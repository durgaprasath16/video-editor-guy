"""7 Pro & Viral Premiere+CapCut Templates + Rich Synthetic Demo Media Generator."""

from __future__ import annotations

import math
import wave
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..config import ASPECT_PRESETS, MEDIA_DIR, get_font_path
from ..media_utils import generate_thumbnail, probe_media, run_ffmpeg
from ..models import (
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
from .captions_engine import split_segment_words

TEMPLATES: dict[str, dict[str, Any]] = {
    "viral_short_9x16": {
        "name": "CapCut Viral Reel / Short (9:16)",
        "category": "CapCut Viral",
        "aspect_ratio": "9:16",
        "description": "Fast-paced vertical 9:16 edit with Hormozi bold animated captions, punch-in zooms, top retention progress bar, and -13 LUFS punchy mastering.",
        "color_preset": "vivid_youtube",
        "caption_style": "hormozi_bold",
        "transition": "zoomin",
        "audio_standard": "reels_shorts",
    },
    "cinematic_trailer": {
        "name": "Hollywood Cinema Trailer (21:9)",
        "category": "Premiere Pro",
        "aspect_ratio": "21:9",
        "description": "Anamorphic 21:9 widescreen, Teal & Orange LUT, dramatic fade-to-black transitions, Ken Burns motion, and -16 LUFS theatrical mastering.",
        "color_preset": "teal_orange",
        "caption_style": "cinema_sub",
        "transition": "fadeblack",
        "audio_standard": "cinema",
    },
    "youtube_explainer": {
        "name": "YouTube Pro Explainer (16:9)",
        "category": "Premiere Pro",
        "aspect_ratio": "16:9",
        "description": "Broadcast 16:9 HD with title intro, lower-third speaker card, clean Rec.709 color, auto-ducked background music, and -14 LUFS mastering.",
        "color_preset": "vivid_youtube",
        "caption_style": "capcut_pop",
        "transition": "smoothleft",
        "audio_standard": "youtube",
    },
    "beat_sync_montage": {
        "name": "Beat-Sync Music Montage (9:16)",
        "category": "CapCut Viral",
        "aspect_ratio": "9:16",
        "description": "Spectral-flux beat-synced rapid cuts, alternating zooms, Cyberpunk Neon grade, and flash/zoom transitions locked to the rhythm.",
        "color_preset": "cyberpunk_neon",
        "caption_style": "neon_glow",
        "transition": "zoomin",
        "audio_standard": "reels_shorts",
    },
    "podcast_clip": {
        "name": "Podcast Viral Clip (9:16)",
        "category": "CapCut Viral",
        "aspect_ratio": "9:16",
        "description": "Blur-framed vertical podcast highlight with MrBeast energy captions, lower-third episode badge, and -16 LUFS broadcast voice mastering.",
        "color_preset": "warm_golden",
        "caption_style": "mrbeast_impact",
        "transition": "dissolve",
        "audio_standard": "podcast_video",
    },
    "product_showcase": {
        "name": "Luxury Product Commercial (16:9)",
        "category": "Premiere Pro",
        "aspect_ratio": "16:9",
        "description": "Kodak 2383 film print grade, slow Ken Burns macro push-ins, minimal Apple-clean captions, and smooth dissolve transitions.",
        "color_preset": "kodak_2383",
        "caption_style": "minimal_clean",
        "transition": "dissolve",
        "audio_standard": "youtube",
    },
    "noir_documentary": {
        "name": "Noir Mini-Documentary (16:9)",
        "category": "Premiere Pro",
        "aspect_ratio": "16:9",
        "description": "Silver Halide B&W monochrome grade, deliberate J/L cut transitions, festival subtitles, and deep cinematic vignette.",
        "color_preset": "noir_bw",
        "caption_style": "cinema_sub",
        "transition": "fadeblack",
        "audio_standard": "cinema",
    },
}


def list_templates() -> list[dict[str, Any]]:
    return [{"key": k, **v} for k, v in TEMPLATES.items()]


def _write_wav(path: Path, samples: np.ndarray, sr: int = 48000) -> None:
    clipped = np.clip(samples, -0.98, 0.98)
    pcm = (clipped * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def generate_demo_beat_track(out_path: Path, duration: float = 12.0, bpm: float = 120.0) -> Path:
    """Synthesize a crisp 48kHz stereo 120 BPM studio beat track (kick + snare + warm synth bass) for Beat-Sync testing."""
    sr = 48000
    n = int(sr * duration)
    t = np.linspace(0, duration, n, endpoint=False)
    beat_sec = 60.0 / bpm
    mix_l = np.zeros(n, dtype=np.float32)
    mix_r = np.zeros(n, dtype=np.float32)

    # Kick on every beat, crisp snare/clap on 2 & 4, lush synth chord progression
    chords = [(220.0, 261.63, 329.63), (174.61, 220.0, 261.63), (196.0, 246.94, 293.66), (164.81, 196.0, 246.94)]
    num_beats = int(duration / beat_sec)
    rng = np.random.default_rng(42)

    for b in range(num_beats):
        start_i = int(b * beat_sec * sr)
        # Kick drum (pitch drop 135 Hz -> 42 Hz)
        k_len = min(int(0.18 * sr), n - start_i)
        if k_len > 0:
            kt = np.linspace(0, k_len / sr, k_len, endpoint=False)
            freq = 42.0 + 95.0 * np.exp(-kt * 26.0)
            phase = 2.0 * np.pi * np.cumsum(freq) / sr
            kick = np.sin(phase) * np.exp(-kt * 14.0) * 0.65
            mix_l[start_i : start_i + k_len] += kick
            mix_r[start_i : start_i + k_len] += kick

        # Snare/hat transient on odd beats
        if b % 2 == 1:
            s_len = min(int(0.11 * sr), n - start_i)
            if s_len > 0:
                st = np.linspace(0, s_len / sr, s_len, endpoint=False)
                noise = rng.normal(0, 1, s_len).astype(np.float32)
                snare = noise * np.exp(-st * 28.0) * 0.32
                mix_l[start_i : start_i + s_len] += snare * 0.9
                mix_r[start_i : start_i + s_len] += snare * 1.1

        # Warm synth pad per bar
        if b % 4 == 0:
            bar_len = min(int(4 * beat_sec * sr), n - start_i)
            if bar_len > 0:
                bt = np.linspace(0, bar_len / sr, bar_len, endpoint=False)
                env = np.minimum(1.0, bt / 0.08) * np.minimum(1.0, (bar_len / sr - bt) / 0.12)
                chord = chords[(b // 4) % len(chords)]
                pad = sum(np.sin(2.0 * np.pi * f * bt) for f in chord) / len(chord)
                mix_l[start_i : start_i + bar_len] += (pad * env * 0.18).astype(np.float32)
                mix_r[start_i : start_i + bar_len] += (pad * env * 0.18 * np.cos(0.3)).astype(np.float32)

    stereo = np.stack([mix_l, mix_r], axis=1)
    wav_tmp = out_path.with_suffix(".wav")
    _write_wav(wav_tmp, stereo, sr=sr)
    run_ffmpeg(["-i", str(wav_tmp), "-c:a", "aac", "-b:a", "192k", str(out_path)])
    wav_tmp.unlink(missing_ok=True)
    return out_path


def _generate_styled_scene_video(
    out_path: Path,
    headline: str,
    tag: str,
    palette: tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]],
    duration: float = 4.0,
    width: int = 1280,
    height: int = 720,
    with_silences: bool = False,
) -> Path:
    """Create a rich, dynamic animated scene clip (not a flat box!) with crisp typography & realistic audio."""
    c1, c2, acc = palette
    bg_png = out_path.with_suffix(".png")
    img = Image.new("RGB", (width, height), c1)
    draw = ImageDraw.Draw(img)

    # Diagonal studio lighting gradient
    for y in range(0, height, 4):
        f = y / max(1, height)
        r = int(c1[0] * (1 - f) + c2[0] * f)
        g = int(c1[1] * (1 - f) + c2[1] * f)
        b = int(c1[2] * (1 - f) + c2[2] * f)
        draw.rectangle([0, y, width, y + 4], fill=(r, g, b))

    # Geometric cinema bokeh circles & viewfinder framing
    draw.ellipse([int(width * 0.65), int(height * 0.1), int(width * 0.98), int(height * 0.68)], fill=(acc[0] // 3, acc[1] // 3, acc[2] // 3))
    draw.ellipse([int(width * -0.08), int(height * 0.45), int(width * 0.30), int(height * 1.05)], fill=(c2[0] // 2, c2[1] // 2, c2[2] // 2))
    draw.rectangle([44, 44, width - 44, height - 44], outline=(*acc,), width=3)

    try:
        f_tag = ImageFont.truetype(get_font_path(bold=True), 26)
        f_big = ImageFont.truetype(get_font_path(bold=True), 64)
        f_sub = ImageFont.truetype(get_font_path(bold=False), 24)
    except OSError:
        f_tag = f_big = f_sub = ImageFont.load_default()

    draw.rounded_rectangle([84, 88, 380, 138], radius=8, fill=acc)
    draw.text((104, 98), tag, fill=(10, 12, 16), font=f_tag)
    draw.text((84, height // 2 - 48), headline, fill=(248, 250, 252), font=f_big)
    draw.text((84, height // 2 + 44), "VIDEO EDITOR GUY  •  PRO STUDIO FOOTAGE", fill=(203, 213, 225), font=f_sub)
    img.save(bg_png)

    # Audio track (either speech-cadence with intentional dead-air silences, or warm harmonic tone)
    sr = 48000
    n = int(sr * duration)
    t = np.linspace(0, duration, n, endpoint=False)
    if with_silences:
        # Three distinct vocal-like bursts separated by clean 1.0s silent pauses
        env = np.zeros(n, dtype=np.float32)
        for s_t, e_t in [(0.15, 1.35), (2.45, 3.65), (4.75, min(duration - 0.1, 5.85))]:
            i0, i1 = int(s_t * sr), int(min(duration, e_t) * sr)
            if i1 > i0:
                seg = np.linspace(0, 1, i1 - i0)
                env[i0:i1] = np.sin(np.pi * seg) ** 0.35 * (0.6 + 0.4 * np.sin(2 * np.pi * 5.0 * seg))
        sig = (np.sin(2 * np.pi * 195 * t) * 0.45 + np.sin(2 * np.pi * 390 * t) * 0.25) * env * 0.45
    else:
        env = np.minimum(1.0, t / 0.15) * np.minimum(1.0, (duration - t) / 0.2)
        sig = (np.sin(2 * np.pi * 220 * t) * 0.25 + np.sin(2 * np.pi * 330 * t) * 0.15) * env * 0.35

    wav_tmp = out_path.with_suffix(".wav")
    _write_wav(wav_tmp, np.stack([sig, sig], axis=1), sr=sr)

    try:
        # Subtle dynamic zoom + moving cinema scan bar so frames show motion
        run_ffmpeg(
            [
                "-loop",
                "1",
                "-t",
                f"{duration:.3f}",
                "-i",
                str(bg_png),
                "-i",
                str(wav_tmp),
                "-vf",
                f"zoompan=z='1+0.06*(on/{int(duration * 30)})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={width}x{height}:fps=30,format=yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "20",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
                "-movflags",
                "+faststart",
                str(out_path),
            ]
        )
    finally:
        bg_png.unlink(missing_ok=True)
        wav_tmp.unlink(missing_ok=True)
    return out_path


def ensure_demo_media_pack() -> list[dict[str, Any]]:
    """Generate a ready-to-edit suite of studio demo clips + 120 BPM beat track in data/media/."""
    demo_dir = MEDIA_DIR / "demo_pack"
    demo_dir.mkdir(parents=True, exist_ok=True)

    specs = [
        (
            "scene_01_hook.mp4",
            "01  THE 3-SECOND HOOK",
            "SCENE A  •  INTRO",
            ((15, 23, 42), (30, 58, 95), (245, 158, 11)),
            3.5,
            False,
        ),
        (
            "scene_02_story.mp4",
            "02  PREMIERE PRECISION",
            "SCENE B  •  TIMELINE",
            ((17, 24, 39), (15, 62, 66), (6, 182, 212)),
            3.5,
            False,
        ),
        (
            "scene_03_capcut.mp4",
            "03  CAPCUT VIRAL FLOW",
            "SCENE C  •  CAPTIONS",
            ((24, 24, 27), (63, 42, 20), (16, 185, 129)),
            3.5,
            False,
        ),
        (
            "scene_04_talking_silences.mp4",
            "TALKING HEAD + SILENCES",
            "SILENCE CUT TEST",
            ((20, 22, 30), (45, 36, 54), (249, 115, 22)),
            6.0,
            True,
        ),
    ]

    assets: list[dict[str, Any]] = []
    for fname, headline, tag, pal, dur, has_sil in specs:
        fp = demo_dir / fname
        if not fp.exists():
            _generate_styled_scene_video(fp, headline, tag, pal, duration=dur, with_silences=has_sil)
        info = probe_media(fp)
        thumb = generate_thumbnail(fp)
        assets.append(
            {
                "id": f"demo_{fp.stem}",
                "name": fp.name,
                "kind": info["kind"],
                "path": str(fp.resolve()),
                "duration": info["duration"],
                "width": info["width"],
                "height": info["height"],
                "fps": info["fps"],
                "has_audio": info["has_audio"],
                "thumb_path": thumb,
                "meta": {"demo": True, "tag": tag},
            }
        )

    beat_fp = demo_dir / "studio_beat_120bpm.m4a"
    if not beat_fp.exists():
        generate_demo_beat_track(beat_fp, duration=12.0, bpm=120.0)
    b_info = probe_media(beat_fp)
    b_thumb = generate_thumbnail(beat_fp)
    assets.append(
        {
            "id": "demo_studio_beat_120bpm",
            "name": beat_fp.name,
            "kind": "audio",
            "path": str(beat_fp.resolve()),
            "duration": b_info["duration"],
            "width": 0,
            "height": 0,
            "fps": 0.0,
            "has_audio": True,
            "thumb_path": b_thumb,
            "meta": {"demo": True, "bpm": 120},
        }
    )
    return assets


def create_project_from_template(
    template_key: str,
    media_paths: list[str] | None = None,
    music_path: str | None = None,
    project_name: str | None = None,
) -> TimelineProject:
    """Instantiate a ready-to-render TimelineProject from any of the 7 Premiere+CapCut templates."""
    tpl = TEMPLATES.get(template_key, TEMPLATES["viral_short_9x16"])
    aspect = tpl["aspect_ratio"]
    w, h, _ = ASPECT_PRESETS.get(aspect, (1920, 1080, ""))
    # Use snappy 720p-class dimensions for super-fast studio iteration while keeping exact aspect ratio
    if aspect == "9:16":
        w, h = 720, 1280
    elif aspect == "16:9":
        w, h = 1280, 720
    elif aspect == "21:9":
        w, h = 1280, 540

    if not media_paths:
        demo = ensure_demo_media_pack()
        media_paths = [a["path"] for a in demo if a["kind"] == "video" and "silences" not in a["name"]]
        if not music_path:
            music_path = next((a["path"] for a in demo if a["kind"] == "audio"), None)

    clips: list[VideoClip] = []
    if template_key in {"youtube_explainer", "cinematic_trailer"}:
        clips.append(
            VideoClip(
                name="Title Intro Card",
                source="title:intro",
                clip_type="title_card",
                duration=2.0,
                title_text=project_name or tpl["name"].split("(")[0].strip(),
                subtitle_text="Edited with VIDEO EDITOR GUY",
                accent_color="#F59E0B",
            )
        )

    kb_modes = ["zoom_in", "pan_right", "zoom_out", "punch_in"]
    for idx, mp in enumerate(media_paths):
        info = probe_media(mp)
        dur = min(3.0, max(1.2, info["duration"]))
        clips.append(
            VideoClip(
                name=Path(mp).stem,
                source=str(Path(mp).resolve()),
                trim_start=0.0,
                trim_end=round(dur, 2),
                duration=round(dur, 2),
                transition_in=tpl["transition"] if (idx > 0 or clips) else "none",
                transition_duration=0.35,
                transform=TransformConfig(ken_burns=kb_modes[idx % len(kb_modes)], ken_burns_amount=0.10),  # type: ignore[arg-type]
            )
        )

    overlays = [
        OverlayItem(
            kind="lower_third",
            content="VIDEO EDITOR GUY",
            subtext=tpl["name"],
            start=0.4,
            end=3.4,
            position="bottom-left",
            accent_color="#F59E0B",
        )
    ]
    if aspect == "9:16":
        overlays.append(
            OverlayItem(
                kind="progress_bar",
                content="",
                start=0.0,
                end=30.0,
                accent_color="#F59E0B",
            )
        )

    sample_captions = [
        CaptionSegment(start=0.3, end=2.4, text="Stop paying for bloated video editors"),
        CaptionSegment(start=2.5, end=5.0, text="Premiere Pro precision meets CapCut speed"),
        CaptionSegment(start=5.1, end=7.6, text="Powered by an Autonomous AI Editor Agent"),
    ]
    for seg in sample_captions:
        seg.words = split_segment_words(seg)

    audio_tracks: list[AudioTrackItem] = []
    if music_path and Path(music_path).exists():
        audio_tracks.append(
            AudioTrackItem(
                name=Path(music_path).name,
                role="music",
                source=str(Path(music_path).resolve()),
                volume=0.28,
                loop=True,
                duck_under_dialogue=True,
            )
        )

    std = tpl["audio_standard"]
    lufs_map = {"reels_shorts": -13.0, "youtube": -14.0, "cinema": -16.0, "podcast_video": -16.0}

    return TimelineProject(
        name=project_name or tpl["name"],
        description=tpl["description"],
        aspect_ratio=aspect,
        width=w,
        height=h,
        fps=30,
        reframe_mode="blur" if aspect == "9:16" else "crop",
        global_color=ColorGradeConfig(preset=tpl["color_preset"]),
        audio_master=AudioMasterConfig(
            standard=std,  # type: ignore[arg-type]
            normalize_lufs=True,
            target_lufs=lufs_map.get(std, -14.0),
            true_peak_db=-1.0,
            auto_duck_music=True,
        ),
        captions=CaptionConfig(
            enabled=True,
            style=tpl["caption_style"],  # type: ignore[arg-type]
            segments=sample_captions,
            font_size=52 if aspect == "9:16" else 48,
            max_words_per_line=3 if aspect == "9:16" else 4,
        ),
        video_clips=clips,
        overlays=overlays,
        audio_tracks=audio_tracks,
    )
