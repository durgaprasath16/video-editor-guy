"""Computer Vision Engine: Dynamic Face-Tracking 9:16 Smart Reframe, Visual Scene Detection & Raw Exposure Forensics."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np

from ..config import ASPECT_PRESETS
from ..media_utils import probe_media, run_ffmpeg


def _load_face_cascade() -> cv2.CascadeClassifier | None:
    cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    if cascade_path.exists():
        clf = cv2.CascadeClassifier(str(cascade_path))
        if not clf.empty():
            return clf
    return None


def analyze_raw_footage_visuals(video_path: str | Path, sample_fps: float = 2.0) -> dict[str, Any]:
    """Inspect raw video with OpenCV: detect faces/subject trajectory, visual scene cuts, and exposure/contrast health."""
    src = Path(video_path)
    info = probe_media(src)
    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        return {
            "duration": info["duration"],
            "width": info["width"],
            "height": info["height"],
            "mean_luma": 0.45,
            "contrast_std": 0.20,
            "mean_sat": 0.30,
            "is_flat_or_dark": False,
            "recommended_exposure_ev": 0.0,
            "recommended_contrast": 1.0,
            "recommended_saturation": 1.0,
            "faces_detected_ratio": 0.0,
            "subject_x_norm": 0.5,
            "trajectory": [],
            "scene_cuts": [],
        }

    fps = cap.get(cv2.CAP_PROP_FPS) or info["fps"] or 30.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    step = max(1, int(round(fps / max(0.5, sample_fps))))
    face_clf = _load_face_cascade()

    lumas: list[float] = []
    contrasts: list[float] = []
    sats: list[float] = []
    trajectory: list[tuple[float, float]] = []  # (time_sec, normalized_x in [0, 1])
    face_hits = 0
    sampled = 0
    prev_hist = None
    scene_cuts: list[float] = []

    frame_idx = 0
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        if frame_idx % step == 0:
            t_sec = frame_idx / fps
            small = cv2.resize(frame, (320, max(120, int(frame.shape[0] * (320 / max(1, frame.shape[1]))))))
            hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

            # Visual exposure & saturation stats
            lumas.append(float(np.mean(gray)) / 255.0)
            contrasts.append(float(np.std(gray)) / 255.0)
            sats.append(float(np.mean(hsv[:, :, 1])) / 255.0)

            # Scene boundary detection via HSV histogram correlation
            hist = cv2.calcHist([hsv], [0, 1], None, [24, 24], [0, 180, 0, 256])
            cv2.normalize(hist, hist)
            if prev_hist is not None:
                corr = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL))
                if corr < 0.58 and (not scene_cuts or t_sec - scene_cuts[-1] > 0.75):
                    scene_cuts.append(round(t_sec, 3))
            prev_hist = hist

            # Face detection -> fallback to visual saliency centroid (Sobel energy weighted)
            cx_norm = None
            if face_clf is not None:
                faces = face_clf.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=4, minSize=(28, 28))
                if len(faces) > 0:
                    # Pick largest face
                    fx, fy, fw, fh = max(faces, key=lambda b: b[2] * b[3])
                    cx_norm = (fx + fw * 0.5) / small.shape[1]
                    face_hits += 1

            if cx_norm is None:
                # 1. YCrCb human skin-tone chroma peak detector (locks onto off-center presenters cleanly!)
                ycrcb = cv2.cvtColor(small, cv2.COLOR_BGR2YCrCb)
                skin_mask = cv2.inRange(ycrcb, np.array([35, 132, 77], dtype=np.uint8), np.array([245, 175, 128], dtype=np.uint8))
                h_s, w_s = skin_mask.shape
                skin_band = skin_mask[int(h_s * 0.10) : int(h_s * 0.85), :]
                skin_cols = np.sum(skin_band > 0, axis=0).astype(np.float32)
                if float(np.sum(skin_cols)) > (w_s * h_s * 0.008):
                    # Peak sliding window (width ~18% of frame) finds the dominant speaker instead of averaging background clutter
                    win_w = max(8, int(w_s * 0.18))
                    kernel = np.ones(win_w, dtype=np.float32) / win_w
                    conv = np.convolve(skin_cols, kernel, mode="same")
                    cx_norm = float(np.argmax(conv)) / max(1, w_s)
                    face_hits += 1
                else:
                    # 2. Peak edge-saliency sliding window fallback
                    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
                    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
                    mag = cv2.magnitude(gx, gy)
                    band = mag[int(h_s * 0.12) : int(h_s * 0.88), :]
                    col_energy = np.sum(band, axis=0)
                    win_w = max(8, int(w_s * 0.20))
                    conv = np.convolve(col_energy, np.ones(win_w) / win_w, mode="same")
                    if float(np.max(conv)) > 1e-3:
                        cx_norm = float(np.argmax(conv)) / max(1, w_s)
                    else:
                        cx_norm = 0.5

            trajectory.append((round(t_sec, 3), round(float(np.clip(cx_norm, 0.15, 0.85)), 3)))
            sampled += 1

        frame_idx += 1
        if total_frames and frame_idx > total_frames + 10:
            break

    cap.release()

    mean_luma = float(np.mean(lumas)) if lumas else 0.45
    contrast_std = float(np.mean(contrasts)) if contrasts else 0.20
    mean_sat = float(np.mean(sats)) if sats else 0.30

    # Smooth trajectory with EMA gimbal damping (zero jitter)
    smoothed: list[tuple[float, float]] = []
    alpha = 0.25
    cur_x = trajectory[0][1] if trajectory else 0.5
    for t_s, x_raw in trajectory:
        cur_x = alpha * x_raw + (1.0 - alpha) * cur_x
        smoothed.append((t_s, round(cur_x, 3)))

    median_x = float(np.median([x for _, x in smoothed])) if smoothed else 0.5

    # Adaptive LOG / Raw Footage Rescue Calculation
    rec_exp = 0.0
    rec_con = 1.0
    rec_sat = 1.0
    if mean_luma < 0.24:
        rec_exp = round(min(0.65, (0.36 - mean_luma) * 1.9), 2)
    elif mean_luma > 0.78:
        rec_exp = round(max(-0.45, (0.65 - mean_luma) * 1.4), 2)
    if contrast_std < 0.16:
        rec_con = round(min(1.28, 1.0 + (0.22 - contrast_std) * 1.6), 2)
    if mean_sat < 0.22:
        rec_sat = round(min(1.30, 1.0 + (0.30 - mean_sat) * 1.3), 2)

    is_flat_or_dark = (mean_luma < 0.24) or (contrast_std < 0.15) or (mean_sat < 0.20)

    return {
        "duration": info["duration"],
        "width": info["width"],
        "height": info["height"],
        "mean_luma": round(mean_luma, 3),
        "contrast_std": round(contrast_std, 3),
        "mean_sat": round(mean_sat, 3),
        "is_flat_or_dark": is_flat_or_dark,
        "recommended_exposure_ev": rec_exp,
        "recommended_contrast": rec_con,
        "recommended_saturation": rec_sat,
        "faces_detected_ratio": round(face_hits / max(1, sampled), 3),
        "subject_x_norm": round(median_x, 3),
        "trajectory": smoothed,
        "scene_cuts": scene_cuts,
    }


def reframe_face_tracked(
    input_path: str | Path,
    output_path: str | Path,
    aspect: str = "9:16",
    target_width: int | None = None,
    target_height: int | None = None,
    crf: int = 19,
) -> dict[str, Any]:
    """Dynamic Subject/Face-Tracked Smart Reframe: pans crop window smoothly to keep off-center speakers dead-center."""
    analysis = analyze_raw_footage_visuals(input_path, sample_fps=2.0)
    w, h, _ = ASPECT_PRESETS.get(aspect, ASPECT_PRESETS["9:16"])
    if target_width and target_height:
        w, h = target_width, target_height
    w -= w % 2
    h -= h % 2

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    # Compute scaled dimensions covering w x h
    src_w = max(2, analysis["width"] or 1280)
    src_h = max(2, analysis["height"] or 720)
    scale_factor = max(w / src_w, h / src_h)
    scaled_w = int(round(src_w * scale_factor))
    scaled_h = int(round(src_h * scale_factor))
    scaled_w += scaled_w % 2
    scaled_h += scaled_h % 2

    max_x = max(0, scaled_w - w)
    traj = analysis["trajectory"]

    # Build piecewise linear smooth crop-x expression over time `t`
    if max_x <= 4 or not traj:
        crop_x_expr = f"{max_x // 2}"
    else:
        # Downsample trajectory to <= 12 key waypoints so FFmpeg expression stays super fast
        step = max(1, len(traj) // 10)
        pts = traj[::step]
        if pts[-1] != traj[-1]:
            pts.append(traj[-1])

        def _x_px(xn: float) -> float:
            return max(0.0, min(float(max_x), xn * scaled_w - w * 0.5))

        if len(pts) == 1:
            crop_x_expr = f"{_x_px(pts[0][1]):.1f}"
        else:
            expr = f"{_x_px(pts[-1][1]):.1f}"
            for i in range(len(pts) - 2, -1, -1):
                t0, x0 = pts[i][0], _x_px(pts[i][1])
                t1, x1 = pts[i + 1][0], _x_px(pts[i + 1][1])
                dt = max(0.05, t1 - t0)
                seg = f"({x0:.1f}+({x1 - x0:.1f})*clip((t-{t0:.2f})/{dt:.2f},0,1))"
                expr = f"if(lt(t,{t1:.2f}),{seg},{expr})"
            crop_x_expr = expr

    crop_y = max(0, (scaled_h - h) // 2)
    vf = f"scale={scaled_w}:{scaled_h}:flags=lanczos,crop={w}:{h}:x='{crop_x_expr}':y={crop_y},setsar=1,format=yuv420p"

    run_ffmpeg(
        [
            "-i",
            str(input_path),
            "-vf",
            vf,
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
    return {
        "output_path": str(out),
        "width": w,
        "height": h,
        "subject_x_norm": analysis["subject_x_norm"],
        "faces_detected_ratio": analysis["faces_detected_ratio"],
        "analysis": analysis,
    }


def _segment_foreground_mask(frame_bgr: np.ndarray) -> np.ndarray:
    """Fast green-screenless speaker/foreground segmentation (returns feathered float32 alpha mask [H, W] in 0..1).

    Uses border-sampled Lab color distance + YCrCb skin/torso prior + GrabCut refinement with morphological smoothing
    so real webcam videos AND studio clips get crisp subject edges with zero GPU required.
    """
    h, w = frame_bgr.shape[:2]
    small_w = 240
    small_h = max(120, int(round(h * (small_w / max(1, w)))))
    small = cv2.resize(frame_bgr, (small_w, small_h), interpolation=cv2.INTER_AREA)

    # Estimate background color statistics from top/left/right frame borders
    border_pixels = np.concatenate(
        [
            small[: max(6, small_h // 14), :, :].reshape(-1, 3),
            small[:, : max(6, small_w // 14), :].reshape(-1, 3),
            small[:, -max(6, small_w // 14) :, :].reshape(-1, 3),
        ],
        axis=0,
    )
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
    b_lab = cv2.cvtColor(border_pixels.reshape(-1, 1, 3), cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
    bg_med = np.median(b_lab, axis=0)
    dist = np.linalg.norm(lab - bg_med[None, None, :], axis=2)

    # Skin-tone foreground boost (YCrCb)
    ycrcb = cv2.cvtColor(small, cv2.COLOR_BGR2YCrCb)
    skin = cv2.inRange(ycrcb, np.array([35, 132, 77], dtype=np.uint8), np.array([245, 175, 128], dtype=np.uint8)) > 0

    # Initialize GrabCut mask: definite BG at top/side edges, probable FG where color differs from wall or skin is present
    gc_mask = np.full((small_h, small_w), cv2.GC_PR_BGD, dtype=np.uint8)
    gc_mask[: max(6, small_h // 14), :] = cv2.GC_BGD
    gc_mask[:, : max(4, small_w // 18)] = cv2.GC_BGD
    gc_mask[:, -max(4, small_w // 18) :] = cv2.GC_BGD

    thresh = max(11.0, float(np.percentile(dist, 64)))
    fg_cand = (dist > thresh) | skin
    # Exclude extreme top edge noise
    fg_cand[: max(6, small_h // 14), :] = False
    gc_mask[fg_cand] = cv2.GC_PR_FGD
    gc_mask[skin] = cv2.GC_FGD

    try:
        bgd_m = np.zeros((1, 65), np.float64)
        fgd_m = np.zeros((1, 65), np.float64)
        if np.any(gc_mask == cv2.GC_FGD) or np.sum(gc_mask == cv2.GC_PR_FGD) > 40:
            cv2.grabCut(small, gc_mask, None, bgd_m, fgd_m, 2, cv2.GC_INIT_WITH_MASK)
            bin_mask = np.where((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
        else:
            bin_mask = (fg_cand.astype(np.uint8) * 255)
    except Exception:
        bin_mask = (fg_cand.astype(np.uint8) * 255)

    # Keep largest connected foreground region (removes stray background lamp/noise blobs)
    num_lbls, lbls, stats, _ = cv2.connectedComponentsWithStats(bin_mask, connectivity=8)
    if num_lbls > 1:
        areas = stats[1:, cv2.CC_STAT_AREA]
        largest_idx = 1 + int(np.argmax(areas))
        bin_mask = np.where(lbls == largest_idx, 255, 0).astype(np.uint8)

    # Smooth & feather edges with v5.0 Edge-Preserving Guided Filter (locks alpha matte tightly to hair/shoulder edges)
    k_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    bin_mask = cv2.morphologyEx(bin_mask, cv2.MORPH_CLOSE, k_close)
    soft = cv2.GaussianBlur(bin_mask, (5, 5), 0).astype(np.float32) / 255.0
    refined = _guided_alpha_refine(small, soft, radius=6, eps=1e-3)
    return cv2.resize(refined, (w, h), interpolation=cv2.INTER_LINEAR)


def _guided_alpha_refine(guide_bgr: np.ndarray, alpha: np.ndarray, radius: int = 6, eps: float = 1e-3) -> np.ndarray:
    """Fast box-guided filter (He et al.) aligning soft foreground matte directly to real RGB luminance edges."""
    I = cv2.cvtColor(guide_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
    p = alpha.astype(np.float32)
    k = (2 * radius + 1, 2 * radius + 1)
    mean_I = cv2.boxFilter(I, cv2.CV_32F, k)
    mean_p = cv2.boxFilter(p, cv2.CV_32F, k)
    mean_Ip = cv2.boxFilter(I * p, cv2.CV_32F, k)
    cov_Ip = mean_Ip - mean_I * mean_p
    mean_II = cv2.boxFilter(I * I, cv2.CV_32F, k)
    var_I = mean_II - mean_I * mean_I
    a = cov_Ip / (var_I + eps)
    b = mean_p - a * mean_I
    mean_a = cv2.boxFilter(a, cv2.CV_32F, k)
    mean_b = cv2.boxFilter(b, cv2.CV_32F, k)
    q = mean_a * I + mean_b
    return np.clip(q, 0.0, 1.0)


def detect_matting_backend() -> dict[str, Any]:
    """Detect available neural person matting runtime (ONNX Runtime + local model or Guided GrabCut v5.0)."""
    from ..config import DATA_DIR

    has_ort = False
    providers: list[str] = []
    try:
        import onnxruntime as ort  # type: ignore

        has_ort = True
        providers = list(ort.get_available_providers())
    except Exception:
        pass
    model_path = DATA_DIR / "models" / "person_matting.onnx"
    if has_ort and model_path.exists():
        return {"backend": "onnx_neural_rvm", "onnxruntime": True, "providers": providers, "model": str(model_path)}
    return {
        "backend": "guided_bilateral_v5",
        "onnxruntime": has_ort,
        "providers": providers,
        "model": None,
    }


def apply_ai_depth_effects(
    input_path: str | Path,
    output_path: str | Path,
    studio_bokeh: bool = True,
    depth_headline: str | None = None,
    ai_bg_color: str | None = None,
    headline_accent: str = "#F59E0B",
    crf: int = 19,
) -> dict[str, Any]:
    """Green-Screenless AI Person Segmentation compositor:
    - Studio DSLR f/1.4 Bokeh background blur
    - Iconic Viral Text-Behind-Subject depth layer (giant typography passing behind speaker's head/shoulders!)
    - Optional instant AI background color swap
    """
    from PIL import Image, ImageDraw, ImageFont
    from ..config import get_font_path

    src = Path(input_path)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    info = probe_media(src)
    w, h = info["width"] or 720, info["height"] or 1280
    fps = info["fps"] or 30.0

    # Pre-render the giant depth-layer headline RGBA graphic once (for blazing-fast per-frame compositing!)
    text_layer_bgr = None
    text_layer_alpha = None
    if depth_headline:
        txt = depth_headline.strip().upper()
        pil_img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(pil_img)
        # Giant bold typography spanning across upper-behind-head zone
        lines = txt.split("\n") if "\n" in txt else ([txt] if len(txt) <= 10 else txt.split(" ", 1))
        font_sz = max(48, int(min(w, h) * (0.17 if len(lines) == 1 else 0.145)))
        try:
            font = ImageFont.truetype(get_font_path(bold=True), font_sz)
        except OSError:
            font = ImageFont.load_default()

        c = headline_accent.lstrip("#")
        rgb = (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)) if len(c) == 6 else (245, 158, 11)
        start_y = int(h * 0.16)
        for li, line in enumerate(lines):
            bb = draw.textbbox((0, 0), line, font=font)
            tw, th = bb[2] - bb[0], bb[3] - bb[1]
            tx = (w - tw) // 2
            ty = start_y + li * int(th * 1.18)
            # Subtle cinema shadow + bold amber/ivory fill
            fill = (*rgb, 240) if li == 0 else (248, 250, 252, 235)
            draw.text((tx + 4, ty + 4), line, fill=(8, 10, 14, 175), font=font)
            draw.text((tx, ty), line, fill=fill, font=font)

        rgba = np.asarray(pil_img, dtype=np.uint8)
        text_layer_bgr = cv2.cvtColor(rgba[:, :, :3], cv2.COLOR_RGB2BGR).astype(np.float32)
        text_layer_alpha = (rgba[:, :, 3:4].astype(np.float32) / 255.0)

    cap = cv2.VideoCapture(str(src))
    tmp_raw_vid = out.parent / f"._ai_depth_{out.stem}.mp4"
    writer = cv2.VideoWriter(str(tmp_raw_vid), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))

    # Recompute segmentation mask every 15 frames (2 Hz) with temporal EMA smoothing for crisp, jitter-free 30s renders!
    cached_mask: np.ndarray | None = None
    frame_idx = 0
    bg_solid = None
    if ai_bg_color:
        hc = ai_bg_color.lstrip("#")
        if len(hc) == 6:
            bg_solid = np.full((h, w, 3), (int(hc[4:6], 16), int(hc[2:4], 16), int(hc[0:2], 16)), dtype=np.float32)

    try:
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            if frame.shape[1] != w or frame.shape[0] != h:
                frame = cv2.resize(frame, (w, h))

            if cached_mask is None or frame_idx % 15 == 0:
                new_m = _segment_foreground_mask(frame)
                cached_mask = new_m if cached_mask is None else (0.55 * new_m + 0.45 * cached_mask)

            alpha = cached_mask[:, :, None]  # [H, W, 1]
            fg = frame.astype(np.float32)

            # 1. Background layer (solid swap or Studio DSLR bokeh blur + subtle cinema depth darken)
            if bg_solid is not None:
                bg = bg_solid.copy()
            elif studio_bokeh:
                # Quarter-res Gaussian bokeh for creamy lens blur at blazing speed
                small_bg = cv2.resize(frame, (max(32, w // 4), max(32, h // 4)))
                small_bg = cv2.GaussianBlur(small_bg, (15, 15), 0)
                bg = cv2.resize(small_bg, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32) * 0.88
            else:
                bg = fg.copy()

            # 2. Sandwich Giant Depth Headline BETWEEN background and speaker foreground!
            if text_layer_bgr is not None and text_layer_alpha is not None:
                bg = bg * (1.0 - text_layer_alpha) + text_layer_bgr * text_layer_alpha

            # 3. Composite razor-sharp speaker cleanly IN FRONT of blurred background & depth headline!
            comp = np.clip(fg * alpha + bg * (1.0 - alpha), 0, 255).astype(np.uint8)
            writer.write(comp)
            frame_idx += 1
    finally:
        cap.release()
        writer.release()

    # Re-mux with original audio into broadcast-universal H.264 yuv420p
    try:
        run_ffmpeg(
            [
                "-i",
                str(tmp_raw_vid),
                "-i",
                str(src),
                "-map",
                "0:v",
                "-map",
                "1:a?",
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
                "-shortest",
                "-movflags",
                "+faststart",
                str(out),
            ]
        )
    finally:
        tmp_raw_vid.unlink(missing_ok=True)

    return {
        "output_path": str(out),
        "frames_processed": frame_idx,
        "studio_bokeh": studio_bokeh,
        "depth_headline": depth_headline,
    }

