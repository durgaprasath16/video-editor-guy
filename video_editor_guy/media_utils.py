"""Media inspection, FFmpeg execution helpers, waveforms, thumbnails, and contact sheets."""

from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .config import THUMBS_DIR, get_font_path


class FFmpegError(RuntimeError):
    """Raised when an ffmpeg/ffprobe invocation fails."""


def run_ffmpeg(args: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise FFmpegError(f"FFmpeg failed ({proc.returncode}): {proc.stderr.strip()}")
    return proc


def run_ffmpeg_full(args: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    """Run ffmpeg keeping info stderr (needed for loudnorm/silencedetect/blackdetect)."""
    cmd = ["ffmpeg", "-y", "-hide_banner", *args]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def probe_media(path: str | Path) -> dict[str, Any]:
    """Return structured technical metadata for any video, audio, or image file."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Media file not found: {path}")

    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise FFmpegError(f"ffprobe failed for {path}: {proc.stderr.strip()}")

    raw = json.loads(proc.stdout or "{}")
    fmt = raw.get("format", {})
    streams = raw.get("streams", [])

    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    fps = 0.0
    if v_stream:
        r_fps = v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate") or "0/1"
        if "/" in r_fps:
            num, den = r_fps.split("/", 1)
            fps = float(num) / float(den) if float(den) else 0.0
        else:
            fps = float(r_fps)

    duration = float(fmt.get("duration") or (v_stream or a_stream or {}).get("duration") or 0.0)
    ext = path.suffix.lower()
    if ext in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
        kind = "image"
    elif v_stream:
        kind = "video"
    elif a_stream:
        kind = "audio"
    else:
        kind = "unknown"

    return {
        "path": str(path.resolve()),
        "name": path.name,
        "kind": kind,
        "duration": round(duration, 3),
        "size_bytes": int(fmt.get("size") or path.stat().st_size),
        "bitrate": int(fmt.get("bit_rate") or 0),
        "format_name": fmt.get("format_name", ""),
        "has_video": v_stream is not None and kind == "video",
        "has_audio": a_stream is not None,
        "width": int(v_stream.get("width", 0)) if v_stream else 0,
        "height": int(v_stream.get("height", 0)) if v_stream else 0,
        "fps": round(fps, 3),
        "video_codec": v_stream.get("codec_name", "") if v_stream else "",
        "pix_fmt": v_stream.get("pix_fmt", "") if v_stream else "",
        "audio_codec": a_stream.get("codec_name", "") if a_stream else "",
        "sample_rate": int(a_stream.get("sample_rate", 0)) if a_stream else 0,
        "channels": int(a_stream.get("channels", 0)) if a_stream else 0,
    }


def measure_loudness(path: str | Path) -> dict[str, float]:
    """Measure integrated LUFS, True Peak (dBTP), and LRA via EBU R128 loudnorm."""
    info = probe_media(path)
    if not info["has_audio"]:
        return {"has_audio": 0.0, "input_i": -70.0, "input_tp": -70.0, "input_lra": 0.0, "input_thresh": -70.0}

    proc = run_ffmpeg_full(
        ["-i", str(path), "-af", "loudnorm=I=-14:TP=-1:LRA=11:print_format=json", "-f", "null", "-"]
    )
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", proc.stderr, flags=re.DOTALL)
    if not matches:
        return {"has_audio": 1.0, "input_i": -24.0, "input_tp": -3.0, "input_lra": 6.0, "input_thresh": -34.0}
    data = json.loads(matches[-1])

    def _safe_float(val: Any, fallback: float) -> float:
        try:
            f = float(val)
            return fallback if (math.isnan(f) or math.isinf(f)) else f
        except (TypeError, ValueError):
            return fallback

    return {
        "has_audio": 1.0,
        "input_i": _safe_float(data.get("input_i"), -24.0),
        "input_tp": _safe_float(data.get("input_tp"), -3.0),
        "input_lra": _safe_float(data.get("input_lra"), 6.0),
        "input_thresh": _safe_float(data.get("input_thresh"), -34.0),
    }


def extract_waveform_peaks(path: str | Path, num_bars: int = 80) -> list[float]:
    """Extract normalized RMS amplitude peaks (0.0-1.0) for NLE timeline waveform display."""
    info = probe_media(path)
    if not info["has_audio"]:
        return [0.05] * num_bars
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(path),
        "-ac",
        "1",
        "-ar",
        "8000",
        "-f",
        "f32le",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=60)
    if proc.returncode != 0 or not proc.stdout:
        return [0.1] * num_bars
    samples = np.frombuffer(proc.stdout, dtype=np.float32)
    if samples.size < num_bars:
        return [0.1] * num_bars
    chunks = np.array_split(np.abs(samples), num_bars)
    peaks = [float(np.sqrt(np.mean(c * c))) if c.size else 0.0 for c in chunks]
    max_p = max(peaks) if peaks else 1.0
    if max_p <= 1e-6:
        return [0.05] * num_bars
    return [round(min(1.0, max(0.05, p / max_p)), 3) for p in peaks]


def generate_thumbnail(path: str | Path, out_path: str | Path | None = None, at_sec: float | None = None) -> str:
    """Extract a clean 320px thumbnail JPEG for media bin display."""
    src = Path(path)
    info = probe_media(src)
    if out_path is None:
        out_path = THUMBS_DIR / f"{src.stem}_thumb.jpg"
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    if info["kind"] == "image":
        img = Image.open(src).convert("RGB")
        img.thumbnail((360, 240))
        img.save(out, quality=85)
        return str(out)

    if info["kind"] == "audio":
        peaks = extract_waveform_peaks(src, 48)
        img = Image.new("RGB", (320, 180), (18, 22, 29))
        draw = ImageDraw.Draw(img)
        bar_w = 320 / len(peaks)
        for idx, p in enumerate(peaks):
            h = max(6, int(p * 120))
            x0 = int(idx * bar_w) + 1
            x1 = max(x0 + 2, int((idx + 1) * bar_w) - 1)
            y0 = 90 - h // 2
            y1 = 90 + h // 2
            draw.rectangle([x0, y0, x1, y1], fill=(6, 182, 212))
        img.save(out, quality=88)
        return str(out)

    ts = at_sec if at_sec is not None else min(1.0, max(0.1, info["duration"] * 0.25))
    run_ffmpeg(
        [
            "-ss",
            f"{ts:.3f}",
            "-i",
            str(src),
            "-vframes",
            "1",
            "-vf",
            "scale=360:-2:flags=lanczos",
            "-q:v",
            "3",
            str(out),
        ]
    )
    return str(out)


def render_contact_sheet(
    video_path: str | Path,
    out_path: str | Path,
    cols: int = 3,
    rows: int = 2,
    tile_w: int = 420,
) -> str:
    """Create a timestamped keyframe contact sheet for visual verification and QC."""
    src = Path(video_path)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    info = probe_media(src)
    dur = max(0.2, info["duration"])
    total = cols * rows
    times = [dur * (i + 0.5) / total for i in range(total)]

    frames: list[tuple[float, Image.Image]] = []
    for i, t in enumerate(times):
        tmp = out.parent / f"._cs_{src.stem}_{i}.png"
        try:
            run_ffmpeg(["-ss", f"{t:.3f}", "-i", str(src), "-vframes", "1", "-vf", f"scale={tile_w}:-2", str(tmp)])
            if tmp.exists():
                frames.append((t, Image.open(tmp).convert("RGB")))
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)

    if not frames:
        raise FFmpegError(f"Could not extract any frames from {src}")

    tw, th = frames[0][1].size
    header_h = 36
    pad = 8
    canvas_w = cols * tw + (cols + 1) * pad
    canvas_h = header_h + rows * th + (rows + 1) * pad
    sheet = Image.new("RGB", (canvas_w, canvas_h), (14, 17, 22))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype(get_font_path(bold=True), 15)
        small_font = ImageFont.truetype(get_font_path(bold=True), 13)
    except OSError:
        font = ImageFont.load_default()
        small_font = font

    title = (
        f"VIDEO EDITOR GUY — {src.name} | {info['width']}x{info['height']} @ {info['fps']}fps | "
        f"{dur:.2f}s | {info['video_codec'].upper()}"
    )
    draw.text((pad, 9), title, fill=(245, 158, 11), font=font)

    for idx, (t, img) in enumerate(frames):
        r, c = divmod(idx, cols)
        x = pad + c * (tw + pad)
        y = header_h + pad + r * (th + pad)
        sheet.paste(img, (x, y))
        label = f"{t:05.2f}s"
        draw.rectangle([x + 6, y + 6, x + 70, y + 26], fill=(10, 12, 16))
        draw.text((x + 11, y + 9), label, fill=(255, 255, 255), font=small_font)

    sheet.save(out)
    return str(out)
