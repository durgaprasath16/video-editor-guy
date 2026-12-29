"""Rich Typer CLI for VIDEO EDITOR GUY (`video-editor-guy`)."""

from __future__ import annotations

import json
from pathlib import Path

import typer
import uvicorn
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from ..agent.editor_agent import AutonomousVideoEditorAgent
from ..config import ASPECT_PRESETS, RENDER_DIR
from ..engines.audio_engine import master_audio_ebu_r128
from ..engines.auto_edit_engine import auto_edit_raw_footage, generate_realistic_raw_sample
from ..engines.captions_engine import (
    CAPTION_EFFECTS,
    CAPTION_FONTS,
    CAPTION_STYLES,
    auto_transcribe_to_captions,
    burn_captions_on_video,
    parse_srt,
    render_caption_styles_showcase,
)
from ..engines.color_engine import COLOR_PRESETS, apply_color_grade
from ..engines.effects_engine import apply_chroma_key, apply_speed_ramp, reframe_video, render_split_screen
from ..engines.qc_engine import analyze_video_qc, render_with_self_tuning_qc
from ..engines.smart_cuts_engine import build_beat_sync_clips, build_silence_cut_clips
from ..engines.templates_engine import TEMPLATES, create_project_from_template, ensure_demo_media_pack
from ..engines.timeline_engine import export_gif, render_timeline_project
from ..models import AudioTrackItem, CaptionConfig, ChromaKeyConfig, ColorGradeConfig, TimelineProject

app = typer.Typer(
    name="video-editor-guy",
    help="VIDEO EDITOR GUY — Free Open-Source Premiere Pro + CapCut Hybrid Studio & Autonomous AI Video Editor Agent.",
    no_args_is_help=True,
)
console = Console()


@app.command()
def serve(
    host: str = typer.Option("0.0.0.0", help="Bind host"),
    port: int = typer.Option(8010, help="Bind port"),
    reload: bool = typer.Option(False, help="Enable uvicorn auto-reload"),
) -> None:
    """Launch the VIDEO EDITOR GUY Web NLE Studio & REST API server."""
    console.print(
        Panel.fit(
            f"[bold amber]VIDEO EDITOR GUY[/bold amber] Web NLE Studio\n"
            f"URL: [cyan]http://localhost:{port}[/cyan]\n"
            f"API Docs: [cyan]http://localhost:{port}/docs[/cyan]",
            title="Studio Online",
            border_style="yellow",
        )
    )
    uvicorn.run("video_editor_guy.api.server:app", host=host, port=port, reload=reload)


@app.command()
def ask(
    prompt: str = typer.Argument(..., help="Natural-language editing brief for the Autonomous AI Editor Agent"),
    media: list[Path] = typer.Option([], "--media", "-m", help="Optional input media file(s)"),
    out: Path = typer.Option(RENDER_DIR / "agent_master.mp4", "--out", "-o", help="Output MP4 path"),
    no_render: bool = typer.Option(False, help="Only build timeline JSON without rendering"),
) -> None:
    """Ask Kiran (Autonomous AI Video Editor Agent) to plan, edit, render, and QC-tune a video from plain English."""
    agent = AutonomousVideoEditorAgent()
    avail = []
    for p in media:
        if p.exists():
            kind = "audio" if p.suffix.lower() in {".mp3", ".wav", ".m4a", ".flac", ".ogg"} else "video"
            avail.append({"path": str(p.resolve()), "name": p.name, "kind": kind})

    res = agent.edit_from_prompt(
        prompt,
        available_media=avail or None,
        auto_render=not no_render,
        output_path=out,
    )
    console.print(Panel(res["summary"], title=res["agent"], border_style="cyan"))
    if res.get("render"):
        qc = res["render"]["qc_report"]
        console.print(
            f"[bold green]Rendered:[/bold green] {res['render']['output_path']}  |  "
            f"[bold yellow]QC Score:[/bold yellow] {qc['total_score']}/100 (Grade {qc['grade']})"
        )


@app.command()
def demo(
    template: str = typer.Option("viral_short_9x16", help="Template key (viral_short_9x16, cinematic_trailer, youtube_explainer, beat_sync_montage, ...)"),
    out: Path = typer.Option(RENDER_DIR / "demo_master.mp4", "--out", "-o", help="Output MP4 path"),
) -> None:
    """Generate demo media and render a full Self-Tuning QC showcase video."""
    ensure_demo_media_pack()
    proj = create_project_from_template(template)
    cs = out.with_suffix(".contact.png")
    res = render_with_self_tuning_qc(proj, out, contact_sheet_path=cs)
    qc = res["qc_report"]
    console.print(
        Panel(
            f"Template: [bold]{template}[/bold]\n"
            f"Output: [cyan]{res['output_path']}[/cyan]\n"
            f"Contact Sheet: [cyan]{cs}[/cyan]\n"
            f"Resolution: {res['width']}x{res['height']} @ {res['fps']}fps ({res['duration']}s)\n"
            f"Forensic QC Score: [bold green]{qc['total_score']}/100 (Grade {qc['grade']})[/bold green]",
            title="VIDEO EDITOR GUY Demo Render",
            border_style="green",
        )
    )


@app.command("auto-edit")
def auto_edit_cmd(
    raw_video: Path = typer.Argument(..., help="Raw unedited video file"),
    out: Path = typer.Option(RENDER_DIR / "auto_edited_master.mp4", "--out", "-o", help="Edited master MP4 path"),
    style: str = typer.Option("viral_short", help="viral_short, youtube_pro, cinema_trailer, podcast_clip, beat_sync"),
    reframe: str = typer.Option("auto", help="auto, face_track, blur, crop"),
    compare: Path | None = typer.Option(None, "--compare", help="Optional side-by-side Before/After comparison MP4 path"),
) -> None:
    """One-Click Autonomous Raw-Footage-to-Master Editor (Whisper STT + Filler/Silence Cut + Face Tracking + SFX/BGM + Grade + QC)."""
    res = auto_edit_raw_footage(
        raw_video,
        output_path=out,
        style=style,
        reframe_strategy=reframe,
        comparison_output_path=compare,
        run_render=True,
    )
    qc = res["render"]["qc_report"]
    raw_m = res["raw_metrics"]
    console.print(
        Panel(
            f"Raw Input: {raw_m['resolution']} | {raw_m['duration']:.2f}s | Raw QC: {raw_m['qc_score']}/100 ({raw_m['qc_grade']}) | {raw_m['lufs']} LUFS\n"
            f"Edited Master: [cyan]{res['render']['output_path']}[/cyan]\n"
            f"Master Specs: {res['render']['width']}x{res['render']['height']} | {res['render']['duration']:.2f}s | "
            f"[bold green]QC {qc['total_score']}/100 (Grade {qc['grade']})[/bold green] | {qc['metrics']['audio']['measured_lufs']} LUFS\n\n"
            + "\n".join(f"• {line}" for line in res["director_log"]),
            title="VIDEO EDITOR GUY v2.0 — Autonomous Raw-to-Master",
            border_style="green",
        )
    )


@app.command("raw-showcase")
def raw_showcase_cmd(
    style: str = typer.Option("viral_short", help="Target edit style"),
    out_dir: Path = typer.Option(RENDER_DIR / "raw_vs_edited", "--out-dir", help="Output directory"),
) -> None:
    """Generate a realistic Raw Footage clip and autonomously edit it into a Before vs. After showcase."""
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_info = generate_realistic_raw_sample(out_dir / "sample_raw_footage.mp4")
    edited_p = out_dir / "sample_edited_master.mp4"
    comp_p = out_dir / "sample_before_after_comparison.mp4"
    res = auto_edit_raw_footage(
        raw_info["path"],
        output_path=edited_p,
        style=style,
        reframe_strategy="face_track",
        comparison_output_path=comp_p,
        run_render=True,
    )
    qc = res["render"]["qc_report"]
    console.print(
        Panel(
            f"RAW Footage:    [yellow]{raw_info['path']}[/yellow] (QC {res['raw_metrics']['qc_score']}/100, {res['raw_metrics']['duration']:.1f}s)\n"
            f"EDITED Master:  [green]{edited_p}[/green] (QC {qc['total_score']}/100 Grade {qc['grade']}, {res['render']['duration']:.1f}s)\n"
            f"BEFORE/AFTER:   [cyan]{comp_p}[/cyan]\n\n"
            + "\n".join(f"• {line}" for line in res["director_log"]),
            title="Raw-to-Edited Showcase Complete",
            border_style="cyan",
        )
    )


@app.command("cut-silence")
def cut_silence_cmd(
    input_video: Path = typer.Argument(..., help="Input video file"),
    out: Path = typer.Option(..., "--out", "-o", help="Output MP4 path"),
    noise_db: float = typer.Option(-32.0, help="Silence threshold in dB"),
    min_silence: float = typer.Option(0.45, help="Minimum silence duration to cut (seconds)"),
    punch_in: bool = typer.Option(True, help="Alternate 1.12x punch-in zoom on jump cuts"),
) -> None:
    """CapCut Auto-Silence Removal: strip dead air and create crisp jump-cuts with optional punch-in zoom."""
    clips, stats = build_silence_cut_clips(input_video, noise_db=noise_db, min_silence_dur=min_silence, punch_in_zoom=punch_in)
    proj = TimelineProject(name=f"Silence Cut — {input_video.stem}", video_clips=clips)
    res = render_timeline_project(proj, out)
    console.print(
        f"[green]Removed {stats['removed_seconds']:.2f}s of silence ({len(clips)} cuts)[/green] -> {res['output_path']}"
    )


@app.command("beat-sync")
def beat_sync_cmd(
    music: Path = typer.Option(..., "--music", "-m", help="Background music track"),
    clips: list[Path] = typer.Argument(..., help="Input video clips to sync onto beats"),
    out: Path = typer.Option(..., "--out", "-o", help="Output MP4 path"),
    beats_per_cut: int = typer.Option(2, help="Number of musical beats per video cut"),
    transition: str = typer.Option("zoomin", help="Transition between beat cuts"),
    aspect: str = typer.Option("9:16", help="Target aspect ratio"),
) -> None:
    """CapCut Beat-Sync Auto-Editor: detect spectral-flux beats and snap cuts directly onto rhythm."""
    v_clips, info = build_beat_sync_clips(clips, music, beats_per_cut=beats_per_cut, transition=transition)
    w, h, _ = ASPECT_PRESETS.get(aspect, (720, 1280, ""))
    proj = TimelineProject(
        name="Beat-Sync Edit",
        aspect_ratio=aspect,
        width=w if aspect != "9:16" else 720,
        height=h if aspect != "9:16" else 1280,
        video_clips=v_clips,
        audio_tracks=[AudioTrackItem(name=music.name, role="music", source=str(music.resolve()), volume=0.4, loop=True)],
        beat_markers=info["beats"],
    )
    res = render_with_self_tuning_qc(proj, out)
    console.print(
        f"[green]Beat-Synced at {info['bpm']} BPM ({len(v_clips)} cuts)[/green] -> {res['output_path']} (QC {res['qc_report']['total_score']}/100)"
    )


@app.command()
def captions(
    input_video: Path = typer.Argument(..., help="Input video"),
    out: Path = typer.Option(..., "--out", "-o", help="Output captioned MP4"),
    style: str = typer.Option("hormozi_bold", help=f"Style: {', '.join(CAPTION_STYLES.keys())}"),
    font: str | None = typer.Option(None, "--font", help="Override font family (Ubuntu, Lato, Roboto, Noto Serif Display, DejaVu Sans Mono, Noto Sans)"),
    effect: str | None = typer.Option(None, "--effect", help="Kinetic effect: pop_bounce, elastic_zoom, glow_pulse, slide_rise, karaoke_fill, fade_clean"),
    highlight: str | None = typer.Option(None, "--highlight", help="Active word highlight hex color (e.g. #22D3EE)"),
    primary: str | None = typer.Option(None, "--primary", help="Primary text hex color (e.g. #FFFFFF)"),
    position: str = typer.Option("lower_third", help="top, center, lower_third, bottom"),
    srt: Path | None = typer.Option(None, "--srt", help="Optional SRT subtitle file"),
    script: str | None = typer.Option(None, "--script", help="Optional script text for alignment"),
) -> None:
    """Burn trendy animated captions (13 styles, 10 fonts, 6 kinetic effects, custom colors) onto a video."""
    if srt and srt.exists():
        segs = parse_srt(srt.read_text(encoding="utf-8"))
    else:
        segs = auto_transcribe_to_captions(input_video, fallback_script=script)
    cfg = CaptionConfig(
        enabled=True,
        style=style,  # type: ignore[arg-type]
        font_family=font,
        animation=effect,  # type: ignore[arg-type]
        highlight_color=highlight,
        primary_color=primary,
        position=position,  # type: ignore[arg-type]
        segments=segs,
    )
    res = burn_captions_on_video(input_video, out, cfg)
    console.print(f"[green]Burned {len(segs)} '{style}' captions (font={font or 'preset'}, effect={effect or 'preset'})[/green] -> {res}")


@app.command("caption-showcase")
def caption_showcase_cmd(
    sample_video: Path = typer.Argument(..., help="Sample video footage"),
    out: Path = typer.Option(RENDER_DIR / "caption_styles_showcase.png", "--out", "-o", help="Output 6-style comparison PNG"),
    text: str = typer.Option("Transform raw footage into viral studio masters", help="Sample caption text"),
) -> None:
    """Render a 6-style visual comparison grid of trendy caption styles, fonts, colors & effects on real footage."""
    res = render_caption_styles_showcase(sample_video, out, sample_text=text)
    console.print(f"[bold green]Caption Styles Showcase rendered:[/bold green] {res}")


@app.command()
def grade(
    input_video: Path = typer.Argument(..., help="Input video"),
    out: Path = typer.Option(..., "--out", "-o", help="Output graded MP4"),
    preset: str = typer.Option("teal_orange", help=f"LUT preset: {', '.join(COLOR_PRESETS.keys())}"),
    exposure: float = typer.Option(0.0, help="Exposure EV (-2..+2)"),
    contrast: float = typer.Option(1.0, help="Contrast (0.2..2.5)"),
    saturation: float = typer.Option(1.0, help="Saturation (0..3)"),
    vignette: float = typer.Option(0.0, help="Vignette strength (0..1)"),
    grain: float = typer.Option(0.0, help="Film grain (0..1)"),
) -> None:
    """Premiere Pro Lumetri Color Grade a video with presets or manual sliders."""
    cfg = ColorGradeConfig(
        preset=preset, exposure=exposure, contrast=contrast, saturation=saturation, vignette=vignette, grain=grain
    )
    res = apply_color_grade(input_video, out, cfg)
    console.print(f"[green]Graded with '{preset}'[/green] -> {res}")


@app.command()
def reframe(
    input_video: Path = typer.Argument(..., help="Input video"),
    out: Path = typer.Option(..., "--out", "-o", help="Output reframed MP4"),
    aspect: str = typer.Option("9:16", help="Target aspect: 9:16, 16:9, 1:1, 4:5, 21:9"),
    mode: str = typer.Option("blur", help="Reframe mode: crop, blur, pad"),
) -> None:
    """Smart Aspect Ratio Reframer for Reels, Shorts, TikTok, YouTube & Cinema."""
    res = reframe_video(input_video, out, aspect=aspect, mode=mode)
    console.print(f"[green]Reframed to {aspect} ({mode})[/green] -> {res}")


@app.command()
def speed(
    input_video: Path = typer.Argument(..., help="Input video"),
    out: Path = typer.Option(..., "--out", "-o", help="Output MP4"),
    factor: float = typer.Option(1.5, help="Speed multiplier (0.2x..8.0x)"),
    start: float | None = typer.Option(None, help="Optional ramp start sec"),
    end: float | None = typer.Option(None, help="Optional ramp end sec"),
    reverse: bool = typer.Option(False, help="Reverse video & audio"),
) -> None:
    """Apply Premiere Pro speed ramp, slow-motion, speed-up, or reverse."""
    res = apply_speed_ramp(input_video, out, factor=factor, start=start, end=end, reverse=reverse)
    console.print(f"[green]Speed remapped ({factor}x)[/green] -> {res}")


@app.command()
def chroma(
    foreground: Path = typer.Argument(..., help="Green/blue screen foreground video"),
    out: Path = typer.Option(..., "--out", "-o", help="Output composited MP4"),
    background: Path | None = typer.Option(None, "--bg", help="Optional background video or image"),
    color: str = typer.Option("#00FF00", help="Key color hex"),
    similarity: float = typer.Option(0.28, help="Key similarity (0.01..0.9)"),
) -> None:
    """Premiere Pro Ultra Key-style Chroma Key green/blue screen compositing."""
    cfg = ChromaKeyConfig(
        enabled=True,
        color=color,
        similarity=similarity,
        background_source=str(background.resolve()) if background else None,
    )
    res = apply_chroma_key(foreground, out, cfg)
    console.print(f"[green]Chroma keyed[/green] -> {res}")


@app.command("split-screen")
def split_screen_cmd(
    first: Path = typer.Argument(..., help="Left or top video"),
    second: Path = typer.Argument(..., help="Right or bottom video"),
    out: Path = typer.Option(..., "--out", "-o", help="Output MP4"),
    layout: str = typer.Option("horizontal", help="horizontal or vertical"),
) -> None:
    """Render side-by-side or top-bottom split screen comparison."""
    res = render_split_screen(first, second, out, layout=layout)
    console.print(f"[green]Split-screen ({layout}) rendered[/green] -> {res}")


@app.command()
def master_audio(
    input_media: Path = typer.Argument(..., help="Input video or audio"),
    out: Path = typer.Option(..., "--out", "-o", help="Output mastered file"),
    standard: str = typer.Option("youtube", help="youtube (-14), reels_shorts (-13), cinema (-16), podcast_video (-16), broadcast_ebu (-23)"),
) -> None:
    """Master audio with 2-pass linear EBU R128 loudness normalization & brickwall true-peak limiter."""
    res = master_audio_ebu_r128(input_media, out, standard=standard)
    console.print(f"[green]Mastered ({standard}, target {res['target_lufs']} LUFS)[/green] -> {out}")


@app.command()
def gif(
    input_video: Path = typer.Argument(..., help="Input video"),
    out: Path = typer.Option(..., "--out", "-o", help="Output GIF"),
    start: float = typer.Option(0.0),
    duration: float = typer.Option(3.5),
    fps: int = typer.Option(12),
    width: int = typer.Option(480),
) -> None:
    """Export a high-clarity 2-pass palette GIF."""
    res = export_gif(input_video, out, start=start, duration=duration, fps=fps, width=width)
    console.print(f"[green]GIF exported[/green] -> {res}")


@app.command()
def qc(
    video: Path = typer.Argument(..., help="Video file to inspect"),
    standard: str = typer.Option("youtube", help="Broadcast audio standard"),
) -> None:
    """Run Forensic 0-100 Video & Audio QC analysis."""
    rep = analyze_video_qc(video, audio_standard=standard)
    tbl = Table(title=f"Forensic QC — {video.name} | Score {rep['total_score']}/100 (Grade {rep['grade']})")
    tbl.add_column("Pillar", style="cyan")
    tbl.add_column("Score", justify="right", style="bold green")
    for k, v in rep["breakdown"].items():
        tbl.add_row(k.replace("_", " ").title(), f"{v}/25")
    console.print(tbl)
    console.print(json.dumps(rep["metrics"], indent=2))


@app.command()
def render(
    timeline_json: Path = typer.Argument(..., help="TimelineProject JSON file"),
    out: Path = typer.Option(..., "--out", "-o", help="Output MP4 path"),
    auto_qc: bool = typer.Option(True, help="Run Always-On Self-Tuning QC Loop"),
) -> None:
    """Render a declarative TimelineProject JSON file to broadcast-grade MP4."""
    proj = TimelineProject.model_validate_json(timeline_json.read_text(encoding="utf-8"))
    cs = out.with_suffix(".contact.png")
    if auto_qc:
        res = render_with_self_tuning_qc(proj, out, contact_sheet_path=cs)
        console.print(
            f"[bold green]Rendered + QC Tuned:[/bold green] {res['output_path']} (QC {res['qc_report']['total_score']}/100)"
        )
    else:
        res = render_timeline_project(proj, out, contact_sheet_path=cs)
        console.print(f"[bold green]Rendered:[/bold green] {res['output_path']}")


@app.command()
def templates() -> None:
    """List all built-in Premiere Pro + CapCut studio templates."""
    tbl = Table(title="VIDEO EDITOR GUY Templates")
    tbl.add_column("Key", style="yellow")
    tbl.add_column("Category", style="cyan")
    tbl.add_column("Aspect")
    tbl.add_column("Description")
    for k, v in TEMPLATES.items():
        tbl.add_row(k, v["category"], v["aspect_ratio"], v["description"])
    console.print(tbl)


@app.command("tune-system")
def tune_system_cmd(
    videos: list[Path] = typer.Argument(None, help="Optional rendered MP4 files to audit & feed into the Inside Self-Tuner"),
) -> None:
    """Run the Inside Self-Tuner on rendered masters to optimize engine hyperparameters."""
    from ..engines.self_tuner_upgrader import InsideTuner, chief_editor_audit_video

    targets = [p for p in (videos or []) if p.exists()]
    if not targets:
        targets = sorted(RENDER_DIR.rglob("*.mp4"), key=lambda x: x.stat().st_mtime, reverse=True)[:10]
    audits = [chief_editor_audit_video(p, None, style_label=p.stem) for p in targets]
    res = InsideTuner().tune_from_audits(audits)
    console.print(Panel(json.dumps(res, indent=2), title="Inside Self-Tuner Report", border_style="green"))


@app.command("upgrade-check")
def upgrade_check_cmd() -> None:
    """Inspect all tools, encoders, fonts & agents and generate the Next-Version Upgrade Manifest."""
    from ..engines.self_tuner_upgrader import NextVersionUpgrader

    m = NextVersionUpgrader().inspect_system()
    console.print(Panel(json.dumps(m, indent=2), title=f"Next-Version Upgrader (Readiness {m['system_readiness_10']}/10)", border_style="cyan"))


@app.command("upgrade-apply")
def upgrade_apply_cmd() -> None:
    """Apply safe system & agent upgrades and sync Inside Tuner defaults."""
    from ..engines.self_tuner_upgrader import NextVersionUpgrader

    res = NextVersionUpgrader().apply_safe_upgrades()
    console.print(Panel("\n".join(f"• {a}" for a in res["actions"]), title=f"Upgraded to v{res['version']}", border_style="green"))


if __name__ == "__main__":
    app()
