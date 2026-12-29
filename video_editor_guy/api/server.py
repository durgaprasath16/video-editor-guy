"""FastAPI Backend Server for VIDEO EDITOR GUY Web NLE Studio & REST API."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __app_name__, __version__
from ..agent.editor_agent import AutonomousVideoEditorAgent
from ..agent.knowledge import EDITOR_PERSONA, GENRE_PLAYBOOKS, RULE_OF_SIX, diagnose_timeline_editorial_health
from ..config import ASPECT_PRESETS, AUDIO_STANDARDS, MEDIA_DIR, RENDER_DIR, TRANSITIONS, WEB_DIR
from ..db import (
    delete_project,
    get_media_asset,
    get_project,
    init_db,
    list_media_assets,
    list_projects,
    record_render,
    save_media_asset,
    save_project,
)
from ..engines.auto_edit_engine import auto_edit_raw_footage, generate_realistic_raw_sample
from ..engines.captions_engine import (
    auto_transcribe_to_captions,
    list_caption_effects,
    list_caption_fonts,
    list_caption_styles,
)
from ..engines.color_engine import list_color_presets
from ..engines.qc_engine import analyze_video_qc, render_with_self_tuning_qc
from ..engines.smart_cuts_engine import build_beat_sync_clips, build_silence_cut_clips
from ..engines.templates_engine import create_project_from_template, ensure_demo_media_pack, list_templates
from ..engines.timeline_engine import render_timeline_project
from ..media_utils import extract_waveform_peaks, generate_thumbnail, probe_media
from ..models import AudioTrackItem, TimelineProject

app = FastAPI(
    title="VIDEO EDITOR GUY Studio API",
    version=__version__,
    description="100% Free Open-Source Premiere Pro + CapCut Hybrid NLE Studio, AI Video Editor Agent & Forensic QC Engine.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

agent = AutonomousVideoEditorAgent()


@app.on_event("startup")
def _startup() -> None:
    init_db()


# --- Request Schemas ---
class CreateProjectRequest(BaseModel):
    name: str | None = None
    template: str | None = None
    aspect_ratio: str = "16:9"
    media_ids: list[str] = Field(default_factory=list)


class RenderRequest(BaseModel):
    auto_qc: bool = True
    target_score: float = 90.0
    max_passes: int = 3
    export_profile: str | None = None


class AgentChatRequest(BaseModel):
    prompt: str
    project_id: str | None = None
    auto_render: bool = False


class SilenceCutRequest(BaseModel):
    media_id: str | None = None
    source_path: str | None = None
    noise_db: float = -32.0
    min_silence_dur: float = 0.45
    punch_in_zoom: bool = True


class BeatSyncRequest(BaseModel):
    music_media_id: str | None = None
    beats_per_cut: int = 2
    transition: str = "zoomin"


class AutoCaptionRequest(BaseModel):
    script: str | None = None
    style: str = "hormozi_bold"


class QCAnalyzeRequest(BaseModel):
    path: str
    audio_standard: str = "youtube"


# --- Studio Web UI ---
@app.get("/", response_class=HTMLResponse)
def serve_studio() -> HTMLResponse:
    idx = WEB_DIR / "index.html"
    if not idx.exists():
        return HTMLResponse("<h1>VIDEO EDITOR GUY API Running</h1>", status_code=200)
    return HTMLResponse(idx.read_text(encoding="utf-8"))


# --- Health & Catalog ---
@app.get("/api/health")
def health_and_catalog() -> dict[str, Any]:
    return {
        "status": "ok",
        "app": __app_name__,
        "version": __version__,
        "persona": EDITOR_PERSONA,
        "catalog": {
            "aspects": {k: {"width": v[0], "height": v[1], "label": v[2]} for k, v in ASPECT_PRESETS.items()},
            "color_presets": list_color_presets(),
            "caption_styles": list_caption_styles(),
            "caption_fonts": list_caption_fonts(),
            "caption_effects": list_caption_effects(),
            "transitions": TRANSITIONS,
            "templates": list_templates(),
            "audio_standards": AUDIO_STANDARDS,
            "rule_of_six": RULE_OF_SIX,
            "playbooks": GENRE_PLAYBOOKS,
        },
    }


# --- Media Library ---
@app.get("/api/media")
def api_list_media() -> dict[str, Any]:
    return {"items": list_media_assets()}


@app.post("/api/media/demo-pack")
def api_load_demo_pack() -> dict[str, Any]:
    assets = ensure_demo_media_pack()
    saved = [save_media_asset(a) for a in assets]
    return {"items": saved, "count": len(saved)}


@app.post("/api/media/upload")
async def api_upload_media(file: UploadFile = File(...)) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename")
    safe_name = Path(file.filename).name.replace(" ", "_")
    asset_id = f"med_{uuid.uuid4().hex[:8]}"
    dest = MEDIA_DIR / f"{asset_id}_{safe_name}"
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    try:
        info = probe_media(dest)
        thumb = generate_thumbnail(dest)
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"Unsupported or corrupt media file: {exc}")

    asset = save_media_asset(
        {
            "id": asset_id,
            "name": safe_name,
            "kind": info["kind"],
            "path": str(dest.resolve()),
            "duration": info["duration"],
            "width": info["width"],
            "height": info["height"],
            "fps": info["fps"],
            "has_audio": info["has_audio"],
            "thumb_path": thumb,
            "meta": {"video_codec": info["video_codec"], "audio_codec": info["audio_codec"]},
        }
    )
    return {"asset": asset}


@app.get("/api/media/file/{asset_id}")
def api_serve_media_file(asset_id: str) -> FileResponse:
    asset = get_media_asset(asset_id)
    if not asset or not Path(asset["path"]).exists():
        raise HTTPException(status_code=404, detail="Media asset not found")
    return FileResponse(asset["path"])


@app.get("/api/media/thumb/{asset_id}")
def api_serve_media_thumb(asset_id: str) -> FileResponse:
    asset = get_media_asset(asset_id)
    if not asset or not asset.get("thumb_path") or not Path(asset["thumb_path"]).exists():
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    return FileResponse(asset["thumb_path"], media_type="image/jpeg")


@app.get("/api/media/waveform/{asset_id}")
def api_media_waveform(asset_id: str, bars: int = 72) -> dict[str, Any]:
    asset = get_media_asset(asset_id)
    if not asset or not Path(asset["path"]).exists():
        raise HTTPException(status_code=404, detail="Media asset not found")
    return {"id": asset_id, "peaks": extract_waveform_peaks(asset["path"], num_bars=max(16, min(200, bars)))}


# --- Projects CRUD ---
@app.get("/api/projects")
def api_list_projects() -> dict[str, Any]:
    return {"projects": list_projects()}


@app.post("/api/projects")
def api_create_project(req: CreateProjectRequest) -> dict[str, Any]:
    if req.template:
        # Ensure demo pack is registered in DB so media thumbnails work seamlessly
        for a in ensure_demo_media_pack():
            save_media_asset(a)
        media_paths: list[str] = []
        music_path: str | None = None
        for mid in req.media_ids:
            a = get_media_asset(mid)
            if a:
                if a["kind"] == "audio" and not music_path:
                    music_path = a["path"]
                elif a["kind"] in {"video", "image"}:
                    media_paths.append(a["path"])
        proj = create_project_from_template(
            req.template,
            media_paths=media_paths or None,
            music_path=music_path,
            project_name=req.name,
        )
    else:
        w, h, _ = ASPECT_PRESETS.get(req.aspect_ratio, (1280, 720, ""))
        if req.aspect_ratio == "16:9":
            w, h = 1280, 720
        elif req.aspect_ratio == "9:16":
            w, h = 720, 1280
        proj = TimelineProject(name=req.name or "New Studio Edit", aspect_ratio=req.aspect_ratio, width=w, height=h)

    save_project(proj)
    return {
        "project": proj.model_dump(),
        "editorial_health": diagnose_timeline_editorial_health(proj.model_dump()),
    }


@app.get("/api/projects/{project_id}")
def api_get_project(project_id: str) -> dict[str, Any]:
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return {
        "project": proj.model_dump(),
        "editorial_health": diagnose_timeline_editorial_health(proj.model_dump()),
    }


@app.put("/api/projects/{project_id}")
def api_update_project(project_id: str, project: TimelineProject) -> dict[str, Any]:
    project.id = project_id
    save_project(project)
    return {
        "project": project.model_dump(),
        "editorial_health": diagnose_timeline_editorial_health(project.model_dump()),
    }


@app.delete("/api/projects/{project_id}")
def api_delete_project(project_id: str) -> dict[str, Any]:
    ok = delete_project(project_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Project not found")
    return {"deleted": True, "id": project_id}


@app.get("/api/projects/{project_id}/export")
def api_export_project_veg(project_id: str) -> dict[str, Any]:
    """Export a portable non-destructive .veg.json project file for later re-editing."""
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return {"format": "video-editor-guy/v3", "project": proj.model_dump()}


@app.post("/api/projects/import")
def api_import_project_veg(payload: dict[str, Any]) -> dict[str, Any]:
    """Import a saved .veg.json project file cleanly for later non-destructive edits."""
    raw = payload.get("project", payload)
    proj = TimelineProject.model_validate(raw)
    save_project(proj)
    return {
        "project": proj.model_dump(),
        "editorial_health": diagnose_timeline_editorial_health(proj.model_dump()),
    }


# --- CapCut & Premiere Smart Tools ---
@app.post("/api/projects/{project_id}/silence-cut")
def api_silence_cut(project_id: str, req: SilenceCutRequest) -> dict[str, Any]:
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    src = req.source_path
    if not src and req.media_id:
        asset = get_media_asset(req.media_id)
        if asset:
            src = asset["path"]
    if not src:
        # Prefer any silence-demo clip in project or library
        for c in proj.video_clips:
            if c.clip_type == "video" and Path(c.source).exists():
                src = c.source
                break
    if not src or not Path(src).exists():
        raise HTTPException(status_code=400, detail="No valid video clip found for silence detection.")

    clips, stats = build_silence_cut_clips(
        src,
        noise_db=req.noise_db,
        min_silence_dur=req.min_silence_dur,
        punch_in_zoom=req.punch_in_zoom,
    )
    proj.video_clips = clips
    save_project(proj)
    return {"project": proj.model_dump(), "analysis": stats}


@app.post("/api/projects/{project_id}/beat-sync")
def api_beat_sync(project_id: str, req: BeatSyncRequest) -> dict[str, Any]:
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    music_src = None
    if req.music_media_id:
        a = get_media_asset(req.music_media_id)
        if a:
            music_src = a["path"]
    if not music_src:
        music_src = next((t.source for t in proj.audio_tracks if Path(t.source).exists()), None)
    if not music_src:
        assets = list_media_assets()
        music_src = next((a["path"] for a in assets if a["kind"] == "audio"), None)
    if not music_src:
        demo = ensure_demo_media_pack()
        for a in demo:
            save_media_asset(a)
        music_src = next((a["path"] for a in demo if a["kind"] == "audio"), None)

    vids = [c.source for c in proj.video_clips if c.clip_type == "video" and Path(c.source).exists()]
    if not vids:
        assets = list_media_assets()
        vids = [a["path"] for a in assets if a["kind"] == "video"][:3]
    if not music_src or not vids:
        raise HTTPException(status_code=400, detail="Need at least one video clip and one audio track for beat-sync.")

    clips, beat_info = build_beat_sync_clips(
        vids, music_src, beats_per_cut=req.beats_per_cut, transition=req.transition
    )
    proj.video_clips = clips
    proj.beat_markers = beat_info["beats"]
    if not any(t.source == music_src for t in proj.audio_tracks):
        proj.audio_tracks.append(
            AudioTrackItem(name=Path(music_src).name, role="music", source=music_src, volume=0.35, loop=True)
        )
    save_project(proj)
    return {"project": proj.model_dump(), "beat_info": beat_info}


@app.post("/api/projects/{project_id}/auto-captions")
def api_auto_captions(project_id: str, req: AutoCaptionRequest) -> dict[str, Any]:
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    first_src = next((c.source for c in proj.video_clips if c.clip_type == "video" and Path(c.source).exists()), None)
    if not first_src:
        raise HTTPException(status_code=400, detail="Add a video clip before generating captions.")
    segs = auto_transcribe_to_captions(first_src, fallback_script=req.script)
    proj.captions.enabled = True
    proj.captions.style = req.style  # type: ignore[arg-type]
    proj.captions.segments = segs
    save_project(proj)
    return {"project": proj.model_dump(), "segments_count": len(segs)}


class AutoEditRawRequest(BaseModel):
    media_id: str | None = None
    source_path: str | None = None
    style: str = "viral_short"
    reframe_strategy: str = "auto"
    add_bgm: bool = True
    add_sfx: bool = True
    remove_fillers: bool = True
    run_render: bool = True


@app.post("/api/media/raw-sample")
def api_generate_raw_sample() -> dict[str, Any]:
    res = generate_realistic_raw_sample()
    info = probe_media(res["path"])
    thumb = generate_thumbnail(res["path"])
    asset = save_media_asset(
        {
            "id": "demo_sample_raw_footage",
            "name": Path(res["path"]).name,
            "kind": "video",
            "path": res["path"],
            "duration": info["duration"],
            "width": info["width"],
            "height": info["height"],
            "fps": info["fps"],
            "has_audio": info["has_audio"],
            "thumb_path": thumb,
            "meta": {"raw_sample": True},
        }
    )
    return {"asset": asset, "sample": res}


@app.post("/api/projects/{project_id}/auto-edit-raw")
def api_auto_edit_raw(project_id: str, req: AutoEditRawRequest) -> dict[str, Any]:
    proj = get_project(project_id)
    src = req.source_path
    if not src and req.media_id:
        a = get_media_asset(req.media_id)
        if a:
            src = a["path"]
    if not src and proj and proj.video_clips:
        src = next((c.source for c in proj.video_clips if c.clip_type == "video" and Path(c.source).exists()), None)
    if not src or not Path(src).exists():
        raise HTTPException(status_code=400, detail="No valid raw video file found to auto-edit.")

    rid = f"ae_{uuid.uuid4().hex[:8]}"
    out_name = f"{project_id}_{rid}.mp4"
    out_path = RENDER_DIR / out_name
    comp_name = f"{project_id}_{rid}_compare.mp4"
    comp_path = RENDER_DIR / comp_name

    ae = auto_edit_raw_footage(
        src,
        output_path=out_path,
        style=req.style,
        reframe_strategy=req.reframe_strategy,
        add_bgm=req.add_bgm,
        add_sfx=req.add_sfx,
        remove_fillers=req.remove_fillers,
        comparison_output_path=comp_path if req.run_render else None,
        run_render=req.run_render,
    )
    updated: TimelineProject = ae["project"]
    updated.id = project_id
    save_project(updated)
    if ae["render"]:
        record_render(rid, project_id, str(out_path), "completed", ae["render"]["qc_report"])

    return {
        "project": updated.model_dump(),
        "director_log": ae["director_log"],
        "raw_metrics": ae["raw_metrics"],
        "paper_edit": ae["paper_edit"],
        "render": ae["render"],
        "video_url": f"/api/renders/{out_name}" if ae["render"] else None,
        "contact_sheet_url": f"/api/renders/{out_path.with_suffix('.contact.png').name}" if ae["render"] else None,
        "comparison_url": f"/api/renders/{comp_name}" if ae.get("comparison_video") else None,
    }


# --- Render & Forensic QC ---
@app.post("/api/projects/{project_id}/render")
def api_render_project(project_id: str, req: RenderRequest) -> dict[str, Any]:
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    if not proj.video_clips:
        raise HTTPException(status_code=400, detail="Timeline has no video clips to render.")
    if req.export_profile:
        proj.export_profile = req.export_profile

    render_id = f"ren_{uuid.uuid4().hex[:8]}"
    out_name = f"{proj.id}_{render_id}.mp4"
    out_path = RENDER_DIR / out_name
    cs_name = f"{proj.id}_{render_id}_contact.png"
    cs_path = RENDER_DIR / cs_name

    try:
        if req.auto_qc:
            res = render_with_self_tuning_qc(
                proj,
                out_path,
                contact_sheet_path=cs_path,
                target_score=req.target_score,
                max_passes=req.max_passes,
            )
            qc_report = res["qc_report"]
        else:
            res = render_timeline_project(proj, out_path, contact_sheet_path=cs_path)
            qc_report = analyze_video_qc(
                out_path,
                audio_standard=proj.audio_master.standard,
                expected_width=proj.width,
                expected_height=proj.height,
            )
            res["qc_report"] = qc_report
            res["qc_passes"] = [{"pass": 1, "score": qc_report["total_score"], "grade": qc_report["grade"], "flaws": qc_report["flaws"]}]
    except Exception as exc:
        record_render(render_id, proj.id, str(out_path), "failed")
        raise HTTPException(status_code=500, detail=f"Render failed: {exc}")

    proj.last_render_path = str(out_path)
    proj.last_qc_report = qc_report
    save_project(proj)
    record_render(render_id, proj.id, str(out_path), "completed", qc_report)

    return {
        "render_id": render_id,
        "video_url": f"/api/renders/{out_name}",
        "contact_sheet_url": f"/api/renders/{cs_name}",
        "result": res,
        "project": proj.model_dump(),
    }


@app.get("/api/renders/{filename}")
def api_serve_render(filename: str) -> FileResponse:
    safe = Path(filename).name
    target = RENDER_DIR / safe
    if not target.exists():
        raise HTTPException(status_code=404, detail="Render file not found")
    return FileResponse(target)


@app.post("/api/qc/analyze")
def api_qc_analyze(req: QCAnalyzeRequest) -> dict[str, Any]:
    p = Path(req.path)
    if not p.exists():
        raise HTTPException(status_code=404, detail=f"File not found: {req.path}")
    return analyze_video_qc(p, audio_standard=req.audio_standard)


# --- Autonomous AI Video Editor Agent ---
@app.post("/api/agent/chat")
def api_agent_chat(req: AgentChatRequest) -> dict[str, Any]:
    proj = get_project(req.project_id) if req.project_id else None
    media = list_media_assets()
    if not media:
        media = [save_media_asset(a) for a in ensure_demo_media_pack()]

    out_path = None
    if req.auto_render or any(k in req.prompt.lower() for k in ("render", "export")):
        rid = f"ag_{uuid.uuid4().hex[:8]}"
        out_path = RENDER_DIR / f"{(proj.id if proj else 'agent')}_{rid}.mp4"

    res = agent.edit_from_prompt(
        req.prompt,
        project=proj,
        available_media=media,
        auto_render=req.auto_render,
        output_path=out_path,
    )
    updated_proj: TimelineProject = res["project"]
    save_project(updated_proj)

    video_url = None
    contact_url = None
    if res.get("render") and res["render"].get("output_path"):
        out_p = Path(res["render"]["output_path"])
        video_url = f"/api/renders/{out_p.name}"
        cs_p = out_p.with_suffix(".contact.png")
        if cs_p.exists():
            contact_url = f"/api/renders/{cs_p.name}"

    return {
        "agent": res["agent"],
        "summary": res["summary"],
        "actions": res["actions"],
        "editorial_notes": res["editorial_notes"],
        "editorial_health": res["editorial_health"],
        "project": updated_proj.model_dump(),
        "video_url": video_url,
        "contact_sheet_url": contact_url,
        "render": res.get("render"),
    }


# --- Inside Self-Tuner & Next-Version Upgrader ---
@app.get("/api/system/tuner")
def api_get_tuner() -> dict[str, Any]:
    from ..engines.self_tuner_upgrader import TUNER_HISTORY_PATH, load_tuner_profile

    history = []
    if TUNER_HISTORY_PATH.exists():
        import json

        try:
            history = json.loads(TUNER_HISTORY_PATH.read_text(encoding="utf-8"))
        except Exception:
            history = []
    return {"profile": load_tuner_profile(), "history": history[-10:]}


@app.post("/api/system/tune")
def api_run_inside_tuner(project_id: str | None = None) -> dict[str, Any]:
    from ..engines.self_tuner_upgrader import InsideTuner, chief_editor_audit_video

    audits = []
    if project_id:
        p = get_project(project_id)
        if p and p.last_render_path and Path(p.last_render_path).exists():
            audits.append(chief_editor_audit_video(p.last_render_path, p, style_label=p.name))
    if not audits:
        # Audit recent rendered MP4s in RENDER_DIR
        for mp4 in sorted(RENDER_DIR.glob("*.mp4"), key=lambda x: x.stat().st_mtime, reverse=True)[:5]:
            audits.append(chief_editor_audit_video(mp4, None, style_label=mp4.stem))
    tuner = InsideTuner()
    return tuner.tune_from_audits(audits)


@app.get("/api/system/upgrade-plan")
def api_upgrade_plan() -> dict[str, Any]:
    from ..engines.self_tuner_upgrader import NextVersionUpgrader

    return NextVersionUpgrader().inspect_system()


@app.post("/api/system/upgrade-apply")
def api_upgrade_apply() -> dict[str, Any]:
    from ..engines.self_tuner_upgrader import NextVersionUpgrader

    return NextVersionUpgrader().apply_safe_upgrades()
