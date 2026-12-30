"""
noise_analyzer.py — Noise Texture & Frequency Analysis for ForensiX
--------------------------------------------------------------------
Detects AI-generated images (ChatGPT/DALL-E, Midjourney, SD) using signals
that remain effective even when ELA returns near-zero (which it always does
on AI-generated PNGs that have no prior JPEG compression history).

Signals produced:
  noise_score           — composite 0–1 suspicion score (0=clean, 1=AI/tampered)
  noise_block_cv        — robust noise coefficient of variation (MAD/median)
  noise_mean            — mean local noise across image
  noise_std_of_stds     — std dev of block noise levels
  freq_high_ratio       — fraction of DCT energy in high-frequency bands
  freq_uniformity       — flatness of frequency spectrum
  freq_peak_score       — strength (robust sigma) of the strongest periodic
                          spectral peak (GAN/diffusion upsampling tell); NEW,
                          diagnostic only, not yet in the weighted score
  freq_peak_count       — number of strong (>6 sigma) periodic spectral peaks
  bg_min_corner_std     — minimum corner patch std (AI backgrounds are perfectly flat)
  bg_mean_corner_std    — mean of all four corner patch stds
  ai_smooth_flag        — True if image is suspiciously smooth

Key thresholds (originally derived from the ChatGPT vs real photo comparison):
  bg_min_corner_std < 3.0  → AI-generated (perfectly rendered background)
  bg_min_corner_std < 1.0  → near-certain AI generation (pure white/solid bg)
  noise_block_cv > 1.0     → highly heterogeneous (many flat + some high blocks)

Holdout validation (Phase 4, evaluation/calibrate_noise.py against the Phase 0
split, forged-vs-authentic ROC-AUC):
  * These thresholds target FULL-SIZE AI-generated PNGs. On the CIFAKE (32x32
    GAN) + CASIA (splicing) holdout they are weak discriminators:
    bg_min_corner_std AUC≈0.53, noise_block_cv AUC≈0.49 (both ≈ chance) —
    the corner-background heuristic is meaningless at 32x32 and irrelevant to
    splices; freq_high_ratio AUC≈0.59 overall / 0.77 on CIFAKE.
  * The composite noise_score is the strongest single feature (AUC≈0.71 overall,
    0.87 CIFAKE, 0.81 CASIA).
  DECISION: the constants are intentionally NOT overwritten with holdout-optimal
  values — that would overfit to CIFAKE/CASIA and degrade the full-size-AI use
  case these signals exist for. Phase 6's fusion grid-search re-weights the whole
  noise_component on the holdout, which is the proper place to down-weight these.
"""

import numpy as np
from PIL import Image


# ─── Thresholds ───────────────────────────────────────────────────────────────
AI_BG_STD_CRITICAL  = 1.0   # min corner std below this = near-certain AI
AI_BG_STD_WARNING   = 3.0   # min corner std below this = suspicious
FREQ_LOW_THRESHOLD  = 0.12  # freq_high_ratio below this = suspiciously smooth


def _spectral_peak_signals(fft_mag: np.ndarray, dc_exclude_frac: float = 0.06) -> tuple:
    """
    Detect periodic spectral peaks — the hallmark of GAN/diffusion upsampling
    (transposed conv / nearest-neighbour upsampling leaves a regular grid of
    peaks in the frequency spectrum that radial energy stats alone miss).

    Method: subtract the natural radial 1/f baseline (mean magnitude per integer
    radius) from the shifted magnitude spectrum, so only anomalous peaks remain,
    then normalise the residual by its robust scale (MAD).

    Returns (freq_peak_score, freq_peak_count):
      freq_peak_score — height of the strongest off-DC periodic peak in robust-
                        sigma units (higher = stronger periodic artifact).
      freq_peak_count — number of residual peaks above 6 sigma outside the DC core.
    Diagnostic only — NOT folded into noise_score or the aggregator here.
    """
    fh, fw = fft_mag.shape
    cy, cx = fh // 2, fw // 2
    yy, xx = np.ogrid[:fh, :fw]
    radius = np.sqrt((yy - cy) ** 2 + (xx - cx) ** 2)
    r_int = radius.astype(np.int32)

    # Radial baseline: mean magnitude at each integer radius.
    r_max = int(r_int.max())
    if r_max < 2:
        return 0.0, 0
    sums = np.bincount(r_int.ravel(), weights=fft_mag.ravel(), minlength=r_max + 1)
    counts = np.bincount(r_int.ravel(), minlength=r_max + 1).astype(np.float64)
    baseline_by_r = sums / np.maximum(counts, 1)
    residual = fft_mag - baseline_by_r[r_int]

    # Exclude the DC core (low frequencies dominate and are not periodic peaks).
    dc_r = max(1.0, dc_exclude_frac * min(fh, fw))
    outside = radius > dc_r
    res_out = residual[outside]
    if res_out.size == 0:
        return 0.0, 0

    med = float(np.median(res_out))
    mad = float(np.median(np.abs(res_out - med))) + 1e-9
    res_norm = (res_out - med) / (1.4826 * mad)   # robust z-score

    freq_peak_score = float(np.max(res_norm))
    freq_peak_count = int(np.sum(res_norm > 6.0))
    return round(freq_peak_score, 4), freq_peak_count


def _to_gray(image_path: str) -> np.ndarray:
    return np.array(Image.open(image_path).convert("L"), dtype=np.float32)


def _to_rgb(image_path: str) -> np.ndarray:
    return np.array(Image.open(image_path).convert("RGB"), dtype=np.float32)


def analyze_noise(image_path: str, block_size: int = 8,
                  include_maps: bool = False) -> dict:
    """
    Compute noise texture and frequency signals from an image.

    Args:
        image_path:   image to analyse.
        block_size:   edge of the square blocks local noise is measured over.
        include_maps: additionally return `block_std_map`, the per-block
                      standard deviations reshaped to their (rows, cols) grid.
                      DISPLAY ONLY and off by default — it is an array, not a
                      signal, and callers that merge this dict into a
                      ForensixResult must not pick it up by accident. It costs
                      one reshape: the values are already computed for
                      noise_mean / noise_std_of_stds / noise_block_cv below.

    Returns:
        dict of noise/frequency signals ready to merge into detector signals dict.
    """
    try:
        gray = _to_gray(image_path)
        arr  = _to_rgb(image_path)
        h, w = gray.shape

        # ── 1. Block noise (local std per block) ─────────────────────────────
        # n_rows/n_cols mirror the loop bounds so the flat list can be folded
        # back into its grid without re-deriving the geometry (and silently
        # disagreeing with it if these bounds ever change).
        n_rows = n_cols = 0
        block_stds = []
        for i in range(0, h - block_size, block_size):
            n_rows += 1
            n_cols = 0
            for j in range(0, w - block_size, block_size):
                n_cols += 1
                block = gray[i:i + block_size, j:j + block_size]
                block_stds.append(float(np.std(block)))
        block_stds = np.array(block_stds)

        noise_mean     = float(np.mean(block_stds))
        noise_std_stds = float(np.std(block_stds))

        # Robust CV: median absolute deviation / median
        # More stable than std/mean when many blocks are near-zero (flat bg)
        med_bs = np.median(block_stds)
        mad_bs = np.median(np.abs(block_stds - med_bs))
        noise_block_cv = float(mad_bs / (med_bs + 1e-9))

        # ── 2. Background uniformity — KEY AI-detection signal ────────────────
        # Sample the four corners (most likely to be background in portraits)
        # AI-generated images: perfectly rendered white/solid bg → std < 1.0
        # Real photographs:    real-world texture/noise → std typically > 5.0
        patch_size = max(32, min(h, w) // 8)
        patches = [
            arr[:patch_size, :patch_size],            # top-left
            arr[:patch_size, -patch_size:],            # top-right
            arr[-patch_size:, :patch_size],            # bottom-left
            arr[-patch_size:, -patch_size:],           # bottom-right
        ]
        patch_stds = [float(np.std(p)) for p in patches]
        bg_min_corner_std  = float(min(patch_stds))
        bg_mean_corner_std = float(np.mean(patch_stds))

        # ── 3. Frequency domain (FFT magnitude spectrum) ──────────────────────
        crop_size = min(256, h, w)
        cy, cx = h // 2, w // 2
        half   = crop_size // 2
        crop   = gray[cy - half:cy + half, cx - half:cx + half]

        fft     = np.fft.fft2(crop)
        fft_mag = np.abs(np.fft.fftshift(fft))
        total_e = float(np.sum(fft_mag))

        if total_e < 1e-6:
            freq_high_ratio = 0.0
            freq_uniformity = 1.0
            freq_peak_score = 0.0
            freq_peak_count = 0
        else:
            # Periodic spectral-peak detection (GAN/diffusion upsampling tell).
            # Diagnostic signals — NOT folded into noise_score / the aggregator
            # here (that wiring is Phase 6's job).
            freq_peak_score, freq_peak_count = _spectral_peak_signals(fft_mag)
            fh, fw = fft_mag.shape
            cy2, cx2 = fh // 2, fw // 2
            yy, xx   = np.ogrid[:fh, :fw]
            dist     = np.sqrt((yy - cy2) ** 2 + (xx - cx2) ** 2)
            inner_r  = 0.30 * min(fh, fw)
            high_e   = float(np.sum(fft_mag[dist > inner_r]))
            freq_high_ratio = high_e / total_e

            # Angular uniformity (8 sectors)
            sector_energies = []
            for s in range(8):
                a0 = s * (2 * np.pi / 8)
                a1 = (s + 1) * (2 * np.pi / 8)
                angle = np.arctan2(yy - cy2, xx - cx2) % (2 * np.pi)
                mask  = (angle >= a0) & (angle < a1)
                sector_energies.append(float(np.sum(fft_mag[mask])))
            se  = np.array(sector_energies)
            mse = float(np.mean(se))
            freq_uniformity = float(
                np.clip(1.0 - (np.std(se) / (mse + 1e-9)), 0.0, 1.0)
            )

        # ── 4. AI-smooth flag ─────────────────────────────────────────────────
        # Fires when background is suspiciously flat (strongest AI tell)
        ai_smooth_flag = bg_min_corner_std < AI_BG_STD_WARNING

        # ── 5. Composite noise_score ──────────────────────────────────────────
        # Weighted combination of the two most reliable signals:
        #   bg_min_corner_std: 0.0 (perfectly flat) → 1.0 (very noisy background)
        #   freq_high_ratio:   already 0–1 (higher = more high-freq content)
        #
        # For noise_score: 0 = authentic, 1 = suspicious
        #
        # Background component: penalise suspiciously flat backgrounds
        if bg_min_corner_std < AI_BG_STD_CRITICAL:
            bg_component = 0.9    # near-certain AI
        elif bg_min_corner_std < AI_BG_STD_WARNING:
            # Scale linearly between critical and warning threshold
            bg_component = 0.4 + 0.5 * (1.0 - (bg_min_corner_std - AI_BG_STD_CRITICAL)
                                              / (AI_BG_STD_WARNING - AI_BG_STD_CRITICAL))
        else:
            bg_component = 0.0

        # Freq component: very low high-freq = suspicious (but only mildly)
        freq_component = max(0.0, (FREQ_LOW_THRESHOLD - freq_high_ratio) / FREQ_LOW_THRESHOLD) \
                         if freq_high_ratio < FREQ_LOW_THRESHOLD else 0.0

        noise_score = float(np.clip(0.70 * bg_component + 0.30 * freq_component, 0.0, 1.0))

        signals = {
            "noise_score":         round(noise_score, 4),
            "noise_block_cv":      round(noise_block_cv, 4),
            "noise_mean":          round(noise_mean, 4),
            "noise_std_of_stds":   round(noise_std_stds, 4),
            "freq_high_ratio":     round(freq_high_ratio, 4),
            "freq_uniformity":     round(freq_uniformity, 4),
            "freq_peak_score":     freq_peak_score,
            "freq_peak_count":     freq_peak_count,
            "bg_min_corner_std":   round(bg_min_corner_std, 4),
            "bg_mean_corner_std":  round(bg_mean_corner_std, 4),
            "ai_smooth_flag":      ai_smooth_flag,
            "noise_error":         None,
        }
        if include_maps:
            signals["block_std_map"] = (
                block_stds.reshape(n_rows, n_cols)
                if n_rows and n_cols and block_stds.size == n_rows * n_cols
                else None
            )
        return signals

    except Exception as e:
        failed = {
            "noise_score":        None,
            "noise_block_cv":     None,
            "noise_mean":         None,
            "noise_std_of_stds":  None,
            "freq_high_ratio":    None,
            "freq_uniformity":    None,
            "freq_peak_score":    None,
            "freq_peak_count":    None,
            "bg_min_corner_std":  None,
            "bg_mean_corner_std": None,
            "ai_smooth_flag":     False,
            "noise_error":        str(e),
        }
        if include_maps:
            failed["block_std_map"] = None
        return failed
