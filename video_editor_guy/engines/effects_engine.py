"""Premiere Pro + CapCut Visual Effects Engine: Chroma Key, Speed Ramps, Smart Reframe, Title Cards, Overlays & Split-Screen."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ..config import ASPECT_PRESETS, get_font_path
from ..media_utils import probe_media, run_ffmpeg
from ..models import ChromaKeyConfig, OverlayItem


def build_reframe_filters(
    width: int,
    height: int,
    mode: str = "crop",
) -> list[str]:
    """Build aspect-ratio reframing filter graph (crop, blur background, or letterbox pad)."""
    if mode == "blur":
        # Handled via filter_complex in helper; for linear -vf fallback use cover crop
        return [
            f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos",
            f"crop={width}:{height}",
            "setsar=1",
        ]
    if mode == "pad":
        return [
            f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos",
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x0B0E14",
            "setsar=1",
        ]
    # Default: smart center cover crop
    return [
        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos",
        f"crop={width}:{height}",
        "setsar=1",
    ]


def reframe_video(
    input_path: str | Path,
    output_path: str | Path,
    aspect: str = "9:16",
    mode: str = "blur",
    crf: int = 19,
) -> str:
    """Standalone CapCut Smart Aspect Ratio Reframer (9:16, 1:1, 4:5, 16:9, 21:9)."""
    w, h, _ = ASPECT_PRESETS.get(aspect, ASPECT_PRESETS["9:16"])
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if mode == "blur":
        bw = max(64, (w // 4) - ((w // 4) % 2))
        bh = max(64, (h // 4) - ((h // 4) % 2))
        fc = (
            f"[0:v]split=2[b0][f0];"
            f"[b0]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},boxblur=6:2,scale={w}:{h}[bg];"
            f"[f0]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2:shortest=1,setsar=1[vout]"
        )
        run_ffmpeg(
            [
                "-i",
                str(input_path),
                "-filter_complex",
                fc,
                "-map",
                "[vout]",
                "-map",
                "0:a?",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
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
                str(out),
            ]
        )
        return str(out)

    vf = ",".join(build_reframe_filters(w, h, mode=mode))
    run_ffmpeg(
        [
            "-i",
            str(input_path),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(out),
        ]
    )
    return str(out)


def _atempo_chain(factor: float) -> str:
    """Build chained atempo filters supporting arbitrary speed factors (0.2x..8.0x)."""
    parts: list[str] = []
    rem = max(0.2, min(8.0, factor))
    while rem > 2.0:
        parts.append("atempo=2.0")
        rem /= 2.0
    while rem < 0.5:
        parts.append("atempo=0.5")
        rem /= 0.5
    parts.append(f"atempo={rem:.4f}")
    return ",".join(parts)


def apply_speed_ramp(
    input_path: str | Path,
    output_path: str | Path,
    factor: float = 1.5,
    start: float | None = None,
    end: float | None = None,
    reverse: bool = False,
    crf: int = 19,
) -> str:
    """Global speed change, reverse, or Premiere Pro localized speed-ramp window [start, end]."""
    info = probe_media(input_path)
    dur = max(0.2, info["duration"])
    has_a = info["has_audio"]
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    factor = max(0.2, min(8.0, factor))

    if start is None and end is None:
        vf_parts = [f"setpts=PTS/{factor:.4f}"]
        af_parts = [_atempo_chain(factor)] if has_a else []
        if reverse:
            vf_parts.append("reverse")
            if has_a:
                af_parts.append("areverse")
        args = ["-i", str(input_path), "-vf", ",".join(vf_parts)]
        if has_a:
            args += ["-af", ",".join(af_parts)]
        args += [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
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
            str(out),
        ]
        run_ffmpeg(args)
        return str(out)

    # Localized speed ramp window: pre [0..start] + ramp [start..end] + post [end..dur]
    s = max(0.0, min(dur - 0.1, start or 0.0))
    e = max(s + 0.1, min(dur, end if end is not None else dur))
    fc: list[str] = []
    segs: list[str] = []

    if s > 0.05:
        fc.append(f"[0:v]trim=0:{s:.3f},setpts=PTS-STARTPTS[v0]")
        if has_a:
            fc.append(f"[0:a]atrim=0:{s:.3f},asetpts=PTS-STARTPTS[a0]")
            segs += ["[v0]", "[a0]"]
        else:
            segs += ["[v0]"]

    fc.append(f"[0:v]trim={s:.3f}:{e:.3f},setpts=(PTS-STARTPTS)/{factor:.4f}[v1]")
    if has_a:
        fc.append(f"[0:a]atrim={s:.3f}:{e:.3f},asetpts=PTS-STARTPTS,{_atempo_chain(factor)}[a1]")
        segs += ["[v1]", "[a1]"]
    else:
        segs += ["[v1]"]

    if e < dur - 0.05:
        fc.append(f"[0:v]trim={e:.3f}:{dur:.3f},setpts=PTS-STARTPTS[v2]")
        if has_a:
            fc.append(f"[0:a]atrim={e:.3f}:{dur:.3f},asetpts=PTS-STARTPTS[a2]")
            segs += ["[v2]", "[a2]"]
        else:
            segs += ["[v2]"]

    n_segs = len(segs) // (2 if has_a else 1)
    if has_a:
        fc.append(f"{''.join(segs)}concat=n={n_segs}:v=1:a=1[vout][aout]")
        maps = ["-map", "[vout]", "-map", "[aout]"]
    else:
        fc.append(f"{''.join(segs)}concat=n={n_segs}:v=1:a=0[vout]")
        maps = ["-map", "[vout]"]

    run_ffmpeg(
        [
            "-i",
            str(input_path),
            "-filter_complex",
            ";".join(fc),
            *maps,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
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
            str(out),
        ]
    )
    return str(out)


def apply_chroma_key(
    foreground_path: str | Path,
    output_path: str | Path,
    cfg: ChromaKeyConfig,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    crf: int = 19,
) -> str:
    """Premiere Pro Ultra Key-style Chroma Key green/blue screen compositor with despill."""
    info = probe_media(foreground_path)
    dur = max(0.5, info["duration"])
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    key_hex = "0x" + cfg.color.lstrip("#")
    bg_hex = "0x" + cfg.background_color.lstrip("#")

    if cfg.background_source and Path(cfg.background_source).exists():
        bg_info = probe_media(cfg.background_source)
        if bg_info["kind"] == "image":
            inputs = ["-loop", "1", "-t", f"{dur:.3f}", "-i", str(cfg.background_source), "-i", str(foreground_path)]
        else:
            inputs = ["-stream_loop", "-1", "-i", str(cfg.background_source), "-i", str(foreground_path)]
        bg_chain = f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,trim=0:{dur:.3f},setpts=PTS-STARTPTS[bg]"
    else:
        inputs = ["-f", "lavfi", "-i", f"color=c={bg_hex}:s={width}x{height}:r={fps}:d={dur:.3f}", "-i", str(foreground_path)]
        bg_chain = "[0:v]format=rgba[bg]"

    fg_chain = (
        f"[1:v]scale={width}:{height}:force_original_aspect_ratio=decrease,setsar=1,format=rgba,"
        f"colorkey={key_hex}:{cfg.similarity:.3f}:{cfg.blend:.3f}[fg]"
    )
    fc = f"{bg_chain};{fg_chain};[bg][fg]overlay=(W-w)/2:(H-h)/2:shortest=1,format=yuv420p[vout]"

    run_ffmpeg(
        [
            *inputs,
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
            "-map",
            "1:a?",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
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
            str(out),
        ]
    )
    return str(out)


def _hex_to_rgb(hex_str: str, default: tuple[int, int, int] = (13, 17, 23)) -> tuple[int, int, int]:
    c = hex_str.lstrip("#")
    if len(c) != 6:
        return default
    try:
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))
    except ValueError:
        return default


def render_title_card(
    output_path: str | Path,
    title: str,
    subtitle: str = "",
    duration: float = 2.5,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    bg_color: str = "#0D1117",
    accent_color: str = "#F59E0B",
) -> str:
    """Generate a broadcast-crisp cinema motion title card MP4 with silent stereo audio."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    png_path = out.parent / f"._{out.stem}_card.png"

    bg = _hex_to_rgb(bg_color, (13, 17, 23))
    acc = _hex_to_rgb(accent_color, (245, 158, 11))

    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)

    # Subtle vertical cinema gradient & radial studio glow
    for y in range(0, height, 4):
        frac = y / max(1, height)
        r = min(255, int(bg[0] + 18 * (1 - abs(frac - 0.5) * 2)))
        g = min(255, int(bg[1] + 22 * (1 - abs(frac - 0.5) * 2)))
        b = min(255, int(bg[2] + 30 * (1 - abs(frac - 0.5) * 2)))
        draw.rectangle([0, y, width, y + 4], fill=(r, g, b))

    # Minimal cinema framing hairlines
    margin = int(min(width, height) * 0.06)
    draw.rectangle([margin, margin, width - margin, height - margin], outline=(48, 56, 69), width=2)

    title_size = max(36, int(min(width, height) * 0.072))
    sub_size = max(22, int(min(width, height) * 0.032))
    try:
        title_font = ImageFont.truetype(get_font_path(bold=True), title_size)
        sub_font = ImageFont.truetype(get_font_path(bold=False), sub_size)
    except OSError:
        title_font = ImageFont.load_default()
        sub_font = title_font

    # Centered title
    bbox = draw.textbbox((0, 0), title, font=title_font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (width - tw) // 2
    ty = (height - th) // 2 - (int(sub_size * 1.1) if subtitle else 0)

    # Accent bar above title
    bar_w = min(int(width * 0.22), max(90, tw // 3))
    draw.rectangle([(width - bar_w) // 2, ty - 28, (width + bar_w) // 2, ty - 22], fill=acc)
    draw.text((tx, ty), title, fill=(248, 250, 252), font=title_font)

    if subtitle:
        sb = draw.textbbox((0, 0), subtitle, font=sub_font)
        sw = sb[2] - sb[0]
        draw.text(((width - sw) // 2, ty + th + 26), subtitle, fill=(203, 213, 225), font=sub_font)

    img.save(png_path)
    try:
        fade_d = min(0.35, duration * 0.25)
        fade_out_st = max(0.0, duration - fade_d)
        run_ffmpeg(
            [
                "-loop",
                "1",
                "-t",
                f"{duration:.3f}",
                "-i",
                str(png_path),
                "-f",
                "lavfi",
                "-t",
                f"{duration:.3f}",
                "-i",
                "anullsrc=channel_layout=stereo:sample_rate=48000",
                "-vf",
                f"fps={fps},fade=t=in:st=0:d={fade_d:.3f},fade=t=out:st={fade_out_st:.3f}:d={fade_d:.3f},format=yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "18",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
                "-movflags",
                "+faststart",
                str(out),
            ]
        )
    finally:
        png_path.unlink(missing_ok=True)
    return str(out)


def render_overlay_png(item: OverlayItem, width: int, height: int, out_png: Path) -> Path:
    """Render a crisp transparent RGBA PNG graphic for text callouts, lower-thirds, or badges."""
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    acc = _hex_to_rgb(item.accent_color, (245, 158, 11))
    box = _hex_to_rgb(item.box_color, (13, 17, 23))
    fg = _hex_to_rgb(item.text_color, (255, 255, 255))
    alpha = int(max(30, min(255, item.opacity * 235)))

    scale_f = min(width, height) / 1080.0
    f_main = max(18, int(item.font_size * scale_f))
    f_sub = max(13, int(item.font_size * 0.54 * scale_f))
    try:
        font_main = ImageFont.truetype(get_font_path(bold=True), f_main)
        font_sub = ImageFont.truetype(get_font_path(bold=False), f_sub)
    except OSError:
        font_main = ImageFont.load_default()
        font_sub = font_main

    pad_x = int(28 * scale_f)
    pad_y = int(16 * scale_f)
    mb = draw.textbbox((0, 0), item.content or " ", font=font_main)
    mw, mh = mb[2] - mb[0], mb[3] - mb[1]
    sw, sh = 0, 0
    if item.subtext:
        sb = draw.textbbox((0, 0), item.subtext, font=font_sub)
        sw, sh = sb[2] - sb[0], sb[3] - sb[1]

    card_w = max(mw, sw) + pad_x * 2 + (14 if item.kind == "lower_third" else 0)
    card_h = mh + (sh + int(10 * scale_f) if item.subtext else 0) + pad_y * 2

    margin_x = int(width * 0.05)
    margin_y = int(height * 0.08)

    if "left" in item.position:
        x0 = margin_x
    elif "right" in item.position:
        x0 = width - margin_x - card_w
    else:
        x0 = (width - card_w) // 2

    if "top" in item.position:
        y0 = margin_y
    elif "bottom" in item.position:
        y0 = height - margin_y - card_h
    else:
        y0 = (height - card_h) // 2

    # Rounded dark studio plaque
    radius = max(8, int(12 * scale_f))
    draw.rounded_rectangle([x0, y0, x0 + card_w, y0 + card_h], radius=radius, fill=(*box, alpha))
    if item.kind == "lower_third":
        draw.rectangle([x0, y0 + 6, x0 + max(6, int(8 * scale_f)), y0 + card_h - 6], fill=(*acc, 255))
        tx = x0 + pad_x + int(10 * scale_f)
    elif item.kind == "badge":
        draw.rounded_rectangle([x0, y0, x0 + card_w, y0 + card_h], radius=radius, outline=(*acc, 255), width=3)
        tx = x0 + pad_x
    else:
        tx = x0 + pad_x

    ty = y0 + pad_y - mb[1]
    draw.text((tx, ty), item.content, fill=(*fg, 255), font=font_main)
    if item.subtext:
        draw.text((tx, ty + mh + int(8 * scale_f)), item.subtext, fill=(*acc, 255), font=font_sub)

    img.save(out_png)
    return out_png


def apply_overlays_to_video(
    base_video: str | Path,
    overlays: list[OverlayItem],
    output_path: str | Path,
    width: int,
    height: int,
    crf: int = 19,
) -> str:
    """Composite all V2/T1 overlays (text callouts, lower-thirds, badges, progress bars, logos, PiP videos)."""
    if not overlays:
        run_ffmpeg(["-i", str(base_video), "-c", "copy", str(output_path)])
        return str(output_path)

    info = probe_media(base_video)
    total_dur = max(0.5, info["duration"])
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    inputs: list[str] = ["-i", str(base_video)]
    fc: list[str] = []
    cur_v = "[0:v]"
    temp_files: list[Path] = []
    input_idx = 1

    try:
        for idx, ov in enumerate(overlays):
            st = max(0.0, ov.start)
            en = min(total_dur, ov.end if ov.end > st else total_dur)
            if en <= st + 0.02:
                continue

            if ov.kind == "progress_bar":
                bar_h = max(8, int(height * 0.011))
                acc = "0x" + ov.accent_color.lstrip("#")
                nxt = f"[v_ov_{idx}]"
                fc.append(
                    f"{cur_v}drawbox=x=0:y=ih-{bar_h}:w='iw*min(1,t/{total_dur:.3f})':h={bar_h}:color={acc}@0.95:t=fill{nxt}"
                )
                cur_v = nxt
                continue

            if ov.kind in {"text", "lower_third", "badge"}:
                png = out.parent / f"._ov_{out.stem}_{idx}.png"
                render_overlay_png(ov, width, height, png)
                temp_files.append(png)
                inputs += ["-loop", "1", "-t", f"{total_dur:.3f}", "-i", str(png)]
                nxt = f"[v_ov_{idx}]"
                fc.append(
                    f"{cur_v}[{input_idx}:v]overlay=0:0:enable='between(t,{st:.3f},{en:.3f})':shortest=1{nxt}"
                )
                cur_v = nxt
                input_idx += 1
                continue

            if ov.kind == "broll" and ov.source and Path(ov.source).exists():
                # Full-frame B-Roll cutaway on V2: covers [st, en] cleanly with smooth alpha fade while A1 audio plays uninterrupted underneath!
                b_dur = max(0.3, en - st)
                fade_d = min(ov.fade_duration, b_dur * 0.25)
                b_info = probe_media(ov.source)
                if b_info["kind"] == "image":
                    inputs += ["-loop", "1", "-t", f"{b_dur:.3f}", "-i", str(ov.source)]
                else:
                    inputs += ["-stream_loop", "-1", "-t", f"{b_dur:.3f}", "-i", str(ov.source)]
                fade_in_f = f",fade=t=in:st=0:d={fade_d:.3f}:alpha=1" if fade_d > 0.02 else ""
                fade_out_f = f",fade=t=out:st={max(0.0, b_dur - fade_d):.3f}:d={fade_d:.3f}:alpha=1" if fade_d > 0.02 else ""
                fc.append(
                    f"[{input_idx}:v]scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={width}:{height},setsar=1,format=rgba{fade_in_f}{fade_out_f},"
                    f"setpts=PTS-STARTPTS+{st:.3f}/TB[broll_{idx}]"
                )
                nxt = f"[v_ov_{idx}]"
                fc.append(
                    f"{cur_v}[broll_{idx}]overlay=0:0:enable='between(t,{st:.3f},{en:.3f})':eof_action=pass{nxt}"
                )
                cur_v = nxt
                input_idx += 1
                continue

            if ov.kind in {"image", "pip"} and ov.source and Path(ov.source).exists():
                ov_w = max(64, int(width * ov.scale))
                ov_w += ov_w % 2
                pad = max(20, int(min(width, height) * 0.035))
                if "left" in ov.position:
                    px = str(pad)
                elif "right" in ov.position:
                    px = f"W-w-{pad}"
                else:
                    px = "(W-w)/2"
                if "top" in ov.position:
                    py = str(pad)
                elif "bottom" in ov.position:
                    py = f"H-h-{pad}"
                else:
                    py = "(H-h)/2"

                if ov.kind == "image":
                    inputs += ["-loop", "1", "-t", f"{total_dur:.3f}", "-i", str(ov.source)]
                else:
                    inputs += ["-i", str(ov.source)]

                prep = f"[ov_p_{idx}]"
                border_f = (
                    f",pad=iw+{ov.border_width * 2}:ih+{ov.border_width * 2}:{ov.border_width}:{ov.border_width}:color=0x{ov.accent_color.lstrip('#')}"
                    if ov.border_width > 0
                    else ""
                )
                alpha_f = f",format=rgba,colorchannelmixer=aa={ov.opacity:.2f}" if ov.opacity < 0.99 else ""
                fc.append(f"[{input_idx}:v]scale={ov_w}:-2:flags=lanczos{border_f}{alpha_f}[ov_s_{idx}]")
                if ov.kind == "pip":
                    fc.append(f"[ov_s_{idx}]setpts=PTS-STARTPTS+{st:.3f}/TB{prep}")
                else:
                    fc.append(f"[ov_s_{idx}]copy{prep}")
                nxt = f"[v_ov_{idx}]"
                fc.append(
                    f"{cur_v}{prep}overlay={px}:{py}:enable='between(t,{st:.3f},{en:.3f})':eof_action=pass{nxt}"
                )
                cur_v = nxt
                input_idx += 1

        if not fc:
            run_ffmpeg(["-i", str(base_video), "-c", "copy", str(out)])
            return str(out)

        run_ffmpeg(
            [
                *inputs,
                "-filter_complex",
                ";".join(fc),
                "-map",
                cur_v,
                "-map",
                "0:a?",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                str(crf),
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "copy",
                "-movflags",
                "+faststart",
                str(out),
            ]
        )
    finally:
        for tf in temp_files:
            tf.unlink(missing_ok=True)
    return str(out)


def render_split_screen(
    left_or_top_path: str | Path,
    right_or_bottom_path: str | Path,
    output_path: str | Path,
    layout: str = "horizontal",
    width: int = 1920,
    height: int = 1080,
    crf: int = 19,
    left_label: str | None = None,
    right_label: str | None = None,
) -> str:
    """Create Premiere/CapCut side-by-side or top-bottom split screen comparison with optional Before/After badges."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    font = get_font_path(bold=True).replace("\\", "/").replace(":", "\\:")

    def _lbl_filter(text: str | None, box_col: str) -> str:
        if not text:
            return ""
        safe = text.replace(":", "\\:").replace("'", "")
        return (
            f",drawbox=x=16:y=16:w=iw-32:h=42:color={box_col}@0.88:t=fill"
            f",drawtext=fontfile='{font}':text='{safe}':fontcolor=white:fontsize=20:x=30:y=27"
        )

    if layout == "vertical":
        hh = height // 2
        l_f = _lbl_filter(left_label, "0x1E293B")
        r_f = _lbl_filter(right_label, "0xD97706")
        fc = (
            f"[0:v]scale={width}:{hh}:force_original_aspect_ratio=decrease,pad={width}:{hh}:(ow-iw)/2:(oh-ih)/2:color=0x0B0E14,setsar=1{l_f}[v0];"
            f"[1:v]scale={width}:{hh}:force_original_aspect_ratio=decrease,pad={width}:{hh}:(ow-iw)/2:(oh-ih)/2:color=0x0B0E14,setsar=1{r_f}[v1];"
            f"[v0][v1]vstack=inputs=2[vout]"
        )
    else:
        hw = width // 2
        l_f = _lbl_filter(left_label, "0x334155")
        r_f = _lbl_filter(right_label, "0xD97706")
        fc = (
            f"[0:v]scale={hw}:{height}:force_original_aspect_ratio=decrease,pad={hw}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x0B0E14,setsar=1{l_f}[v0];"
            f"[1:v]scale={hw}:{height}:force_original_aspect_ratio=decrease,pad={hw}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x0B0E14,setsar=1{r_f}[v1];"
            f"[v0][v1]hstack=inputs=2[vout]"
        )
    run_ffmpeg(
        [
            "-i",
            str(left_or_top_path),
            "-i",
            str(right_or_bottom_path),
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
            "-map",
            "1:a?",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out),
        ]
    )
    return str(out)
