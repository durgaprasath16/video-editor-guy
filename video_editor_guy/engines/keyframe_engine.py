"""Keyframe Animation & Ken Burns Motion Engine (Premiere Pro Transform compiler)."""

from __future__ import annotations

from ..models import Keyframe, TransformConfig


def _eased_progress_expr(t0: float, t1: float, easing: str) -> str:
    """Build an FFmpeg expression for eased progress p in [0, 1] between t0 and t1."""
    dt = max(0.001, t1 - t0)
    raw_p = f"clip((t-{t0:.3f})/{dt:.3f},0,1)"
    if easing == "linear":
        return raw_p
    if easing == "ease_in":
        return f"pow({raw_p},2)"
    if easing == "ease_out":
        return f"(1-pow(1-{raw_p},2))"
    # smoothstep ease_in_out: 3p^2 - 2p^3
    return f"({raw_p}*{raw_p}*(3-2*{raw_p}))"


def compile_keyframe_expr(keyframes: list[Keyframe], default_val: float) -> str:
    """Compile sorted keyframes into a piecewise FFmpeg expression over time `t`."""
    if not keyframes:
        return f"{default_val:.4f}"
    kfs = sorted(keyframes, key=lambda k: k.time)
    if len(kfs) == 1:
        return f"{kfs[0].value:.4f}"

    # Build nested if(lt(t, t_i), ..., ...)
    expr = f"{kfs[-1].value:.4f}"
    for i in range(len(kfs) - 2, -1, -1):
        k0, k1 = kfs[i], kfs[i + 1]
        p = _eased_progress_expr(k0.time, k1.time, k1.easing)
        seg = f"({k0.value:.4f}+({k1.value - k0.value:.4f})*{p})"
        expr = f"if(lt(t,{k1.time:.3f}),{seg},{expr})"
    return f"if(lt(t,{kfs[0].time:.3f}),{kfs[0].value:.4f},{expr})"


def build_transform_filters(
    transform: TransformConfig | None,
    width: int,
    height: int,
    fps: int,
    duration: float,
) -> list[str]:
    """Compile TransformConfig (Ken Burns, Punch-In Zoom, Keyframed Scale/Pan, Rotation) into FFmpeg filters."""
    if transform is None:
        return []

    filters: list[str] = []
    dur = max(0.2, duration)
    frames = max(2, int(round(dur * fps)))

    # 1. Ken Burns or keyframed dynamic zoom/pan
    kb = transform.ken_burns
    amt = max(0.02, min(0.55, transform.ken_burns_amount))

    if kb == "punch_in":
        # Classic CapCut / YouTube speaker punch-in (instant 1.14x tight framing)
        z = round(max(1.08, transform.scale * (1.0 + amt)), 3)
        sw = int(width * z)
        sh = int(height * z)
        sw += sw % 2
        sh += sh % 2
        filters.append(f"scale={sw}:{sh}:flags=lanczos")
        filters.append(f"crop={width}:{height}:(iw-{width})/2:(ih-{height})/2")
    elif kb in {"zoom_in", "zoom_out", "pan_left", "pan_right"}:
        # High-precision supersampled zoompan (smooth motion, zero jitter)
        if kb == "zoom_in":
            z_expr = f"1+{amt:.4f}*(on/{frames})"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        elif kb == "zoom_out":
            z_expr = f"{1.0 + amt:.4f}-{amt:.4f}*(on/{frames})"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        elif kb == "pan_left":
            z_expr = f"{1.0 + amt:.4f}"
            x_expr = f"(iw-iw/zoom)*(1-on/{frames})"
            y_expr = "(ih-ih/zoom)/2"
        else:  # pan_right
            z_expr = f"{1.0 + amt:.4f}"
            x_expr = f"(iw-iw/zoom)*(on/{frames})"
            y_expr = "(ih-ih/zoom)/2"

        filters.append(
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d=1:s={width}x{height}:fps={fps}"
        )
    elif transform.scale_keyframes:
        # Compile keyframed scale into smooth per-frame zoompan using `it` (input timestamp)
        z_expr = compile_keyframe_expr(transform.scale_keyframes, transform.scale).replace("t", "(on/" + str(fps) + ")")
        z_expr = f"max(1.0,{z_expr})"
        filters.append(
            f"zoompan=z='{z_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={width}x{height}:fps={fps}"
        )
    elif abs(transform.scale - 1.0) > 1e-3 or abs(transform.pos_x) > 1e-3 or abs(transform.pos_y) > 1e-3:
        z = max(1.0, transform.scale)
        sw = int(width * z)
        sh = int(height * z)
        sw += sw % 2
        sh += sh % 2
        dx = int(transform.pos_x * (sw - width) * 0.5)
        dy = int(transform.pos_y * (sh - height) * 0.5)
        cx = max(0, min(sw - width, (sw - width) // 2 + dx))
        cy = max(0, min(sh - height, (sh - height) // 2 + dy))
        filters.append(f"scale={sw}:{sh}:flags=lanczos")
        filters.append(f"crop={width}:{height}:{cx}:{cy}")

    # 2. Rotation (degrees -> radians)
    if abs(transform.rotation) > 1e-2:
        rad = transform.rotation * 3.14159265 / 180.0
        filters.append(f"rotate={rad:.4f}:fillcolor=black@1.0")

    return filters
