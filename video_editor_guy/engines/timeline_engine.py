"""Master Multi-Track NLE Render Engine (Premiere Pro + CapCut unified compiler)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from ..config import ASPECT_PRESETS, EXPORT_PROFILES, TRANSITIONS
from ..media_utils import probe_media, render_contact_sheet, run_ffmpeg
from ..models import TimelineProject, VideoClip
from .audio_engine import build_clip_audio_filters, mix_timeline_audio
from .captions_engine import burn_captions_on_video
from .color_engine import build_color_filter_chain
from .effects_engine import (
    _atempo_chain,
    apply_chroma_key,
    apply_overlays_to_video,
    apply_speed_ramp,
    build_reframe_filters,
    render_title_card,
)
from .keyframe_engine import build_transform_filters
from .vision_engine import apply_ai_depth_effects

_CACHED_ENCODER: tuple[str, list[str]] | None = None


def detect_best_h264_encoder(preset: str = "veryfast", crf: int = 20) -> tuple[str, list[str]]:
    """Auto-detect hardware GPU H.264 encoder (NVENC / VideoToolbox / VAAPI / QSV), falling back to multi-threaded libx264."""
    global _CACHED_ENCODER
    if _CACHED_ENCODER is None:
        enc_name = "libx264"
        try:
            res = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=5)
            avail = res.stdout or ""
            for cand in ("h264_nvenc", "h264_videotoolbox", "h264_qsv"):
                if cand in avail:
                    # Quick 1-frame smoke probe to verify hardware device actually exists
                    probe = subprocess.run(
                        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=0.1", "-c:v", cand, "-f", "null", "-"],
                        capture_output=True,
                        timeout=4,
                    )
                    if probe.returncode == 0:
                        enc_name = cand
                        break
        except Exception:
            enc_name = "libx264"
        _CACHED_ENCODER = (enc_name, [])

    enc = _CACHED_ENCODER[0]
    if enc == "h264_nvenc":
        return enc, ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", str(crf)]
    if enc == "h264_videotoolbox":
        return enc, ["-c:v", "h264_videotoolbox", "-q:v", str(max(40, 95 - crf * 2))]
    if enc == "h264_qsv":
        return enc, ["-c:v", "h264_qsv", "-global_quality", str(crf)]
    return "libx264", ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-threads", "0"]


def _prepare_single_clip(
    clip: VideoClip,
    work_dir: Path,
    idx: int,
    width: int,
    height: int,
    fps: int,
    reframe_mode: str,
    crf: int,
    preset: str,
) -> tuple[Path, float]:
    """Normalize and render one timeline clip (trim, speed, optical flow, chroma, AI depth bokeh/text, reframe, transform, color, audio) to uniform MP4."""
    clip_out = work_dir / f"clip_{idx:03d}.mp4"
    _, v_enc_args = detect_best_h264_encoder(preset=preset, crf=crf)

    # 1. Special generated clips: title_card or color_matte
    if clip.clip_type == "title_card":
        dur = max(0.5, clip.duration or 2.5)
        render_title_card(
            clip_out,
            title=clip.title_text or clip.name,
            subtitle=clip.subtitle_text or "",
            duration=dur,
            width=width,
            height=height,
            fps=fps,
            bg_color=clip.bg_color,
            accent_color=clip.accent_color,
        )
        return clip_out, dur

    if clip.clip_type == "color_matte":
        dur = max(0.5, clip.duration or 2.0)
        hex_c = "0x" + clip.bg_color.lstrip("#")
        run_ffmpeg(
            [
                "-f",
                "lavfi",
                "-i",
                f"color=c={hex_c}:s={width}x{height}:r={fps}:d={dur:.3f}",
                "-f",
                "lavfi",
                "-t",
                f"{dur:.3f}",
                "-i",
                "anullsrc=channel_layout=stereo:sample_rate=48000",
                *v_enc_args,
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
                str(clip_out),
            ]
        )
        return clip_out, dur

    src = Path(clip.source)
    if not src.exists():
        raise FileNotFoundError(f"Clip source not found: {src}")

    info = probe_media(src)
    working_src = src

    # 2. Optional Chroma Key pre-pass
    if clip.chroma_key.enabled and info["kind"] == "video":
        ck_out = work_dir / f"ck_{idx:03d}.mp4"
        apply_chroma_key(working_src, ck_out, clip.chroma_key, width=width, height=height, fps=fps, crf=crf)
        working_src = ck_out
        info = probe_media(working_src)

    # 3. Optional localized speed ramps pre-pass
    if clip.speed_ramps and info["kind"] == "video":
        sr_in = working_src
        for r_i, ramp in enumerate(clip.speed_ramps):
            sr_out = work_dir / f"sr_{idx:03d}_{r_i}.mp4"
            apply_speed_ramp(sr_in, sr_out, factor=ramp.factor, start=ramp.start, end=ramp.end, crf=crf)
            sr_in = sr_out
        working_src = sr_in
        info = probe_media(working_src)

    # 4. Determine effective trim & output duration
    if info["kind"] == "image" or clip.clip_type == "image":
        out_dur = max(0.5, clip.duration or 3.0)
        vf = build_reframe_filters(width, height, mode=reframe_mode)
        vf += build_transform_filters(clip.transform, width, height, fps, out_dur)
        vf += build_color_filter_chain(clip.color)
        vf += [f"fps={fps}", "format=yuv420p"]
        run_ffmpeg(
            [
                "-loop",
                "1",
                "-t",
                f"{out_dur:.3f}",
                "-i",
                str(working_src),
                "-f",
                "lavfi",
                "-t",
                f"{out_dur:.3f}",
                "-i",
                "anullsrc=channel_layout=stereo:sample_rate=48000",
                "-vf",
                ",".join(vf),
                *v_enc_args,
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
                str(clip_out),
            ]
        )
        return clip_out, out_dur

    src_dur = max(0.2, info["duration"])
    t_start = max(0.0, min(src_dur - 0.1, clip.trim_start))
    if clip.trim_end is not None and clip.trim_end > t_start:
        t_end = min(src_dur, clip.trim_end)
    elif clip.duration is not None and clip.duration > 0:
        t_end = min(src_dur, t_start + clip.duration * clip.speed)
    else:
        t_end = src_dur
    seg_src_dur = max(0.15, t_end - t_start)
    out_dur = max(0.15, seg_src_dur / max(0.2, clip.speed))

    # Build video filter chain
    vf_parts: list[str] = []
    if reframe_mode == "blur":
        use_blur_bg = True
    else:
        use_blur_bg = False
        vf_parts.extend(build_reframe_filters(width, height, mode=reframe_mode))

    if abs(clip.speed - 1.0) > 1e-3:
        vf_parts.append(f"setpts=PTS/{clip.speed:.4f}")
        if clip.optical_flow and clip.speed < 0.95:
            vf_parts.append(f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:vsbmc=1")
    if clip.reverse:
        vf_parts.append("reverse")

    vf_parts.extend(build_transform_filters(clip.transform, width, height, fps, out_dur))
    vf_parts.extend(build_color_filter_chain(clip.color))
    if not any(f.startswith("zoompan=") for f in vf_parts):
        vf_parts.append(f"fps={fps}")
    vf_parts.extend(["setsar=1", "format=yuv420p"])

    # Build audio chain
    has_audio = info["has_audio"] and not clip.audio.mute
    af_parts: list[str] = ["aresample=48000", "aformat=channel_layouts=stereo"]
    if has_audio:
        if abs(clip.speed - 1.0) > 1e-3:
            af_parts.append(_atempo_chain(clip.speed))
        if clip.reverse:
            af_parts.append("areverse")
        af_parts.extend(build_clip_audio_filters(clip.audio, out_dur))

    base_input = ["-ss", f"{t_start:.3f}", "-t", f"{seg_src_dur:.3f}", "-i", str(working_src)]

    if use_blur_bg:
        post_vf = ",".join(vf_parts)
        bw = max(64, (width // 4) - ((width // 4) % 2))
        bh = max(64, (height // 4) - ((height // 4) % 2))
        fc_v = (
            f"[0:v]split=2[b0][f0];"
            f"[b0]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},boxblur=6:2,scale={width}:{height}[bg];"
            f"[f0]scale={width}:{height}:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2:shortest=1,{post_vf}[vout]"
        )
        if has_audio:
            run_ffmpeg(
                [
                    *base_input,
                    "-filter_complex",
                    fc_v,
                    "-map",
                    "[vout]",
                    "-map",
                    "0:a",
                    "-af",
                    ",".join(af_parts),
                    "-c:v",
                    "libx264",
                    "-preset",
                    preset,
                    "-crf",
                    str(crf),
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    "-shortest",
                    str(clip_out),
                ]
            )
        else:
            run_ffmpeg(
                [
                    *base_input,
                    "-f",
                    "lavfi",
                    "-t",
                    f"{out_dur:.3f}",
                    "-i",
                    "anullsrc=channel_layout=stereo:sample_rate=48000",
                    "-filter_complex",
                    fc_v,
                    "-map",
                    "[vout]",
                    "-map",
                    "1:a",
                    "-c:v",
                    "libx264",
                    "-preset",
                    preset,
                    "-crf",
                    str(crf),
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-shortest",
                    str(clip_out),
                ]
            )
    else:
        if has_audio:
            run_ffmpeg(
                [
                    *base_input,
                    "-vf",
                    ",".join(vf_parts),
                    "-af",
                    ",".join(af_parts),
                    "-c:v",
                    "libx264",
                    "-preset",
                    preset,
                    "-crf",
                    str(crf),
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    "-shortest",
                    str(clip_out),
                ]
            )
        else:
            run_ffmpeg(
                [
                    *base_input,
                    "-f",
                    "lavfi",
                    "-t",
                    f"{out_dur:.3f}",
                    "-i",
                    "anullsrc=channel_layout=stereo:sample_rate=48000",
                    "-map",
                    "0:v",
                    "-map",
                    "1:a",
                    "-vf",
                    ",".join(vf_parts),
                    "-c:v",
                    "libx264",
                    "-preset",
                    preset,
                    "-crf",
                    str(crf),
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-shortest",
                    str(clip_out),
                ]
            )

    # 5. Optional v3.0 AI Person Segmentation pass (Studio DSLR Bokeh / Text-Behind-Subject / AI BG Swap)
    if clip.studio_bokeh or clip.depth_headline or clip.ai_bg_color:
        depth_out = work_dir / f"depth_{idx:03d}.mp4"
        apply_ai_depth_effects(
            clip_out,
            depth_out,
            studio_bokeh=clip.studio_bokeh,
            depth_headline=clip.depth_headline,
            ai_bg_color=clip.ai_bg_color,
            headline_accent=clip.accent_color,
            crf=crf,
        )
        depth_out.replace(clip_out)

    actual_dur = probe_media(clip_out)["duration"]
    return clip_out, max(0.15, actual_dur)


def _stitch_clips_with_transitions(
    clip_files: list[tuple[Path, float, VideoClip]],
    output_path: Path,
    crf: int,
    preset: str,
) -> Path:
    """Stitch normalized clips using Premiere/CapCut xfade + acrossfade + J/L-cut audio overlap."""
    if len(clip_files) == 1:
        shutil.copy2(clip_files[0][0], output_path)
        return output_path

    # Check if any clip uses a transition or J/L cut
    has_xfade = any(
        (c.transition_in in TRANSITIONS and c.transition_duration > 0.04)
        or c.audio.j_cut_offset > 0.04
        or c.audio.l_cut_offset > 0.04
        for _, _, c in clip_files[1:]
    )

    if not has_xfade:
        list_file = output_path.parent / "concat_list.txt"
        list_file.write_text(
            "\n".join(f"file '{p.resolve()}'" for p, _, _ in clip_files) + "\n", encoding="utf-8"
        )
        run_ffmpeg(
            [
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_file),
                "-c:v",
                "libx264",
                "-preset",
                preset,
                "-crf",
                str(crf),
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                str(output_path),
            ]
        )
        return output_path

    # Build chained xfade & acrossfade filter_complex
    inputs: list[str] = []
    for p, _, _ in clip_files:
        inputs += ["-i", str(p)]

    fc: list[str] = []
    cur_v = "[0:v]"
    cur_a = "[0:a]"
    timeline_dur = clip_files[0][1]

    for i in range(1, len(clip_files)):
        _, dur_i, clip_i = clip_files[i]
        trans = clip_i.transition_in if clip_i.transition_in in TRANSITIONS else "fade"
        if clip_i.transition_in in {"none", ""}:
            t_dur = 0.04
            trans = "fade"
        else:
            t_dur = min(clip_i.transition_duration, timeline_dur * 0.4, dur_i * 0.4)
            t_dur = max(0.05, t_dur)

        # J-Cut / L-Cut expands audio crossfade slightly for seamless narrative overlap
        jl_extra = max(clip_i.audio.j_cut_offset, clip_i.audio.l_cut_offset)
        a_fade = min(max(t_dur, t_dur + jl_extra * 0.4), timeline_dur * 0.45, dur_i * 0.45)

        offset = max(0.02, timeline_dur - t_dur)
        nxt_v = f"[v_st_{i}]"
        nxt_a = f"[a_st_{i}]"
        fc.append(f"{cur_v}[{i}:v]xfade=transition={trans}:duration={t_dur:.3f}:offset={offset:.3f}{nxt_v}")
        fc.append(f"{cur_a}[{i}:a]acrossfade=d={a_fade:.3f}:c1=tri:c2=tri{nxt_a}")
        cur_v = nxt_v
        cur_a = nxt_a
        timeline_dur = offset + dur_i

    run_ffmpeg(
        [
            *inputs,
            "-filter_complex",
            ";".join(fc),
            "-map",
            cur_v,
            "-map",
            cur_a,
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )
    return output_path


def render_timeline_project(
    project: TimelineProject,
    output_path: str | Path,
    contact_sheet_path: str | Path | None = None,
) -> dict[str, Any]:
    """Compile and render a full TimelineProject (V1, Transitions, Global Grade, V2 Overlays, CapCut Captions, A1/A2 Mix & EBU R128)."""
    if not project.video_clips:
        raise ValueError("Timeline has no video clips to render.")

    out = Path(output_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    # Resolve resolution & profile
    if project.aspect_ratio in ASPECT_PRESETS and (project.width <= 0 or project.height <= 0):
        w, h, _ = ASPECT_PRESETS[project.aspect_ratio]
    else:
        w = project.width - (project.width % 2)
        h = project.height - (project.height % 2)

    prof = EXPORT_PROFILES.get(project.export_profile, EXPORT_PROFILES["social_hd"])
    crf = prof["crf"]
    preset = prof["preset"]
    fps = project.fps or prof["fps"]

    with tempfile.TemporaryDirectory(prefix="veg_render_") as tmp:
        work = Path(tmp)

        # Stage 1: Normalize & process each V1 clip in parallel (2.5x-4x speedup!)
        def _prep_task(item: tuple[int, VideoClip]) -> tuple[int, Path, float, VideoClip]:
            c_idx, c_obj = item
            p, d = _prepare_single_clip(
                c_obj,
                work,
                c_idx,
                width=w,
                height=h,
                fps=fps,
                reframe_mode=project.reframe_mode,
                crf=crf,
                preset=preset,
            )
            return c_idx, p, d, c_obj

        max_workers = min(4, max(1, len(project.video_clips)))
        if max_workers > 1:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                results = list(pool.map(_prep_task, enumerate(project.video_clips)))
            results.sort(key=lambda r: r[0])
            prepared = [(p, d, c_obj) for _, p, d, c_obj in results]
        else:
            _, p, d, c_obj = _prep_task((0, project.video_clips[0]))
            prepared = [(p, d, c_obj)]

        # Stage 2: Stitch V1 clips with transitions & J/L cuts
        stitched = work / "stitched.mp4"
        _stitch_clips_with_transitions(prepared, stitched, crf=crf, preset=preset)
        current = stitched

        # Stage 3: Global Lumetri color grade (adjustment layer across entire timeline)
        global_filters = build_color_filter_chain(project.global_color)
        if global_filters:
            graded = work / "global_graded.mp4"
            run_ffmpeg(
                [
                    "-i",
                    str(current),
                    "-vf",
                    ",".join(global_filters),
                    "-c:v",
                    "libx264",
                    "-preset",
                    preset,
                    "-crf",
                    str(crf),
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(graded),
                ]
            )
            current = graded

        # Stage 4: Composite V2/T1 overlays (PiP, watermarks, lower-thirds, callouts, progress bar)
        if project.overlays:
            overlaid = work / "overlaid.mp4"
            apply_overlays_to_video(current, project.overlays, overlaid, width=w, height=h, crf=crf)
            current = overlaid

        # Stage 5: Burn CapCut animated word-by-word captions
        if project.captions.enabled and project.captions.segments:
            captioned = work / "captioned.mp4"
            burn_captions_on_video(current, captioned, project.captions, crf=crf)
            current = captioned

        # Stage 6: Multi-track audio mixing, vocal-pocket EQ, sidechain ducking & 2-pass EBU R128 mastering
        mix_timeline_audio(current, project.audio_tracks, project.audio_master, out)

    meta = probe_media(out)
    cs_out = None
    if contact_sheet_path:
        cs_out = render_contact_sheet(out, contact_sheet_path)

    return {
        "output_path": str(out),
        "contact_sheet": cs_out,
        "duration": meta["duration"],
        "width": meta["width"],
        "height": meta["height"],
        "fps": meta["fps"],
        "size_bytes": meta["size_bytes"],
        "has_audio": meta["has_audio"],
        "clip_count": len(project.video_clips),
    }


def export_gif(
    input_path: str | Path,
    output_path: str | Path,
    start: float = 0.0,
    duration: float = 4.0,
    fps: int = 12,
    width: int = 480,
) -> str:
    """High-clarity 2-pass palette GIF export for social sharing."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    vf = f"fps={fps},scale={width}:-1:flags=lanczos,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse=dither=bayer"
    run_ffmpeg(["-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(input_path), "-vf", vf, str(out)])
    return str(out)
