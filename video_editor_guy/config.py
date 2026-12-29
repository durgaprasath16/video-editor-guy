"""Central configuration, broadcast standards, aspect presets, and storage paths."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("VIDEO_EDITOR_GUY_DATA_DIR", BASE_DIR / "data")).resolve()
MEDIA_DIR = DATA_DIR / "media"
RENDER_DIR = DATA_DIR / "renders"
TEMP_DIR = DATA_DIR / "temp"
THUMBS_DIR = DATA_DIR / "thumbs"
DB_PATH = DATA_DIR / "studio.db"
WEB_DIR = Path(__file__).resolve().parent / "web"

for _d in (DATA_DIR, MEDIA_DIR, RENDER_DIR, TEMP_DIR, THUMBS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# Aspect ratio & resolution presets (Premiere Pro + CapCut social standards)
ASPECT_PRESETS: dict[str, tuple[int, int, str]] = {
    "16:9": (1920, 1080, "YouTube / Broadcast HD (16:9)"),
    "9:16": (1080, 1920, "Reels / Shorts / TikTok (9:16)"),
    "1:1": (1080, 1080, "Square Social Feed (1:1)"),
    "4:5": (1080, 1350, "Instagram Portrait (4:5)"),
    "21:9": (2560, 1080, "Anamorphic Cinema (21:9)"),
    "720p": (1280, 720, "Fast Preview HD (16:9)"),
    "9:16_fast": (720, 1280, "Fast Preview Vertical (9:16)"),
}

# Export quality profiles
EXPORT_PROFILES: dict[str, dict] = {
    "draft": {"crf": 26, "preset": "ultrafast", "audio_bitrate": "128k", "fps": 30},
    "social_hd": {"crf": 20, "preset": "veryfast", "audio_bitrate": "192k", "fps": 30},
    "youtube_master": {"crf": 18, "preset": "medium", "audio_bitrate": "256k", "fps": 30},
    "cinema_master": {"crf": 16, "preset": "slow", "audio_bitrate": "320k", "fps": 24},
    "pro_60fps": {"crf": 18, "preset": "fast", "audio_bitrate": "256k", "fps": 60},
}

# Broadcast & Platform Audio Loudness Targets (EBU R128 / ITU-R BS.1770)
AUDIO_STANDARDS: dict[str, dict[str, float]] = {
    "youtube": {"lufs": -14.0, "true_peak": -1.0, "lra": 9.0},
    "reels_shorts": {"lufs": -13.0, "true_peak": -1.0, "lra": 7.0},
    "cinema": {"lufs": -16.0, "true_peak": -1.5, "lra": 12.0},
    "podcast_video": {"lufs": -16.0, "true_peak": -1.0, "lra": 8.0},
    "broadcast_ebu": {"lufs": -23.0, "true_peak": -1.0, "lra": 10.0},
}

# Supported FFmpeg xfade transitions (25+ Premiere + CapCut transitions)
TRANSITIONS: list[str] = [
    "fade",
    "fadeblack",
    "fadewhite",
    "dissolve",
    "wipeleft",
    "wiperight",
    "wipeup",
    "wipedown",
    "slideleft",
    "slideright",
    "slideup",
    "slidedown",
    "smoothleft",
    "smoothright",
    "smoothup",
    "smoothdown",
    "circleopen",
    "circleclose",
    "radial",
    "zoomin",
    "pixelize",
    "diagtl",
    "diagtr",
    "hblur",
    "squeezeh",
    "squeezev",
    "hlslice",
    "hrslice",
]

# QC Self-Tuning Loop defaults
AUTO_QC_LOOP_DEFAULT = os.environ.get("VIDEO_EDITOR_GUY_AUTO_QC", "1") != "0"
QC_TARGET_SCORE = 90.0
QC_MAX_PASSES = 3

# Default system fonts on Linux
DEFAULT_FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
DEFAULT_FONT_REGULAR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
DEFAULT_FONT_MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"


def get_font_path(bold: bool = True) -> str:
    candidates = (
        [
            DEFAULT_FONT_BOLD,
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            DEFAULT_FONT_REGULAR,
        ]
        if bold
        else [
            DEFAULT_FONT_REGULAR,
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            DEFAULT_FONT_BOLD,
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            return path
    return "Sans"
