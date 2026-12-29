"""Pydantic NLE Timeline & Project Data Models (Premiere Pro + CapCut unified schema)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field


def _uid(prefix: str = "id") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Keyframe(BaseModel):
    """Single keyframe point on a clip property."""

    time: float = Field(..., ge=0.0, description="Offset in seconds within the clip")
    value: float = Field(..., description="Property value at this keyframe")
    easing: Literal["linear", "ease_in", "ease_out", "ease_in_out"] = "ease_in_out"


class TransformConfig(BaseModel):
    """Premiere Pro Motion / Transform & Ken Burns animation settings."""

    scale: float = Field(1.0, ge=0.1, le=5.0)
    pos_x: float = Field(0.0, description="Normalized X offset (-1.0 to 1.0)")
    pos_y: float = Field(0.0, description="Normalized Y offset (-1.0 to 1.0)")
    rotation: float = Field(0.0, ge=-360.0, le=360.0)
    opacity: float = Field(1.0, ge=0.0, le=1.0)
    ken_burns: Literal["none", "zoom_in", "zoom_out", "pan_left", "pan_right", "punch_in"] = "none"
    ken_burns_amount: float = Field(0.12, ge=0.0, le=0.6)
    scale_keyframes: list[Keyframe] = Field(default_factory=list)
    x_keyframes: list[Keyframe] = Field(default_factory=list)
    y_keyframes: list[Keyframe] = Field(default_factory=list)
    opacity_keyframes: list[Keyframe] = Field(default_factory=list)


class ColorGradeConfig(BaseModel):
    """Premiere Pro Lumetri-class color grading parameters + LUT preset."""

    preset: str = "none"
    lut_path: str | None = None
    exposure: float = Field(0.0, ge=-2.0, le=2.0)
    contrast: float = Field(1.0, ge=0.2, le=2.5)
    saturation: float = Field(1.0, ge=0.0, le=3.0)
    temperature: float = Field(0.0, ge=-1.0, le=1.0, description="-1 cool blue to +1 warm amber")
    tint: float = Field(0.0, ge=-1.0, le=1.0, description="-1 green to +1 magenta")
    gamma: float = Field(1.0, ge=0.3, le=2.5)
    highlights: float = Field(0.0, ge=-1.0, le=1.0)
    shadows: float = Field(0.0, ge=-1.0, le=1.0)
    vignette: float = Field(0.0, ge=0.0, le=1.0)
    sharpen: float = Field(0.0, ge=0.0, le=2.0)
    grain: float = Field(0.0, ge=0.0, le=1.0)


class ChromaKeyConfig(BaseModel):
    """Green/Blue screen chroma keying configuration."""

    enabled: bool = False
    color: str = "#00FF00"
    similarity: float = Field(0.28, ge=0.01, le=0.9)
    blend: float = Field(0.12, ge=0.0, le=0.9)
    background_source: str | None = None
    background_color: str = "#11161D"


class SpeedRampSegment(BaseModel):
    """Localized speed ramp window inside a clip."""

    start: float = Field(..., ge=0.0)
    end: float = Field(..., gt=0.0)
    factor: float = Field(1.0, ge=0.2, le=8.0)


class AudioClipSettings(BaseModel):
    """Per-clip audio gain, fades, J/L cut offsets, and vocal cleanup."""

    volume: float = Field(1.0, ge=0.0, le=3.0)
    mute: bool = False
    fade_in: float = Field(0.0, ge=0.0, le=10.0)
    fade_out: float = Field(0.0, ge=0.0, le=10.0)
    j_cut_offset: float = Field(0.0, ge=0.0, le=5.0, description="Seconds audio leads before video cut")
    l_cut_offset: float = Field(0.0, ge=0.0, le=5.0, description="Seconds audio trails past video cut")
    denoise: bool = False
    eq_low_db: float = Field(0.0, ge=-12.0, le=12.0)
    eq_mid_db: float = Field(0.0, ge=-12.0, le=12.0)
    eq_high_db: float = Field(0.0, ge=-12.0, le=12.0)


class VideoClip(BaseModel):
    """A video or generated graphic clip placed on the main timeline (V1)."""

    id: str = Field(default_factory=lambda: _uid("clip"))
    name: str = "Untitled Clip"
    source: str = Field(..., description="Absolute path to media file or special 'title:'/'color:' spec")
    clip_type: Literal["video", "image", "title_card", "color_matte"] = "video"
    trim_start: float = Field(0.0, ge=0.0)
    trim_end: float | None = None
    duration: float | None = None
    speed: float = Field(1.0, ge=0.2, le=8.0)
    optical_flow: bool = False
    reverse: bool = False
    speed_ramps: list[SpeedRampSegment] = Field(default_factory=list)
    transition_in: str = "none"
    transition_duration: float = Field(0.4, ge=0.05, le=3.0)
    transform: TransformConfig = Field(default_factory=TransformConfig)
    color: ColorGradeConfig = Field(default_factory=ColorGradeConfig)
    chroma_key: ChromaKeyConfig = Field(default_factory=ChromaKeyConfig)
    audio: AudioClipSettings = Field(default_factory=AudioClipSettings)
    # v3.0 AI Person Segmentation effects (zero green screen!)
    studio_bokeh: bool = False
    depth_headline: str | None = None
    ai_bg_color: str | None = None
    # Optional title card metadata when clip_type == 'title_card'
    title_text: str | None = None
    subtitle_text: str | None = None
    bg_color: str = "#0D1117"
    accent_color: str = "#F59E0B"
    notes: str = ""


class OverlayItem(BaseModel):
    """V2/T1 Track item: Full-frame B-Roll cutaway, PiP video, logo/watermark image, motion text callout, lower-third, or progress bar."""

    id: str = Field(default_factory=lambda: _uid("ov"))
    kind: Literal["text", "lower_third", "image", "pip", "broll", "progress_bar", "badge"] = "text"
    content: str = ""
    subtext: str = ""
    source: str | None = None
    start: float = Field(0.0, ge=0.0)
    end: float = Field(3.0, gt=0.0)
    position: Literal[
        "top-left",
        "top-center",
        "top-right",
        "center",
        "bottom-left",
        "bottom-center",
        "bottom-right",
    ] = "bottom-center"
    scale: float = Field(0.25, ge=0.05, le=1.0)
    opacity: float = Field(1.0, ge=0.05, le=1.0)
    font_size: int = Field(42, ge=12, le=180)
    text_color: str = "#FFFFFF"
    box_color: str = "#0D1117"
    accent_color: str = "#F59E0B"
    border_width: int = Field(3, ge=0, le=20)
    fade_duration: float = Field(0.25, ge=0.0, le=2.0)
    animation: Literal["none", "fade", "slide_up", "pop"] = "fade"


class AudioTrackItem(BaseModel):
    """A1/A2 Audio Track item (Voiceover, BGM, SFX)."""

    id: str = Field(default_factory=lambda: _uid("aud"))
    name: str = "Audio Track"
    role: Literal["voiceover", "music", "sfx", "dialogue"] = "music"
    source: str
    start_offset: float = Field(0.0, ge=0.0)
    trim_start: float = Field(0.0, ge=0.0)
    trim_end: float | None = None
    volume: float = Field(0.25, ge=0.0, le=3.0)
    loop: bool = False
    fade_in: float = Field(0.4, ge=0.0, le=10.0)
    fade_out: float = Field(1.2, ge=0.0, le=10.0)
    duck_under_dialogue: bool = True
    mute: bool = False


class CaptionWord(BaseModel):
    """Single word timing for CapCut word-by-word animated captions."""

    word: str
    start: float = Field(..., ge=0.0)
    end: float = Field(..., gt=0.0)


class CaptionSegment(BaseModel):
    """A subtitle / caption cue with optional word-level timings."""

    id: str = Field(default_factory=lambda: _uid("cap"))
    start: float = Field(..., ge=0.0)
    end: float = Field(..., gt=0.0)
    text: str
    words: list[CaptionWord] = Field(default_factory=list)


class CaptionConfig(BaseModel):
    """CapCut + Premiere Pro Trendy Caption Designer (12 styles, custom fonts, colors & 6 kinetic animation effects)."""

    enabled: bool = False
    style: Literal[
        "hormozi_bold",
        "capcut_pop",
        "mrbeast_impact",
        "ali_abdaal_pill",
        "box_word_pop",
        "neon_cyber",
        "neon_glow",
        "editorial_serif",
        "typewriter_mono",
        "karaoke_gold",
        "fire_punch",
        "minimal_clean",
        "cinema_sub",
    ] = "hormozi_bold"
    font_family: str | None = None
    font_size: int = Field(62, ge=18, le=140)
    primary_color: str | None = None
    highlight_color: str | None = None
    outline_color: str | None = None
    bg_color: str | None = None
    animation: Literal["pop_bounce", "elastic_zoom", "glow_pulse", "slide_rise", "karaoke_fill", "fade_clean"] | None = None
    position: Literal["bottom", "center", "lower_third", "top"] = "lower_third"
    max_words_per_line: int = Field(4, ge=1, le=10)
    uppercase: bool | None = None
    segments: list[CaptionSegment] = Field(default_factory=list)


class AudioMasterConfig(BaseModel):
    """Master bus audio processing (EBU R128 + auto-ducking)."""

    standard: Literal["youtube", "reels_shorts", "cinema", "podcast_video", "broadcast_ebu"] = "youtube"
    normalize_lufs: bool = True
    target_lufs: float = -14.0
    true_peak_db: float = -1.0
    auto_duck_music: bool = True
    duck_amount_db: float = -10.0


class TimelineProject(BaseModel):
    """Complete Premiere Pro + CapCut NLE Project specification."""

    id: str = Field(default_factory=lambda: _uid("proj"))
    name: str = "Untitled Studio Project"
    description: str = ""
    aspect_ratio: str = "16:9"
    width: int = 1920
    height: int = 1080
    fps: int = 30
    reframe_mode: Literal["crop", "blur", "pad"] = "crop"
    export_profile: str = "social_hd"
    global_color: ColorGradeConfig = Field(default_factory=ColorGradeConfig)
    audio_master: AudioMasterConfig = Field(default_factory=AudioMasterConfig)
    captions: CaptionConfig = Field(default_factory=CaptionConfig)
    video_clips: list[VideoClip] = Field(default_factory=list)
    overlays: list[OverlayItem] = Field(default_factory=list)
    audio_tracks: list[AudioTrackItem] = Field(default_factory=list)
    beat_markers: list[float] = Field(default_factory=list)
    last_render_path: str | None = None
    last_qc_report: dict[str, Any] | None = None
    created_at: str = Field(default_factory=_now_iso)
    updated_at: str = Field(default_factory=_now_iso)
