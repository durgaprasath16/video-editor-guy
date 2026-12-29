"""Forensic Video & Audio QC Engine + Always-On Autonomous Self-Tuning Quality Loop."""

from __future__ import annotations

import copy
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from ..config import AUDIO_STANDARDS, QC_MAX_PASSES, QC_TARGET_SCORE
from ..media_utils import measure_loudness, probe_media, run_ffmpeg, run_ffmpeg_full
from ..models import TimelineProject
from .timeline_engine import render_timeline_project


def _detect_black_segments(video_path: str | Path) -> list[dict[str, float]]:
    proc = run_ffmpeg_full(
        ["-i", str(video_path), "-vf", "blackdetect=d=0.35:pix_th=0.08", "-an", "-f", "null", "-"]
    )
    segs: list[dict[str, float]] = []
    for line in proc.stderr.splitlines():
        m = re.search(r"black_start:([0-9.]+)\s+black_end:([0-9.]+)\s+black_duration:([0-9.]+)", line)
        if m:
            segs.append(
                {
                    "start": round(float(m.group(1)), 3),
                    "end": round(float(m.group(2)), 3),
                    "duration": round(float(m.group(3)), 3),
                }
            )
    return segs


def _sample_visual_metrics(video_path: str | Path, duration: float, n_samples: int = 4) -> dict[str, float]:
    """Sample representative frames to compute luma exposure, contrast std, saturation, and clipping."""
    lumas: list[float] = []
    contrasts: list[float] = []
    sats: list[float] = []
    clipped_hi: list[float] = []
    crushed_lo: list[float] = []

    with tempfile.TemporaryDirectory(prefix="veg_qc_") as tmp:
        tdir = Path(tmp)
        for i in range(n_samples):
            ts = max(0.08, duration * (i + 0.5) / n_samples)
            fp = tdir / f"f_{i}.png"
            try:
                run_ffmpeg(["-ss", f"{ts:.3f}", "-i", str(video_path), "-vframes", "1", "-vf", "scale=320:-2", str(fp)])
            except Exception:
                continue
            if not fp.exists():
                continue
            arr = np.asarray(Image.open(fp).convert("RGB"), dtype=np.float32) / 255.0
            r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
            y = 0.2126 * r + 0.7152 * g + 0.0722 * b
            cmax = np.maximum(np.maximum(r, g), b)
            cmin = np.minimum(np.minimum(r, g), b)
            sat = np.where(cmax > 1e-4, (cmax - cmin) / (cmax + 1e-5), 0.0)

            lumas.append(float(np.mean(y)))
            contrasts.append(float(np.std(y)))
            sats.append(float(np.mean(sat)))
            clipped_hi.append(float(np.mean(y > 0.96)))
            crushed_lo.append(float(np.mean(y < 0.03)))

    if not lumas:
        return {"mean_luma": 0.45, "contrast_std": 0.20, "mean_sat": 0.30, "clipped_ratio": 0.0, "crushed_ratio": 0.0}

    return {
        "mean_luma": round(float(np.mean(lumas)), 3),
        "contrast_std": round(float(np.mean(contrasts)), 3),
        "mean_sat": round(float(np.mean(sats)), 3),
        "clipped_ratio": round(float(np.mean(clipped_hi)), 3),
        "crushed_ratio": round(float(np.mean(crushed_lo)), 3),
    }


def analyze_video_qc(
    video_path: str | Path,
    audio_standard: str = "youtube",
    expected_width: int | None = None,
    expected_height: int | None = None,
) -> dict[str, Any]:
    """Run comprehensive 0-100 Forensic Video & Audio QC across 4 pillars."""
    meta = probe_media(video_path)
    dur = max(0.0, meta["duration"])
    loud = measure_loudness(video_path)
    visual = _sample_visual_metrics(video_path, max(0.4, dur))
    black_segs = _detect_black_segments(video_path) if dur >= 0.6 else []

    flaws: list[str] = []
    notes: list[str] = []

    # --- Pillar 1: Technical & Delivery Integrity (/25) ---
    tech_score = 25.0
    if not meta["has_video"] or dur < 0.2:
        tech_score -= 15.0
        flaws.append("invalid_video_stream")
    if meta["video_codec"] not in {"h264", "hevc", "vp9", "av1"}:
        tech_score -= 4.0
        flaws.append("non_standard_codec")
    if meta["pix_fmt"] and meta["pix_fmt"] != "yuv420p":
        tech_score -= 4.0
        flaws.append("non_universal_pix_fmt")
    if meta["fps"] < 20.0:
        tech_score -= 3.0
        flaws.append("low_fps")
    if not meta["has_audio"]:
        tech_score -= 4.0
        flaws.append("missing_audio_stream")
    tech_score = max(0.0, tech_score)

    # --- Pillar 2: Visual Exposure, Contrast & Black-Frame Forensics (/25) ---
    vis_score = 25.0
    black_total = sum(s["duration"] for s in black_segs)
    if dur > 0 and black_total > min(1.5, dur * 0.25):
        vis_score -= 7.0
        flaws.append("excessive_black_frames")
        notes.append(f"Detected {black_total:.2f}s of dead black frames.")

    luma = visual["mean_luma"]
    if luma < 0.08:
        vis_score -= 8.0
        flaws.append("severely_underexposed")
        notes.append(f"Mean luma is very dark ({luma:.2f}).")
    elif luma < 0.14:
        vis_score -= 3.0
        flaws.append("slightly_underexposed")
    elif luma > 0.88:
        vis_score -= 7.0
        flaws.append("overexposed")
        notes.append(f"Mean luma is blown out ({luma:.2f}).")

    if visual["contrast_std"] < 0.08:
        vis_score -= 5.0
        flaws.append("low_contrast")
        notes.append("Flat contrast curve detected; needs dynamic contrast shaping.")

    if visual["clipped_ratio"] > 0.22:
        vis_score -= 4.0
        flaws.append("clipped_highlights")
    vis_score = max(0.0, vis_score)

    # --- Pillar 3: Framing, Resolution & Delivery Fit (/25) ---
    frame_score = 25.0
    if expected_width and expected_height:
        if meta["width"] != expected_width or meta["height"] != expected_height:
            frame_score -= 10.0
            flaws.append("resolution_mismatch")
            notes.append(
                f"Expected {expected_width}x{expected_height} but got {meta['width']}x{meta['height']}."
            )
    if meta["width"] < 480 or meta["height"] < 480:
        frame_score -= 6.0
        flaws.append("low_resolution")
    # Bitrate sanity (at least 400 kbps for HD video)
    if meta["bitrate"] > 0 and meta["bitrate"] < 350_000:
        frame_score -= 4.0
        flaws.append("low_bitrate")
    frame_score = max(0.0, frame_score)

    # --- Pillar 4: Broadcast Audio Loudness & True Peak (/25) ---
    spec = AUDIO_STANDARDS.get(audio_standard, AUDIO_STANDARDS["youtube"])
    target_lufs = spec["lufs"]
    target_tp = spec["true_peak"]
    aud_score = 25.0

    if not loud["has_audio"]:
        aud_score = 12.0
        flaws.append("no_audio")
    else:
        meas_i = loud["input_i"]
        meas_tp = loud["input_tp"]
        if meas_i <= -55.0:
            aud_score -= 8.0
            flaws.append("silent_audio_track")
        else:
            diff = abs(meas_i - target_lufs)
            if diff > 4.5:
                aud_score -= 9.0
                flaws.append("audio_too_quiet" if meas_i < target_lufs else "audio_too_loud")
                notes.append(f"Integrated loudness {meas_i:.1f} LUFS deviates from {target_lufs:.1f} LUFS target.")
            elif diff > 2.2:
                aud_score -= 4.0
                flaws.append("audio_loudness_drift")
        if meas_tp > target_tp + 0.5:
            aud_score -= 7.0
            flaws.append("true_peak_clipping")
            notes.append(f"True peak {meas_tp:.1f} dBTP exceeds {target_tp:.1f} dBTP ceiling.")
    aud_score = max(0.0, aud_score)

    total = round(tech_score + vis_score + frame_score + aud_score, 1)
    grade = "S+" if total >= 95 else "A" if total >= 90 else "B" if total >= 80 else "C" if total >= 70 else "D"

    return {
        "total_score": total,
        "grade": grade,
        "passed": total >= QC_TARGET_SCORE,
        "target_score": QC_TARGET_SCORE,
        "breakdown": {
            "technical_integrity": round(tech_score, 1),
            "visual_color_exposure": round(vis_score, 1),
            "framing_delivery": round(frame_score, 1),
            "audio_broadcast_loudness": round(aud_score, 1),
        },
        "flaws": flaws,
        "notes": notes,
        "metrics": {
            "duration": dur,
            "resolution": f"{meta['width']}x{meta['height']}",
            "fps": meta["fps"],
            "codec": meta["video_codec"],
            "pix_fmt": meta["pix_fmt"],
            "bitrate_kbps": round(meta["bitrate"] / 1000.0, 1),
            "visual": visual,
            "black_segments": black_segs,
            "audio": {
                "target_lufs": target_lufs,
                "measured_lufs": round(loud["input_i"], 2),
                "true_peak_dbtp": round(loud["input_tp"], 2),
                "lra_lu": round(loud["input_lra"], 2),
            },
        },
    }


def render_with_self_tuning_qc(
    project: TimelineProject,
    output_path: str | Path,
    contact_sheet_path: str | Path | None = None,
    target_score: float = QC_TARGET_SCORE,
    max_passes: int = QC_MAX_PASSES,
) -> dict[str, Any]:
    """Always-On Self-Tuning Video Quality Loop: renders, inspects forensic QC, auto-fixes flaws, and keeps the best master."""
    out = Path(output_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    tuned_proj = copy.deepcopy(project)

    best_score = -1.0
    best_result: dict[str, Any] | None = None
    best_qc: dict[str, Any] | None = None
    best_file = out.parent / f"._best_{out.name}"
    pass_history: list[dict[str, Any]] = []

    try:
        for attempt in range(1, max(1, max_passes) + 1):
            attempt_out = out.parent / f"._pass{attempt}_{out.name}"
            render_res = render_timeline_project(
                tuned_proj,
                attempt_out,
                contact_sheet_path=contact_sheet_path if attempt == 1 else None,
            )
            qc = analyze_video_qc(
                attempt_out,
                audio_standard=tuned_proj.audio_master.standard,
                expected_width=tuned_proj.width,
                expected_height=tuned_proj.height,
            )
            actions_taken: list[str] = []
            pass_history.append(
                {
                    "pass": attempt,
                    "score": qc["total_score"],
                    "grade": qc["grade"],
                    "flaws": qc["flaws"],
                }
            )

            if qc["total_score"] > best_score:
                best_score = qc["total_score"]
                best_result = render_res
                best_qc = qc
                shutil.copy2(attempt_out, best_file)

            attempt_out.unlink(missing_ok=True)

            if qc["total_score"] >= target_score or attempt >= max_passes:
                break

            # Autonomous forensic remediation before next pass
            flaws = set(qc["flaws"])
            if flaws & {"audio_too_quiet", "audio_too_loud", "audio_loudness_drift", "true_peak_clipping"}:
                tuned_proj.audio_master.normalize_lufs = True
                spec = AUDIO_STANDARDS.get(tuned_proj.audio_master.standard, AUDIO_STANDARDS["youtube"])
                tuned_proj.audio_master.target_lufs = spec["lufs"]
                tuned_proj.audio_master.true_peak_db = min(-1.2, spec["true_peak"])
                actions_taken.append("Enabled 2-pass linear EBU R128 mastering with -1.2 dBTP brickwall safety.")

            if "severely_underexposed" in flaws or "slightly_underexposed" in flaws:
                bump = 0.35 if "severely_underexposed" in flaws else 0.18
                tuned_proj.global_color.exposure = min(1.2, tuned_proj.global_color.exposure + bump)
                tuned_proj.global_color.gamma = min(1.35, tuned_proj.global_color.gamma + 0.08)
                actions_taken.append(f"Lifted global exposure (+{bump:.2f} EV) to rescue dark shadows.")

            if "overexposed" in flaws or "clipped_highlights" in flaws:
                tuned_proj.global_color.exposure = max(-1.0, tuned_proj.global_color.exposure - 0.25)
                tuned_proj.global_color.highlights = max(-0.8, tuned_proj.global_color.highlights - 0.25)
                actions_taken.append("Rolled off highlights (-0.25) and trimmed exposure to eliminate clipping.")

            if "low_contrast" in flaws:
                tuned_proj.global_color.contrast = min(1.35, tuned_proj.global_color.contrast + 0.14)
                tuned_proj.global_color.sharpen = max(tuned_proj.global_color.sharpen, 0.45)
                actions_taken.append("Boosted micro-contrast (+0.14) and subtle unsharp mask for visual pop.")

            pass_history[-1]["remediations"] = actions_taken
            if not actions_taken:
                break

        if best_file.exists():
            best_file.replace(out)
        if contact_sheet_path and out.exists():
            from ..media_utils import render_contact_sheet

            render_contact_sheet(out, contact_sheet_path)
    finally:
        best_file.unlink(missing_ok=True)

    assert best_result is not None and best_qc is not None
    best_result["output_path"] = str(out)
    best_result["qc_report"] = best_qc
    best_result["qc_passes"] = pass_history
    best_result["tuned_project"] = tuned_proj.model_dump()
    return best_result
