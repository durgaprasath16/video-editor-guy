"""Premiere Pro Lumetri-class Color Grading Engine & 12+ Cinema LUT Presets."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..media_utils import run_ffmpeg
from ..models import ColorGradeConfig

# 12+ Cinema & Creator Color Grading Presets (FFmpeg filter chains + preview CSS hints)
COLOR_PRESETS: dict[str, dict[str, Any]] = {
    "none": {
        "label": "Original (Neutral)",
        "category": "Base",
        "description": "Unmodified source color pipeline.",
        "filters": [],
        "css": "none",
    },
    "teal_orange": {
        "label": "Hollywood Teal & Orange",
        "category": "Cinema",
        "description": "Classic blockbuster teal shadows with warm skin-tone amber highlights.",
        "filters": [
            "colorbalance=rs=-0.08:gs=0.02:bs=0.14:rm=0.05:gm=0.0:bm=-0.04:rh=0.14:gh=0.05:bh=-0.10",
            "eq=contrast=1.18:saturation=1.20:brightness=0.05:gamma=1.12",
        ],
        "css": "contrast(1.16) saturate(1.22) sepia(0.12) brightness(1.06)",
    },
    "kodak_2383": {
        "label": "Kodak 2383 Film Print",
        "category": "Film",
        "description": "Rich filmic contrast, warm rolled highlights, deep velvet blacks.",
        "filters": [
            "curves=r='0/0.03 0.25/0.24 0.5/0.55 0.75/0.84 1/0.98':g='0/0.02 0.5/0.53 1/0.97':b='0/0.04 0.5/0.50 1/0.93'",
            "eq=contrast=1.28:saturation=1.15:brightness=0.03:gamma=1.06",
        ],
        "css": "contrast(1.22) saturate(1.15) sepia(0.14) brightness(1.05)",
    },
    "fuji_eterna": {
        "label": "Fuji Eterna Cinema",
        "category": "Film",
        "description": "Soft desaturated cinematic greens and gentle highlight roll-off.",
        "filters": [
            "colorbalance=rs=-0.03:gs=0.05:bs=0.06:rh=0.04:gh=0.03:bh=-0.02",
            "eq=contrast=1.12:saturation=0.90:brightness=0.05:gamma=1.12",
        ],
        "css": "contrast(1.10) saturate(0.90) brightness(1.06)",
    },
    "moody_cinema": {
        "label": "Moody Dark Cinema",
        "category": "Cinema",
        "description": "Low-key dramatic grade with controlled shadows and cool undertones.",
        "filters": [
            "colorbalance=rs=-0.06:gs=-0.01:bs=0.09:rh=0.06:gh=0.01:bh=-0.05",
            "eq=contrast=1.24:brightness=0.03:saturation=0.88:gamma=1.06",
            "vignette=PI/5.2",
        ],
        "css": "contrast(1.24) brightness(0.98) saturate(0.88)",
    },
    "cyberpunk_neon": {
        "label": "Cyberpunk Neon",
        "category": "Stylized",
        "description": "Electric cyan shadows, punchy magenta-amber highlights, crisp contrast.",
        "filters": [
            "colorbalance=rs=-0.10:gs=0.06:bs=0.18:rh=0.16:gh=-0.04:bh=0.14",
            "eq=contrast=1.30:saturation=1.42:brightness=0.03:gamma=1.08",
        ],
        "css": "contrast(1.26) saturate(1.45) hue-rotate(-8deg) brightness(1.04)",
    },
    "noir_bw": {
        "label": "Silver Halide Noir B&W",
        "category": "Monochrome",
        "description": "High-contrast theatrical black-and-white with broadcast-safe silver shadow detail.",
        "filters": [
            "hue=s=0",
            "eq=contrast=1.28:brightness=0.07:gamma=1.18",
            "vignette=PI/5.5",
        ],
        "css": "grayscale(1) contrast(1.28) brightness(1.08)",
    },
    "warm_golden": {
        "label": "Golden Hour Glow",
        "category": "Creator",
        "description": "Sunlit amber warmth ideal for travel, lifestyle, and Tamil/Indian festive visuals.",
        "filters": [
            "colorbalance=rs=0.06:gs=0.02:bs=-0.08:rh=0.14:gh=0.06:bh=-0.14",
            "eq=contrast=1.16:saturation=1.20:brightness=0.04:gamma=1.06",
        ],
        "css": "sepia(0.2) saturate(1.25) brightness(1.05)",
    },
    "vivid_youtube": {
        "label": "Crisp YouTube Creator",
        "category": "Creator",
        "description": "Bright, clean, scroll-stopping clarity for YouTube & Shorts.",
        "filters": [
            "eq=contrast=1.16:saturation=1.22:brightness=0.04:gamma=1.08",
            "unsharp=5:5:0.75:5:5:0.0",
        ],
        "css": "contrast(1.16) saturate(1.22) brightness(1.05)",
    },
    "pastel_vlog": {
        "label": "Soft Pastel Vlog",
        "category": "Creator",
        "description": "Lifted blacks, airy highlights, gentle pastel color palette.",
        "filters": [
            "curves=all='0/0.07 0.5/0.55 1/0.98'",
            "colorbalance=rs=0.03:gs=0.01:bs=0.03",
            "eq=contrast=1.06:saturation=0.94:brightness=0.04",
        ],
        "css": "contrast(1.04) brightness(1.08) saturate(0.92)",
    },
    "vintage_8mm": {
        "label": "Vintage Super 8mm",
        "category": "Film",
        "description": "Warm sepia fade, organic film grain, soft nostalgia.",
        "filters": [
            "colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131",
            "eq=contrast=1.26:saturation=0.84:brightness=0.04:gamma=1.12",
            "noise=alls=10:allf=t+u",
            "vignette=PI/5.2",
        ],
        "css": "sepia(0.45) contrast(1.22) brightness(1.04)",
    },
    "bleach_bypass": {
        "label": "Action Bleach Bypass",
        "category": "Cinema",
        "description": "Gritty silver-retention look for trailers and action sequences.",
        "filters": [
            "eq=contrast=1.34:saturation=0.60:brightness=0.05:gamma=1.16",
            "unsharp=5:5:0.85:5:5:0.0",
        ],
        "css": "contrast(1.30) saturate(0.60) brightness(1.06)",
    },
    "clean_rec709": {
        "label": "Broadcast Rec.709 Master",
        "category": "Broadcast",
        "description": "Legal-range crisp Rec.709 broadcast color normalization.",
        "filters": [
            "eq=contrast=1.26:saturation=1.10:brightness=0.03:gamma=1.08",
            "unsharp=3:3:0.5:3:3:0.0",
        ],
        "css": "contrast(1.22) saturate(1.10) brightness(1.04)",
    },
}


def list_color_presets() -> list[dict[str, Any]]:
    return [
        {
            "key": k,
            "label": v["label"],
            "category": v["category"],
            "description": v["description"],
            "css": v["css"],
        }
        for k, v in COLOR_PRESETS.items()
    ]


def build_color_filter_chain(cfg: ColorGradeConfig | None) -> list[str]:
    """Compile a ColorGradeConfig (preset + .cube LUT + Lumetri sliders) into FFmpeg filters."""
    if cfg is None:
        return []

    filters: list[str] = []

    # 1. Preset base look
    if cfg.preset and cfg.preset != "none" and cfg.preset in COLOR_PRESETS:
        filters.extend(COLOR_PRESETS[cfg.preset]["filters"])

    # 2. Optional 3D .cube LUT file
    if cfg.lut_path and Path(cfg.lut_path).exists():
        escaped = str(Path(cfg.lut_path).resolve()).replace("\\", "/").replace(":", "\\:")
        filters.append(f"lut3d=file='{escaped}'")

    # 3. Lumetri Basic Correction (exposure, contrast, saturation, gamma)
    has_eq = (
        abs(cfg.exposure) > 1e-3
        or abs(cfg.contrast - 1.0) > 1e-3
        or abs(cfg.saturation - 1.0) > 1e-3
        or abs(cfg.gamma - 1.0) > 1e-3
    )
    if has_eq:
        # Map exposure (-2..+2 EV) safely into FFmpeg eq brightness (-0.4..+0.4)
        brightness = max(-0.45, min(0.45, cfg.exposure * 0.22))
        filters.append(
            f"eq=brightness={brightness:.3f}:contrast={cfg.contrast:.3f}:"
            f"saturation={cfg.saturation:.3f}:gamma={cfg.gamma:.3f}"
        )

    # 4. White Balance Temperature & Tint via colorbalance
    if abs(cfg.temperature) > 1e-3 or abs(cfg.tint) > 1e-3:
        t = max(-1.0, min(1.0, cfg.temperature))
        ti = max(-1.0, min(1.0, cfg.tint))
        rm = round(t * 0.16 + ti * 0.06, 3)
        gm = round(-ti * 0.14, 3)
        bm = round(-t * 0.16 + ti * 0.06, 3)
        filters.append(f"colorbalance=rm={rm}:gm={gm}:bm={bm}:rh={rm * 0.8:.3f}:bh={bm * 0.8:.3f}")

    # 5. Highlights & Shadows curve shaping
    if abs(cfg.highlights) > 1e-3 or abs(cfg.shadows) > 1e-3:
        sh = max(0.05, min(0.42, 0.25 + cfg.shadows * 0.12))
        hi = max(0.58, min(0.95, 0.75 + cfg.highlights * 0.12))
        filters.append(f"curves=all='0/0 0.25/{sh:.3f} 0.75/{hi:.3f} 1/1'")

    # 6. Sharpen (Lumetri Creative)
    if cfg.sharpen > 1e-3:
        amt = min(2.0, cfg.sharpen)
        filters.append(f"unsharp=5:5:{amt:.2f}:5:5:0.0")

    # 7. Film Grain
    if cfg.grain > 1e-3:
        strength = int(max(3, min(35, cfg.grain * 28)))
        filters.append(f"noise=alls={strength}:allf=t+u")

    # 8. Vignette
    if cfg.vignette > 1e-3:
        angle = 0.2 + cfg.vignette * 1.15
        filters.append(f"vignette=angle={angle:.3f}")

    return filters


def apply_color_grade(
    input_path: str | Path,
    output_path: str | Path,
    cfg: ColorGradeConfig,
    crf: int = 19,
) -> str:
    """Standalone CLI/API helper to color-grade a single video file."""
    filters = build_color_filter_chain(cfg)
    vf = ",".join(filters) if filters else "null"
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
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
