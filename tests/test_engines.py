"""End-to-end pytest suite for VIDEO EDITOR GUY engines, AI Agent, QC loop, and FastAPI server."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from video_editor_guy.agent.editor_agent import AutonomousVideoEditorAgent
from video_editor_guy.api.server import app
from video_editor_guy.engines.captions_engine import generate_ass_subtitles, parse_srt
from video_editor_guy.engines.color_engine import apply_color_grade, build_color_filter_chain
from video_editor_guy.engines.effects_engine import (
    apply_chroma_key,
    apply_speed_ramp,
    reframe_video,
    render_split_screen,
    render_title_card,
)
from video_editor_guy.engines.keyframe_engine import compile_keyframe_expr
from video_editor_guy.engines.qc_engine import analyze_video_qc, render_with_self_tuning_qc
from video_editor_guy.engines.smart_cuts_engine import (
    build_beat_sync_clips,
    build_silence_cut_clips,
    detect_audio_beats,
)
from video_editor_guy.engines.templates_engine import create_project_from_template, ensure_demo_media_pack
from video_editor_guy.media_utils import extract_waveform_peaks, probe_media, run_ffmpeg
from video_editor_guy.models import CaptionConfig, CaptionSegment, ChromaKeyConfig, ColorGradeConfig, Keyframe


@pytest.fixture(scope="module")
def demo_assets():
    return ensure_demo_media_pack()


def test_demo_pack_and_media_probe(demo_assets):
    assert len(demo_assets) == 5
    videos = [a for a in demo_assets if a["kind"] == "video"]
    audios = [a for a in demo_assets if a["kind"] == "audio"]
    assert len(videos) == 4
    assert len(audios) == 1
    peaks = extract_waveform_peaks(audios[0]["path"], num_bars=32)
    assert len(peaks) == 32
    assert max(peaks) >= 0.8


def test_keyframe_compiler_and_color_engine(demo_assets, tmp_path: Path):
    expr = compile_keyframe_expr(
        [Keyframe(time=0.0, value=1.0), Keyframe(time=2.0, value=1.3, easing="ease_in_out")],
        default_val=1.0,
    )
    assert "clip(" in expr
    cfg = ColorGradeConfig(preset="teal_orange", exposure=0.1, contrast=1.1, vignette=0.3)
    chain = build_color_filter_chain(cfg)
    assert len(chain) >= 3

    vid = next(a["path"] for a in demo_assets if a["kind"] == "video")
    out = tmp_path / "graded.mp4"
    apply_color_grade(vid, out, cfg)
    info = probe_media(out)
    assert info["has_video"] and info["duration"] > 1.0


def test_silence_removal_and_beat_sync(demo_assets):
    talk_vid = next(a["path"] for a in demo_assets if "silences" in a["name"])
    clips, stats = build_silence_cut_clips(talk_vid, noise_db=-30.0, min_silence_dur=0.45, punch_in_zoom=True)
    assert stats["removed_seconds"] >= 1.0
    assert len(clips) >= 2
    assert any(c.transform.ken_burns == "punch_in" for c in clips)

    beat_aud = next(a["path"] for a in demo_assets if a["kind"] == "audio")
    beat_info = detect_audio_beats(beat_aud)
    assert 95.0 <= beat_info["bpm"] <= 145.0
    assert beat_info["beat_count"] >= 6

    vids = [a["path"] for a in demo_assets if a["kind"] == "video" and "silences" not in a["name"]]
    b_clips, _ = build_beat_sync_clips(vids, beat_aud, beats_per_cut=2)
    assert len(b_clips) >= 3


def test_captions_srt_and_ass(tmp_path: Path):
    srt = "1\n00:00:00,200 --> 00:00:02,000\nPremiere precision meets CapCut speed\n"
    segs = parse_srt(srt)
    assert len(segs) == 1
    cfg = CaptionConfig(enabled=True, style="hormozi_bold", segments=segs)
    ass_path = tmp_path / "test.ass"
    generate_ass_subtitles(cfg, 720, 1280, ass_path)
    content = ass_path.read_text(encoding="utf-8")
    assert "[Events]" in content
    assert "Dialogue:" in content
    assert "PREMIERE" in content


def test_effects_reframe_speed_chroma_split_title(demo_assets, tmp_path: Path):
    vids = [a["path"] for a in demo_assets if a["kind"] == "video"]
    # Reframe 9:16 blur
    ref_out = tmp_path / "reframe_9x16.mp4"
    reframe_video(vids[0], ref_out, aspect="9:16", mode="blur")
    r_info = probe_media(ref_out)
    assert r_info["width"] == 1080 and r_info["height"] == 1920

    # Speed ramp
    sp_out = tmp_path / "speed.mp4"
    apply_speed_ramp(vids[0], sp_out, factor=2.0, start=0.5, end=2.0)
    assert probe_media(sp_out)["duration"] < probe_media(vids[0])["duration"]

    # Title card + Split screen
    tc_out = tmp_path / "title.mp4"
    render_title_card(tc_out, "TEST TITLE", "Subtitle", duration=1.2, width=640, height=360)
    assert probe_media(tc_out)["has_audio"]

    ss_out = tmp_path / "split.mp4"
    render_split_screen(vids[0], vids[1], ss_out, layout="horizontal", width=640, height=360)
    assert probe_media(ss_out)["width"] == 640

    # Chroma key on synthetic green screen clip
    gs_src = tmp_path / "greenscreen.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "color=c=0x00FF00:s=320x180:r=24:d=1.0", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(gs_src)])
    ck_out = tmp_path / "chroma.mp4"
    apply_chroma_key(gs_src, ck_out, ChromaKeyConfig(enabled=True, color="#00FF00"), width=320, height=180, fps=24)
    assert probe_media(ck_out)["has_video"]


def test_full_timeline_render_and_self_tuning_qc(demo_assets, tmp_path: Path):
    proj = create_project_from_template("viral_short_9x16")
    out = tmp_path / "viral_master.mp4"
    cs = tmp_path / "viral_contact.png"
    res = render_with_self_tuning_qc(proj, out, contact_sheet_path=cs, target_score=90.0, max_passes=2)
    assert Path(res["output_path"]).exists()
    assert cs.exists()
    qc = res["qc_report"]
    assert qc["total_score"] >= 85.0
    assert qc["metrics"]["resolution"] == "720x1280"
    assert res["has_audio"]


def test_autonomous_ai_editor_agent(demo_assets, tmp_path: Path):
    agent = AutonomousVideoEditorAgent()
    out = tmp_path / "agent_trailer.mp4"
    res = agent.edit_from_prompt(
        "Make a 21:9 cinema trailer with teal and orange grade, fadeblack transitions, J-cuts, Hormozi captions, and render",
        available_media=demo_assets,
        auto_render=True,
        output_path=out,
    )
    assert len(res["actions"]) >= 4
    assert res["project"].aspect_ratio == "21:9"
    assert res["project"].global_color.preset == "teal_orange"
    assert res["render"] is not None
    assert Path(res["render"]["output_path"]).exists()
    assert res["render"]["qc_report"]["total_score"] >= 85.0


def test_fastapi_endpoints():
    client = TestClient(app)
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert len(body["catalog"]["templates"]) == 7
    assert len(body["catalog"]["color_presets"]) >= 12

    r_ui = client.get("/")
    assert r_ui.status_code == 200
    assert "VIDEO EDITOR GUY" in r_ui.text

    r_demo = client.post("/api/media/demo-pack")
    assert r_demo.status_code == 200
    assert r_demo.json()["count"] == 5

    r_proj = client.post("/api/projects", json={"template": "youtube_explainer", "name": "API Test Edit"})
    assert r_proj.status_code == 200
    pid = r_proj.json()["project"]["id"]

    r_chat = client.post(
        "/api/agent/chat",
        json={"prompt": "Switch to 9:16 with Kodak 2383 look and CapCut pop captions", "project_id": pid, "auto_render": False},
    )
    assert r_chat.status_code == 200
    assert r_chat.json()["project"]["aspect_ratio"] == "9:16"
    assert r_chat.json()["project"]["global_color"]["preset"] == "kodak_2383"


def test_v2_master_iq_vision_sfx_bgm_and_auto_edit_raw(tmp_path: Path):
    from video_editor_guy.agent.knowledge import is_filler_word, score_hook_strength
    from video_editor_guy.engines.auto_edit_engine import auto_edit_raw_footage, generate_realistic_raw_sample
    from video_editor_guy.engines.sfx_bgm_engine import build_sfx_timeline_track, compose_studio_bgm
    from video_editor_guy.engines.vision_engine import analyze_raw_footage_visuals

    assert is_filler_word("um,") and is_filler_word("Uh...")
    assert not is_filler_word("cinema")
    assert score_hook_strength("Stop wasting 3 hours editing every video!") > score_hook_strength("Hey guys welcome back")

    # SFX + BGM synthesis
    sfx_p = build_sfx_timeline_track([1.2, 2.8], 4.5, tmp_path / "sfx.m4a", style="viral_pop")
    bgm_p = compose_studio_bgm("upbeat_creator", 5.0, tmp_path / "bgm.m4a")
    assert probe_media(sfx_p)["has_audio"] and probe_media(bgm_p)["has_audio"]

    # Raw sample -> Autonomous Auto-Edit Raw -> QC >= 90
    raw_info = generate_realistic_raw_sample(tmp_path / "raw_sample.mp4")
    vis = analyze_raw_footage_visuals(raw_info["path"])
    assert vis["subject_x_norm"] > 0.58  # Locks onto off-center presenter (~0.68)

    out_master = tmp_path / "edited_master.mp4"
    out_comp = tmp_path / "compare.mp4"
    ae = auto_edit_raw_footage(
        raw_info["path"],
        output_path=out_master,
        style="viral_short",
        reframe_strategy="face_track",
        enable_ai_depth=True,
        comparison_output_path=out_comp,
        run_render=True,
    )
    assert out_master.exists() and out_comp.exists()
    assert ae["render"]["qc_report"]["total_score"] >= 90.0
    assert ae["render"]["duration"] < ae["raw_metrics"]["duration"]
    # Verify v3.0 Story Director kinetic callouts, AI depth headline & GPU encoder detection
    from video_editor_guy.engines.timeline_engine import detect_best_h264_encoder

    enc_name, enc_args = detect_best_h264_encoder()
    assert enc_name in {"libx264", "h264_nvenc", "h264_videotoolbox", "h264_qsv"}
    assert "-c:v" in enc_args
    assert any(o.kind == "badge" for o in ae["project"].overlays)
    assert ae["project"].video_clips[0].depth_headline is not None


def test_v31_trendy_captions_broll_and_veg_export_import(demo_assets, tmp_path: Path):
    from video_editor_guy.engines.captions_engine import (
        CAPTION_EFFECTS,
        CAPTION_FONTS,
        CAPTION_STYLES,
        generate_ass_subtitles,
        render_caption_styles_showcase,
    )
    from video_editor_guy.engines.effects_engine import apply_overlays_to_video
    from video_editor_guy.models import OverlayItem

    assert len(CAPTION_STYLES) >= 12
    assert len(CAPTION_FONTS) >= 8
    assert len(CAPTION_EFFECTS) == 6

    # Verify custom font + elastic_zoom + highlight color in generated ASS
    ass_p = tmp_path / "custom.ass"
    cfg = CaptionConfig(
        enabled=True,
        style="editorial_serif",
        font_family="Noto Serif Display",
        animation="elastic_zoom",
        highlight_color="#F43F5E",
        segments=[CaptionSegment(start=0.0, end=2.0, text="Luxury serif captions")],
    )
    generate_ass_subtitles(cfg, 720, 1280, ass_p)
    txt = ass_p.read_text(encoding="utf-8")
    assert "Noto Serif Display" in txt
    assert "\\fscx128" in txt

    # Verify 6-style visual caption showcase + Full-frame V2 B-Roll cutaway render
    vids = [a["path"] for a in demo_assets if a["kind"] == "video"]
    sheet = render_caption_styles_showcase(vids[0], tmp_path / "cap_grid.png", styles=["hormozi_bold", "editorial_serif", "neon_cyber"])
    assert Path(sheet).exists()

    broll_out = tmp_path / "with_broll.mp4"
    apply_overlays_to_video(
        vids[0],
        [OverlayItem(kind="broll", content="Cutaway", source=vids[1], start=0.6, end=2.0, fade_duration=0.2)],
        broll_out,
        width=640,
        height=360,
    )
    assert probe_media(broll_out)["has_video"]

    # Verify portable .veg.json export & import API
    client = TestClient(app)
    h = client.get("/api/health").json()
    assert len(h["catalog"]["caption_fonts"]) >= 8
    assert len(h["catalog"]["caption_effects"]) == 6
    p_id = client.post("/api/projects", json={"name": "Later Edit Test"}).json()["project"]["id"]
    exported = client.get(f"/api/projects/{p_id}/export")
    assert exported.status_code == 200
    reimported = client.post("/api/projects/import", json=exported.json())
    assert reimported.status_code == 200
    assert reimported.json()["project"]["name"] == "Later Edit Test"


def test_v4_broll_inside_tuner_and_upgrader(demo_assets, tmp_path: Path, monkeypatch):
    from video_editor_guy import __version__
    from video_editor_guy.engines import self_tuner_upgrader as stu
    from video_editor_guy.engines.audio_engine import separate_audio_stems
    from video_editor_guy.engines.broll_engine import auto_plan_topic_broll, synthesize_motion_broll_clip
    from video_editor_guy.engines.self_tuner_upgrader import (
        InsideTuner,
        NextVersionUpgrader,
        chief_editor_audit_video,
    )
    from video_editor_guy.engines.vision_engine import detect_matting_backend
    from video_editor_guy.models import CaptionWord

    assert __version__ == "5.0.0"
    monkeypatch.setattr(stu, "TUNER_PROFILE_PATH", tmp_path / "tuner_profile.json")
    monkeypatch.setattr(stu, "TUNER_HISTORY_PATH", tmp_path / "tuner_history.json")
    monkeypatch.setattr(stu, "UPGRADE_MANIFEST_PATH", tmp_path / "upgrade_manifest.json")

    # 1. Live 30fps Procedural Motion B-Roll synthesis + topic planner
    broll_p = synthesize_motion_broll_clip("time_saving", tmp_path / "broll_time.mp4", duration=1.8, width=640, height=360)
    broll_meta = probe_media(broll_p)
    assert broll_meta["has_video"] and broll_meta["duration"] >= 1.5

    words = [
        CaptionWord(start=3.0, end=3.6, word="wasting"),
        CaptionWord(start=3.7, end=4.2, word="hours"),
        CaptionWord(start=9.2, end=9.8, word="broadcast"),
        CaptionWord(start=9.9, end=10.5, word="audio"),
    ]
    planned = auto_plan_topic_broll(words, total_duration=14.0, width=640, height=360)
    assert len(planned) >= 1 and all(o.kind == "broll" and o.source for o in planned)

    # 2. v5.0 Matting backend detector + Audio stem separator
    matting = detect_matting_backend()
    assert matting["backend"] in {"onnx_neural_rvm", "guided_bilateral_v5"}
    vids = [a["path"] for a in demo_assets if a["kind"] == "video"]
    stems = separate_audio_stems(vids[0], tmp_path / "stems")
    assert Path(stems["vocals"]).exists() and Path(stems["instrumental"]).exists()

    # 3. Honest Chief Editor 5-Pillar Auditor + Inside Self-Tuner + Next-Version Upgrader
    audit = chief_editor_audit_video(vids[0], style_label="Unit Test Style", target_duration=probe_media(vids[0])["duration"])
    assert 4.0 <= audit["overall_10"] <= 10.0
    assert set(audit["pillars_10"].keys()) == {"technical", "visual_color", "pacing_layers", "captions", "audio_mix"}

    tuner = InsideTuner()
    tune_res = tuner.tune_from_audits([audit])
    assert tune_res["status"] == "tuned"
    assert tune_res["cycle"] == 1

    upgrader = NextVersionUpgrader()
    manifest = upgrader.inspect_system()
    assert manifest["current_version"] == "5.0.0"
    assert manifest["next_version"] == "6.0.0"
    assert 8.0 <= manifest["system_readiness_10"] <= 10.0
    assert len(manifest["upgrade_roadmap"]) >= 4

    # 4. Verify v5.0 /api/system/* REST endpoints
    client = TestClient(app)
    r_tuner = client.get("/api/system/tuner")
    assert r_tuner.status_code == 200
    assert "profile" in r_tuner.json()

    r_plan = client.get("/api/system/upgrade-plan")
    assert r_plan.status_code == 200
    assert r_plan.json()["next_version"] == "6.0.0"




