"""CapCut + Premiere Pro Trendy Captions Engine: 12 Styles, 10 Studio Fonts, 6 Kinetic Animation Effects, Custom Colors & Whisper Base STT."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from ..config import get_font_path
from ..media_utils import probe_media, run_ffmpeg
from ..models import CaptionConfig, CaptionSegment, CaptionWord

# 10 Verified Free Studio Font Families installed via fontconfig
CAPTION_FONTS: list[dict[str, str]] = [
    {"family": "Ubuntu", "label": "Ubuntu Bold (Modern Creator)", "category": "Sans"},
    {"family": "Lato", "label": "Lato Black (Clean Viral)", "category": "Sans"},
    {"family": "Roboto", "label": "Roboto Bold (YouTube Native)", "category": "Sans"},
    {"family": "DejaVu Sans", "label": "DejaVu Sans (Heavy Impact)", "category": "Sans"},
    {"family": "Liberation Sans", "label": "Liberation Sans (Broadcast)", "category": "Sans"},
    {"family": "Noto Serif Display", "label": "Noto Serif Display (Luxury Editorial)", "category": "Serif"},
    {"family": "Liberation Serif", "label": "Liberation Serif (Cinema Classic)", "category": "Serif"},
    {"family": "DejaVu Serif", "label": "DejaVu Serif (Documentary)", "category": "Serif"},
    {"family": "DejaVu Sans Mono", "label": "DejaVu Mono (Tech / AI Code)", "category": "Mono"},
    {"family": "Noto Sans", "label": "Noto Sans (Multilingual / Tamil / Indic)", "category": "Global"},
]

# 6 Kinetic Word-Level Caption Animation Effects
CAPTION_EFFECTS: list[dict[str, str]] = [
    {"key": "pop_bounce", "label": "Pop Bounce", "description": "Active word pops 118% -> 100% with crisp energy."},
    {"key": "elastic_zoom", "label": "Elastic Spring Zoom", "description": "CapCut-style 128% -> 96% -> 100% elastic spring overshoot."},
    {"key": "glow_pulse", "label": "Neon Glow Pulse", "description": "Glowing halo blur + bright color pulse on the active word."},
    {"key": "slide_rise", "label": "Kinetic Rise-In", "description": "Subtle crisp fade & upward scale-settle on every active beat."},
    {"key": "karaoke_fill", "label": "Karaoke Color Sweep", "description": "Smooth left-to-right ASS karaoke sweep across words."},
    {"key": "fade_clean", "label": "Cinema Soft Fade", "description": "Theatrical 100ms fade-in/out without word bounce."},
]

# 12+ Trendy Viral & Cinema Caption Styles (distinct fonts, color palettes, borders & effects!)
CAPTION_STYLES: dict[str, dict[str, Any]] = {
    "hormozi_bold": {
        "label": "Hormozi Bold Pop",
        "description": "Heavy uppercase viral sans with electric yellow active word pop & thick black stroke.",
        "font": "Lato",
        "bold": -1,
        "italic": 0,
        "primary": "#FFFFFF",
        "highlight": "#FACC15",
        "outline": "#000000",
        "bg": "#0B0F17",
        "outline_w": 6,
        "shadow": 4,
        "uppercase": True,
        "animation": "pop_bounce",
        "box_bg": False,
    },
    "capcut_pop": {
        "label": "CapCut Viral Bounce",
        "description": "Punchy cyan elastic spring bounce in crisp Ubuntu Bold for Reels & Shorts.",
        "font": "Ubuntu",
        "bold": -1,
        "italic": 0,
        "primary": "#FFFFFF",
        "highlight": "#22D3EE",
        "outline": "#090D16",
        "bg": "#090D16",
        "outline_w": 5,
        "shadow": 3,
        "uppercase": False,
        "animation": "elastic_zoom",
        "box_bg": False,
    },
    "mrbeast_impact": {
        "label": "MrBeast Energy",
        "description": "Oversized heavy impact lettering with neon emerald active word & deep drop shadow.",
        "font": "DejaVu Sans",
        "bold": -1,
        "italic": 0,
        "primary": "#FFFFFF",
        "highlight": "#34D399",
        "outline": "#000000",
        "bg": "#000000",
        "outline_w": 7,
        "shadow": 5,
        "uppercase": True,
        "animation": "elastic_zoom",
        "box_bg": False,
    },
    "ali_abdaal_pill": {
        "label": "Ali Abdaal Studio Pill",
        "description": "Sleek translucent obsidian glass pill with crisp Roboto typography & warm amber focus.",
        "font": "Roboto",
        "bold": -1,
        "italic": 0,
        "primary": "#F8FAFC",
        "highlight": "#F59E0B",
        "outline": "#111827",
        "bg": "#0B0F19",
        "outline_w": 3,
        "shadow": 0,
        "uppercase": False,
        "animation": "slide_rise",
        "box_bg": True,
    },
    "box_word_pop": {
        "label": "TikTok Highlight Box",
        "description": "Bold dark slate backdrop box with bright lime-yellow active pop & punchy readability.",
        "font": "Ubuntu",
        "bold": -1,
        "italic": 0,
        "primary": "#F8FAFC",
        "highlight": "#A3E635",
        "outline": "#0F172A",
        "bg": "#0F172A",
        "outline_w": 4,
        "shadow": 0,
        "uppercase": True,
        "animation": "pop_bounce",
        "box_bg": True,
    },
    "neon_cyber": {
        "label": "Neon Cyber Glow",
        "description": "Glowing electric cyan & neon pink/amber pulse blur for tech, gaming, and night reels.",
        "font": "Ubuntu",
        "bold": -1,
        "italic": 0,
        "primary": "#E0F2FE",
        "highlight": "#F43F5E",
        "outline": "#082F49",
        "bg": "#020617",
        "outline_w": 4,
        "shadow": 3,
        "uppercase": True,
        "animation": "glow_pulse",
        "box_bg": False,
    },
    "neon_glow": {
        "label": "Neon Amber Glow",
        "description": "Glowing warm cinema amber active halo with dark hairline stroke.",
        "font": "Lato",
        "bold": -1,
        "italic": 0,
        "primary": "#F8FAFC",
        "highlight": "#F59E0B",
        "outline": "#111827",
        "bg": "#0B0F17",
        "outline_w": 5,
        "shadow": 2,
        "uppercase": True,
        "animation": "glow_pulse",
        "box_bg": False,
    },
    "editorial_serif": {
        "label": "Luxury Editorial Serif",
        "description": "High-fashion Noto Serif Display with champagne ivory text & warm studio gold focus.",
        "font": "Noto Serif Display",
        "bold": -1,
        "italic": -1,
        "primary": "#FEF9EF",
        "highlight": "#FBBF24",
        "outline": "#14110F",
        "bg": "#14110F",
        "outline_w": 3,
        "shadow": 3,
        "uppercase": False,
        "animation": "slide_rise",
        "box_bg": False,
    },
    "typewriter_mono": {
        "label": "AI Tech Mono",
        "description": "Developer monospace aesthetic with terminal dark backdrop & emerald-cyan highlight.",
        "font": "DejaVu Sans Mono",
        "bold": -1,
        "italic": 0,
        "primary": "#E2E8F0",
        "highlight": "#2DD4BF",
        "outline": "#090D12",
        "bg": "#090D12",
        "outline_w": 3,
        "shadow": 0,
        "uppercase": False,
        "animation": "pop_bounce",
        "box_bg": True,
    },
    "fire_punch": {
        "label": "Fire Punch Viral",
        "description": "High-octane orange-red active pop on crisp bold white for motivation & sports edits.",
        "font": "Lato",
        "bold": -1,
        "italic": 0,
        "primary": "#FFFFFF",
        "highlight": "#FB923C",
        "outline": "#1C0A00",
        "bg": "#1C0A00",
        "outline_w": 6,
        "shadow": 4,
        "uppercase": True,
        "animation": "elastic_zoom",
        "box_bg": False,
    },
    "karaoke_gold": {
        "label": "Karaoke Gold Sweep",
        "description": "Smooth left-to-right gold karaoke fill sweep ideal for music & lyrical reels.",
        "font": "Roboto",
        "bold": -1,
        "italic": 0,
        "primary": "#F59E0B",
        "highlight": "#FFFFFF",
        "outline": "#000000",
        "bg": "#000000",
        "outline_w": 4,
        "shadow": 2,
        "uppercase": False,
        "animation": "karaoke_fill",
        "box_bg": False,
    },
    "minimal_clean": {
        "label": "Apple Minimal Clean",
        "description": "Refined translucent dark pill with modern light-bold Roboto typography.",
        "font": "Roboto",
        "bold": 0,
        "italic": 0,
        "primary": "#F8FAFC",
        "highlight": "#F59E0B",
        "outline": "#000000",
        "bg": "#0B0F17",
        "outline_w": 2,
        "shadow": 1,
        "uppercase": False,
        "animation": "fade_clean",
        "box_bg": True,
    },
    "cinema_sub": {
        "label": "Festival Cinema Subtitle",
        "description": "Classic theatrical film serif subtitle styling with warm ivory lettering.",
        "font": "Liberation Serif",
        "bold": 0,
        "italic": 0,
        "primary": "#FEF3C7",
        "highlight": "#FDE68A",
        "outline": "#000000",
        "bg": "#000000",
        "outline_w": 3,
        "shadow": 2,
        "uppercase": False,
        "animation": "fade_clean",
        "box_bg": False,
    },
}


def list_caption_styles() -> list[dict[str, Any]]:
    return [{"key": k, **{ik: iv for ik, iv in v.items()}} for k, v in CAPTION_STYLES.items()]


def list_caption_fonts() -> list[dict[str, str]]:
    return list(CAPTION_FONTS)


def list_caption_effects() -> list[dict[str, str]]:
    return list(CAPTION_EFFECTS)


def _hex_to_ass_bgr(hex_color: str, alpha: int = 0) -> str:
    """Convert #RRGGBB to ASS &HAABBGGRR color format."""
    c = (hex_color or "#FFFFFF").lstrip("#")
    if len(c) != 6:
        c = "FFFFFF"
    r, g, b = c[0:2], c[2:4], c[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _fmt_ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _escape_ass(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")


def split_segment_words(seg: CaptionSegment) -> list[CaptionWord]:
    """Ensure every CaptionSegment has word-level timings (auto-interpolated by syllable/length if absent)."""
    if seg.words:
        return seg.words
    tokens = [w for w in seg.text.strip().split() if w]
    if not tokens:
        return []
    total_dur = max(0.15, seg.end - seg.start)
    weights = [max(2, len(re.sub(r"[^A-Za-z0-9]", "", w))) for w in tokens]
    w_sum = sum(weights) or 1
    out: list[CaptionWord] = []
    cur = seg.start
    for tok, wt in zip(tokens, weights):
        dur = total_dur * (wt / w_sum)
        out.append(CaptionWord(word=tok, start=round(cur, 3), end=round(cur + dur, 3)))
        cur += dur
    if out:
        out[-1].end = round(seg.end, 3)
    return out


def chunk_segments_for_viral(segments: list[CaptionSegment], max_words: int = 4) -> list[CaptionSegment]:
    """Break long subtitle lines into punchy 2-4 word viral CapCut chunks."""
    chunked: list[CaptionSegment] = []
    for seg in segments:
        words = split_segment_words(seg)
        if not words:
            continue
        for i in range(0, len(words), max(1, max_words)):
            grp = words[i : i + max(1, max_words)]
            chunked.append(
                CaptionSegment(
                    start=grp[0].start,
                    end=max(grp[0].start + 0.1, grp[-1].end),
                    text=" ".join(w.word for w in grp),
                    words=grp,
                )
            )
    return chunked


def generate_ass_subtitles(
    cfg: CaptionConfig,
    width: int,
    height: int,
    out_path: str | Path,
) -> str:
    """Render a trendy CapCut/Premiere ASS subtitle file supporting 12 styles, custom fonts, custom colors & 6 kinetic effects."""
    style_meta = CAPTION_STYLES.get(cfg.style, CAPTION_STYLES["hormozi_bold"])
    font_name = cfg.font_family or style_meta["font"]
    bold = style_meta["bold"]
    italic = style_meta.get("italic", 0)
    primary = _hex_to_ass_bgr(cfg.primary_color or style_meta["primary"])
    highlight = _hex_to_ass_bgr(cfg.highlight_color or style_meta["highlight"])
    outline = _hex_to_ass_bgr(cfg.outline_color or style_meta["outline"])
    box_bg = bool(style_meta.get("box_bg"))
    back = _hex_to_ass_bgr(cfg.bg_color or style_meta.get("bg", "#0B0F17"), alpha=90 if box_bg else 145)
    border_style = 3 if box_bg else 1
    outline_w = style_meta["outline_w"]
    shadow = style_meta["shadow"]
    anim = cfg.animation or style_meta.get("animation", "pop_bounce")
    uppercase = style_meta["uppercase"] if cfg.uppercase is None else cfg.uppercase

    # Scale font size proportionally to constraining dimension so 9:16 lines never clip horizontally
    scale_base = min(width, height) / 1080.0
    scaled_font = max(24, int(cfg.font_size * scale_base * (1.25 if width < height else 1.0)))
    margin_lr = max(48, int(width * 0.08))

    pos_map = {
        "top": (8, int(height * 0.10)),
        "center": (5, int(height * 0.05)),
        "lower_third": (2, int(height * 0.22)),
        "bottom": (2, int(height * 0.10)),
    }
    align, margin_v = pos_map.get(cfg.position, (2, int(height * 0.20)))

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
ScaledBorderAndShadow: yes
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{scaled_font},{primary},{highlight},{outline},{back},{bold},{italic},0,0,100,100,0,0,{border_style},{outline_w},{shadow},{align},{margin_lr},{margin_lr},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    chunks = chunk_segments_for_viral(cfg.segments, cfg.max_words_per_line)
    events: list[str] = []

    for chunk in chunks:
        words = split_segment_words(chunk)
        if not words:
            continue

        if anim == "fade_clean":
            txt = _escape_ass(chunk.text.upper() if uppercase else chunk.text)
            events.append(
                f"Dialogue: 0,{_fmt_ass_time(chunk.start)},{_fmt_ass_time(chunk.end)},Default,,0,0,0,,{{\\fad(100,100)}}{txt}"
            )
            continue

        if anim == "karaoke_fill":
            # True smooth ASS \kf sweep across every word
            parts_k: list[str] = []
            for w in words:
                cs = max(8, int(round((w.end - w.start) * 100)))
                disp = _escape_ass(w.word.upper() if uppercase else w.word)
                parts_k.append(f"{{\\kf{cs}}}{disp}")
            events.append(
                f"Dialogue: 0,{_fmt_ass_time(chunk.start)},{_fmt_ass_time(chunk.end)},Default,,0,0,0,,{' '.join(parts_k)}"
            )
            continue

        # Word-by-word kinetic animations (pop_bounce, elastic_zoom, glow_pulse, slide_rise)
        for active_idx, active_w in enumerate(words):
            parts: list[str] = []
            for j, w in enumerate(words):
                display = _escape_ass(w.word.upper() if uppercase else w.word)
                if j == active_idx:
                    if anim == "elastic_zoom":
                        tag = (
                            f"{{\\c{highlight}\\fscx128\\fscy128"
                            f"\\t(0,75,\\fscx96\\fscy96)\\t(75,140,\\fscx100\\fscy100)}}"
                        )
                    elif anim == "glow_pulse":
                        tag = f"{{\\c{highlight}\\blur3\\fscx114\\fscy114\\t(0,110,\\blur1\\fscx104\\fscy104)}}"
                    elif anim == "slide_rise":
                        tag = f"{{\\c{highlight}\\fscx110\\fscy110\\t(0,100,\\fscx100\\fscy100)}}"
                    else:  # pop_bounce
                        tag = f"{{\\c{highlight}\\fscx118\\fscy118\\t(0,95,\\fscx100\\fscy100)}}"
                    parts.append(f"{tag}{display}{{\\r}}")
                else:
                    parts.append(display)
            events.append(
                f"Dialogue: 0,{_fmt_ass_time(active_w.start)},{_fmt_ass_time(active_w.end)},Default,,0,0,0,,{' '.join(parts)}"
            )

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return str(out)


def parse_srt(srt_text: str) -> list[CaptionSegment]:
    """Parse standard SRT text into CaptionSegment list."""
    blocks = re.split(r"\r?\n\r?\n+", srt_text.strip())
    segments: list[CaptionSegment] = []
    time_re = re.compile(
        r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
    )
    for blk in blocks:
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        m = None
        text_start = 0
        for idx, ln in enumerate(lines):
            m = time_re.search(ln)
            if m:
                text_start = idx + 1
                break
        if not m:
            continue
        h1, m1, s1, ms1, h2, m2, s2, ms2 = map(int, m.groups())
        t0 = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0
        t1 = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0
        txt = " ".join(lines[text_start:]).strip()
        if txt and t1 > t0:
            segments.append(CaptionSegment(start=round(t0, 3), end=round(t1, 3), text=txt))
    return segments


def auto_transcribe_to_captions(
    media_path: str | Path,
    fallback_script: str | None = None,
    model_size: str = "base",
    initial_prompt: str | None = None,
) -> list[CaptionSegment]:
    """Auto-transcribe speech with local faster-whisper (base + beam_size=5 + glossary), or align script fallback."""
    src = Path(media_path)
    info = probe_media(src)
    duration = max(1.0, info["duration"])

    # 1. Try local free faster-whisper (decode 16kHz mono float32 via FFmpeg to bypass PyAV issues)
    try:
        import subprocess
        import numpy as np
        from faster_whisper import WhisperModel  # type: ignore

        pcm_proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(src), "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
            capture_output=True,
            timeout=60,
        )
        if pcm_proc.returncode == 0 and pcm_proc.stdout:
            audio_f32 = np.frombuffer(pcm_proc.stdout, dtype=np.float32)
            peak = float(np.max(np.abs(audio_f32))) if audio_f32.size else 0.0
            if 1e-4 < peak < 0.6:
                audio_f32 = np.clip(audio_f32 * (0.85 / peak), -1.0, 1.0)

            glossary = (
                initial_prompt
                or "Video Editor Guy, Premiere Pro, CapCut, Whisper, raw clip, raw footage, viral studio master, AI depth bokeh, B-roll cutaways, cinema color grades, broadcast sound, EBU R128, dead air, audio."
            )
            model = WhisperModel(model_size, device="cpu", compute_type="int8")
            raw_segs, _ = model.transcribe(
                audio_f32,
                word_timestamps=True,
                vad_filter=True,
                beam_size=5,
                initial_prompt=glossary,
            )
            out: list[CaptionSegment] = []
            for s in raw_segs:
                words = [
                    CaptionWord(word=w.word.strip(), start=round(w.start, 3), end=round(max(w.start + 0.08, w.end), 3))
                    for w in (s.words or [])
                    if w.word.strip()
                ]
                txt = (s.text or "").strip()
                if not txt:
                    continue
                # v5.0 Broadcast Cue Splitter: split long merged Whisper paragraphs into crisp 4-6 word / sentence cues
                if len(words) > 6:
                    buf: list[CaptionWord] = []
                    for w in words:
                        buf.append(w)
                        ends_punct = bool(re.search(r"[.!?,;:]$", w.word))
                        dur_span = buf[-1].end - buf[0].start
                        if (ends_punct and len(buf) >= 3) or len(buf) >= 6 or dur_span >= 3.0:
                            out.append(
                                CaptionSegment(
                                    start=buf[0].start,
                                    end=max(buf[0].start + 0.15, buf[-1].end),
                                    text=" ".join(x.word for x in buf),
                                    words=list(buf),
                                )
                            )
                            buf = []
                    if buf:
                        out.append(
                            CaptionSegment(
                                start=buf[0].start,
                                end=max(buf[0].start + 0.15, buf[-1].end),
                                text=" ".join(x.word for x in buf),
                                words=list(buf),
                            )
                        )
                else:
                    out.append(
                        CaptionSegment(
                            start=round(s.start, 3),
                            end=round(max(s.start + 0.15, s.end), 3),
                            text=txt,
                            words=words,
                        )
                    )
            if out:
                return out
    except Exception:
        pass

    # 2. Fallback: align provided script across clip duration
    text = (fallback_script or "").strip()
    if not text:
        text = "Welcome to VIDEO EDITOR GUY — Free Premiere Pro and CapCut AI Studio."
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]
    if not sentences:
        sentences = [text]
    total_chars = sum(len(s) for s in sentences) or 1
    out = []
    cur = 0.2
    usable = max(0.8, duration - 0.4)
    for s in sentences:
        seg_dur = max(0.6, usable * (len(s) / total_chars))
        end_t = min(duration - 0.05, cur + seg_dur)
        if end_t > cur + 0.1:
            seg = CaptionSegment(start=round(cur, 3), end=round(end_t, 3), text=s)
            seg.words = split_segment_words(seg)
            out.append(seg)
        cur = end_t
    return out


def burn_captions_on_video(
    input_path: str | Path,
    output_path: str | Path,
    cfg: CaptionConfig,
    crf: int = 19,
) -> str:
    """Burn animated trendy ASS captions directly onto a video."""
    info = probe_media(input_path)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    ass_path = out.parent / f"._{out.stem}_captions.ass"
    generate_ass_subtitles(cfg, info["width"] or 1920, info["height"] or 1080, ass_path)
    escaped = str(ass_path.resolve()).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    try:
        run_ffmpeg(
            [
                "-i",
                str(input_path),
                "-vf",
                f"ass='{escaped}'",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                str(crf),
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "copy",
                "-movflags",
                "+faststart",
                str(out),
            ]
        )
    finally:
        ass_path.unlink(missing_ok=True)
    return str(out)


def render_caption_styles_showcase(
    sample_video: str | Path,
    out_sheet_path: str | Path,
    styles: list[str] | None = None,
    sample_text: str = "Transform raw footage into viral studio masters",
) -> str:
    """Render a 6-panel visual comparison sheet showing different trendy caption styles, fonts, colors & effects on real footage."""
    src = Path(sample_video)
    out = Path(out_sheet_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    info = probe_media(src)
    w, h = info["width"] or 720, info["height"] or 1280
    chosen = styles or [
        "hormozi_bold",
        "ali_abdaal_pill",
        "editorial_serif",
        "neon_cyber",
        "typewriter_mono",
        "fire_punch",
    ]

    tiles: list[tuple[str, Image.Image]] = []
    with tempfile.TemporaryDirectory(prefix="veg_cap_show_") as tmp:
        tdir = Path(tmp)
        # Extract 1 clean base frame as a 1.5s clip so all 6 styles render in ~2 seconds total!
        base_clip = tdir / "base.mp4"
        ts = min(1.5, max(0.3, info["duration"] * 0.25))
        run_ffmpeg(
            [
                "-ss",
                f"{ts:.2f}",
                "-t",
                "1.4",
                "-i",
                str(src),
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-an",
                str(base_clip),
            ]
        )

        for st_key in chosen:
            meta = CAPTION_STYLES.get(st_key, CAPTION_STYLES["hormozi_bold"])
            seg = CaptionSegment(start=0.0, end=1.4, text=sample_text)
            seg.words = split_segment_words(seg)
            cfg = CaptionConfig(
                enabled=True,
                style=st_key,  # type: ignore[arg-type]
                font_size=54,
                max_words_per_line=3 if w < h else 5,
                segments=[seg],
            )
            ass_p = tdir / f"{st_key}.ass"
            generate_ass_subtitles(cfg, w, h, ass_p)
            esc = str(ass_p.resolve()).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
            png_p = tdir / f"{st_key}.png"
            run_ffmpeg(
                [
                    "-ss",
                    "0.42",
                    "-i",
                    str(base_clip),
                    "-vframes",
                    "1",
                    "-vf",
                    f"ass='{esc}',scale=420:-2",
                    str(png_p),
                ]
            )
            if png_p.exists():
                lbl = f"{meta['label']}  •  {meta['font']}  •  {meta['animation']}"
                tiles.append((lbl, Image.open(png_p).convert("RGB")))

    if not tiles:
        raise RuntimeError("Failed to render caption style showcase tiles.")

    cols = 3
    rows = (len(tiles) + cols - 1) // cols
    tw, th = tiles[0][1].size
    hdr_h = 42
    tile_bar = 28
    pad = 10
    canvas = Image.new("RGB", (cols * tw + (cols + 1) * pad, hdr_h + rows * (th + tile_bar) + (rows + 1) * pad), (12, 15, 20))
    draw = ImageDraw.Draw(canvas)
    try:
        f_hdr = ImageFont.truetype(get_font_path(bold=True), 17)
        f_lbl = ImageFont.truetype(get_font_path(bold=True), 12)
    except OSError:
        f_hdr = f_lbl = ImageFont.load_default()

    draw.text((pad, 11), "VIDEO EDITOR GUY v3.1 — TRENDY CAPTION STYLES, FONTS, COLORS & EFFECTS SHOWCASE", fill=(245, 158, 11), font=f_hdr)

    for idx, (lbl, im) in enumerate(tiles):
        r, c = divmod(idx, cols)
        x = pad + c * (tw + pad)
        y = hdr_h + pad + r * (th + tile_bar + pad)
        draw.rectangle([x, y, x + tw, y + tile_bar], fill=(22, 27, 36))
        draw.text((x + 8, y + 7), lbl[:52], fill=(241, 245, 249), font=f_lbl)
        canvas.paste(im, (x, y + tile_bar))

    canvas.save(out)
    return str(out)
