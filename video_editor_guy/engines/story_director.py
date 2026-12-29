"""Kiran v3.0 Multimodal Story & Retention Director: Hook-First Reassembly, Kinetic Stat Callouts & Depth Headlines."""

from __future__ import annotations

import re
from typing import Any

from ..agent.knowledge import HOOK_POWER_WORDS, score_hook_strength
from ..models import CaptionWord, OverlayItem

NUMBER_WORDS = {
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
    "hundred": "100",
    "thousand": "1K",
    "million": "1M",
    "billion": "1B",
}


def extract_kinetic_callouts(
    remapped_words: list[CaptionWord],
    total_duration: float,
    max_callouts: int = 2,
) -> list[OverlayItem]:
    """Scan post-cut transcript words for high-impact numbers, stats, or power claims and emit timed V2 Kinetic Badges."""
    if not remapped_words:
        return []

    callouts: list[OverlayItem] = []
    used_times: list[float] = []

    for i, w in enumerate(remapped_words):
        if len(callouts) >= max_callouts:
            break
        clean = re.sub(r"[^a-zA-Z0-9%]", "", w.word).lower()
        nxt_word = re.sub(r"[^a-zA-Z0-9%]", "", remapped_words[i + 1].word).upper() if i + 1 < len(remapped_words) else ""

        badge_title = None
        badge_sub = None

        # 1. Stat / Number Callout (e.g., "three hours" -> "3 HOURS", "100% free" -> "100% FREE")
        if clean in NUMBER_WORDS or any(ch.isdigit() for ch in clean):
            num_str = NUMBER_WORDS.get(clean, clean.upper())
            if nxt_word and len(nxt_word) >= 3:
                badge_title = f"{num_str} {nxt_word}"
                badge_sub = "KEY STAT CALLOUT"
        # 2. High-impact creator payoff phrases
        elif clean in {"viral", "master", "free", "instant", "transforms", "automatically"} and nxt_word:
            if clean == "viral" and nxt_word in {"STUDIO", "VIDEO", "SHORT", "REEL"}:
                badge_title = f"VIRAL {nxt_word}"
                badge_sub = "AI MASTERCLASS"
            elif clean == "transforms":
                badge_title = "RAW -> MASTER"
                badge_sub = "ZERO-TOUCH AI EDIT"

        if badge_title:
            st = max(0.3, w.start - 0.1)
            if any(abs(st - ut) < 3.5 for ut in used_times):
                continue
            en = min(total_duration - 0.1, st + 2.4)
            if en > st + 0.6:
                callouts.append(
                    OverlayItem(
                        kind="badge",
                        content=badge_title,
                        subtext=badge_sub or "",
                        start=round(st, 2),
                        end=round(en, 2),
                        position="top-right" if len(callouts) % 2 == 0 else "top-left",
                        font_size=34,
                        text_color="#FFFFFF",
                        box_color="#0F172A",
                        accent_color="#F59E0B",
                    )
                )
                used_times.append(st)

    return callouts


def select_depth_headline(transcript_text: str, style: str = "viral_short") -> str:
    """Pick a punchy 2-line giant typography headline for the AI Text-Behind-Subject depth layer."""
    t = transcript_text.lower()
    if "three hours" in t or "3 hours" in t:
        return "SAVE 3\nHOURS"
    if "raw" in t and ("master" in t or "viral" in t):
        return "RAW TO\nMASTER"
    if "free" in t:
        return "100%\nFREE AI"
    if style == "cinema_trailer":
        return "CINEMA\nMASTER"
    if style == "podcast_clip":
        return "STUDIO\nTALK"
    return "PRO AI\nEDITOR"


def plan_story_edit(
    windows: list[tuple[float, float]],
    window_texts: list[str],
    allow_hook_reorder: bool = False,
) -> dict[str, Any]:
    """Evaluate narrative beats, compute hook scores per take, and optionally flag/apply Hook-First Reassembly."""
    beats: list[dict[str, Any]] = []
    for idx, ((ws, we), txt) in enumerate(zip(windows, window_texts)):
        hs = score_hook_strength(txt)
        beats.append(
            {
                "index": idx,
                "start": ws,
                "end": we,
                "duration": round(we - ws, 2),
                "text": txt,
                "hook_score": hs,
                "role": "hook" if idx == 0 else ("payoff" if idx == len(windows) - 1 else "body"),
            }
        )

    reordered = False
    ordered_indices = list(range(len(windows)))
    if allow_hook_reorder and len(beats) >= 3:
        best_beat = max(beats, key=lambda b: b["hook_score"])
        if best_beat["index"] != 0 and best_beat["hook_score"] >= beats[0]["hook_score"] + 18.0:
            best_i = best_beat["index"]
            ordered_indices = [best_i] + [i for i in range(len(windows)) if i != best_i]
            reordered = True

    return {
        "beats": beats,
        "ordered_indices": ordered_indices,
        "hook_reordered": reordered,
        "peak_hook_score": max((b["hook_score"] for b in beats), default=65.0),
    }
