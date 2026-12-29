"""Optional Native Bridge to VOICE GUY (durgaprasath16/voice-guy) for Multilingual Dubbing, 34-Layer SFX & 8-Mood BGM."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from .sfx_bgm_engine import compose_studio_bgm, synth_sfx_layer

VOICE_GUY_CLI = Path("/home/antigravity/voice-guy/.venv/bin/voice-guy")


def is_voice_guy_available() -> bool:
    return VOICE_GUY_CLI.exists() or shutil.which("voice-guy") is not None


def _vg_bin() -> str | None:
    if VOICE_GUY_CLI.exists():
        return str(VOICE_GUY_CLI)
    return shutil.which("voice-guy")


def generate_voiceover_or_dub(
    text: str,
    out_path: str | Path,
    voice: str = "en-US-AndrewNeural",
) -> dict[str, Any]:
    """Synthesize broadcast-mastered multilingual voiceover via VOICE GUY if installed (zero API key)."""
    vg = _vg_bin()
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if vg:
        proc = subprocess.run(
            [vg, "tts", text, "--voice", voice, "--out", str(out)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode == 0 and out.exists():
            return {"engine": "voice-guy", "path": str(out), "voice": voice}
    return {"engine": "unavailable", "path": None, "detail": "Install durgaprasath16/voice-guy for multilingual TTS/dubbing."}


def generate_cinema_sfx(prompt: str, duration: float, out_path: str | Path, fallback_kind: str = "whoosh") -> dict[str, Any]:
    """Use VOICE GUY's 34-layer cinema SFX engine if available, otherwise fall back to built-in 48kHz stereo SFX."""
    vg = _vg_bin()
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if vg:
        proc = subprocess.run(
            [vg, "sfx", prompt, "--duration", f"{duration:.2f}", "--out", str(out)],
            capture_output=True,
            text=True,
            timeout=90,
        )
        if proc.returncode == 0 and out.exists():
            return {"engine": "voice-guy", "path": str(out)}
    # Fallback to built-in 48kHz SFX engine
    from .sfx_bgm_engine import _write_stereo_m4a

    arr = synth_sfx_layer(fallback_kind, duration=duration)
    _write_stereo_m4a(arr, out)
    return {"engine": "builtin_48khz", "path": str(out)}


def generate_bgm_track(mood: str, duration: float, out_path: str | Path) -> dict[str, Any]:
    """Compose BGM using built-in vocal-pocket composer (with VOICE GUY mood compatibility)."""
    out = compose_studio_bgm(mood=mood, duration=duration, out_path=out_path)
    return {"engine": "builtin_48khz", "path": out, "voice_guy_installed": is_voice_guy_available()}
