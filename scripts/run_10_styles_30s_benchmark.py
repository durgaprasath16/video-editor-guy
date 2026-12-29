"""Generate ONE 30-second master spoken video and render 10 completely different Masterclass edit styles,
audit all 10 with Chief Editor 5-Pillar IQ, compute Overall Mean, and run the Inside Self-Tuner & Next-Version Upgrader."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from video_editor_guy.config import DATA_DIR, RENDER_DIR, get_font_path
from video_editor_guy.engines.broll_engine import synthesize_motion_broll_clip
from video_editor_guy.engines.captions_engine import auto_transcribe_to_captions, split_segment_words
from video_editor_guy.engines.qc_engine import render_with_self_tuning_qc
from video_editor_guy.engines.self_tuner_upgrader import (
    InsideTuner,
    NextVersionUpgrader,
    chief_editor_audit_video,
)
from video_editor_guy.engines.sfx_bgm_engine import build_sfx_timeline_track, compose_studio_bgm
from video_editor_guy.engines.story_director import extract_kinetic_callouts
from video_editor_guy.engines.timeline_engine import render_timeline_project
from video_editor_guy.engines.vision_engine import reframe_face_tracked
from video_editor_guy.media_utils import probe_media, render_contact_sheet, run_ffmpeg
from video_editor_guy.models import (
    AudioClipSettings,
    AudioMasterConfig,
    AudioTrackItem,
    CaptionConfig,
    CaptionSegment,
    ColorGradeConfig,
    OverlayItem,
    TimelineProject,
    TransformConfig,
    VideoClip,
)

OUT_DIR = RENDER_DIR / "ten_styles_30s"


def build_shared_30s_source(dest: Path) -> Path:
    """Create ONE authentic 30-second spoken 16:9 studio source clip shared identically across all 10 edit styles."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and 29.0 <= probe_media(dest)["duration"] <= 31.0:
        return dest

    # 6 punchy spoken lines calibrated to hit ~30.0 seconds cleanly at broadcast pace
    lines = [
        ("Stop wasting three hours editing every video by hand.", 0.30),
        ("Raw footage often suffers from flat color, awkward pauses, and uneven audio.", 0.30),
        ("Video Editor Guy fuses Premiere Pro precision with CapCut speed for free.", 0.30),
        ("Local Whisper strips dead air and locks animated captions in perfect sync.", 0.30),
        ("AI depth bokeh, topic B-roll cutaways, cinema color grades, and broadcast sound run automatically.", 0.30),
        ("From raw clip to a studio master in thirty seconds flat!", 0.40),
    ]

    espeak = shutil.which("espeak-ng") or shutil.which("espeak")
    if not espeak:
        raise RuntimeError("espeak-ng is required to synthesize the 30-second shared spoken master.")

    with tempfile.TemporaryDirectory(prefix="veg_src30_") as tmp:
        tdir = Path(tmp)
        inputs: list[str] = []
        fc: list[str] = []
        lbls: list[str] = []
        idx = 0
        for i, (text, pause_s) in enumerate(lines):
            wav_p = tdir / f"l_{i}.wav"
            subprocess.run([espeak, "-v", "en-us", "-s", "162", "-p", "44", "-w", str(wav_p), text], check=True, capture_output=True)
            inputs += ["-i", str(wav_p)]
            fc.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.88[a{idx}]")
            lbls.append(f"[a{idx}]")
            idx += 1
            inputs += ["-f", "lavfi", "-t", f"{pause_s:.2f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
            fc.append(f"[{idx}:a]aformat=channel_layouts=stereo[a{idx}]")
            lbls.append(f"[a{idx}]")
            idx += 1

        aud_p = tdir / "narration_30s.m4a"
        run_ffmpeg(
            [
                *inputs,
                "-filter_complex",
                ";".join(fc) + f";{''.join(lbls)}concat=n={len(lbls)}:v=0:a=1[aout]",
                "-map",
                "[aout]",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                str(aud_p),
            ]
        )
        dur = probe_media(aud_p)["duration"]
        # Fit gently to exact 30.00s (pad if slightly under, gentle atempo if slightly over)
        if dur > 30.4:
            tempo = min(1.35, max(1.01, dur / 29.8))
            aud_fit = tdir / "narration_30s_fit.m4a"
            run_ffmpeg(["-i", str(aud_p), "-af", f"atempo={tempo:.4f},apad=pad_dur=0.6,atrim=0:30.00", "-c:a", "aac", "-b:a", "192k", str(aud_fit)])
            aud_p = aud_fit
            dur = 30.0
        elif dur < 29.6:
            pad_s = round(30.0 - dur, 2)
            aud_padded = tdir / "narration_30s_pad.m4a"
            run_ffmpeg(
                [
                    "-i",
                    str(aud_p),
                    "-af",
                    f"apad=pad_dur={pad_s:.2f},atrim=0:30.00",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    str(aud_padded),
                ]
            )
            aud_p = aud_padded
            dur = 30.0

        # Properly key-lit 16:9 broadcast studio presenter scene (off-center at x=64% so face-tracking is genuinely exercised!)
        # True 30fps live animation: subtle speaking mouth motion, natural blink, and live studio monitor waveform!
        import math

        w, h, fps = 1280, 720, 30
        base_img = Image.new("RGB", (w, h), (42, 54, 72))
        draw = ImageDraw.Draw(base_img)
        for y in range(0, h, 4):
            f = y / h
            draw.rectangle([0, y, w, y + 4], fill=(int(46 + 38 * f), int(62 + 42 * f), int(84 + 48 * f)))
        # Bright studio key-light softbox glow + cool cyan rim lights (zero false skin-tone interference!)
        draw.ellipse([40, 80, 440, 480], fill=(34, 84, 108))
        draw.ellipse([640, 60, 1020, 440], fill=(44, 96, 134))
        draw.rounded_rectangle([85, 145, 425, 575], radius=14, fill=(44, 58, 76), outline=(104, 132, 162), width=3)
        draw.rounded_rectangle([118, 192, 392, 360], radius=10, fill=(22, 34, 50), outline=(6, 182, 212), width=3)
        # Studio desk edge
        draw.rectangle([0, 610, w, h], fill=(36, 46, 62))
        draw.line([(0, 610), (w, 610)], fill=(96, 128, 160), width=3)

        cx = int(w * 0.64)
        # Presenter shoulders, collar, neck, head, hair, broadcast mic
        draw.pieslice([cx - 190, 362, cx + 190, 768], 180, 360, fill=(68, 92, 122))
        draw.polygon([(cx - 42, 376), (cx + 42, 376), (cx, 446)], fill=(230, 238, 248))
        draw.rectangle([cx - 28, 315, cx + 28, 395], fill=(198, 162, 138))
        draw.ellipse([cx - 84, 156, cx + 84, 342], fill=(214, 174, 148))
        draw.pieslice([cx - 86, 144, cx + 86, 266], 180, 360, fill=(36, 32, 30))
        # Broadcast boom arm & condenser mic
        draw.line([cx - 180, 608, cx - 44, 422], fill=(28, 34, 42), width=8)
        draw.rounded_rectangle([cx - 66, 384, cx - 22, 448], radius=14, fill=(48, 56, 68), outline=(140, 158, 180), width=2)

        raw_vid = tdir / "studio_anim_noaudio.mp4"
        total_frames = max(30, int(round(dur * fps)))
        enc_cmd = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-vcodec",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{w}x{h}",
            "-r",
            str(fps),
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-an",
            str(raw_vid),
        ]
        proc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE)
        assert proc.stdin is not None
        try:
            for fi in range(total_frames):
                t = fi / fps
                frame = base_img.copy()
                fd = ImageDraw.Draw(frame)
                # Natural blink every 3.8s
                blinking = (t % 3.8) > 3.68
                if blinking:
                    fd.line([(cx - 36, 239), (cx - 18, 239)], fill=(28, 24, 24), width=3)
                    fd.line([(cx + 18, 239), (cx + 36, 239)], fill=(28, 24, 24), width=3)
                else:
                    fd.ellipse([cx - 35, 230, cx - 18, 247], fill=(24, 22, 22))
                    fd.ellipse([cx + 18, 230, cx + 35, 247], fill=(24, 22, 22))
                    fd.ellipse([cx - 29, 233, cx - 24, 238], fill=(248, 250, 252))
                    fd.ellipse([cx + 24, 233, cx + 29, 238], fill=(248, 250, 252))
                # Animated speaking mouth cadence
                open_h = int(4 + 9 * abs(math.sin(t * 9.5)) * (0.55 + 0.45 * math.cos(t * 3.1)))
                fd.rounded_rectangle([cx - 22, 280 - open_h // 2, cx + 22, 284 + open_h // 2], radius=6, fill=(118, 68, 62))
                # Live animated waveform bars inside the studio desk monitor
                for bi in range(14):
                    bh = int(16 + 96 * abs(math.sin(t * 6.0 + bi * 0.48)) * (0.6 + 0.4 * math.cos(t * 2.2 + bi * 0.3)))
                    bx = 136 + bi * 17
                    col = (6, 182, 212) if bi % 3 else (245, 158, 11)
                    fd.rounded_rectangle([bx, 344 - bh, bx + 11, 344], radius=3, fill=col)
                # Subtle live ON-AIR tally LED pulse
                led_col = (239, 68, 68) if int(t * 2) % 2 == 0 else (180, 42, 42)
                fd.ellipse([132, 386, 148, 402], fill=led_col)
                proc.stdin.write(frame.tobytes())
        finally:
            proc.stdin.close()
            proc.wait(timeout=90)

        run_ffmpeg(
            [
                "-i",
                str(raw_vid),
                "-i",
                str(aud_p),
                "-c:v",
                "copy",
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
    return dest


def _slice_clips(
    src_path: str,
    total_dur: float,
    cut_points: list[float],
    transitions: list[str],
    trans_dur: float = 0.0,
    kb_cycle: list[str] | None = None,
    j_cut: float = 0.0,
    l_cut: float = 0.0,
    bokeh: bool = False,
    depth_headline: str | None = None,
    title_intro: tuple[str, str] | None = None,
) -> list[VideoClip]:
    kb = kb_cycle or ["none", "punch_in", "zoom_in", "punch_in", "zoom_out", "punch_in"]
    clips: list[VideoClip] = []
    if title_intro:
        clips.append(
            VideoClip(
                name="Title Intro",
                source="title:intro",
                clip_type="title_card",
                duration=2.2,
                title_text=title_intro[0],
                subtitle_text=title_intro[1],
                accent_color="#F59E0B",
            )
        )

    pts = [0.0] + [p for p in cut_points if 0.8 < p < total_dur - 0.8] + [total_dur]
    for i in range(len(pts) - 1):
        s, e = pts[i], pts[i + 1]
        # Slightly pad end when transitions overlap so final duration stays ~30s!
        ov_pad = trans_dur if (i > 0 and trans_dur > 0.05) else 0.0
        e_adj = min(total_dur, e + ov_pad)
        d = max(0.8, e_adj - s)
        tr = transitions[(i - 1) % len(transitions)] if (i > 0 and transitions) else "none"
        if title_intro and i == 0 and transitions:
            tr = transitions[0]
        clips.append(
            VideoClip(
                name=f"Beat {i + 1}",
                source=src_path,
                trim_start=round(s, 3),
                trim_end=round(e_adj, 3),
                duration=round(d, 3),
                transition_in=tr,
                transition_duration=trans_dur if tr != "none" else 0.05,
                transform=TransformConfig(ken_burns=kb[i % len(kb)], ken_burns_amount=0.12 if kb[i % len(kb)] == "punch_in" else 0.08),  # type: ignore[arg-type]
                studio_bokeh=bokeh and (i == 0 or i == 2),
                depth_headline=depth_headline if (bokeh and depth_headline and i == 0) else None,
                audio=AudioClipSettings(volume=1.0, denoise=True, eq_mid_db=1.6, j_cut_offset=j_cut, l_cut_offset=l_cut),
            )
        )
    return clips


def _shift_captions(segs: list[CaptionSegment], offset: float) -> list[CaptionSegment]:
    out: list[CaptionSegment] = []
    for s in segs:
        ws = [w.model_copy(update={"start": round(w.start + offset, 3), "end": round(w.end + offset, 3)}) for w in split_segment_words(s)]
        out.append(CaptionSegment(start=round(s.start + offset, 3), end=round(s.end + offset, 3), text=s.text, words=ws))
    return out


def build_ten_style_specs(
    src_16x9: Path,
    src_9x16: Path,
    src_1x1: Path,
    src_4x5: Path,
    total_dur: float,
    base_segs: list[CaptionSegment],
    brolls: dict[str, str],
    bgms: dict[str, str],
    sfx_tracks: dict[str, str],
) -> list[tuple[str, str, TimelineProject]]:
    """Construct 10 radically different 30-second Masterclass edit styles using the EXACT SAME spoken content."""
    all_words = [w for s in base_segs for w in split_segment_words(s)]
    callouts = extract_kinetic_callouts(all_words, total_duration=total_dur, max_callouts=2)

    specs: list[tuple[str, str, TimelineProject]] = []

    # 1. Viral Hormozi Short (9:16) — Face-Tracked + AI Bokeh + Depth Text-Behind-Subject + B-Roll + Kinetic Badges
    p1 = TimelineProject(
        name="01 Viral Hormozi Short (9:16)",
        aspect_ratio="9:16",
        width=720,
        height=1280,
        fps=30,
        export_profile="standard",
        global_color=ColorGradeConfig(preset="vivid_youtube", exposure=0.12, contrast=1.10, sharpen=0.4),
        audio_master=AudioMasterConfig(standard="reels_shorts", target_lufs=-13.0, true_peak_db=-1.2, normalize_lufs=True, auto_duck_music=True),
        captions=CaptionConfig(enabled=True, style="hormozi_bold", font_family="Lato", animation="pop_bounce", font_size=54, max_words_per_line=3, segments=base_segs),
        video_clips=_slice_clips(
            str(src_9x16), total_dur, [5.0, 10.5, 16.0, 21.5, 26.0], ["none"], 0.0,
            kb_cycle=["none", "punch_in", "zoom_in", "punch_in", "zoom_out", "punch_in"],
            bokeh=True, depth_headline="SAVE 3\nHOURS",
        ),
        overlays=[
            OverlayItem(kind="broll", content="Workflow B-Roll", source=brolls["time_saving_9x16"], start=8.5, end=12.0, fade_duration=0.22),
            OverlayItem(kind="broll", content="Audio Mix B-Roll", source=brolls["audio_master_9x16"], start=19.5, end=23.0, fade_duration=0.22),
            OverlayItem(kind="lower_third", content="VIDEO EDITOR GUY v5.0", subtext="01 • VIRAL HORMOZI SHORT", start=0.4, end=3.8, position="bottom-left"),
            *callouts,
            OverlayItem(kind="progress_bar", start=0.0, end=35.0, accent_color="#FACC15"),
        ],
        audio_tracks=[
            AudioTrackItem(name="SFX Viral Pop", role="sfx", source=sfx_tracks["viral_pop"], volume=0.35, duck_under_dialogue=False),
            AudioTrackItem(name="BGM Upbeat", role="music", source=bgms["upbeat_creator"], volume=0.22, loop=True, duck_under_dialogue=True),
        ],
    )
    specs.append(("01_viral_hormozi_9x16", "01. Viral Hormozi Short (9:16)", p1))

    # 2. Hollywood Cinema Trailer (21:9) — Anamorphic + Title Card + Teal & Orange + J/L Cuts + Fadeblack + Cinema Sub
    p2 = TimelineProject(
        name="02 Hollywood Cinema Trailer (21:9)",
        aspect_ratio="21:9",
        width=1280,
        height=540,
        fps=30,
        export_profile="standard",
        global_color=ColorGradeConfig(preset="teal_orange", vignette=0.38, contrast=1.12),
        audio_master=AudioMasterConfig(standard="cinema", target_lufs=-16.0, true_peak_db=-1.5, normalize_lufs=True, auto_duck_music=True),
        captions=CaptionConfig(enabled=True, style="cinema_sub", font_family="Liberation Serif", animation="fade_clean", font_size=42, max_words_per_line=7, position="bottom", segments=_shift_captions(base_segs, 1.9)),
        video_clips=_slice_clips(
            str(src_16x9), total_dur - 1.8, [7.5, 15.0, 22.0], ["fadeblack", "dissolve", "fadeblack"], 0.45,
            kb_cycle=["zoom_in", "pan_right", "zoom_out", "zoom_in"],
            j_cut=0.45, l_cut=0.35, title_intro=("THE FUTURE OF EDITING", "A VIDEO EDITOR GUY PRODUCTION"),
        ),
        overlays=[
            OverlayItem(kind="broll", content="Cinema Color B-Roll", source=brolls["color_cinema_16x9"], start=11.0, end=14.8, fade_duration=0.35),
            OverlayItem(kind="badge", content="ANAMORPHIC 21:9", subtext="TEAL & ORANGE MASTER", start=2.8, end=6.2, position="top-right"),
        ],
        audio_tracks=[
            AudioTrackItem(name="SFX Cinema Hits", role="sfx", source=sfx_tracks["cinema_hit"], volume=0.36, duck_under_dialogue=False),
            AudioTrackItem(name="BGM Cinema Epic", role="music", source=bgms["cinematic_epic"], volume=0.25, loop=True, duck_under_dialogue=True),
        ],
    )
    specs.append(("02_hollywood_cinema_21x9", "02. Hollywood Cinema Trailer (21:9)", p2))

    # 3. Ali Abdaal YouTube Explainer (16:9) — Kodak 2383 + Glass Pill Captions + 2 B-Rolls + Lower-Third
    p3 = TimelineProject(
        name="03 Ali Abdaal YouTube Explainer (16:9)",
        aspect_ratio="16:9",
        width=1280,
        height=720,
        fps=30,
        export_profile="standard",
        global_color=ColorGradeConfig(preset="kodak_2383", exposure=0.08),
        audio_master=AudioMasterConfig(standard="youtube", target_lufs=-14.0, true_peak_db=-1.2, normalize_lufs=True, auto_duck_music=True),
        captions=CaptionConfig(enabled=True, style="ali_abdaal_pill", font_family="Roboto", animation="slide_rise", font_size=46, max_words_per_line=5, segments=base_segs),
        video_clips=_slice_clips(
            str(src_16x9), total_dur, [6.5, 13.5, 20.5, 25.5], ["smoothleft", "dissolve", "smoothright", "fade"], 0.30,
            kb_cycle=["zoom_in", "punch_in", "none", "zoom_out", "punch_in"], j_cut=0.35, bokeh=True,
        ),
        overlays=[
            OverlayItem(kind="broll", content="Workflow B-Roll", source=brolls["time_saving_16x9"], start=6.8, end=10.5, fade_duration=0.25),
            OverlayItem(kind="broll", content="AI Studio B-Roll", source=brolls["ai_studio_16x9"], start=18.0, end=21.8, fade_duration=0.25),
            OverlayItem(kind="lower_third", content="KIRAN v5.0 STUDIO", subtext="YouTube Pro Explainer • Kodak 2383", start=0.5, end=4.2, position="bottom-left"),
            *callouts[:1],
        ],
        audio_tracks=[
            AudioTrackItem(name="SFX Clean Whoosh", role="sfx", source=sfx_tracks["clean_whoosh"], volume=0.34, duck_under_dialogue=False),
            AudioTrackItem(name="BGM Upbeat", role="music", source=bgms["upbeat_creator"], volume=0.20, loop=True, duck_under_dialogue=True),
        ],
    )
    specs.append(("03_ali_abdaal_youtube_16x9", "03. Ali Abdaal YouTube Explainer (16:9)", p3))

    # 4. Cyberpunk Neon Beat-Sync (9:16) — Rapid Rhythm Cuts + Zoomin + Neon Cyber Glow + Crimson Progress Bar
    p4 = TimelineProject(
        name="04 Cyberpunk Neon Beat-Sync (9:16)",
        aspect_ratio="9:16",
        width=720,
        height=1280,
        fps=30,
        export_profile="standard",
        global_color=ColorGradeConfig(preset="cyberpunk_neon", exposure=0.10, sharpen=0.5),
        audio_master=AudioMasterConfig(standard="reels_shorts", target_lufs=-13.0, true_peak_db=-1.2, normalize_lufs=True, auto_duck_music=True),
        captions=CaptionConfig(enabled=True, style="neon_cyber", font_family="Ubuntu", animation="glow_pulse", highlight_color="#F43F5E", font_size=54, max_words_per_line=3, segments=base_segs),
        video_clips=_slice_clips(
            str(src_9x16), total_dur, [3.8, 7.6, 11.4, 15.2, 19.0, 22.8, 26.4], ["zoomin", "smoothleft", "radial", "zoomin", "smoothright", "zoomin", "wipeleft"], 0.24,
            kb_cycle=["punch_in", "zoom_in", "punch_in", "zoom_out"], bokeh=True,
        ),
        overlays=[
            OverlayItem(kind="broll", content="Cyber AI B-Roll", source=brolls["ai_studio_9x16"], start=11.5, end=15.0, fade_duration=0.18),
            OverlayItem(kind="badge", content="128 BPM BEAT-SYNC", subtext="CYBERPUNK NEON", start=0.4, end=3.6, position="top-right", accent_color="#F43F5E"),
            OverlayItem(kind="progress_bar", start=0.0, end=35.0, accent_color="#F43F5E"),
        ],
        audio_tracks=[
            AudioTrackItem(name="SFX Cinema Hits", role="sfx", source=sfx_tracks["cinema_hit"], volume=0.34, duck_under_dialogue=False),
            AudioTrackItem(name="BGM Cyber Drive", role="music", source=bgms["cyber_drive"], volume=0.24, loop=True, duck_under_dialogue=True),
        ],
    )
    specs.append(("04_cyberpunk_beatsync_9x16", "04. Cyberpunk Neon Beat-Sync (9:16)", p4))

    # 5. Luxury Editorial Portrait (4:5) — Fuji Eterna + AI Bokeh + Noto Serif Display Gold + Soft Dissolves
    p5 = TimelineProject(
        name="05 Luxury Editorial Portrait (4:5)",
        aspect_ratio="4:5",
        width=864,
        height=1080,
        fps=30,
        export_profile="standard",
        global_color=ColorGradeConfig(preset="fuji_eterna", exposure=0.14, contrast=1.08, vignette=0.22),
        audio_master=AudioMasterConfig(standard="youtube", target_lufs=-14.0, true_peak_db=-1.2, normalize_lufs=True, auto_duck_music=True),
        captions=CaptionConfig(enabled=True, style="editorial_serif", font_family="Noto Serif Display", animation="slide_rise", font_size=50, max_words_per_line=4, segments=base_segs),
        video_clips=_slice_clips(
            str(src_4x5), total_dur, [7.5, 15.0, 22.5], ["dissolve", "fade", "dissolve"], 0.40,
            kb_cycle=["zoom_in", "zoom_out", "pan_right", "zoom_in"], bokeh=True,
        ),
        overlays=[
            OverlayItem(kind="broll", content="Color Cinema B-Roll", source=brolls["color_cinema_16x9"], start=14.0, end=17.8, fade_duration=0.35),
            OverlayItem(kind="lower_third", content="EDITORIAL EDITION", subtext="FUJI ETERNA • NOTO SERIF", start=0.6, end=4.0, position="bottom-left", accent_color="#FBBF24"),
        ],
        audio_tracks=[
            AudioTrackItem(name="SFX Clean Whoosh", role="sfx", source=sfx_tracks["clean_whoosh"], volume=0.30, duck_under_dialogue=False),
            AudioTrackItem(name="BGM Lo-Fi Chill", role="music", source=bgms["lofi_podcast"], volume=0.22, loop=True, duck_under_dialogue=True),
        ],
    )
    specs.append(("05_luxury_editorial_4x5", "05. Luxury Editorial Portrait (4:5)", p5))

    # 6. AI Developer Tech Breakdown (16:9) — Clean Rec.709 + DejaVu Sans Mono Terminal Captions + 2 Motion Tech B-Rolls
    p6 = TimelineProject(
        name="06 AI Developer Tech Breakdown (16:9)",
        aspect_ratio="16:9",
        width=1280,
        height=720,
        fps=30,
        export_profile="standard",
        global_color=ColorGradeConfig(preset="clean_rec709", exposure=0.10, sharpen=0.6),
        audio_master=AudioMasterConfig(standard="youtube", target_lufs=-14.0, true_peak_db=-1.2, normalize_lufs=True, auto_duck_music=True),
        captions=CaptionConfig(enabled=True, style="typewriter_mono", font_family="DejaVu Sans Mono", animation="pop_bounce", font_size=42, max_words_per_line=5, segments=base_segs),
        video_clips=_slice_clips(
            str(src_16x9), total_dur, [6.0, 12.5, 19.0, 24.5], ["wipeleft", "smoothleft", "wiperight", "fade"], 0.25,
            kb_cycle=["none", "punch_in", "zoom_in", "punch_in", "none"], bokeh=True,
        ),
        overlays=[
            OverlayItem(kind="broll", content="AI Studio Tech B-Roll", source=brolls["ai_studio_16x9"], start=9.0, end=12.8, fade_duration=0.20),
            OverlayItem(kind="broll", content="Audio Stack B-Roll", source=brolls["audio_master_16x9"], start=20.0, end=23.6, fade_duration=0.20),
            OverlayItem(kind="badge", content="DEV ARCH v5.0", subtext="WHISPER + FFMPEG + OPENCV", start=0.5, end=4.5, position="top-right", accent_color="#2DD4BF"),
            OverlayItem(kind="progress_bar", start=0.0, end=35.0, accent_color="#2DD4BF"),
        ],
        audio_tracks=[
            AudioTrackItem(name="SFX Viral Pop", role="sfx", source=sfx_tracks["viral_pop"], volume=0.32, duck_under_dialogue=False),
            AudioTrackItem(name="BGM Cyber Drive", role="music", source=bgms["cyber_drive"], volume=0.19, loop=True, duck_under_dialogue=True),
        ],
    )
    specs.append(("06_tech_ai_mono_16x9", "06. AI Developer Tech Breakdown (16:9)", p6))

    # 7. MrBeast High-Energy Retention (9:16) — Rapid Punch-Ins + Emerald Elastic Impact + 2 Badges + B-Roll
    p7 = TimelineProject(
        name="07 MrBeast High-Energy Retention (9:16)",
        aspect_ratio="9:16",
        width=720,
        height=1280,
        fps=30,
        export_profile="standard",
        global_color=ColorGradeConfig(preset="vivid_youtube", exposure=0.16, contrast=1.18, saturation=1.22, sharpen=0.55),
        audio_master=AudioMasterConfig(standard="reels_shorts", target_lufs=-13.0, true_peak_db=-1.2, normalize_lufs=True, auto_duck_music=True),
        captions=CaptionConfig(enabled=True, style="mrbeast_impact", font_family="DejaVu Sans", animation="elastic_zoom", font_size=56, max_words_per_line=3, segments=base_segs),
        video_clips=_slice_clips(
            str(src_9x16), total_dur, [4.2, 8.4, 12.6, 16.8, 21.0, 25.2], ["smoothleft", "zoomin", "smoothright", "zoomin", "wipeleft", "zoomin"], 0.22,
            kb_cycle=["punch_in", "zoom_in", "punch_in", "zoom_out"], bokeh=True,
        ),
        overlays=[
            OverlayItem(kind="broll", content="Time Saving B-Roll", source=brolls["time_saving_9x16"], start=12.8, end=16.2, fade_duration=0.18),
            *callouts,
            OverlayItem(kind="progress_bar", start=0.0, end=35.0, accent_color="#34D399"),
        ],
        audio_tracks=[
            AudioTrackItem(name="SFX Viral Pop", role="sfx", source=sfx_tracks["viral_pop"], volume=0.38, duck_under_dialogue=False),
            AudioTrackItem(name="BGM Upbeat", role="music", source=bgms["upbeat_creator"], volume=0.24, loop=True, duck_under_dialogue=True),
        ],
    )
    specs.append(("07_mrbeast_hyper_9x16", "07. MrBeast High-Energy Retention (9:16)", p7))

    # 8. Silver Halide Noir Documentary (16:9) — B&W Monochrome + Grain + J/L Cuts + Opening Title + Minimal Pill
    p8 = TimelineProject(
        name="08 Silver Halide Noir Documentary (16:9)",
        aspect_ratio="16:9",
        width=1280,
        height=720,
        fps=30,
        export_profile="standard",
        global_color=ColorGradeConfig(preset="noir_bw", grain=0.28, vignette=0.40, exposure=0.14),
        audio_master=AudioMasterConfig(standard="cinema", target_lufs=-16.0, true_peak_db=-1.5, normalize_lufs=True, auto_duck_music=True),
        captions=CaptionConfig(enabled=True, style="minimal_clean", font_family="Roboto", animation="fade_clean", font_size=44, max_words_per_line=6, position="bottom", segments=_shift_captions(base_segs, 1.9)),
        video_clips=_slice_clips(
            str(src_16x9), total_dur - 1.8, [9.0, 18.0], ["dissolve", "fadeblack"], 0.50,
            kb_cycle=["zoom_in", "pan_left", "zoom_out"],
            j_cut=0.50, l_cut=0.40, title_intro=("CHAPTER ONE", "THE NOIR DOCUMENTARY CUT"),
        ),
        overlays=[
            OverlayItem(kind="broll", content="Noir Color B-Roll", source=brolls["color_cinema_16x9"], start=13.5, end=17.5, fade_duration=0.40),
            OverlayItem(kind="lower_third", content="NOIR ARCHIVE", subtext="SILVER HALIDE 35MM • EBU -16 LUFS", start=2.6, end=6.2, position="bottom-left", accent_color="#E2E8F0"),
        ],
        audio_tracks=[
            AudioTrackItem(name="SFX Clean Whoosh", role="sfx", source=sfx_tracks["clean_whoosh"], volume=0.28, duck_under_dialogue=False),
            AudioTrackItem(name="BGM Cinema Epic", role="music", source=bgms["cinematic_epic"], volume=0.24, loop=True, duck_under_dialogue=True),
        ],
    )
    specs.append(("08_noir_documentary_16x9", "08. Silver Halide Noir Documentary (16:9)", p8))

    # 9. Fire Punch Square Promo (1:1) — Bleach Bypass + AI Depth Text ('NO LIMITS') + Fire Punch Elastic Zoom
    p9 = TimelineProject(
        name="09 Fire Punch Square Promo (1:1)",
        aspect_ratio="1:1",
        width=900,
        height=900,
        fps=30,
        export_profile="standard",
        global_color=ColorGradeConfig(preset="bleach_bypass", exposure=0.14, sharpen=0.5),
        audio_master=AudioMasterConfig(standard="reels_shorts", target_lufs=-13.0, true_peak_db=-1.2, normalize_lufs=True, auto_duck_music=True),
        captions=CaptionConfig(enabled=True, style="fire_punch", font_family="Lato", animation="elastic_zoom", font_size=50, max_words_per_line=4, segments=base_segs),
        video_clips=_slice_clips(
            str(src_1x1), total_dur, [5.5, 11.5, 17.5, 23.5], ["zoomin", "wipeleft", "zoomin", "smoothright"], 0.25,
            kb_cycle=["none", "punch_in", "zoom_in", "punch_in", "zoom_out"],
            bokeh=True, depth_headline="NO\nLIMITS",
        ),
        overlays=[
            OverlayItem(kind="broll", content="Workflow B-Roll", source=brolls["time_saving_16x9"], start=15.0, end=18.5, fade_duration=0.22),
            OverlayItem(kind="badge", content="ACTION PROMO 1:1", subtext="BLEACH BYPASS + FIRE PUNCH", start=0.4, end=3.8, position="top-right", accent_color="#FB923C"),
            OverlayItem(kind="progress_bar", start=0.0, end=35.0, accent_color="#FB923C"),
        ],
        audio_tracks=[
            AudioTrackItem(name="SFX Cinema Hits", role="sfx", source=sfx_tracks["cinema_hit"], volume=0.35, duck_under_dialogue=False),
            AudioTrackItem(name="BGM Cyber Drive", role="music", source=bgms["cyber_drive"], volume=0.23, loop=True, duck_under_dialogue=True),
        ],
    )
    specs.append(("09_fire_motivation_1x1", "09. Fire Punch Square Promo (1:1)", p9))

    # 10. Vintage Lo-Fi Podcast Highlight (9:16) — Blur Framed + Vintage 8mm + Karaoke Gold Sweep + Lo-Fi BGM
    p10 = TimelineProject(
        name="10 Vintage Lo-Fi Podcast Highlight (9:16)",
        aspect_ratio="9:16",
        width=720,
        height=1280,
        fps=30,
        reframe_mode="blur",
        export_profile="standard",
        global_color=ColorGradeConfig(preset="vintage_8mm", exposure=0.14),
        audio_master=AudioMasterConfig(standard="podcast_video", target_lufs=-16.0, true_peak_db=-1.2, normalize_lufs=True, auto_duck_music=True),
        captions=CaptionConfig(enabled=True, style="karaoke_gold", font_family="Roboto", animation="karaoke_fill", font_size=52, max_words_per_line=3, segments=base_segs),
        video_clips=_slice_clips(
            str(src_16x9), total_dur, [7.0, 14.5, 22.0], ["dissolve", "fade", "dissolve"], 0.35,
            kb_cycle=["none", "zoom_in", "none", "zoom_out"],
        ),
        overlays=[
            OverlayItem(kind="broll", content="Audio Stack B-Roll", source=brolls["audio_master_9x16"], start=16.0, end=19.5, fade_duration=0.25),
            OverlayItem(kind="lower_third", content="EP. 04 • CREATOR PODCAST", subtext="VINTAGE 8MM • KARAOKE GOLD", start=0.5, end=4.5, position="bottom-left", accent_color="#F59E0B"),
            OverlayItem(kind="progress_bar", start=0.0, end=35.0, accent_color="#F59E0B"),
        ],
        audio_tracks=[
            AudioTrackItem(name="SFX Clean Whoosh", role="sfx", source=sfx_tracks["clean_whoosh"], volume=0.30, duck_under_dialogue=False),
            AudioTrackItem(name="BGM Lo-Fi Podcast", role="music", source=bgms["lofi_podcast"], volume=0.23, loop=True, duck_under_dialogue=True),
        ],
    )
    specs.append(("10_vintage_podcast_9x16", "10. Vintage Lo-Fi Podcast Highlight (9:16)", p10))

    return specs


def build_master_10_collage(audits: list[dict[str, Any]], out_png: Path) -> str:
    """Build a crisp 2x5 visual master gallery of all 10 rendered 30s styles with their Chief Editor /10 ratings."""
    tiles: list[tuple[str, str, Image.Image]] = []
    with tempfile.TemporaryDirectory(prefix="veg_10grid_") as tmp:
        tdir = Path(tmp)
        for idx, a in enumerate(audits):
            vp = Path(a["video_path"])
            frame_p = tdir / f"f_{idx}.png"
            # Grab frame around 2.8s (shows hook / captions / lower-third / depth text)
            ts = 3.2 if idx in (1, 7) else 2.2
            run_ffmpeg(["-ss", f"{ts:.2f}", "-i", str(vp), "-vframes", "1", "-vf", "scale=360:240:force_original_aspect_ratio=decrease,pad=360:240:(ow-iw)/2:(oh-ih)/2:color=0x0B0E14", str(frame_p)])
            if frame_p.exists():
                tiles.append((a["style_label"], f"{a['overall_10']}/10 • QC {a['qc_score_100']} ({a['qc_grade']})", Image.open(frame_p).convert("RGB")))

    cols, rows = 5, 2
    tw, th = 360, 240
    hdr_h, bar_h, pad = 48, 38, 10
    canvas = Image.new("RGB", (cols * tw + (cols + 1) * pad, hdr_h + rows * (th + bar_h) + (rows + 1) * pad), (11, 14, 20))
    draw = ImageDraw.Draw(canvas)
    try:
        f_hdr = ImageFont.truetype(get_font_path(bold=True), 20)
        f_t = ImageFont.truetype(get_font_path(bold=True), 12)
        f_s = ImageFont.truetype(get_font_path(bold=True), 11)
    except OSError:
        f_hdr = f_t = f_s = ImageFont.load_default()

    mean_10 = round(sum(a["overall_10"] for a in audits) / max(1, len(audits)), 2)
    draw.text((pad, 13), f"VIDEO EDITOR GUY v5.0 — 10-STYLE 30-SECOND MASTERCLASS BENCHMARK  |  OVERALL MEAN: {mean_10}/10", fill=(245, 158, 11), font=f_hdr)

    for idx, (title, sub, im) in enumerate(tiles):
        r, c = divmod(idx, cols)
        x = pad + c * (tw + pad)
        y = hdr_h + pad + r * (th + bar_h + pad)
        draw.rectangle([x, y, x + tw, y + bar_h], fill=(20, 26, 36))
        draw.text((x + 8, y + 5), title[:40], fill=(248, 250, 252), font=f_t)
        draw.text((x + 8, y + 21), sub, fill=(16, 185, 129), font=f_s)
        canvas.paste(im, (x, y + bar_h))

    canvas.save(out_png)
    return str(out_png)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    assets_dir = OUT_DIR / "_shared_assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    print("1/5 Building shared 30-second spoken master source...", flush=True)
    src_16x9 = build_shared_30s_source(assets_dir / "master_source_30s.mp4")
    total_dur = probe_media(src_16x9)["duration"]
    print(f"    Master source ready: {src_16x9} ({total_dur:.2f}s)", flush=True)

    print("2/5 Pre-tracking 9:16, 1:1, 4:5 sources + Whisper base STT + B-Rolls + BGM/SFX...", flush=True)
    src_9x16 = Path(reframe_face_tracked(src_16x9, assets_dir / "src_9x16.mp4", aspect="9:16", target_width=720, target_height=1280)["output_path"])
    src_1x1 = Path(reframe_face_tracked(src_16x9, assets_dir / "src_1x1.mp4", aspect="1:1", target_width=900, target_height=900)["output_path"])
    src_4x5 = Path(reframe_face_tracked(src_16x9, assets_dir / "src_4x5.mp4", aspect="4:5", target_width=864, target_height=1080)["output_path"])

    base_segs = auto_transcribe_to_captions(src_16x9, model_size="base")
    print(f"    Whisper base transcribed {len(base_segs)} spoken segments.", flush=True)

    brolls = {
        "time_saving_9x16": synthesize_motion_broll_clip("time_saving", assets_dir / "br_time_9x16.mp4", duration=3.8, width=720, height=1280),
        "audio_master_9x16": synthesize_motion_broll_clip("audio_master", assets_dir / "br_aud_9x16.mp4", duration=3.8, width=720, height=1280),
        "ai_studio_9x16": synthesize_motion_broll_clip("ai_studio", assets_dir / "br_ai_9x16.mp4", duration=3.8, width=720, height=1280),
        "time_saving_16x9": synthesize_motion_broll_clip("time_saving", assets_dir / "br_time_16x9.mp4", duration=4.0, width=1280, height=720),
        "audio_master_16x9": synthesize_motion_broll_clip("audio_master", assets_dir / "br_aud_16x9.mp4", duration=4.0, width=1280, height=720),
        "color_cinema_16x9": synthesize_motion_broll_clip("color_cinema", assets_dir / "br_col_16x9.mp4", duration=4.2, width=1280, height=720),
        "ai_studio_16x9": synthesize_motion_broll_clip("ai_studio", assets_dir / "br_ai_16x9.mp4", duration=4.0, width=1280, height=720),
    }
    bgms = {
        mood: compose_studio_bgm(mood, duration=34.0, out_path=assets_dir / f"bgm_{mood}.m4a")
        for mood in ("upbeat_creator", "cinematic_epic", "lofi_podcast", "cyber_drive")
    }
    sfx_tracks = {
        st: build_sfx_timeline_track([5.0, 10.5, 16.0, 21.5, 26.0], total_duration=32.0, out_path=assets_dir / f"sfx_{st}.m4a", style=st, lower_third_at=0.4)
        for st in ("viral_pop", "cinema_hit", "clean_whoosh")
    }

    specs = build_ten_style_specs(src_16x9, src_9x16, src_1x1, src_4x5, total_dur, base_segs, brolls, bgms, sfx_tracks)

    print("3/5 Rendering all 10 distinct 30-second Masterclass styles...", flush=True)

    def _render_one(spec: tuple[str, str, TimelineProject]) -> dict[str, Any]:
        slug, label, proj = spec
        mp4_p = OUT_DIR / f"{slug}.mp4"
        cs_p = OUT_DIR / f"{slug}.contact.png"
        veg_p = OUT_DIR / f"{slug}.veg.json"
        veg_p.write_text(proj.model_dump_json(indent=2), encoding="utf-8")
        res = render_with_self_tuning_qc(proj, mp4_p, contact_sheet_path=cs_p, target_score=90.0, max_passes=2)
        audit = chief_editor_audit_video(mp4_p, proj, style_label=label, target_duration=30.0)
        audit["slug"] = slug
        audit["contact_sheet"] = str(cs_p)
        audit["veg_project"] = str(veg_p)
        audit["caption_style"] = proj.captions.style
        audit["caption_font"] = proj.captions.font_family or "default"
        audit["caption_effect"] = proj.captions.animation or "default"
        audit["color_preset"] = proj.global_color.preset
        audit["aspect_ratio"] = proj.aspect_ratio
        audit["layers_summary"] = (
            f"{len(proj.video_clips)} V1 cuts + "
            f"{sum(1 for o in proj.overlays if o.kind == 'broll')} B-Roll + "
            f"{sum(1 for o in proj.overlays if o.kind != 'broll')} GFX + "
            f"{len(proj.audio_tracks)} Audio stems"
            + (" + AI Depth" if any(c.studio_bokeh or c.depth_headline for c in proj.video_clips) else "")
        )
        print(f"    DONE {label} -> {audit['duration_sec']}s | QC {audit['qc_score_100']} ({audit['qc_grade']}) | Chief Rating {audit['overall_10']}/10", flush=True)
        return audit

    with ThreadPoolExecutor(max_workers=2) as pool:
        audits = list(pool.map(_render_one, specs))

    print("4/5 Running Inside Self-Tuner & Next-Version Upgrader on all 10 renders...", flush=True)
    tuner_res = InsideTuner().tune_from_audits(audits)
    upgrade_res = NextVersionUpgrader().apply_safe_upgrades()

    print("5/5 Building 10-Style Master Visual Collage & saving benchmark JSON...", flush=True)
    collage_p = build_master_10_collage(audits, OUT_DIR / "ten_styles_master_grid.png")

    mean_overall = round(sum(a["overall_10"] for a in audits) / len(audits), 2)
    pillar_means = {
        k: round(sum(a["pillars_10"][k] for a in audits) / len(audits), 2)
        for k in ("technical", "visual_color", "pacing_layers", "captions", "audio_mix")
    }
    summary = {
        "shared_source": str(src_16x9),
        "total_videos": len(audits),
        "overall_mean_10": mean_overall,
        "pillar_means_10": pillar_means,
        "collage_png": collage_p,
        "audits": audits,
        "tuner_report": tuner_res,
        "upgrader_report": upgrade_res,
    }
    res_json = OUT_DIR / "ten_styles_benchmark_results.json"
    res_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"ALL 10 STYLES COMPLETE! OVERALL MEAN: {mean_overall}/10 | RESULTS: {res_json}", flush=True)


if __name__ == "__main__":
    main()
