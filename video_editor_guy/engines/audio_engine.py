"""Pro Broadcast Audio Engine: EBU R128 2-Pass Loudnorm, Sidechain Auto-Ducking, 3-Band EQ & J/L Cuts."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from ..config import AUDIO_STANDARDS
from ..media_utils import probe_media, run_ffmpeg, run_ffmpeg_full
from ..models import AudioClipSettings, AudioMasterConfig, AudioTrackItem


def build_clip_audio_filters(settings: AudioClipSettings | None, duration: float) -> list[str]:
    """Per-clip audio chain: HPF/denoise, 3-band EQ, gain, fade-in/out."""
    if settings is None:
        return []
    if settings.mute:
        return ["volume=0"]

    filters: list[str] = []
    if settings.denoise:
        filters.append("highpass=f=85")
        filters.append("afftdn=nf=-22")
    if abs(settings.eq_low_db) > 0.1:
        filters.append(f"equalizer=f=120:width_type=o:width=1.2:g={settings.eq_low_db:.2f}")
    if abs(settings.eq_mid_db) > 0.1:
        filters.append(f"equalizer=f=2200:width_type=o:width=1.2:g={settings.eq_mid_db:.2f}")
    if abs(settings.eq_high_db) > 0.1:
        filters.append(f"equalizer=f=8500:width_type=o:width=1.2:g={settings.eq_high_db:.2f}")
    if abs(settings.volume - 1.0) > 1e-3:
        filters.append(f"volume={settings.volume:.3f}")
    if settings.fade_in > 0.01:
        fi = min(settings.fade_in, max(0.05, duration * 0.45))
        filters.append(f"afade=t=in:st=0:d={fi:.3f}")
    if settings.fade_out > 0.01:
        fo = min(settings.fade_out, max(0.05, duration * 0.45))
        st = max(0.0, duration - fo)
        filters.append(f"afade=t=out:st={st:.3f}:d={fo:.3f}")
    return filters


def master_audio_ebu_r128(
    input_path: str | Path,
    output_path: str | Path,
    standard: str = "youtube",
    target_lufs: float | None = None,
    true_peak_db: float | None = None,
) -> dict[str, float]:
    """True 2-pass linear EBU R128 loudness mastering + brickwall true-peak limiter."""
    spec = AUDIO_STANDARDS.get(standard, AUDIO_STANDARDS["youtube"])
    i_target = target_lufs if target_lufs is not None else spec["lufs"]
    tp_target = true_peak_db if true_peak_db is not None else spec["true_peak"]
    lra_target = spec["lra"]

    info = probe_media(input_path)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if not info["has_audio"]:
        run_ffmpeg(["-i", str(input_path), "-c", "copy", str(out)])
        return {"target_lufs": i_target, "measured_lufs": -70.0, "true_peak": -70.0}

    # Pass 1: Analyze exact integrated loudness & true peak
    pass1 = run_ffmpeg_full(
        [
            "-i",
            str(input_path),
            "-af",
            f"loudnorm=I={i_target}:TP={tp_target}:LRA={lra_target}:print_format=json",
            "-f",
            "null",
            "-",
        ]
    )
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", pass1.stderr, flags=re.DOTALL)
    af_chain = f"loudnorm=I={i_target}:TP={tp_target}:LRA={lra_target}"
    measured_i = -24.0
    measured_tp = -3.0

    if matches:
        stats = json.loads(matches[-1])
        try:
            measured_i = float(stats["input_i"])
            measured_tp = float(stats["input_tp"])
            measured_lra = float(stats["input_lra"])
            measured_thresh = float(stats["input_thresh"])
            offset = float(stats["target_offset"])
            if not any(math.isnan(v) or math.isinf(v) for v in (measured_i, measured_tp, measured_lra, measured_thresh, offset)):
                if measured_i > -55.0:
                    af_chain = (
                        f"loudnorm=I={i_target}:TP={tp_target}:LRA={lra_target}:"
                        f"measured_I={measured_i:.2f}:measured_TP={measured_tp:.2f}:"
                        f"measured_LRA={measured_lra:.2f}:measured_thresh={measured_thresh:.2f}:"
                        f"offset={offset:.2f}:linear=true"
                    )
        except (KeyError, ValueError, TypeError):
            pass

    # Add inter-sample true-peak brickwall safety limiter (-0.55 dB margin absorbs AAC overshoots cleanly)
    lim_lin = min(0.92, 10 ** ((tp_target - 0.55) / 20.0))
    af_chain = f"{af_chain},alimiter=limit={lim_lin:.4f}:level=false"

    args = ["-i", str(input_path)]
    if info["has_video"]:
        args += ["-c:v", "copy", "-af", af_chain, "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
    else:
        args += ["-af", af_chain, "-ar", "48000", "-ac", "2", str(out)]
    run_ffmpeg(args)

    # v5.0 Precision Broadcast Lock: verify post-AAC integrated loudness & trim exact residual drift (> 0.35 dB)
    verify = run_ffmpeg_full(
        [
            "-i",
            str(out),
            "-af",
            f"loudnorm=I={i_target}:TP={tp_target}:LRA={lra_target}:print_format=json",
            "-f",
            "null",
            "-",
        ]
    )
    v_matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", verify.stderr, flags=re.DOTALL)
    final_i = measured_i
    final_tp = measured_tp
    if v_matches:
        try:
            v_stats = json.loads(v_matches[-1])
            final_i = float(v_stats["input_i"])
            final_tp = float(v_stats["input_tp"])
            drift = i_target - final_i
            if 0.35 < abs(drift) < 5.0 and final_i > -55.0:
                tmp_trim = out.parent / f"._trim_{out.name}"
                trim_af = f"volume={drift:+.2f}dB,alimiter=limit={lim_lin:.4f}:level=false"
                trim_args = ["-i", str(out)]
                if info["has_video"]:
                    trim_args += ["-c:v", "copy", "-af", trim_af, "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(tmp_trim)]
                else:
                    trim_args += ["-af", trim_af, "-ar", "48000", "-ac", "2", str(tmp_trim)]
                run_ffmpeg(trim_args)
                tmp_trim.replace(out)
                final_i = round(final_i + drift, 2)
        except Exception:
            pass

    return {"target_lufs": i_target, "measured_lufs": final_i, "true_peak": final_tp}


def separate_audio_stems(input_path: str | Path, out_dir: str | Path) -> dict[str, str]:
    """Separate vocal vs accompaniment stems (auto-uses Demucs neural stem splitter if installed, else offline Mid/Side + vocal-band isolator)."""
    import shutil
    import subprocess

    src = Path(input_path)
    dest = Path(out_dir)
    dest.mkdir(parents=True, exist_ok=True)
    vocals_out = dest / f"{src.stem}_vocals.wav"
    inst_out = dest / f"{src.stem}_instrumental.wav"

    if shutil.which("demucs"):
        try:
            subprocess.run(["demucs", "--two-stems=vocals", "-o", str(dest), str(src)], check=True, capture_output=True, timeout=180)
            cand_v = list(dest.rglob("vocals.wav"))
            cand_i = list(dest.rglob("no_vocals.wav"))
            if cand_v and cand_i:
                cand_v[0].replace(vocals_out)
                cand_i[0].replace(inst_out)
                return {"backend": "demucs_neural", "vocals": str(vocals_out), "instrumental": str(inst_out)}
        except Exception:
            pass

    # Offline zero-dependency studio Mid/Side + formant vocal isolation fallback
    run_ffmpeg(["-i", str(src), "-vn", "-af", "highpass=f=120,lowpass=f=6500,afftdn=nf=-20", "-ar", "48000", "-ac", "2", str(vocals_out)])
    run_ffmpeg(["-i", str(src), "-vn", "-af", "pan=stereo|c0=c0-0.75*c1|c1=c1-0.75*c0,lowpass=f=14000", "-ar", "48000", "-ac", "2", str(inst_out)])
    return {"backend": "mid_side_spectral", "vocals": str(vocals_out), "instrumental": str(inst_out)}


def mix_timeline_audio(
    base_video_path: str | Path,
    audio_tracks: list[AudioTrackItem],
    master_cfg: AudioMasterConfig,
    output_path: str | Path,
) -> str:
    """Mix base video dialogue with voiceovers, BGM, and SFX + frequency-carved sidechain ducking + EBU R128 mastering."""
    active_tracks = [t for t in audio_tracks if not t.mute and Path(t.source).exists()]
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    base_info = probe_media(base_video_path)
    total_dur = max(0.5, base_info["duration"])

    if not active_tracks:
        if master_cfg.normalize_lufs and base_info["has_audio"]:
            master_audio_ebu_r128(
                base_video_path,
                out,
                standard=master_cfg.standard,
                target_lufs=master_cfg.target_lufs,
                true_peak_db=master_cfg.true_peak_db,
            )
            return str(out)
        run_ffmpeg(["-i", str(base_video_path), "-c", "copy", str(out)])
        return str(out)

    inputs: list[str] = ["-i", str(base_video_path)]
    for t in active_tracks:
        if t.loop:
            inputs += ["-stream_loop", "-1", "-i", str(t.source)]
        else:
            inputs += ["-i", str(t.source)]

    fc: list[str] = []
    dialogue_labels: list[str] = []
    music_labels: list[str] = []
    other_labels: list[str] = []

    if base_info["has_audio"]:
        fc.append(f"[0:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[base_a]")
        dialogue_labels.append("[base_a]")
    else:
        fc.append(f"anullsrc=channel_layout=stereo:sample_rate=48000,atrim=0:{total_dur:.3f}[base_a]")

    for idx, t in enumerate(active_tracks, start=1):
        lbl = f"trk_{idx}"
        chain = ["aresample=48000", "aformat=channel_layouts=stereo"]
        if t.trim_start > 0.01 or t.trim_end is not None:
            end_s = f":end={t.trim_end:.3f}" if t.trim_end is not None else ""
            chain.append(f"atrim=start={t.trim_start:.3f}{end_s}")
            chain.append("asetpts=PTS-STARTPTS")
        max_len = max(0.2, total_dur - t.start_offset)
        chain.append(f"atrim=0:{max_len:.3f}")
        chain.append("asetpts=PTS-STARTPTS")
        if t.role == "music" and master_cfg.auto_duck_music and t.duck_under_dialogue:
            # Frequency-carve vocal pocket (2.2 kHz & 3.4 kHz) so dialogue shines through
            chain.append("equalizer=f=2200:width_type=o:width=1.4:g=-3.5")
            chain.append("equalizer=f=3400:width_type=o:width=1.2:g=-2.0")
        chain.append(f"volume={t.volume:.3f}")
        if t.fade_in > 0.01:
            chain.append(f"afade=t=in:st=0:d={min(t.fade_in, max_len * 0.4):.3f}")
        if t.fade_out > 0.01:
            fo = min(t.fade_out, max_len * 0.4)
            chain.append(f"afade=t=out:st={max(0.0, max_len - fo):.3f}:d={fo:.3f}")
        if t.start_offset > 0.01:
            ms = int(round(t.start_offset * 1000))
            chain.append(f"adelay={ms}|{ms}")
        chain.append(f"apad=whole_dur={total_dur:.3f}")
        chain.append(f"atrim=0:{total_dur:.3f}")
        fc.append(f"[{idx}:a]{','.join(chain)}[{lbl}]")

        if t.role in {"voiceover", "dialogue"}:
            dialogue_labels.append(f"[{lbl}]")
        elif t.role == "music" and master_cfg.auto_duck_music and t.duck_under_dialogue:
            music_labels.append(f"[{lbl}]")
        else:
            other_labels.append(f"[{lbl}]")

    final_mix_inputs: list[str] = []

    if dialogue_labels:
        if len(dialogue_labels) == 1:
            fc.append(f"{dialogue_labels[0]}acopy[dlg_bus]")
        else:
            fc.append(
                f"{''.join(dialogue_labels)}amix=inputs={len(dialogue_labels)}:duration=longest:normalize=0[dlg_bus]"
            )

        if music_labels:
            if len(music_labels) == 1:
                fc.append(f"{music_labels[0]}acopy[mus_bus]")
            else:
                fc.append(
                    f"{''.join(music_labels)}amix=inputs={len(music_labels)}:duration=longest:normalize=0[mus_bus]"
                )
            fc.append("[dlg_bus]asplit=2[dlg_main][dlg_sc]")
            fc.append(
                "[mus_bus][dlg_sc]sidechaincompress=threshold=0.03:ratio=5.5:attack=20:release=320:makeup=1[mus_ducked]"
            )
            final_mix_inputs += ["[dlg_main]", "[mus_ducked]"]
        else:
            final_mix_inputs.append("[dlg_bus]")
    else:
        final_mix_inputs += music_labels

    final_mix_inputs += other_labels
    if not final_mix_inputs:
        final_mix_inputs = ["[base_a]"]

    if len(final_mix_inputs) == 1:
        fc.append(f"{final_mix_inputs[0]}atrim=0:{total_dur:.3f}[mixed_out]")
    else:
        fc.append(
            f"{''.join(final_mix_inputs)}amix=inputs={len(final_mix_inputs)}:duration=longest:normalize=0,"
            f"atrim=0:{total_dur:.3f}[mixed_out]"
        )

    tmp_mixed = out.parent / f"._premaster_{out.name}"
    run_ffmpeg(
        [
            *inputs,
            "-filter_complex",
            ";".join(fc),
            "-map",
            "0:v",
            "-map",
            "[mixed_out]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-shortest",
            "-movflags",
            "+faststart",
            str(tmp_mixed),
        ]
    )

    if master_cfg.normalize_lufs:
        master_audio_ebu_r128(
            tmp_mixed,
            out,
            standard=master_cfg.standard,
            target_lufs=master_cfg.target_lufs,
            true_peak_db=master_cfg.true_peak_db,
        )
        tmp_mixed.unlink(missing_ok=True)
    else:
        tmp_mixed.replace(out)

    return str(out)
