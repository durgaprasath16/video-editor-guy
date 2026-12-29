"""Cinema Transition SFX & Royalty-Free 4-Mood Studio BGM Composer (48 kHz Stereo, Zero External APIs)."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
from scipy.signal import butter, filtfilt

from ..media_utils import run_ffmpeg

SR = 48000


def _write_stereo_m4a(samples: np.ndarray, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    peak = float(np.max(np.abs(samples))) if samples.size else 1.0
    if peak > 0.95:
        samples = samples * (0.94 / peak)
    pcm = (np.clip(samples, -0.98, 0.98) * 32767.0).astype(np.int16)
    wav_tmp = out_path.with_suffix(".wav")
    with wave.open(str(wav_tmp), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    try:
        run_ffmpeg(["-i", str(wav_tmp), "-c:a", "aac", "-b:a", "192k", "-ar", str(SR), "-ac", "2", str(out_path)])
    finally:
        wav_tmp.unlink(missing_ok=True)
    return out_path


def _bandpass(sig: np.ndarray, lo: float, hi: float) -> np.ndarray:
    nyq = SR * 0.5
    b, a = butter(2, [max(0.002, lo / nyq), min(0.98, hi / nyq)], btype="band")
    return filtfilt(b, a, sig).astype(np.float32)


def synth_sfx_layer(kind: str = "whoosh", duration: float = 0.42, seed: int = 7) -> np.ndarray:
    """Synthesize a crisp 48 kHz stereo cinema transition SFX (returns shape [N, 2] float32)."""
    rng = np.random.default_rng(seed)
    n = max(1200, int(SR * duration))
    t = np.linspace(0.0, duration, n, endpoint=False).astype(np.float32)

    if kind == "whoosh":
        # Swelling air-sweep with stereo L->R pan + sub-air body
        noise = rng.normal(0, 1, n).astype(np.float32)
        low_air = _bandpass(noise, 180, 950)
        hi_air = _bandpass(noise, 1100, 4800)
        env = np.sin(np.pi * (t / duration)) ** 1.6
        # Pitch-swept resonant air core
        f_sweep = 160.0 + 480.0 * np.sin(np.pi * t / duration)
        core = np.sin(2.0 * np.pi * np.cumsum(f_sweep) / SR) * 0.18
        mono = (low_air * 0.55 + hi_air * 0.42 + core) * env
        pan = np.linspace(0.25, 0.75, n, dtype=np.float32)
        return np.stack([mono * (1.0 - pan) * 1.4, mono * pan * 1.4], axis=1) * 0.75

    if kind == "pop_click":
        # Crisp CapCut UI / caption / lower-third pop transient
        freq = 320.0 + 620.0 * np.exp(-t * 38.0)
        phase = 2.0 * np.pi * np.cumsum(freq) / SR
        env = np.exp(-t * 28.0) * np.minimum(1.0, t / 0.004)
        tone = np.sin(phase) * env * 0.65
        return np.stack([tone, tone], axis=1)

    if kind == "cinematic_hit":
        # Deep Hollywood trailer boom + metallic transient crack
        f_sub = 38.0 + 110.0 * np.exp(-t * 14.0)
        sub = np.sin(2.0 * np.pi * np.cumsum(f_sub) / SR) * np.exp(-t * 4.5) * 0.85
        crack = _bandpass(rng.normal(0, 1, n).astype(np.float32), 900, 6500) * np.exp(-t * 26.0) * 0.55
        l_ch = sub + crack * 0.95
        r_ch = sub + crack * 1.05
        return np.stack([l_ch, r_ch], axis=1) * 0.82

    if kind == "riser":
        # Tension sweep building right into a cut/reveal
        noise = _bandpass(rng.normal(0, 1, n).astype(np.float32), 300, 5200)
        env = (t / duration) ** 2.2
        f_up = 120.0 * (4.5 ** (t / duration))
        tone = np.sin(2.0 * np.pi * np.cumsum(f_up) / SR) * 0.25
        sig = (noise * 0.55 + tone) * env
        return np.stack([sig * 0.95, sig * 1.05], axis=1) * 0.65

    # Default subtle shimmer
    chord = (np.sin(2 * np.pi * 523.25 * t) + np.sin(2 * np.pi * 659.25 * t) + np.sin(2 * np.pi * 783.99 * t)) / 3.0
    env = np.minimum(1.0, t / 0.03) * np.exp(-t * 5.0)
    return np.stack([chord * env * 0.45, chord * env * 0.45], axis=1)


def build_sfx_timeline_track(
    cut_timestamps: list[float],
    total_duration: float,
    out_path: str | Path,
    style: str = "viral_pop",
    lower_third_at: float | None = None,
) -> str:
    """Render a sample-accurate 48 kHz stereo SFX stem placing whooshes/hits/pops precisely on edits."""
    dur = max(1.0, total_duration)
    n_total = int(SR * dur)
    buf = np.zeros((n_total, 2), dtype=np.float32)

    def _stamp(sfx: np.ndarray, at_sec: float, gain: float = 1.0) -> None:
        i0 = max(0, int(at_sec * SR))
        i1 = min(n_total, i0 + sfx.shape[0])
        if i1 > i0:
            buf[i0:i1] += sfx[: i1 - i0] * gain

    # Optional crisp pop on opening lower-third reveal
    if lower_third_at is not None and lower_third_at < dur - 0.2:
        _stamp(synth_sfx_layer("pop_click", duration=0.18, seed=11), lower_third_at, gain=0.55)

    for idx, ts in enumerate(cut_timestamps):
        if ts <= 0.25 or ts >= dur - 0.2:
            continue
        if style == "cinema_hit":
            _stamp(synth_sfx_layer("riser", duration=0.45, seed=20 + idx), max(0.0, ts - 0.45), gain=0.35)
            _stamp(synth_sfx_layer("cinematic_hit", duration=0.65, seed=50 + idx), max(0.0, ts - 0.04), gain=0.52)
        elif style == "clean_whoosh":
            _stamp(synth_sfx_layer("whoosh", duration=0.36, seed=30 + idx), max(0.0, ts - 0.14), gain=0.42)
        else:  # viral_pop
            kind = "whoosh" if idx % 2 == 0 else "pop_click"
            lead = 0.14 if kind == "whoosh" else 0.02
            _stamp(synth_sfx_layer(kind, duration=0.34 if kind == "whoosh" else 0.16, seed=40 + idx), max(0.0, ts - lead), gain=0.46)

    out = _write_stereo_m4a(buf, Path(out_path))
    return str(out)


def compose_studio_bgm(mood: str = "upbeat_creator", duration: float = 15.0, out_path: str | Path = "bgm.m4a") -> str:
    """Compose a royalty-free, vocal-pocket-friendly 48 kHz stereo studio BGM track."""
    dur = max(3.0, duration)
    n = int(SR * dur)
    rng = np.random.default_rng(101)
    mix_l = np.zeros(n, dtype=np.float32)
    mix_r = np.zeros(n, dtype=np.float32)

    mood_cfg = {
        "upbeat_creator": {"bpm": 118.0, "chords": [(261.63, 329.63, 392.0), (220.0, 261.63, 329.63), (174.61, 220.0, 261.63), (196.0, 246.94, 293.66)], "kick": 0.48, "hat": 0.16, "pad": 0.16},
        "cinematic_epic": {"bpm": 88.0, "chords": [(146.83, 220.0, 293.66), (116.54, 174.61, 233.08), (130.81, 196.0, 261.63), (110.0, 164.81, 220.0)], "kick": 0.56, "hat": 0.06, "pad": 0.24},
        "lofi_podcast": {"bpm": 84.0, "chords": [(220.0, 261.63, 329.63, 392.0), (174.61, 220.0, 261.63, 329.63), (196.0, 246.94, 293.66, 349.23), (164.81, 196.0, 246.94, 293.66)], "kick": 0.34, "hat": 0.10, "pad": 0.18},
        "cyber_drive": {"bpm": 128.0, "chords": [(164.81, 246.94, 329.63), (130.81, 196.0, 261.63), (146.83, 220.0, 293.66), (123.47, 185.0, 246.94)], "kick": 0.58, "hat": 0.20, "pad": 0.18},
    }
    cfg = mood_cfg.get(mood, mood_cfg["upbeat_creator"])
    beat_s = 60.0 / cfg["bpm"]
    n_beats = int(dur / beat_s) + 1

    for b in range(n_beats):
        i0 = int(b * beat_s * SR)
        if i0 >= n:
            break
        # Sub-centered warm kick
        k_len = min(int(0.18 * SR), n - i0)
        if k_len > 0:
            kt = np.linspace(0, k_len / SR, k_len, endpoint=False)
            kf = 44.0 + 88.0 * np.exp(-kt * 25.0)
            kick = np.sin(2.0 * np.pi * np.cumsum(kf) / SR) * np.exp(-kt * 13.0) * cfg["kick"]
            mix_l[i0 : i0 + k_len] += kick
            mix_r[i0 : i0 + k_len] += kick

        # Crisp off-beat hi-hat / shaker
        h_i0 = i0 + int(beat_s * 0.5 * SR)
        h_len = min(int(0.05 * SR), n - h_i0)
        if h_i0 < n and h_len > 100:
            ht = np.linspace(0, h_len / SR, h_len, endpoint=False)
            hat = _bandpass(rng.normal(0, 1, h_len).astype(np.float32), 5500, 12000) * np.exp(-ht * 45.0) * cfg["hat"]
            mix_l[h_i0 : h_i0 + h_len] += hat * 0.85
            mix_r[h_i0 : h_i0 + h_len] += hat * 1.15

        # Lush stereo pad & warm bass every bar (4 beats)
        if b % 4 == 0:
            bar_len = min(int(4 * beat_s * SR), n - i0)
            if bar_len > 0:
                bt = np.linspace(0, bar_len / SR, bar_len, endpoint=False)
                env = np.minimum(1.0, bt / 0.12) * np.minimum(1.0, (bar_len / SR - bt) / 0.18)
                chord = cfg["chords"][(b // 4) % len(cfg["chords"])]
                bass = np.sin(2.0 * np.pi * (chord[0] * 0.5) * bt) * 0.24
                pad_l = sum(np.sin(2.0 * np.pi * (f * 0.998) * bt) for f in chord) / len(chord)
                pad_r = sum(np.sin(2.0 * np.pi * (f * 1.002) * bt) for f in chord) / len(chord)
                mix_l[i0 : i0 + bar_len] += ((pad_l * cfg["pad"] + bass) * env).astype(np.float32)
                mix_r[i0 : i0 + bar_len] += ((pad_r * cfg["pad"] + bass) * env).astype(np.float32)

    # Smooth start/end fades
    fade_n = min(n // 8, int(0.8 * SR))
    if fade_n > 0:
        ramp = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
        mix_l[:fade_n] *= ramp
        mix_r[:fade_n] *= ramp
        mix_l[-fade_n:] *= ramp[::-1]
        mix_r[-fade_n:] *= ramp[::-1]

    stereo = np.stack([mix_l, mix_r], axis=1)
    out = _write_stereo_m4a(stereo, Path(out_path))
    return str(out)
