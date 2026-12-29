"""CapCut Smart Cut Engines: Auto-Silence Jump-Cut Removal (with Punch-In Zoom) & Spectral-Flux Beat-Sync Editor."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

from ..media_utils import probe_media, run_ffmpeg_full
from ..models import TransformConfig, VideoClip


def detect_speech_segments(
    media_path: str | Path,
    noise_db: float = -32.0,
    min_silence_dur: float = 0.45,
    padding: float = 0.10,
    min_segment_dur: float = 0.25,
) -> dict[str, Any]:
    """Detect non-silent speech intervals via FFmpeg silencedetect."""
    info = probe_media(media_path)
    duration = max(0.1, info["duration"])
    if not info["has_audio"]:
        return {
            "duration": duration,
            "silences": [],
            "keep_segments": [{"start": 0.0, "end": round(duration, 3)}],
            "removed_seconds": 0.0,
        }

    proc = run_ffmpeg_full(
        [
            "-i",
            str(media_path),
            "-af",
            f"silencedetect=noise={noise_db}dB:d={min_silence_dur}",
            "-f",
            "null",
            "-",
        ]
    )

    silences: list[tuple[float, float]] = []
    cur_start: float | None = None
    for line in proc.stderr.splitlines():
        m_start = re.search(r"silence_start:\s*([0-9.]+)", line)
        if m_start:
            cur_start = float(m_start.group(1))
        m_end = re.search(r"silence_end:\s*([0-9.]+)", line)
        if m_end and cur_start is not None:
            silences.append((cur_start, float(m_end.group(1))))
            cur_start = None
    if cur_start is not None:
        silences.append((cur_start, duration))

    # Invert silences -> speech intervals with natural breath padding
    keep: list[list[float]] = []
    cursor = 0.0
    for s_start, s_end in silences:
        seg_start = max(0.0, cursor - padding if cursor > 0 else cursor)
        seg_end = min(duration, s_start + padding)
        if seg_end - seg_start >= min_segment_dur:
            if keep and seg_start <= keep[-1][1] + 0.05:
                keep[-1][1] = max(keep[-1][1], seg_end)
            else:
                keep.append([seg_start, seg_end])
        cursor = s_end

    if duration - cursor >= min_segment_dur:
        seg_start = max(0.0, cursor - padding)
        if keep and seg_start <= keep[-1][1] + 0.05:
            keep[-1][1] = duration
        else:
            keep.append([seg_start, duration])

    if not keep:
        keep = [[0.0, duration]]

    kept_total = sum(e - s for s, e in keep)
    return {
        "duration": round(duration, 3),
        "silences": [{"start": round(a, 3), "end": round(b, 3)} for a, b in silences],
        "keep_segments": [{"start": round(s, 3), "end": round(e, 3)} for s, e in keep],
        "kept_seconds": round(kept_total, 3),
        "removed_seconds": round(max(0.0, duration - kept_total), 3),
    }


def build_silence_cut_clips(
    media_path: str | Path,
    noise_db: float = -32.0,
    min_silence_dur: float = 0.45,
    padding: float = 0.10,
    punch_in_zoom: bool = True,
) -> tuple[list[VideoClip], dict[str, Any]]:
    """Convert a raw talking-head video into tight CapCut/YouTube jump-cut VideoClips with alternating punch-in zooms."""
    analysis = detect_speech_segments(media_path, noise_db=noise_db, min_silence_dur=min_silence_dur, padding=padding)
    src = str(Path(media_path).resolve())
    stem = Path(media_path).stem
    clips: list[VideoClip] = []
    for idx, seg in enumerate(analysis["keep_segments"]):
        transform = TransformConfig()
        if punch_in_zoom and idx % 2 == 1:
            transform.ken_burns = "punch_in"
            transform.ken_burns_amount = 0.12
        clips.append(
            VideoClip(
                name=f"{stem} (Take {idx + 1})",
                source=src,
                trim_start=seg["start"],
                trim_end=seg["end"],
                duration=round(seg["end"] - seg["start"], 3),
                transition_in="none",
                transform=transform,
            )
        )
    return clips, analysis


def detect_audio_beats(
    audio_path: str | Path,
    min_beat_gap: float = 0.35,
    sensitivity: float = 1.25,
    max_beats: int = 120,
) -> dict[str, Any]:
    """Detect musical beats & rhythmic onset timestamps using NumPy STFT spectral flux."""
    src = Path(audio_path)
    sr = 22050
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(src),
        "-ac",
        "1",
        "-ar",
        str(sr),
        "-f",
        "f32le",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=60)
    if proc.returncode != 0 or not proc.stdout:
        return {"bpm": 120.0, "beats": [], "duration": 0.0}

    y = np.frombuffer(proc.stdout, dtype=np.float32)
    duration = float(y.size) / sr
    if y.size < 2048:
        return {"bpm": 120.0, "beats": [0.0], "duration": round(duration, 3)}

    # Frame STFT magnitude & positive spectral flux
    hop = 512
    win = 1024
    n_frames = 1 + (y.size - win) // hop
    hann = np.hanning(win).astype(np.float32)
    idx = np.arange(win)[None, :] + np.arange(n_frames)[:, None] * hop
    frames = y[idx] * hann
    spec = np.abs(np.fft.rfft(frames, axis=1))
    # Weight low-mid kick/snare energy slightly higher for punchier visual edits
    freqs = np.fft.rfftfreq(win, 1.0 / sr)
    weights = np.where((freqs >= 40) & (freqs <= 4000), 1.4, 0.7).astype(np.float32)
    spec *= weights

    diff = np.diff(spec, axis=0, prepend=spec[:1])
    flux = np.sum(np.maximum(0.0, diff), axis=1)

    # Adaptive moving-average threshold
    k = 15
    kernel = np.ones(k) / k
    local_mean = np.convolve(flux, kernel, mode="same")
    local_std = np.sqrt(np.convolve((flux - local_mean) ** 2, kernel, mode="same")) + 1e-6
    thresh = local_mean + sensitivity * local_std

    frame_dt = hop / sr
    min_gap_frames = max(1, int(min_beat_gap / frame_dt))
    beats: list[float] = []
    last_f = -min_gap_frames

    for f in range(1, len(flux) - 1):
        if f - last_f < min_gap_frames:
            continue
        if flux[f] > thresh[f] and flux[f] >= flux[f - 1] and flux[f] >= flux[f + 1]:
            beats.append(round(f * frame_dt, 3))
            last_f = f
            if len(beats) >= max_beats:
                break

    # Estimate BPM from median inter-beat interval
    bpm = 120.0
    if len(beats) >= 3:
        ibis = np.diff(beats)
        valid = ibis[(ibis >= 0.25) & (ibis <= 1.5)]
        if valid.size:
            med = float(np.median(valid))
            bpm = round(60.0 / med, 1)
            while bpm < 70:
                bpm *= 2.0
            while bpm > 180:
                bpm /= 2.0

    # Fallback regular grid if track is purely ambient/continuous
    if len(beats) < 2 and duration >= 1.0:
        step = 60.0 / bpm * 2.0
        beats = [round(t, 3) for t in np.arange(0.0, duration, step)]

    return {"bpm": round(bpm, 1), "beats": beats, "beat_count": len(beats), "duration": round(duration, 3)}


def build_beat_sync_clips(
    media_paths: list[str | Path],
    music_path: str | Path,
    beats_per_cut: int = 2,
    transition: str = "zoomin",
    transition_duration: float = 0.25,
    max_duration: float | None = None,
) -> tuple[list[VideoClip], dict[str, Any]]:
    """Snap a list of video clips precisely onto detected musical beats (CapCut Beat-Sync Edit)."""
    beat_info = detect_audio_beats(music_path)
    beats = beat_info["beats"]
    if not media_paths:
        return [], beat_info

    # Build cut windows every N beats
    cut_points = [0.0] + [b for i, b in enumerate(beats) if i % max(1, beats_per_cut) == 0 and b > 0.35]
    if max_duration:
        cut_points = [t for t in cut_points if t < max_duration]
        cut_points.append(max_duration)
    elif len(cut_points) < 2:
        cut_points = [0.0, min(6.0, beat_info["duration"] or 6.0)]

    clips: list[VideoClip] = []
    ken_burns_cycle = ["zoom_in", "pan_right", "zoom_out", "pan_left"]
    for idx in range(len(cut_points) - 1):
        seg_dur = max(0.6, cut_points[idx + 1] - cut_points[idx])
        src = Path(media_paths[idx % len(media_paths)]).resolve()
        info = probe_media(src)
        avail = max(0.5, info["duration"])
        trim_end = min(avail, seg_dur + transition_duration)
        clips.append(
            VideoClip(
                name=f"Beat {idx + 1} — {src.stem}",
                source=str(src),
                trim_start=0.0,
                trim_end=round(trim_end, 3),
                duration=round(trim_end, 3),
                transition_in=transition if idx > 0 else "none",
                transition_duration=min(transition_duration, trim_end * 0.3),
                transform=TransformConfig(
                    ken_burns=ken_burns_cycle[idx % len(ken_burns_cycle)],  # type: ignore[arg-type]
                    ken_burns_amount=0.10,
                ),
            )
        )
    return clips, beat_info
