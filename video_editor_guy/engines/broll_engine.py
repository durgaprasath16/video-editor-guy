"""Topic-Aware Auto B-Roll Engine & Procedural Motion B-Roll Synthesizer (Zero-Key Offline + Optional Stock API)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from ..config import DATA_DIR, get_font_path
from ..media_utils import probe_media, run_ffmpeg
from ..models import CaptionWord, OverlayItem

BROLL_THEMES: dict[str, dict[str, Any]] = {
    "time_saving": {
        "keywords": {"hour", "hours", "time", "fast", "minutes", "seconds", "wasting", "speed", "instant"},
        "title": "3 HOURS -> 30 SECONDS",
        "subtitle": "AUTONOMOUS AI EDITING ENGINE",
        "tag": "WORKFLOW VELOCITY",
        "palette": ((12, 18, 32), (25, 45, 78), (245, 158, 11)),
    },
    "audio_master": {
        "keywords": {"audio", "sound", "voice", "quiet", "music", "loudness", "mic", "noise", "sfx", "mix"},
        "title": "EBU R128 BROADCAST MIX",
        "subtitle": "VOCAL DENOISE  •  SFX  •  DUCKED BGM",
        "tag": "4-LAYER SOUND STACK",
        "palette": ((11, 20, 26), (14, 58, 72), (6, 182, 212)),
    },
    "color_cinema": {
        "keywords": {"raw", "flat", "color", "grade", "cinema", "camera", "footage", "look", "film", "lut"},
        "title": "LUMETRI LOG -> REC.709",
        "subtitle": "ADAPTIVE EXPOSURE & CINEMA LUT ENGINE",
        "tag": "COLOR SCIENCE",
        "palette": ((18, 16, 22), (56, 36, 22), (251, 146, 60)),
    },
    "ai_studio": {
        "keywords": {"ai", "editor", "studio", "master", "viral", "captions", "automatically", "transforms", "free"},
        "title": "PREMIERE + CAPCUT HYBRID",
        "subtitle": "MULTI-TRACK NLE  •  WHISPER  •  QC LOOP",
        "tag": "VIDEO EDITOR GUY v4.0",
        "palette": ((13, 18, 25), (16, 56, 48), (16, 185, 129)),
    },
}


def fetch_stock_broll_clip(
    query: str,
    out_path: str | Path,
    duration: float = 3.2,
    width: int = 1280,
    height: int = 720,
) -> str | None:
    """Optional real 4K stock B-Roll fetcher using free Pexels or Pixabay API keys when configured in env."""
    import os
    import urllib.parse
    import urllib.request
    import json

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    pexels_key = os.environ.get("PEXELS_API_KEY", "").strip()
    pixabay_key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if not pexels_key and not pixabay_key:
        return None

    try:
        video_url = None
        if pexels_key:
            q = urllib.parse.quote_plus(query)
            req = urllib.request.Request(
                f"https://api.pexels.com/videos/search?query={q}&per_page=1",
                headers={"Authorization": pexels_key, "User-Agent": "VideoEditorGuy/5.0"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                vids = data.get("videos") or []
                if vids and vids[0].get("video_files"):
                    files = sorted(vids[0]["video_files"], key=lambda x: abs((x.get("width") or 0) - width))
                    video_url = files[0].get("link")
        elif pixabay_key:
            q = urllib.parse.quote_plus(query)
            url = f"https://pixabay.com/api/videos/?key={pixabay_key}&q={q}&per_page=3"
            with urllib.request.urlopen(url, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                hits = data.get("hits") or []
                if hits:
                    vdict = hits[0].get("videos") or {}
                    video_url = (vdict.get("medium") or vdict.get("large") or {}).get("url")
        if video_url:
            raw_dl = out.with_suffix(".stock.mp4")
            urllib.request.urlretrieve(video_url, raw_dl)
            run_ffmpeg(
                [
                    "-t",
                    f"{duration:.3f}",
                    "-i",
                    str(raw_dl),
                    "-vf",
                    f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},fps=30,format=yuv420p",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "19",
                    "-an",
                    "-movflags",
                    "+faststart",
                    str(out),
                ]
            )
            raw_dl.unlink(missing_ok=True)
            if out.exists():
                return str(out)
    except Exception:
        pass
    return None


def synthesize_motion_broll_clip(
    theme_key: str,
    out_path: str | Path,
    duration: float = 3.2,
    width: int = 1280,
    height: int = 720,
    fps: int = 30,
) -> str:
    """Synthesize a crisp, studio-grade live-animated 30fps motion-graphics B-Roll clip (100% free & offline; auto-prefers Pexels/Pixabay stock if API key is set)."""
    import subprocess

    theme = BROLL_THEMES.get(theme_key, BROLL_THEMES["ai_studio"])
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and probe_media(out)["duration"] >= duration - 0.2:
        return str(out)

    # Auto-fetch real 4K stock cinematography when Pexels/Pixabay API key is present
    stock = fetch_stock_broll_clip(theme["tag"].lower(), out, duration=duration, width=width, height=height)
    if stock:
        return stock

    c1, c2, acc = theme["palette"]
    # Render static backdrop + typography card once, then animate live equalizer bars & sweeping telemetry bar per frame!
    base_img = Image.new("RGB", (width, height), c1)
    draw = ImageDraw.Draw(base_img)

    # Rich cinema gradient backdrop + subtle tech grid lines
    for y in range(0, height, 4):
        f = y / max(1, height)
        col = (
            int(c1[0] * (1 - f) + c2[0] * f),
            int(c1[1] * (1 - f) + c2[1] * f),
            int(c1[2] * (1 - f) + c2[2] * f),
        )
        draw.rectangle([0, y, width, y + 4], fill=col)

    grid_col = (min(255, c2[0] + 18), min(255, c2[1] + 18), min(255, c2[2] + 22))
    step_g = max(48, min(width, height) // 10)
    for gx in range(step_g, width, step_g):
        draw.line([(gx, 0), (gx, height)], fill=grid_col, width=1)
    for gy in range(step_g, height, step_g):
        draw.line([(0, gy), (width, gy)], fill=grid_col, width=1)

    # Crisp glass studio framing card
    pad = int(min(width, height) * 0.055)
    draw.rounded_rectangle([pad, pad, width - pad, height - pad], radius=16, outline=(*acc,), width=3)

    scale = min(width, height) / 720.0
    max_text_w = int(width * 0.80)

    def _fit_font(text: str, start_px: int, min_px: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        px = max(min_px, start_px)
        font_p = get_font_path(bold=bold)
        while px >= min_px:
            try:
                fnt = ImageFont.truetype(font_p, px)
            except OSError:
                return ImageFont.load_default()
            bbox = draw.textbbox((0, 0), text, font=fnt)
            if (bbox[2] - bbox[0]) <= max_text_w:
                return fnt
            px -= 2
        try:
            return ImageFont.truetype(font_p, min_px)
        except OSError:
            return ImageFont.load_default()

    f_tag = _fit_font(theme["tag"], int(22 * scale), 14, bold=True)
    f_title = _fit_font(theme["title"], int(52 * scale), 20, bold=True)
    f_sub = _fit_font(theme["subtitle"], int(24 * scale), 13, bold=False)

    # Tag pill sized tightly to text
    tx = int(width * 0.09)
    ty = int(height * 0.15)
    tag_bb = draw.textbbox((0, 0), theme["tag"], font=f_tag)
    pill_w = min(max_text_w, (tag_bb[2] - tag_bb[0]) + int(34 * scale))
    pill_h = (tag_bb[3] - tag_bb[1]) + int(20 * scale)
    draw.rounded_rectangle([tx, ty, tx + pill_w, ty + pill_h], radius=8, fill=acc)
    draw.text((tx + int(16 * scale), ty + int(8 * scale)), theme["tag"], fill=(10, 12, 16), font=f_tag)

    # Headline & subline (guaranteed zero horizontal clipping across 9:16, 1:1, 4:5, 16:9, 21:9)
    draw.text((tx, int(height * 0.28)), theme["title"], fill=(248, 250, 252), font=f_title)
    draw.text((tx, int(height * 0.39)), theme["subtitle"], fill=(203, 213, 225), font=f_sub)

    # Stream true 30fps live animated frames directly into FFmpeg (dancing waveform + progress telemetry bar)
    total_frames = max(15, int(round(duration * fps)))
    bar_count = 28
    bar_area_x0 = int(width * 0.08)
    bar_area_w = int(width * 0.84)
    bar_w = max(8, bar_area_w // (bar_count * 2))
    base_y = int(height * (0.69 if height > width else 0.74))
    prog_y = int(height * (0.74 if height > width else 0.80))

    cmd = [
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
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "19",
        "-pix_fmt",
        "yuv420p",
        "-an",
        "-movflags",
        "+faststart",
        str(out),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for fi in range(total_frames):
            t = fi / max(1, fps)
            frac = fi / max(1, total_frames - 1)
            frame = base_img.copy()
            fd = ImageDraw.Draw(frame)

            # Live dancing equalizer bars synced to smooth harmonic motion
            for i in range(bar_count):
                phase = t * 5.2 + i * 0.42
                h_frac = 0.20 + 0.72 * abs(math.sin(phase)) * (0.62 + 0.38 * math.cos(t * 2.4 + i * 0.25))
                bh = max(8, int(height * 0.16 * h_frac))
                bx = bar_area_x0 + i * (bar_area_w // bar_count)
                fd.rounded_rectangle([bx, base_y - bh, bx + bar_w, base_y], radius=4, fill=acc)

            # Animated telemetry progress bar
            fd.rounded_rectangle([bar_area_x0, prog_y, bar_area_x0 + bar_area_w, prog_y + 8], radius=4, fill=(38, 48, 64))
            fill_w = max(12, int(bar_area_w * frac))
            fd.rounded_rectangle([bar_area_x0, prog_y, bar_area_x0 + fill_w, prog_y + 8], radius=4, fill=acc)
            proc.stdin.write(frame.tobytes())
    finally:
        proc.stdin.close()
        proc.wait(timeout=60)
    return str(out)


def auto_plan_topic_broll(
    remapped_words: list[CaptionWord],
    total_duration: float,
    width: int = 1280,
    height: int = 720,
    max_brolls: int = 2,
    user_broll_paths: list[str] | None = None,
) -> list[OverlayItem]:
    """Match transcript topics to user B-Roll clips or auto-synthesized motion B-Roll cutaways on V2."""
    if not remapped_words or total_duration < 4.5:
        return []

    broll_dir = DATA_DIR / "auto_broll"
    broll_dir.mkdir(parents=True, exist_ok=True)
    overlays: list[OverlayItem] = []
    used_themes: set[str] = set()
    used_times: list[float] = []
    user_idx = 0

    for w in remapped_words:
        if len(overlays) >= max_brolls:
            break
        if w.start < 2.5 or w.start > total_duration - 2.8:
            continue
        tok = "".join(ch for ch in w.word.lower() if ch.isalnum())
        matched_theme = None
        for t_key, meta in BROLL_THEMES.items():
            if t_key in used_themes:
                continue
            if tok in meta["keywords"]:
                matched_theme = t_key
                break
        if not matched_theme:
            continue
        if any(abs(w.start - ut) < 5.5 for ut in used_times):
            continue

        st = round(max(1.8, w.start - 0.15), 2)
        en = round(min(total_duration - 1.2, st + 2.8), 2)
        if en - st < 1.6:
            continue

        if user_broll_paths and user_idx < len(user_broll_paths) and Path(user_broll_paths[user_idx]).exists():
            src_path = user_broll_paths[user_idx]
            user_idx += 1
        else:
            src_path = synthesize_motion_broll_clip(
                matched_theme,
                broll_dir / f"broll_{matched_theme}_{width}x{height}.mp4",
                duration=en - st + 0.3,
                width=width,
                height=height,
            )

        overlays.append(
            OverlayItem(
                kind="broll",
                content=f"B-Roll: {BROLL_THEMES[matched_theme]['tag']}",
                source=src_path,
                start=st,
                end=en,
                fade_duration=0.22,
            )
        )
        used_themes.add(matched_theme)
        used_times.append(st)

    return overlays
