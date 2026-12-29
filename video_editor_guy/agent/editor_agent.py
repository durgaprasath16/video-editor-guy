"""Autonomous AI Video Editor Agent: Translates natural-language creative briefs into full Premiere+CapCut timeline edits & QC-tuned renders."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..config import ASPECT_PRESETS, AUDIO_STANDARDS, DATA_DIR, RENDER_DIR, TRANSITIONS
from ..engines.auto_edit_engine import auto_edit_raw_footage
from ..engines.captions_engine import CAPTION_STYLES, auto_transcribe_to_captions, split_segment_words
from ..engines.color_engine import COLOR_PRESETS
from ..engines.qc_engine import render_with_self_tuning_qc
from ..engines.sfx_bgm_engine import compose_studio_bgm
from ..engines.smart_cuts_engine import build_beat_sync_clips, build_silence_cut_clips
from ..engines.templates_engine import TEMPLATES, create_project_from_template, ensure_demo_media_pack
from ..media_utils import probe_media
from ..models import (
    AudioTrackItem,
    CaptionSegment,
    OverlayItem,
    TimelineProject,
    TransformConfig,
    VideoClip,
)
from .knowledge import EDITOR_PERSONA, GENRE_PLAYBOOKS, diagnose_timeline_editorial_health


class AutonomousVideoEditorAgent:
    """High-skill AI Video Editor Agent (v2.0) with full NLE timeline control, Whisper Paper-Edit, Face Tracking & Masterclass IQ."""

    def __init__(self) -> None:
        self.persona = EDITOR_PERSONA

    def _detect_aspect(self, text: str) -> str | None:
        t = text.lower()
        if any(k in t for k in ("9:16", "vertical", "reel", "reels", "short", "shorts", "tiktok", "portrait")):
            return "9:16"
        if any(k in t for k in ("21:9", "anamorphic", "cinemascope", "ultrawide")):
            return "21:9"
        if any(k in t for k in ("4:5", "instagram feed", "insta portrait")):
            return "4:5"
        if any(k in t for k in ("1:1", "square")):
            return "1:1"
        if any(k in t for k in ("16:9", "youtube", "landscape", "widescreen", "horizontal")):
            return "16:9"
        return None

    def _detect_color_preset(self, text: str) -> str | None:
        t = text.lower()
        aliases = {
            "teal_orange": ["teal", "orange", "blockbuster", "hollywood", "cinematic"],
            "kodak_2383": ["kodak", "2383", "film print", "filmic"],
            "fuji_eterna": ["fuji", "eterna"],
            "moody_cinema": ["moody", "dark cinema", "dramatic", "thriller"],
            "cyberpunk_neon": ["cyberpunk", "neon", "sci-fi", "futuristic"],
            "noir_bw": ["noir", "black and white", "b&w", "monochrome", "bw"],
            "warm_golden": ["golden", "warm", "sunset", "festive", "tamil"],
            "vivid_youtube": ["vivid", "bright", "youtube look", "punchy", "clean pop"],
            "pastel_vlog": ["pastel", "soft vlog", "aesthetic", "dreamy"],
            "vintage_8mm": ["vintage", "retro", "8mm", "nostalgic", "sepia"],
            "bleach_bypass": ["bleach", "gritty", "action"],
            "clean_rec709": ["rec709", "rec.709", "broadcast", "neutral"],
        }
        for preset_key, kws in aliases.items():
            if preset_key in t or any(k in t for k in kws):
                return preset_key
        for k in COLOR_PRESETS:
            if k.replace("_", " ") in t:
                return k
        return None

    def _detect_caption_style(self, text: str) -> str | None:
        t = text.lower()
        aliases = {
            "hormozi_bold": ["hormozi", "bold yellow", "viral caption"],
            "capcut_pop": ["capcut", "pop caption", "bounce"],
            "mrbeast_impact": ["mrbeast", "mr beast", "impact"],
            "ali_abdaal_pill": ["ali abdaal", "abdaal", "glass pill", "studio pill"],
            "box_word_pop": ["tiktok box", "highlight box", "box word", "lime box"],
            "neon_cyber": ["neon cyber", "cyber caption", "cyber glow", "pink glow"],
            "neon_glow": ["neon caption", "glow caption", "amber glow"],
            "editorial_serif": ["editorial", "luxury serif", "serif caption", "fashion"],
            "typewriter_mono": ["typewriter", "mono caption", "code caption", "tech mono"],
            "fire_punch": ["fire punch", "fire caption", "orange pop"],
            "karaoke_gold": ["karaoke", "gold caption"],
            "minimal_clean": ["minimal caption", "clean caption", "apple"],
            "cinema_sub": ["cinema sub", "movie sub", "film sub", "theatrical sub"],
        }
        for style_key, kws in aliases.items():
            if style_key in t or any(k in t for k in kws):
                return style_key
        if any(k in t for k in ("caption", "subtitle", "subtitles", "lyrics")):
            return "hormozi_bold"
        return None

    def _detect_caption_font(self, text: str) -> str | None:
        t = text.lower()
        font_map = {
            "Ubuntu": ["ubuntu"],
            "Lato": ["lato"],
            "Roboto": ["roboto"],
            "Noto Serif Display": ["serif display", "editorial serif", "luxury font"],
            "Liberation Serif": ["liberation serif", "cinema font", "serif font"],
            "DejaVu Sans Mono": ["mono", "monospace", "typewriter font", "code font"],
            "Noto Sans": ["noto", "tamil font", "hindi font"],
            "DejaVu Sans": ["dejavu"],
        }
        for fam, kws in font_map.items():
            if any(k in t for k in kws):
                return fam
        return None

    def _detect_caption_effect(self, text: str) -> str | None:
        t = text.lower()
        if "elastic" in t or "spring" in t:
            return "elastic_zoom"
        if "glow" in t or "neon" in t:
            return "glow_pulse"
        if "slide" in t or "rise" in t:
            return "slide_rise"
        if "karaoke" in t or "sweep" in t:
            return "karaoke_fill"
        if "bounce" in t or "pop" in t:
            return "pop_bounce"
        return None

    def _detect_transition(self, text: str) -> str | None:
        t = text.lower()
        for tr in TRANSITIONS:
            if tr in t:
                return tr
        mapping = {
            "zoom": "zoomin",
            "whip": "smoothleft",
            "slide": "slideleft",
            "wipe": "wipeleft",
            "dip to black": "fadeblack",
            "fade to black": "fadeblack",
            "flash": "fadewhite",
            "crossfade": "dissolve",
            "dissolve": "dissolve",
            "blur transition": "hblur",
            "pixel": "pixelize",
            "circle": "circleopen",
        }
        for k, v in mapping.items():
            if k in t:
                return v
        return None

    def _detect_template(self, text: str) -> str | None:
        t = text.lower()
        if any(k in t for k in ("trailer", "cinema trailer", "movie trailer")):
            return "cinematic_trailer"
        if any(k in t for k in ("beat sync", "beat-sync", "music montage", "music video")):
            return "beat_sync_montage"
        if any(k in t for k in ("podcast", "interview clip")):
            return "podcast_clip"
        if any(k in t for k in ("product", "commercial", "luxury ad")):
            return "product_showcase"
        if any(k in t for k in ("noir", "documentary")):
            return "noir_documentary"
        if any(k in t for k in ("explainer", "tutorial", "youtube video")):
            return "youtube_explainer"
        if any(k in t for k in ("viral", "tiktok", "reel", "short")):
            return "viral_short_9x16"
        return None

    def edit_from_prompt(
        self,
        prompt: str,
        project: TimelineProject | None = None,
        available_media: list[dict[str, Any]] | None = None,
        auto_render: bool = False,
        output_path: str | Path | None = None,
    ) -> dict[str, Any]:
        """Interpret natural language prompt, apply Premiere+CapCut v2.0 operations, explain editorial rationale, and optionally render+QC."""
        p_low = prompt.lower().strip()
        actions: list[str] = []
        editorial_notes: list[str] = []

        # 0. Autonomous One-Click Raw-Footage-to-Master Mode (Whisper + Filler Cut + Face Track + SFX + BGM + Grade + QC)
        if any(k in p_low for k in ("auto edit", "auto-edit", "from raw", "raw footage", "remove filler", "face track")):
            raw_src = None
            if project and project.video_clips:
                for c in project.video_clips:
                    if c.clip_type == "video" and Path(c.source).exists():
                        raw_src = c.source
                        break
            if not raw_src and available_media:
                for m in available_media:
                    if m.get("kind") == "video" and Path(m["path"]).exists():
                        raw_src = m["path"]
                        if "raw" in m.get("name", "").lower():
                            break
            if raw_src:
                style = "viral_short"
                if "youtube" in p_low or "16:9" in p_low:
                    style = "youtube_pro"
                elif "cinema" in p_low or "trailer" in p_low or "21:9" in p_low:
                    style = "cinema_trailer"
                elif "podcast" in p_low:
                    style = "podcast_clip"
                should_render = auto_render or any(k in p_low for k in ("render", "export", "master"))
                ae = auto_edit_raw_footage(
                    raw_src,
                    output_path=output_path,
                    style=style,
                    reframe_strategy="face_track" if "face track" in p_low else "auto",
                    run_render=should_render,
                )
                proj_out: TimelineProject = ae["project"]
                if project:
                    proj_out.id = project.id
                health = diagnose_timeline_editorial_health(proj_out.model_dump())
                summary = (
                    f"**{self.persona['name']}** executed Autonomous Raw-to-Master Pipeline ({len(ae['director_log'])} steps):\n"
                    + "\n".join(f"- {a}" for a in ae["director_log"])
                )
                return {
                    "agent": self.persona["name"],
                    "summary": summary,
                    "actions": ae["director_log"],
                    "editorial_notes": GENRE_PLAYBOOKS.get(style, GENRE_PLAYBOOKS["viral_short"])["rules"][:2],
                    "editorial_health": health,
                    "project": proj_out,
                    "render": ae["render"],
                }

        # Ensure we have a working project (seed with demo media if empty and user asks to create/edit)
        if project is None:
            tpl = self._detect_template(prompt) or "viral_short_9x16"
            media_paths = [m["path"] for m in (available_media or []) if m.get("kind") == "video"]
            music_path = next((m["path"] for m in (available_media or []) if m.get("kind") == "audio"), None)
            project = create_project_from_template(tpl, media_paths=media_paths or None, music_path=music_path)
            actions.append(f"Initialized project using '{TEMPLATES[tpl]['name']}' architecture.")
        elif not project.video_clips:
            demo = ensure_demo_media_pack()
            vids = [m["path"] for m in (available_media or demo) if m.get("kind") == "video" and "silences" not in m.get("name", "")]
            for idx, vp in enumerate(vids[:3]):
                info = probe_media(vp)
                project.video_clips.append(
                    VideoClip(
                        name=Path(vp).stem,
                        source=vp,
                        trim_start=0.0,
                        trim_end=min(3.0, info["duration"]),
                        duration=min(3.0, info["duration"]),
                        transition_in="smoothleft" if idx > 0 else "none",
                        transition_duration=0.35,
                    )
                )
            actions.append(f"Loaded {len(project.video_clips)} clips onto V1 timeline.")

        # 1. Template switch if explicitly requested ("template", "rebuild as", "turn into")
        if any(k in p_low for k in ("template", "rebuild", "make a ", "create a ", "turn into", "style like")):
            tpl = self._detect_template(prompt)
            if tpl:
                existing_vids = [c.source for c in project.video_clips if c.clip_type == "video" and Path(c.source).exists()]
                existing_mus = next((a.source for a in project.audio_tracks if a.role == "music" and Path(a.source).exists()), None)
                new_proj = create_project_from_template(
                    tpl,
                    media_paths=existing_vids or None,
                    music_path=existing_mus,
                    project_name=project.name,
                )
                new_proj.id = project.id
                project = new_proj
                actions.append(f"Applied '{TEMPLATES[tpl]['name']}' blueprint ({project.aspect_ratio}, {project.global_color.preset} LUT, {project.captions.style} captions).")

        # 2. Aspect Ratio & Smart Reframing
        aspect = self._detect_aspect(prompt)
        if aspect:
            project.aspect_ratio = aspect
            if aspect == "9:16":
                project.width, project.height = 720, 1280
                project.audio_master.standard = "reels_shorts"
                project.audio_master.target_lufs = -13.0
                editorial_notes.append(GENRE_PLAYBOOKS["viral_short"]["rules"][0])
            elif aspect == "16:9":
                project.width, project.height = 1280, 720
                project.audio_master.standard = "youtube"
                project.audio_master.target_lufs = -14.0
            elif aspect == "21:9":
                project.width, project.height = 1280, 540
                project.audio_master.standard = "cinema"
                project.audio_master.target_lufs = -16.0
            else:
                w, h, _ = ASPECT_PRESETS[aspect]
                project.width, project.height = w, h

            if "blur" in p_low:
                project.reframe_mode = "blur"
            elif "pad" in p_low or "letterbox" in p_low:
                project.reframe_mode = "pad"
            else:
                project.reframe_mode = "crop"
            actions.append(f"Reframed canvas to {aspect} ({project.width}x{project.height}, mode='{project.reframe_mode}').")

        # 3. Auto Silence Removal (CapCut Dead-Air Killer)
        if any(k in p_low for k in ("silence", "dead air", "jump cut", "jump-cut", "cut pause", "remove pause")):
            # Pick first video clip (prefer talking-head clip if in library)
            target_src = None
            for c in project.video_clips:
                if c.clip_type == "video" and Path(c.source).exists():
                    target_src = c.source
                    if "silence" in Path(c.source).name.lower():
                        break
            if available_media:
                for m in available_media:
                    if m.get("kind") == "video" and "silence" in m.get("name", "").lower():
                        target_src = m["path"]
                        break
            if target_src:
                punch = "no zoom" not in p_low
                cut_clips, stats = build_silence_cut_clips(target_src, punch_in_zoom=punch)
                if cut_clips:
                    project.video_clips = cut_clips
                    actions.append(
                        f"Auto-Silence Cut removed {stats['removed_seconds']:.2f}s of dead air -> {len(cut_clips)} tight jump-cuts"
                        + (" with alternating 1.12x punch-in zooms." if punch else ".")
                    )
                    editorial_notes.append("Alternating 12% punch-in zooms mask jump-cut seams and reset viewer eye-trace every beat.")

        # 4. Beat-Sync Auto-Editor
        if any(k in p_low for k in ("beat sync", "beat-sync", "sync to beat", "sync to music", "on the beat")):
            music_src = next((a.source for a in project.audio_tracks if Path(a.source).exists()), None)
            if not music_src and available_media:
                music_src = next((m["path"] for m in available_media if m.get("kind") == "audio"), None)
            if not music_src:
                demo = ensure_demo_media_pack()
                music_src = next((m["path"] for m in demo if m.get("kind") == "audio"), None)
            vid_sources = [c.source for c in project.video_clips if c.clip_type == "video" and Path(c.source).exists()]
            if music_src and vid_sources:
                beat_clips, b_info = build_beat_sync_clips(vid_sources, music_src, beats_per_cut=2, transition="zoomin")
                if beat_clips:
                    project.video_clips = beat_clips
                    project.beat_markers = b_info["beats"]
                    if not any(a.source == music_src for a in project.audio_tracks):
                        project.audio_tracks.append(
                            AudioTrackItem(name=Path(music_src).name, role="music", source=music_src, volume=0.35, loop=True)
                        )
                    actions.append(
                        f"Beat-Sync Engine detected {b_info['bpm']} BPM ({b_info['beat_count']} beats) and locked {len(beat_clips)} cuts onto rhythm transients."
                    )
                    editorial_notes.append(GENRE_PLAYBOOKS["beat_sync"]["rules"][0])

        # 5. Color Grading & Lumetri Controls
        color_preset = self._detect_color_preset(prompt)
        if color_preset:
            project.global_color.preset = color_preset
            actions.append(f"Applied Lumetri Color Grade preset '{COLOR_PRESETS[color_preset]['label']}'.")
        if "vignette" in p_low:
            project.global_color.vignette = 0.45
            actions.append("Added cinematic lens vignette (0.45).")
        if "grain" in p_low or "film grain" in p_low:
            project.global_color.grain = 0.35
            actions.append("Added organic 35mm film grain (0.35).")
        if "sharpen" in p_low or "crisp" in p_low:
            project.global_color.sharpen = 0.65
            actions.append("Applied Lumetri Creative sharpening (0.65).")
        if "brighter" in p_low or "brighten" in p_low:
            project.global_color.exposure = min(1.0, project.global_color.exposure + 0.25)
            actions.append("Lifted global exposure (+0.25 EV).")
        if "darker" in p_low or "moodier" in p_low:
            project.global_color.exposure = max(-0.8, project.global_color.exposure - 0.20)
            actions.append("Lowered global exposure (-0.20 EV) for moodier contrast.")

        # 6. Transitions & J/L Cuts
        trans = self._detect_transition(prompt)
        if trans and len(project.video_clips) > 1:
            for c in project.video_clips[1:]:
                c.transition_in = trans
                c.transition_duration = 0.35
            actions.append(f"Applied '{trans}' transition (0.35s) across all {len(project.video_clips) - 1} cut boundaries.")

        if any(k in p_low for k in ("j-cut", "j cut", "l-cut", "l cut")):
            for c in project.video_clips[1:]:
                c.audio.j_cut_offset = 0.45
                c.audio.l_cut_offset = 0.35
            actions.append("Enabled Premiere Pro J/L Cut audio overlap (0.45s lead / 0.35s trail) across scene boundaries.")
            editorial_notes.append("J-cuts let the incoming scene's audio pull the viewer's brain forward 0.45s before the visual cut.")

        # 7. Speed / Slow-Mo / Fast-Forward
        m_speed = re.search(r"(\d(?:\.\d+)?)\s*x\b", p_low)
        if m_speed:
            spd = max(0.25, min(4.0, float(m_speed.group(1))))
            for c in project.video_clips:
                if c.clip_type == "video":
                    c.speed = spd
            actions.append(f"Set timeline clip playback speed to {spd:.2f}x with pitch-preserved atempo audio.")
        elif "slow mo" in p_low or "slow-mo" in p_low or "slow motion" in p_low:
            for c in project.video_clips:
                if c.clip_type == "video":
                    c.speed = 0.65
            actions.append("Applied 0.65x cinematic slow-motion speed remap.")
        elif "fast" in p_low and "pace" in p_low:
            for c in project.video_clips:
                if c.clip_type == "video":
                    c.speed = 1.25
            actions.append("Accelerated clip pacing to 1.25x high-retention velocity.")

        # 8. Ken Burns / Keyframe Zoom Motion
        if any(k in p_low for k in ("ken burns", "zoom in", "push in", "dynamic zoom", "punch in")):
            mode = "punch_in" if "punch" in p_low else "zoom_in"
            for idx, c in enumerate(project.video_clips):
                if c.clip_type == "video":
                    c.transform = TransformConfig(
                        ken_burns=mode if idx % 2 == 0 else "zoom_out",  # type: ignore[arg-type]
                        ken_burns_amount=0.12,
                    )
            actions.append(f"Applied smooth keyframed '{mode}' camera motion across V1 clips.")

        # 9. CapCut Trendy Captions (13 styles, custom fonts, colors & kinetic effects)
        cap_style = self._detect_caption_style(prompt)
        cap_font = self._detect_caption_font(prompt)
        cap_fx = self._detect_caption_effect(prompt)
        if cap_style or cap_font or cap_fx:
            project.captions.enabled = True
            if cap_style:
                project.captions.style = cap_style  # type: ignore[arg-type]
            if cap_font:
                project.captions.font_family = cap_font
            if cap_fx:
                project.captions.animation = cap_fx  # type: ignore[arg-type]
            hex_match = re.search(r"#([0-9a-fA-F]{6})\b", prompt)
            if hex_match:
                project.captions.highlight_color = f"#{hex_match.group(1).upper()}"
            quoted = re.findall(r"[\"']([^\"']{6,200})[\"']", prompt)
            if quoted:
                total_d = sum(float(c.duration or 3.0) for c in project.video_clips) or 6.0
                segs = auto_transcribe_to_captions(
                    project.video_clips[0].source if Path(project.video_clips[0].source).exists() else "",
                    fallback_script=" ".join(quoted),
                ) if project.video_clips and Path(project.video_clips[0].source).exists() else []
                if not segs:
                    seg = CaptionSegment(start=0.2, end=max(1.5, total_d - 0.2), text=" ".join(quoted))
                    seg.words = split_segment_words(seg)
                    segs = [seg]
                project.captions.segments = segs
            elif not project.captions.segments:
                default_segs = [
                    CaptionSegment(start=0.3, end=2.4, text="Watch how fast pro editing gets"),
                    CaptionSegment(start=2.5, end=5.0, text="Premiere precision meets CapCut speed"),
                    CaptionSegment(start=5.1, end=7.5, text="Built with VIDEO EDITOR GUY"),
                ]
                for s in default_segs:
                    s.words = split_segment_words(s)
                project.captions.segments = default_segs
            actions.append(
                f"Configured trendy captions (style='{project.captions.style}', font='{project.captions.font_family or 'preset'}', effect='{project.captions.animation or 'preset'}')."
            )
        elif "no caption" in p_low or "remove caption" in p_low or "hide caption" in p_low:
            project.captions.enabled = False
            actions.append("Disabled burned-in captions.")

        # 9b. Full-Frame B-Roll Cutaway on V2 (speaker A1 audio continues seamlessly underneath)
        if any(k in p_low for k in ("b-roll", "broll", "b roll", "cutaway")):
            broll_src = None
            main_sources = {c.source for c in project.video_clips}
            if available_media:
                for m in available_media:
                    if m.get("kind") in {"video", "image"} and m["path"] not in main_sources and Path(m["path"]).exists():
                        broll_src = m["path"]
                        break
            if not broll_src:
                demo = ensure_demo_media_pack()
                broll_src = next((a["path"] for a in demo if a["kind"] == "video" and "scene_02" in a["name"]), demo[0]["path"])
            m_win = re.search(r"(\d+(?:\.\d+)?)\s*s?\s*(?:to|-)\s*(\d+(?:\.\d+)?)\s*s?", p_low)
            b_st = float(m_win.group(1)) if m_win else 2.5
            b_en = float(m_win.group(2)) if m_win else 5.5
            project.overlays.append(
                OverlayItem(
                    kind="broll",
                    content=Path(broll_src).stem,
                    source=broll_src,
                    start=b_st,
                    end=max(b_st + 0.8, b_en),
                    fade_duration=0.25,
                )
            )
            actions.append(f"Added full-frame V2 B-Roll cutaway '{Path(broll_src).name}' ({b_st:.1f}s - {max(b_st + 0.8, b_en):.1f}s) over continuous A1 dialogue.")
            editorial_notes.append("Full-frame B-roll cutaways reset visual attention while keeping the speaker's narrative audio uninterrupted.")

        # 10. Lower-Third, Title Intro & Retention Progress Bar
        if "title card" in p_low or "intro card" in p_low:
            quoted = re.findall(r"[\"']([^\"']{2,80})[\"']", prompt)
            title_txt = quoted[0] if quoted else project.name
            project.video_clips.insert(
                0,
                VideoClip(
                    name="Title Intro",
                    source="title:intro",
                    clip_type="title_card",
                    duration=2.2,
                    title_text=title_txt,
                    subtitle_text="VIDEO EDITOR GUY STUDIO",
                    accent_color="#F59E0B",
                ),
            )
            actions.append(f"Inserted 2.2s animated cinema title card '{title_txt}' at 00:00:00.")

        if "lower third" in p_low or "lower-third" in p_low:
            quoted = re.findall(r"[\"']([^\"']{2,80})[\"']", prompt)
            lt_title = quoted[0] if quoted else "VIDEO EDITOR GUY"
            lt_sub = quoted[1] if len(quoted) > 1 else "PRO AI NLE STUDIO"
            project.overlays.append(
                OverlayItem(kind="lower_third", content=lt_title, subtext=lt_sub, start=0.5, end=4.0, position="bottom-left")
            )
            actions.append(f"Added broadcast lower-third '{lt_title}' (0.5s – 4.0s).")

        if "progress bar" in p_low:
            if not any(o.kind == "progress_bar" for o in project.overlays):
                project.overlays.append(OverlayItem(kind="progress_bar", start=0.0, end=60.0, accent_color="#F59E0B"))
                actions.append("Added CapCut retention progress bar along the bottom edge.")

        # 11. Audio Mastering Standards
        if any(k in p_low for k in ("loudness", "master audio", "ebu", "lufs", "duck")):
            project.audio_master.normalize_lufs = True
            project.audio_master.auto_duck_music = True
            std = project.audio_master.standard
            spec = AUDIO_STANDARDS.get(std, AUDIO_STANDARDS["youtube"])
            project.audio_master.target_lufs = spec["lufs"]
            actions.append(f"Configured 2-pass linear EBU R128 mastering ({spec['lufs']} LUFS, {spec['true_peak']} dBTP) + vocal-pocket music ducking.")

        if not actions:
            # General editorial polish command
            project.global_color.preset = project.global_color.preset if project.global_color.preset != "none" else "vivid_youtube"
            project.audio_master.normalize_lufs = True
            if len(project.video_clips) > 1:
                for c in project.video_clips[1:]:
                    if c.transition_in == "none":
                        c.transition_in = "smoothleft"
            actions.append("Applied Kiran's Pro Polish Pass: Vivid color balance, smooth transitions, and EBU R128 audio mastering.")

        health = diagnose_timeline_editorial_health(project.model_dump())

        render_info = None
        should_render = auto_render or any(k in p_low for k in ("render", "export", "build video", "produce"))
        if should_render and project.video_clips:
            out_file = Path(output_path) if output_path else RENDER_DIR / f"{project.id}_agent_master.mp4"
            cs_file = out_file.with_suffix(".contact.png")
            render_info = render_with_self_tuning_qc(project, out_file, contact_sheet_path=cs_file)
            project.last_render_path = render_info["output_path"]
            project.last_qc_report = render_info["qc_report"]
            actions.append(
                f"Rendered & Self-Tuned Master MP4 -> QC Score {render_info['qc_report']['total_score']}/100 (Grade {render_info['qc_report']['grade']})."
            )

        summary = (
            f"**{self.persona['name']}** executed {len(actions)} editorial action(s):\n"
            + "\n".join(f"- {a}" for a in actions)
        )
        if editorial_notes:
            summary += "\n\n**Director's Rationale:** " + " ".join(editorial_notes)

        return {
            "agent": self.persona["name"],
            "summary": summary,
            "actions": actions,
            "editorial_notes": editorial_notes,
            "editorial_health": health,
            "project": project,
            "render": render_info,
        }
