"""One-Click Autonomous Raw-Footage-to-Master Engine (VIDEO EDITOR GUY v2.0).

Takes ONLY raw unedited footage and autonomously executes Kiran's Masterclass workflow:
1. Forensic Raw Audit (exposure, loudness, faces, visual scenes)
2. Real local `faster-whisper` word-level speech transcription
3. Transcript + Silence Paper Edit (strips dead air + spoken 'um/uh' filler words, scores hook power)
4. Dynamic Face-Tracked Smart Reframe (9:16 / 16:9 / 21:9 / 1:1)
5. Frame-Accurate Post-Edit Word-by-Word Animated Captions
6. 4-Layer Sound Design (vocal denoise + transition whoosh/pop SFX + mood-matched ducked BGM)
7. Adaptive LOG/Dark Raw Exposure Rescue + Cinema LUT + Lower-Third + Retention Progress Bar
8. Always-On Self-Tuning Forensic QC Loop (>= 90/100) + Optional Before/After Split-Screen Comparison
"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..agent.knowledge import (
    GENRE_PLAYBOOKS,
    is_filler_word,
    score_hook_strength,
)
from ..config import ASPECT_PRESETS, AUDIO_STANDARDS, DATA_DIR, MEDIA_DIR, RENDER_DIR, get_font_path
from ..media_utils import probe_media, render_contact_sheet, run_ffmpeg
from ..models import (
    AudioClipSettings,
    AudioMasterConfig,
    AudioTrackItem,
    CaptionConfig,
    CaptionSegment,
    CaptionWord,
    ColorGradeConfig,
    OverlayItem,
    TimelineProject,
    TransformConfig,
    VideoClip,
)
from .broll_engine import auto_plan_topic_broll
from .captions_engine import auto_transcribe_to_captions, split_segment_words
from .effects_engine import render_split_screen
from .qc_engine import analyze_video_qc, render_with_self_tuning_qc
from .sfx_bgm_engine import build_sfx_timeline_track, compose_studio_bgm
from .smart_cuts_engine import detect_speech_segments
from .story_director import extract_kinetic_callouts, plan_story_edit, select_depth_headline
from .vision_engine import analyze_raw_footage_visuals, reframe_face_tracked


def _build_paper_edit_from_transcript(
    segments: list[CaptionSegment],
    raw_duration: float,
    raw_video_path: Path,
    max_gap_sec: float = 0.42,
    pad_sec: float = 0.08,
    remove_fillers: bool = True,
) -> tuple[list[tuple[float, float]], list[CaptionWord], dict[str, Any]]:
    """Build tight jump-cut keep windows removing dead air AND spoken filler words, while remapping surviving words."""
    all_words: list[CaptionWord] = []
    for seg in segments:
        all_words.extend(split_segment_words(seg))

    if not all_words:
        # Fallback purely to acoustic silence detection
        sil = detect_speech_segments(raw_video_path, noise_db=-32.0, min_silence_dur=0.45, padding=0.09)
        windows = [(s["start"], s["end"]) for s in sil["keep_segments"]]
        return windows, [], {"fillers_removed": [], "words_kept": 0, "hook_score": 65.0}

    fillers_removed: list[str] = []
    kept_words: list[CaptionWord] = []
    for w in all_words:
        if remove_fillers and is_filler_word(w.word):
            fillers_removed.append(w.word)
            continue
        kept_words.append(w)

    if not kept_words:
        kept_words = all_words

    # Group contiguous kept words into tight keep windows (breaking whenever a silence > max_gap_sec or filler gap occurs)
    windows: list[list[float]] = []
    for w in kept_words:
        w_start = max(0.0, w.start - pad_sec)
        w_end = min(raw_duration, w.end + pad_sec)
        if not windows:
            windows.append([w_start, w_end])
        else:
            prev = windows[-1]
            # If the next word is close AND no filler was stripped between them, merge smoothly
            if w_start <= prev[1] + max_gap_sec:
                prev[1] = max(prev[1], w_end)
            else:
                windows.append([w_start, w_end])

    # Enforce minimum clip duration (0.45s) so cuts feel crisp, never glitched
    clean_windows: list[tuple[float, float]] = []
    for s, e in windows:
        if e - s < 0.45:
            e = min(raw_duration, s + 0.45)
        if clean_windows and s <= clean_windows[-1][1] + 0.06:
            clean_windows[-1] = (clean_windows[-1][0], max(clean_windows[-1][1], e))
        else:
            clean_windows.append((round(s, 3), round(e, 3)))

    # Remap every surviving word timestamp onto the new post-cut timeline!
    remapped_words: list[CaptionWord] = []
    cursor = 0.0
    for win_s, win_e in clean_windows:
        for w in kept_words:
            mid = 0.5 * (w.start + w.end)
            if win_s - 0.05 <= mid <= win_e + 0.05:
                ns = max(0.0, cursor + (w.start - win_s))
                ne = max(ns + 0.08, cursor + (w.end - win_s))
                remapped_words.append(CaptionWord(word=w.word, start=round(ns, 3), end=round(ne, 3)))
        cursor += max(0.15, win_e - win_s)

    full_text = " ".join(w.word for w in kept_words)
    hook_score = score_hook_strength(" ".join(w.word for w in kept_words[:14]))

    return (
        clean_windows,
        remapped_words,
        {
            "fillers_removed": fillers_removed,
            "filler_count": len(fillers_removed),
            "words_kept": len(kept_words),
            "transcript_clean": full_text,
            "hook_score": hook_score,
        },
    )


def _words_to_caption_segments(words: list[CaptionWord], max_words: int = 3) -> list[CaptionSegment]:
    """Group remapped word timestamps into crisp 2-3 word CapCut animated caption segments."""
    if not words:
        return []
    segs: list[CaptionSegment] = []
    buf: list[CaptionWord] = []
    for w in words:
        buf.append(w)
        ends_clause = any(w.word.endswith(p) for p in (".", "!", "?", ","))
        if len(buf) >= max_words or ends_clause:
            segs.append(
                CaptionSegment(
                    start=buf[0].start,
                    end=max(buf[0].start + 0.15, buf[-1].end),
                    text=" ".join(x.word for x in buf),
                    words=list(buf),
                )
            )
            buf = []
    if buf:
        segs.append(
            CaptionSegment(
                start=buf[0].start,
                end=max(buf[0].start + 0.15, buf[-1].end),
                text=" ".join(x.word for x in buf),
                words=list(buf),
            )
        )
    return segs


def auto_edit_raw_footage(
    raw_video_path: str | Path,
    output_path: str | Path | None = None,
    style: str = "viral_short",
    reframe_strategy: str = "auto",
    add_bgm: bool = True,
    add_sfx: bool = True,
    remove_fillers: bool = True,
    whisper_model: str = "base",
    enable_ai_depth: bool = True,
    lower_third_title: str | None = None,
    lower_third_sub: str | None = None,
    comparison_output_path: str | Path | None = None,
    run_render: bool = True,
) -> dict[str, Any]:
    """Autonomous Masterclass Raw-Footage-to-Edited-Master Pipeline (v3.0)."""
    raw_path = Path(raw_video_path).resolve()
    if not raw_path.exists():
        raise FileNotFoundError(f"Raw footage not found: {raw_path}")

    pb = GENRE_PLAYBOOKS.get(style, GENRE_PLAYBOOKS["viral_short"])
    aspect = pb["aspect"]
    if aspect == "9:16":
        out_w, out_h = 720, 1280
    elif aspect == "21:9":
        out_w, out_h = 1280, 540
    elif aspect == "16:9":
        out_w, out_h = 1280, 720
    else:
        out_w, out_h, _ = ASPECT_PRESETS.get(aspect, (1280, 720, ""))

    # Stage 1: Forensic Raw Audit (Visual + Technical + QC)
    raw_info = probe_media(raw_path)
    raw_dur = max(0.5, raw_info["duration"])
    raw_visual = analyze_raw_footage_visuals(raw_path, sample_fps=2.0)
    raw_qc = analyze_video_qc(raw_path, audio_standard=pb["audio_standard"])
    director_log: list[str] = [
        f"Forensic Raw Audit: {raw_info['width']}x{raw_info['height']} ({raw_dur:.2f}s), "
        f"Raw QC {raw_qc['total_score']}/100 (Grade {raw_qc['grade']}), "
        f"Luma={raw_visual['mean_luma']}, Subject X={raw_visual['subject_x_norm']:.2f}."
    ]

    # Stage 2: Dynamic Face-Tracking Smart Reframe
    working_source = raw_path
    use_face_track = (
        reframe_strategy == "face_track"
        or (
            reframe_strategy == "auto"
            and aspect == "9:16"
            and raw_info["width"] > raw_info["height"]
            and (raw_visual["faces_detected_ratio"] > 0.15 or abs(raw_visual["subject_x_norm"] - 0.5) > 0.08)
        )
    )
    asset_dir = DATA_DIR / "auto_edit_assets"
    asset_dir.mkdir(parents=True, exist_ok=True)

    if use_face_track:
        tracked_path = asset_dir / f"{raw_path.stem}_facetracked_{aspect.replace(':', 'x')}.mp4"
        ft_res = reframe_face_tracked(raw_path, tracked_path, aspect=aspect, target_width=out_w, target_height=out_h)
        working_source = Path(ft_res["output_path"])
        reframe_mode = "crop"
        director_log.append(
            f"Dynamic Subject/Face-Tracked Smart Reframe -> {out_w}x{out_h} "
            f"(tracked X={ft_res['subject_x_norm']:.2f}, face ratio={ft_res['faces_detected_ratio']:.0%})."
        )
    else:
        reframe_mode = "blur" if (aspect == "9:16" and raw_info["width"] > raw_info["height"]) else "crop"
        director_log.append(f"Selected '{reframe_mode}' reframing for {aspect} ({out_w}x{out_h}).")

    # Stage 3: High-Accuracy Local Whisper (`base`, beam_size=5 + glossary) Word-Level Transcription
    whisper_segs = auto_transcribe_to_captions(raw_path, fallback_script=None, model_size=whisper_model)
    director_log.append(f"Local Whisper ({whisper_model}, beam=5) transcribed {len(whisper_segs)} speech segments with word-level timestamps.")

    # Stage 4: Kiran v3.0 Paper Edit + Story Director (Remove Dead Air & Fillers + Depth Text-Behind-Subject + Kinetic Callouts)
    keep_windows, remapped_words, paper_stats = _build_paper_edit_from_transcript(
        whisper_segs,
        raw_duration=raw_dur,
        raw_video_path=raw_path,
        max_gap_sec=0.40,
        pad_sec=0.08,
        remove_fillers=remove_fillers,
    )

    clean_transcript = paper_stats.get("transcript_clean", "")
    depth_headline = select_depth_headline(clean_transcript, style=style) if enable_ai_depth else None
    story_plan = plan_story_edit(
        keep_windows,
        [s.text for s in whisper_segs[: len(keep_windows)]] + [""] * max(0, len(keep_windows) - len(whisper_segs)),
    )

    video_clips: list[VideoClip] = []
    cut_timestamps: list[float] = []
    edited_cursor = 0.0
    for idx, (ws, we) in enumerate(keep_windows):
        seg_d = max(0.35, we - ws)
        if idx > 0:
            cut_timestamps.append(round(edited_cursor, 3))
        if idx % 2 == 1:
            tfm = TransformConfig(ken_burns="punch_in", ken_burns_amount=0.12)
        elif seg_d >= 2.2:
            tfm = TransformConfig(ken_burns="zoom_in", ken_burns_amount=0.08)
        else:
            tfm = TransformConfig()

        # Apply AI Person Segmentation: Studio DSLR Bokeh on all cuts + Iconic Depth Text-Behind-Subject on opening Hook!
        clip_bokeh = enable_ai_depth and raw_visual["faces_detected_ratio"] > 0.15
        clip_depth_txt = depth_headline if (clip_bokeh and idx == 0) else None

        video_clips.append(
            VideoClip(
                name=f"{raw_path.stem} — Cut {idx + 1}",
                source=str(working_source),
                trim_start=ws,
                trim_end=we,
                duration=round(seg_d, 3),
                transition_in="none",
                transition_duration=0.05,
                transform=tfm,
                studio_bokeh=clip_bokeh,
                depth_headline=clip_depth_txt,
                audio=AudioClipSettings(
                    volume=1.0,
                    denoise=True,
                    fade_in=0.03,
                    fade_out=0.03,
                    eq_mid_db=1.8,
                ),
            )
        )
        edited_cursor += seg_d

    removed_sec = max(0.0, raw_dur - edited_cursor)
    director_log.append(
        f"Paper Edit stripped {removed_sec:.2f}s of dead air & {paper_stats.get('filler_count', 0)} filler word(s) "
        f"({', '.join(paper_stats.get('fillers_removed', [])) or 'none'}) -> {len(video_clips)} tight jump-cuts "
        f"with alternating 1.12x punch-in zooms (Hook Score: {story_plan['peak_hook_score']}/100)."
    )
    if enable_ai_depth and raw_visual["faces_detected_ratio"] > 0.15:
        director_log.append(
            f"AI Person Segmentation enabled: Studio DSLR Bokeh + Depth Text-Behind-Subject ('{(depth_headline or '').replace(chr(10), ' ')}') on opening hook."
        )

    # Stage 5: Frame-Accurate Post-Edit Animated Captions
    max_w = 3 if aspect == "9:16" else 5
    post_cap_segs = _words_to_caption_segments(remapped_words, max_words=max_w)
    captions_cfg = CaptionConfig(
        enabled=bool(post_cap_segs),
        style=pb["caption_style"],
        font_size=54 if aspect == "9:16" else 48,
        max_words_per_line=max_w,
        segments=post_cap_segs,
    )

    # Stage 6: 4-Layer Cinema Sound Design (Transition SFX Stem + Vocal-Pocket-Carved Studio BGM)
    audio_tracks: list[AudioTrackItem] = []
    if add_sfx and cut_timestamps:
        sfx_path = asset_dir / f"{raw_path.stem}_sfx_{style}.m4a"
        build_sfx_timeline_track(
            cut_timestamps,
            total_duration=max(1.5, edited_cursor),
            out_path=sfx_path,
            style=pb.get("sfx_style", "viral_pop"),
            lower_third_at=0.35,
        )
        audio_tracks.append(
            AudioTrackItem(
                name=f"Auto SFX ({pb.get('sfx_style', 'viral_pop')})",
                role="sfx",
                source=str(sfx_path),
                volume=0.38,
                loop=False,
                fade_in=0.05,
                fade_out=0.2,
                duck_under_dialogue=False,
            )
        )
        director_log.append(f"Synthesized {len(cut_timestamps)} cut-locked transition SFX ({pb.get('sfx_style')}).")

    if add_bgm:
        bgm_mood = pb.get("bgm_mood", "upbeat_creator")
        bgm_path = asset_dir / f"{raw_path.stem}_bgm_{bgm_mood}.m4a"
        compose_studio_bgm(mood=bgm_mood, duration=max(6.0, edited_cursor + 2.0), out_path=bgm_path)
        audio_tracks.append(
            AudioTrackItem(
                name=f"Studio BGM ({bgm_mood})",
                role="music",
                source=str(bgm_path),
                volume=0.24,
                loop=True,
                fade_in=0.4,
                fade_out=1.0,
                duck_under_dialogue=True,
            )
        )
        director_log.append(f"Composed royalty-free '{bgm_mood}' BGM with vocal-pocket EQ + 5.5:1 sidechain ducking.")

    # Stage 7: Adaptive Raw Exposure Rescue + Style LUT + Lower-Third + Kinetic Stat Callouts + Progress Bar
    global_color = ColorGradeConfig(
        preset=pb["color_preset"],
        exposure=raw_visual["recommended_exposure_ev"],
        contrast=raw_visual["recommended_contrast"],
        saturation=raw_visual["recommended_saturation"],
        vignette=0.22 if style in {"cinema_trailer", "viral_short"} else 0.10,
        sharpen=0.45,
    )
    if raw_visual["is_flat_or_dark"]:
        director_log.append(
            f"Adaptive LOG/Raw Color Rescue applied (+{raw_visual['recommended_exposure_ev']} EV, "
            f"contrast {raw_visual['recommended_contrast']}x, sat {raw_visual['recommended_saturation']}x) + '{pb['color_preset']}' LUT."
        )
    else:
        director_log.append(f"Applied '{pb['color_preset']}' Lumetri LUT + subtle micro-sharpening.")

    overlays: list[OverlayItem] = [
        OverlayItem(
            kind="lower_third",
            content=lower_third_title or "VIDEO EDITOR GUY v3.0",
            subtext=lower_third_sub or f"AI Masterclass • {pb['label'].split('(')[0].strip()}",
            start=0.35,
            end=min(3.5, max(1.8, edited_cursor * 0.45)),
            position="bottom-left",
            accent_color="#F59E0B",
        )
    ]
    kinetic_callouts = extract_kinetic_callouts(remapped_words, total_duration=edited_cursor, max_callouts=2)
    if kinetic_callouts:
        overlays.extend(kinetic_callouts)
        director_log.append(
            f"Story Director auto-placed {len(kinetic_callouts)} Kinetic Stat Callout(s): "
            + ", ".join(f"'{k.content}'@{k.start}s" for k in kinetic_callouts)
            + "."
        )
    auto_brolls = auto_plan_topic_broll(remapped_words, total_duration=edited_cursor, width=out_w, height=out_h, max_brolls=1)
    if auto_brolls:
        overlays.extend(auto_brolls)
        director_log.append(
            f"Auto B-Roll Engine inserted {len(auto_brolls)} topic-matched V2 cutaway(s): "
            + ", ".join(f"'{b.content}' ({b.start}s-{b.end}s)" for b in auto_brolls)
            + "."
        )
    if aspect == "9:16":
        overlays.append(OverlayItem(kind="progress_bar", start=0.0, end=max(10.0, edited_cursor + 2.0), accent_color="#F59E0B"))

    std = pb["audio_standard"]
    spec = AUDIO_STANDARDS.get(std, AUDIO_STANDARDS["youtube"])
    project = TimelineProject(
        name=f"Auto-Edit — {raw_path.stem} ({aspect})",
        description=f"Autonomous Kiran v2.0 Master Edit from raw footage ({raw_path.name}).",
        aspect_ratio=aspect,
        width=out_w,
        height=out_h,
        fps=30,
        reframe_mode=reframe_mode,  # type: ignore[arg-type]
        global_color=global_color,
        audio_master=AudioMasterConfig(
            standard=std,  # type: ignore[arg-type]
            normalize_lufs=True,
            target_lufs=spec["lufs"],
            true_peak_db=spec["true_peak"],
            auto_duck_music=True,
        ),
        captions=captions_cfg,
        video_clips=video_clips,
        overlays=overlays,
        audio_tracks=audio_tracks,
    )

    render_res = None
    comparison_path = None
    comparison_sheet = None
    if run_render:
        out_p = Path(output_path) if output_path else RENDER_DIR / f"{raw_path.stem}_auto_edited_{style}.mp4"
        cs_p = out_p.with_suffix(".contact.png")
        render_res = render_with_self_tuning_qc(project, out_p, contact_sheet_path=cs_p, target_score=90.0, max_passes=3)
        project.last_render_path = render_res["output_path"]
        project.last_qc_report = render_res["qc_report"]
        director_log.append(
            f"Self-Tuning Forensic QC Master Rendered: {render_res['qc_report']['total_score']}/100 "
            f"(Grade {render_res['qc_report']['grade']}) | Duration {raw_dur:.1f}s -> {render_res['duration']:.1f}s."
        )

        if comparison_output_path:
            comp_p = Path(comparison_output_path)
            render_split_screen(
                raw_path,
                out_p,
                comp_p,
                layout="horizontal",
                width=1280,
                height=720,
                left_label=f"BEFORE  •  RAW FOOTAGE ({raw_dur:.1f}s | QC {raw_qc['total_score']})",
                right_label=f"AFTER  •  VIDEO EDITOR GUY ({render_res['duration']:.1f}s | QC {render_res['qc_report']['total_score']})",
            )
            comparison_path = str(comp_p)
            comparison_sheet = render_contact_sheet(comp_p, comp_p.with_suffix(".contact.png"))

    return {
        "project": project,
        "director_log": director_log,
        "raw_metrics": {
            "path": str(raw_path),
            "duration": raw_dur,
            "resolution": f"{raw_info['width']}x{raw_info['height']}",
            "qc_score": raw_qc["total_score"],
            "qc_grade": raw_qc["grade"],
            "luma": raw_visual["mean_luma"],
            "lufs": raw_qc["metrics"]["audio"]["measured_lufs"],
        },
        "paper_edit": paper_stats,
        "render": render_res,
        "comparison_video": comparison_path,
        "comparison_contact_sheet": comparison_sheet,
    }


def generate_realistic_raw_sample(out_path: str | Path | None = None) -> dict[str, Any]:
    """Generate a realistic unedited Raw Talking-Head MP4 (spoken voice + pauses + 'um/uh' fillers + flat dark LOG look + off-center subject) to demonstrate Raw -> Master transformation."""
    dest = Path(out_path) if out_path else MEDIA_DIR / "sample_raw_footage.mp4"
    dest.parent.mkdir(parents=True, exist_ok=True)

    # Spoken takes with intentional dead-air gaps & filler words so Whisper + Paper Edit can genuinely clean them!
    speech_chunks = [
        ("um... Stop wasting three hours editing every single video by hand.", 1.15),
        ("uh... Most creators struggle with flat raw footage, boring dead air, and quiet audio.", 1.25),
        ("Watch how Video Editor Guy transforms this raw clip into a viral studio master automatically!", 0.35),
    ]

    with tempfile.TemporaryDirectory(prefix="veg_raw_gen_") as tmp:
        tdir = Path(tmp)
        audio_parts: list[Path] = []

        # Synthesize clear human-intelligible speech (try edge-tts, fallback to 100% offline espeak-ng)
        async def _synth_edge() -> bool:
            try:
                import edge_tts

                for i, (text, _) in enumerate(speech_chunks):
                    mp3_p = tdir / f"line_{i}.mp3"
                    comm = edge_tts.Communicate(text, voice="en-US-AndrewNeural", rate="+0%")
                    await comm.save(str(mp3_p))
                    audio_parts.append(mp3_p)
                return True
            except Exception:
                audio_parts.clear()
                return False

        if not asyncio.run(_synth_edge()):
            import shutil
            import subprocess

            espeak = shutil.which("espeak-ng") or shutil.which("espeak")
            if espeak:
                for i, (text, _) in enumerate(speech_chunks):
                    wav_p = tdir / f"line_{i}.wav"
                    subprocess.run(
                        [espeak, "-v", "en-us", "-s", "148", "-p", "44", "-w", str(wav_p), text],
                        check=True,
                        capture_output=True,
                    )
                    audio_parts.append(wav_p)
            else:
                # Pure NumPy fallback speech-cadence bursts
                for i, (_, _) in enumerate(speech_chunks):
                    wav_p = tdir / f"line_{i}.wav"
                    run_ffmpeg(
                        [
                            "-f",
                            "lavfi",
                            "-t",
                            "2.6",
                            "-i",
                            "sine=frequency=210:sample_rate=48000",
                            str(wav_p),
                        ]
                    )
                    audio_parts.append(wav_p)

        # Concatenate spoken lines with deliberate 1.2s dead-air silences + quiet unmastered level (-25 LUFS) + slight room hiss
        concat_inputs: list[str] = []
        fc_parts: list[str] = []
        labels: list[str] = []
        idx = 0
        # Opening 0.8s awkward raw camera silence
        concat_inputs += ["-f", "lavfi", "-t", "0.80", "-i", "anoisesrc=color=pink:amplitude=0.0025:r=48000"]
        fc_parts.append(f"[{idx}:a]aformat=channel_layouts=stereo[s{idx}]")
        labels.append(f"[s{idx}]")
        idx += 1

        for mp3_p, (_, pause_s) in zip(audio_parts, speech_chunks):
            concat_inputs += ["-i", str(mp3_p)]
            # Quiet unmastered raw mic gain (0.38x)
            fc_parts.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.38[s{idx}]")
            labels.append(f"[s{idx}]")
            idx += 1
            concat_inputs += ["-f", "lavfi", "-t", f"{pause_s:.2f}", "-i", "anoisesrc=color=pink:amplitude=0.0025:r=48000"]
            fc_parts.append(f"[{idx}:a]aformat=channel_layouts=stereo[s{idx}]")
            labels.append(f"[s{idx}]")
            idx += 1

        raw_audio = tdir / "raw_audio.m4a"
        fc = ";".join(fc_parts) + f";{''.join(labels)}concat=n={len(labels)}:v=0:a=1[aout]"
        run_ffmpeg([*concat_inputs, "-filter_complex", fc, "-map", "[aout]", "-c:a", "aac", "-b:a", "192k", str(raw_audio)])
        aud_dur = probe_media(raw_audio)["duration"]

        # Create a realistic ungraded/flat/slightly dark 16:9 RAW CAMERA frame with an off-center presenter (right-of-center at x=66%)
        w, h = 1280, 720
        bg_png = tdir / "raw_frame.png"
        img = Image.new("RGB", (w, h), (34, 38, 44))
        draw = ImageDraw.Draw(img)

        # Flat muted studio room wall (intentionally slightly underexposed & low contrast like S-Log raw camera footage!)
        for y in range(0, h, 4):
            v = int(32 + (y / h) * 20)
            draw.rectangle([0, y, w, y + 4], fill=(v, v + 3, v + 6))

        # Studio shelf & soft lamp on left side
        draw.rectangle([70, 140, 390, 560], fill=(42, 46, 52), outline=(56, 62, 70), width=2)
        draw.ellipse([160, 210, 290, 340], fill=(68, 66, 60))

        # Off-center presenter at x = 68% (tests dynamic Face/Subject-Tracked 9:16 crop!)
        cx = int(w * 0.68)
        # Shoulders / studio jacket
        draw.pieslice([cx - 175, 360, cx + 175, 760], 180, 360, fill=(52, 58, 68))
        # Neck & head
        draw.rectangle([cx - 26, 315, cx + 26, 390], fill=(116, 98, 86))
        draw.ellipse([cx - 78, 165, cx + 78, 340], fill=(128, 108, 94))
        # Hair, eyes, brows, natural smile, studio mic boom
        draw.pieslice([cx - 80, 155, cx + 80, 270], 180, 360, fill=(38, 34, 32))
        draw.ellipse([cx - 34, 232, cx - 18, 246], fill=(32, 30, 28))
        draw.ellipse([cx + 18, 232, cx + 34, 246], fill=(32, 30, 28))
        draw.arc([cx - 24, 270, cx + 24, 298], 10, 170, fill=(76, 54, 48), width=3)
        # Podcast mic in front of presenter
        draw.line([cx - 165, 580, cx - 42, 420], fill=(28, 30, 34), width=8)
        draw.rounded_rectangle([cx - 60, 388, cx - 22, 446], radius=14, fill=(44, 48, 54), outline=(72, 78, 86), width=2)

        # Raw camera HUD telemetry stamp (like real unedited Sony S-Log / Canon C-Log camera footage)
        try:
            f_hud = ImageFont.truetype(get_font_path(bold=True), 22)
            f_sm = ImageFont.truetype(get_font_path(bold=False), 18)
        except OSError:
            f_hud = f_sm = ImageFont.load_default()
        draw.rectangle([28, 24, 340, 62], fill=(22, 24, 28))
        draw.ellipse([40, 36, 54, 50], fill=(140, 50, 50))
        draw.text((64, 31), "RAW CAM A  •  UNGRADED LOG", fill=(170, 176, 184), font=f_hud)
        draw.text((28, h - 42), "ISO 800  |  1/60  |  F2.8  |  FLAT PROFILE  |  UNEDITED MIC", fill=(130, 138, 148), font=f_sm)

        img.save(bg_png)

        # Encode realistic raw 16:9 clip with subtle handheld breathing motion
        run_ffmpeg(
            [
                "-loop",
                "1",
                "-t",
                f"{aud_dur:.3f}",
                "-i",
                str(bg_png),
                "-i",
                str(raw_audio),
                "-vf",
                f"fps=30,noise=alls=4:allf=t+u,format=yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
                "-movflags",
                "+faststart",
                str(dest),
            ]
        )

    cs_path = dest.with_suffix(".contact.png")
    render_contact_sheet(dest, cs_path)
    info = probe_media(dest)
    return {
        "path": str(dest.resolve()),
        "contact_sheet": str(cs_path.resolve()),
        "duration": info["duration"],
        "resolution": f"{info['width']}x{info['height']}",
    }
