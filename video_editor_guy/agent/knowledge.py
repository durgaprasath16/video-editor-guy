"""Masterclass Film, Commercial & Viral Supervising Editor Knowledge Base (Kiran v2.0 — 9.5+ IQ)."""

from __future__ import annotations

import re
from typing import Any

EDITOR_PERSONA = {
    "name": "Kiran v4.0 — Chief Supervising Film Editor & Masterclass Viral Director",
    "experience": "30+ years cutting Hollywood theatrical trailers, Emmy-level documentaries, global commercials, and 1B+ view viral creator masters",
    "philosophy": (
        "Unite Adobe Premiere Pro's cinema precision (Walter Murch's Rule of Six, 30-degree jump-cut rule, "
        "J/L-cut narrative weaving, Lumetri Rec.709 color science, 4-layer Dolby/EBU R128 sound mixing) with CapCut's "
        "retention-engineered viral velocity (0-3s hooks, Whisper base word-by-word captions across 13 trendy styles & 10 fonts, "
        "filler/dead-air elimination, green-screenless AI DSLR bokeh & Text-Behind-Subject, topic-aware V2 B-Roll cutaways, "
        "and an Always-On Inside Self-Tuner & Forensic QC Loop)."
    ),
}

# Walter Murch's Rule of Six (weighted priority on every edit decision)
RULE_OF_SIX = [
    {"rank": 1, "pillar": "Emotion", "weight": "51%", "rule": "Never sacrifice emotional truth for continuity; cut on the exact breath/transient where the audience feels the shift."},
    {"rank": 2, "pillar": "Story", "weight": "23%", "rule": "Every single frame must advance the narrative, open a curiosity loop, or deliver a payoff."},
    {"rank": 3, "pillar": "Rhythm", "weight": "10%", "rule": "Edit like a drummer — match Average Shot Length (ASL) to genre energy, speech cadence, and musical transients."},
    {"rank": 4, "pillar": "Eye-Trace", "weight": "7%", "rule": "Anchor viewer gaze across cuts (face/eyes centered in upper-middle third for 9:16; rule-of-thirds for 16:9)."},
    {"rank": 5, "pillar": "2D Screen Plane", "weight": "5%", "rule": "Respect the 180-degree axis and match directional momentum across wipes/slides/pans."},
    {"rank": 6, "pillar": "3D Continuity", "weight": "4%", "rule": "Cut 2-3 frames into physical action (match-on-action) and obey the 30-degree / >=12% scale-shift rule on jump cuts."},
]

# Mastercraft Cinematic & Viral Editing Laws (Deep Editorial Doctrine)
MASTER_EDITING_DOCTRINE: dict[str, list[str]] = {
    "story_and_retention": [
        "0-3 Second Hook Mandate: Eliminate throat-clearing ('hey guys welcome back'), open immediately on the highest-stakes claim, question, or visual motion within 0.25s.",
        "Pattern-Interrupt Cadence: Reset viewer attention every 2.5-4.0s via a 12-16% punch-in zoom (obeying the 30-degree rule), B-roll cut, lower-third reveal, SFX whoosh/pop, or caption highlight.",
        "Filler-Word & Dead-Air Elimination: Strip all silences > 0.35s and spoken hesitations ('um', 'uh', 'umm', 'uhh', 'er', 'ah') while preserving 70-90ms of natural vocal breath so speech never sounds robotic.",
        "Kuleshov Juxtaposition: Sequence shots so Shot A + Shot B creates a sharper emotional meaning than either shot alone.",
        "Payoff Compression: Cut right after the final emotional punchline — never let an outro linger in silence.",
    ],
    "sound_design_and_mixing": [
        "4-Layer Broadcast Audio Stack: A1 Clean Dialogue (85 Hz HPF + denoise + compression) -> A2 Room Tone/Ambience -> A3 Transition SFX (whooshes leading cuts by 100-140ms, subtle pops on lower-thirds) -> A4 Frequency-Carved & Sidechain-Ducked BGM.",
        "J-Cut & L-Cut Psychology: Lead incoming scene audio by 0.35-0.65s (J-cut) to pull viewer curiosity forward before the visual cut; trail outgoing dialogue 0.30-0.55s (L-cut) to let emotional beats land.",
        "Vocal Pocket Protection: Carve -3.5 dB @ 2.2 kHz and -2.0 dB @ 3.4 kHz out of BGM beds and apply 5.5:1 sidechain ducking under dialogue so voice clarity stays effortless on phone speakers.",
        "True 2-Pass Linear EBU R128 Mastering: Hit -13.0 LUFS for Reels/Shorts, -14.0 LUFS for YouTube, -16.0 LUFS for Cinema/Podcast, and <= -1.0 dBTP brickwall ceiling with zero clipping.",
    ],
    "color_science": [
        "LOG / Flat Raw Footage Rescue: Measure mean luma and contrast std-dev first — lift underexposed raw footage (+0.20 to +0.45 EV), recover flat contrast with S-curve shaping, and protect skin tones (55-70 IRE).",
        "Complementary Color Separation: Push cool teal subtly into shadows while keeping skin tones warm amber so subjects pop cleanly from backgrounds.",
        "Legal Rec.709 Range & Universal Delivery: Always deliver H.264 `yuv420p` progressive with `+faststart` moov atom for instant streaming playback on every mobile/web player.",
    ],
    "framing_and_typography": [
        "Face-Tracked 9:16 Safe Zones: Dynamically pan crop windows with EMA gimbal damping to keep the speaker's face centered, avoiding the bottom 20% and right 15% TikTok/Reels/Shorts UI chrome.",
        "3-Word Viral Caption Chunking: On 9:16 mobile frames, cap lines at 2-3 bold uppercase words scaled to min(width, height) with active word pop animation and heavy black outline for instant readability muted.",
    ],
}

# Genre Pacing, Hook & Technical Standards Matrix
GENRE_PLAYBOOKS: dict[str, dict[str, Any]] = {
    "viral_short": {
        "label": "TikTok / Reels / YouTube Shorts (9:16)",
        "aspect": "9:16",
        "target_asl_sec": (1.4, 2.8),
        "hook_window_sec": 3.0,
        "caption_style": "hormozi_bold",
        "color_preset": "vivid_youtube",
        "bgm_mood": "upbeat_creator",
        "sfx_style": "viral_pop",
        "audio_standard": "reels_shorts",
        "target_lufs": -13.0,
        "transitions": ["zoomin", "smoothleft", "wipeleft"],
        "rules": [
            "Open with immediate visual motion + bold 2-3 word animated caption within 0.25s (zero slow fades).",
            "Remove silences > 0.38s and filler words ('um/uh'), alternating 1.12x punch-in zooms on emphasis cuts.",
            "Layer subtle transition whooshes/pops + vocal-pocket-carved upbeat BGM ducked under voice.",
            "Add retention progress bar, keep captions in safe zone, and master to -13.0 LUFS / -1.0 dBTP.",
        ],
    },
    "youtube_pro": {
        "label": "YouTube Pro Explainer / Creator Video (16:9)",
        "aspect": "16:9",
        "target_asl_sec": (3.0, 5.5),
        "hook_window_sec": 5.0,
        "caption_style": "capcut_pop",
        "color_preset": "vivid_youtube",
        "bgm_mood": "upbeat_creator",
        "sfx_style": "clean_whoosh",
        "audio_standard": "youtube",
        "target_lufs": -14.0,
        "transitions": ["smoothleft", "dissolve", "fade"],
        "rules": [
            "Strip dead air & filler words while keeping natural 100ms breath padding for authentic conversational flow.",
            "Use J-cuts (0.4s audio lead) between A-roll and B-roll plus a clean 3.2s lower-third speaker card.",
            "Carve 2.2 kHz (-3.5 dB) out of background music and sidechain-duck under dialogue.",
            "Master strictly to -14.0 LUFS / -1.0 dBTP (YouTube loudness normalization sweet spot).",
        ],
    },
    "cinema_trailer": {
        "label": "Cinematic Trailer / Film Sequence (21:9 or 16:9)",
        "aspect": "21:9",
        "target_asl_sec": (1.2, 3.0),
        "hook_window_sec": 2.5,
        "caption_style": "cinema_sub",
        "color_preset": "teal_orange",
        "bgm_mood": "cinematic_epic",
        "sfx_style": "cinema_hit",
        "audio_standard": "cinema",
        "target_lufs": -16.0,
        "transitions": ["fadeblack", "dissolve", "fade"],
        "rules": [
            "Build 3-act accelerating rhythm: slow establishing shots (3s) -> rising tension (1.8s) -> rapid climax montage (0.8s).",
            "Grade with Hollywood Teal & Orange or Kodak 2383 film print, subtle vignette, and cinematic hits/risers.",
            "Use dramatic dip-to-black (`fadeblack`) transitions to punctuate title cards.",
            "Preserve wide dynamic range (LRA 10-12 LU) at -16.0 LUFS / -1.5 dBTP.",
        ],
    },
    "beat_sync": {
        "label": "Beat-Sync Music Edit / Promo Montage",
        "aspect": "9:16",
        "target_asl_sec": (0.8, 1.8),
        "hook_window_sec": 1.5,
        "caption_style": "neon_glow",
        "color_preset": "cyberpunk_neon",
        "bgm_mood": "cyber_drive",
        "sfx_style": "cinema_hit",
        "audio_standard": "reels_shorts",
        "target_lufs": -13.0,
        "transitions": ["zoomin", "radial", "smoothright"],
        "rules": [
            "Detect spectral-flux kick/snare transients and lock every video cut precisely onto downbeats.",
            "Alternate Ken Burns zoom-in / pan directions across consecutive beats to create kinetic flow.",
            "Use brief 0.20-0.28s zoom/whip transitions so rhythm never feels sluggish.",
        ],
    },
    "podcast_clip": {
        "label": "Podcast Highlight Clip (9:16 / 1:1)",
        "aspect": "9:16",
        "target_asl_sec": (2.5, 5.0),
        "hook_window_sec": 2.0,
        "caption_style": "mrbeast_impact",
        "color_preset": "warm_golden",
        "bgm_mood": "lofi_podcast",
        "sfx_style": "viral_pop",
        "audio_standard": "podcast_video",
        "target_lufs": -16.0,
        "transitions": ["dissolve", "fade"],
        "rules": [
            "Use face-tracked or blurred-background vertical framing to keep speakers clear in 9:16.",
            "Enable vocal denoise/HPF at 85 Hz, strip silences & filler words, and master to -16.0 LUFS / -1.0 dBTP.",
            "Pair punchy word-by-word animated captions with an episode lower-third badge.",
        ],
    },
}

# --- Paper-Edit & Transcript Intelligence (Filler Detection + Viral Hook Scoring) ---
FILLER_TOKENS: set[str] = {
    "um",
    "umm",
    "ummm",
    "uh",
    "uhh",
    "uhhh",
    "er",
    "err",
    "ah",
    "ahh",
    "hmm",
    "hmmm",
    "erm",
}

HOOK_POWER_WORDS: set[str] = {
    "stop",
    "secret",
    "mistake",
    "never",
    "free",
    "instant",
    "insane",
    "pro",
    "truth",
    "why",
    "how",
    "watch",
    "wait",
    "finally",
    "best",
    "fastest",
    "zero",
    "hack",
    "transform",
    "master",
    "future",
    "viral",
    "billion",
    "million",
    "10x",
    "100%",
}


def is_filler_word(word: str) -> bool:
    cleaned = re.sub(r"[^a-zA-Z]", "", word).lower()
    return cleaned in FILLER_TOKENS


def score_hook_strength(text: str) -> float:
    """Score a transcript sentence (0-100) for viral hook strength based on retention psychology."""
    t = text.strip()
    if not t:
        return 0.0
    words = [re.sub(r"[^a-zA-Z0-9%]", "", w).lower() for w in t.split() if w.strip()]
    if not words:
        return 0.0

    score = 45.0
    # Questions and exclamations open curiosity loops / signal energy
    if "?" in t:
        score += 16.0
    if "!" in t:
        score += 10.0
    # Numbers/stats boost perceived specificity
    if any(any(ch.isdigit() for ch in w) for w in words):
        score += 12.0
    # Direct second-person address ('you', 'your') grabs attention
    if any(w in {"you", "your", "youre"} for w in words):
        score += 8.0
    # Power words
    hits = sum(1 for w in words if w in HOOK_POWER_WORDS)
    score += min(24.0, hits * 8.0)
    # Penalize weak throat-clearing intros
    low = t.lower()
    if any(low.startswith(p) for p in ("hey guys", "so today", "hi everyone", "welcome back", "um ", "uh ")):
        score -= 18.0
    # Sweet-spot concise punch (5-14 words)
    if 4 <= len(words) <= 15:
        score += 6.0
    return round(max(0.0, min(100.0, score)), 1)


def diagnose_timeline_editorial_health(project_dict: dict[str, Any]) -> list[dict[str, str]]:
    """Evaluate a TimelineProject against Kiran v2.0 Masterclass editorial rules."""
    tips: list[dict[str, str]] = []
    clips = project_dict.get("video_clips", [])
    aspect = project_dict.get("aspect_ratio", "16:9")
    captions = project_dict.get("captions", {})
    color = project_dict.get("global_color", {})
    audio_master = project_dict.get("audio_master", {})
    audio_tracks = project_dict.get("audio_tracks", [])

    if not clips:
        tips.append({"severity": "high", "title": "Empty Timeline", "advice": "Upload raw footage or click Demo Pack / Auto-Edit Raw to begin."})
        return tips

    total_dur = sum(float(c.get("duration") or 3.0) for c in clips)
    asl = total_dur / max(1, len(clips))

    if aspect == "9:16":
        if not captions.get("enabled"):
            tips.append(
                {
                    "severity": "high",
                    "title": "Enable Viral Captions",
                    "advice": "80%+ of vertical mobile viewers watch muted first — enable Hormozi or CapCut Pop word-by-word captions.",
                }
            )
        if asl > 3.8:
            tips.append(
                {
                    "severity": "medium",
                    "title": "Tighten Vertical Pacing",
                    "advice": f"Average shot length is {asl:.1f}s. Run Auto-Edit Raw or Silence Cut to hit 1.8-2.8s retention ASL.",
                }
            )

    if color.get("preset", "none") == "none" and abs(color.get("contrast", 1.0) - 1.0) < 0.02:
        tips.append(
            {
                "severity": "low",
                "title": "Uncolored Raw Footage",
                "advice": "Apply a Lumetri LUT preset (Vivid YouTube, Teal & Orange, or Kodak 2383) for immediate visual polish.",
            }
        )

    if not audio_tracks:
        tips.append(
            {
                "severity": "low",
                "title": "No Sound Design / BGM Layer",
                "advice": "Add vocal-pocket-carved BGM or transition SFX (or click Auto-Edit Raw) to complete the 4-layer sound stack.",
            }
        )

    if not audio_master.get("normalize_lufs", True):
        tips.append(
            {
                "severity": "medium",
                "title": "Enable EBU R128 Loudness Mastering",
                "advice": "Turn on 2-pass linear loudness mastering so dialogue hits platform LUFS specs without clipping.",
            }
        )

    if not tips:
        tips.append(
            {
                "severity": "ok",
                "title": "Master Broadcast & Viral Ready",
                "advice": f"Timeline meets Kiran v2.0 Master benchmarks ({len(clips)} clips, {asl:.1f}s ASL, graded, sound-designed & EBU R128 mastered).",
            }
        )
    return tips
