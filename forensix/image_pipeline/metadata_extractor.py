"""
metadata_extractor.py — EXIF & Image Origin Metadata Analysis for ForensiX
---------------------------------------------------------------------------
Extracts EXIF/metadata signals that indicate image origin and editing history.

Key signals produced:
  has_exif            — bool: EXIF block present in file
  software_tag        — editing software string if present (Photoshop, GIMP, etc.)
  camera_make         — camera manufacturer if present
  camera_model        — camera model if present
  date_time_original  — original capture timestamp
  date_time_digitized — digitization timestamp
  file_format         — PNG / JPEG / etc.
  c2pa_present        — bool: a C2PA/Content Credentials manifest was found
  c2pa_claim_generator— declared generating tool from the signed manifest
  metadata_flags      — list of forensic flag strings raised

Forensic flag logic:
  MISSING_EXIF_ON_JPEG    → JPEG with no EXIF (likely re-saved/edited)
  MISSING_EXIF_ON_PNG     → PNG with no EXIF (common for AI-generated images)
  EDITING_SOFTWARE_DETECTED → explicit editor name in Software EXIF tag
  NO_CAMERA_DATA          → no Make/Model (consistent with AI generation or screenshot)
  TIMESTAMP_MISMATCH      → DateTimeOriginal != DateTimeDigitized
  AI_GENERATOR_SIGNATURE  → software/C2PA claim matches known AI tool names
  C2PA_MANIFEST_PRESENT   → signed Content Credentials present (strong provenance)

IMPORTANT: metadata evidence is CORROBORATING, never load-bearing (fixed 0.15
weight in detector.py). EXIF/C2PA tags are trivially stripped or spoofed and most
social platforms strip EXIF on upload, so these flags only nudge the aggregated
score — a verdict must never rest on a metadata keyword alone. State this in the
paper's methods section as a named limitation.
"""

import json
from pathlib import Path
from typing import Optional

# PIL / Pillow — use getexif() on JPEG, info dict on PNG
from PIL import Image
from PIL.ExifTags import TAGS

# ─── Optional C2PA / Content Credentials support ──────────────────────────────
# c2pa-python is optional. On this project's Python 3.9 the only working version
# is the pinned c2pa-python==0.4.0 (read_file API); 0.5+ needs `cryptography`
# and 0.8+ needs Python 3.10+. The signal degrades gracefully to "unavailable"
# when the library is absent, so it is NOT a hard install requirement.
try:
    import c2pa as _c2pa            # type: ignore
    _C2PA_AVAILABLE = True
except Exception:                    # noqa: BLE001
    _c2pa = None
    _C2PA_AVAILABLE = False

# ─── Known AI generation software signatures ─────────────────────────────────
# NOTE: metadata evidence is CORROBORATING, never load-bearing. EXIF Software
# tags and even C2PA claim_generators are trivially stripped or spoofed (most
# social platforms strip EXIF on upload). These flags should only ever nudge the
# aggregated score (metadata carries a fixed 0.15 weight in detector.py) — a
# verdict must never rest on a metadata keyword alone.
AI_SOFTWARE_KEYWORDS = {
    # Diffusion / GAN generators
    "stable diffusion", "sdxl", "midjourney", "dall-e", "dall·e", "dalle",
    "firefly", "adobe firefly", "imagen", "openai", "chatgpt", "gpt-4o",
    "comfyui", "automatic1111", "invokeai", "leonardo", "runway", "runwayml",
    "bing image creator", "flux", "black forest labs", "ideogram", "recraft",
    "playground", "playground ai", "krea", "nightcafe", "starryai", "dreamstudio",
    "novelai", "fooocus", "gemini", "nano banana", "grok", "aurora",
    "qwen-image", "seedream", "hidream", "reve",
    # Video / frame generators (frames may be exported as images)
    "sora", "kling", "hailuo", "pika", "luma", "veo", "wan", "seedance",
}

# ─── Known editing software keywords ─────────────────────────────────────────
EDITING_SOFTWARE_KEYWORDS = {
    "photoshop", "gimp", "lightroom", "affinity photo", "affinity",
    "paint.net", "canva", "snapseed", "pixelmator", "photopea",
    "capture one", "darktable", "rawtherapee", "krita", "luminar",
    "topaz", "facetune", "picsart", "fotor", "befunky", "acdsee",
    "paintshop", "corel", "photoscape", "polarr", "vsco",
}


def check_c2pa(image_path: str) -> dict:
    """
    Read C2PA / Content Credentials (a signed provenance manifest embedded in the
    file). Presence of a valid manifest is a much stronger provenance signal than
    an EXIF Software keyword — it is cryptographically signed and records the
    creation/edit chain (and whether an AI tool was declared). Absence just means
    "no credentials" (the common case) and is only informative for an image that
    otherwise claims camera-original provenance.

    Returns (all keys always present):
      c2pa_available     — bool: is the c2pa library installed
      c2pa_present       — bool: a manifest was found and parsed
      c2pa_status        — 'no_credentials' | 'credentials_present' |
                           'library_not_installed' | 'error'
      c2pa_claim_generator — the declared generating tool, if any
      c2pa_title         — manifest title, if any
      c2pa_error         — error string on failure, else None
    """
    out = {
        "c2pa_available":       _C2PA_AVAILABLE,
        "c2pa_present":         False,
        "c2pa_status":          "library_not_installed" if not _C2PA_AVAILABLE else "no_credentials",
        "c2pa_claim_generator": None,
        "c2pa_title":           None,
        "c2pa_error":           None,
    }
    if not _C2PA_AVAILABLE:
        return out
    try:
        raw = _c2pa.read_file(image_path, None)
        data = json.loads(raw) if isinstance(raw, str) else (raw or {})
        active = data.get("active_manifest")
        manifests = data.get("manifests", {})
        manifest = manifests.get(active, {}) if active else {}
        out["c2pa_present"] = True
        out["c2pa_status"] = "credentials_present"
        out["c2pa_claim_generator"] = manifest.get("claim_generator")
        out["c2pa_title"] = manifest.get("title")
    except Exception as e:  # noqa: BLE001
        # ManifestNotFound is the normal "no credentials" case, not an error.
        if "ManifestNotFound" in type(e).__name__ or "no JUMBF" in str(e):
            out["c2pa_status"] = "no_credentials"
        else:
            out["c2pa_status"] = "error"
            out["c2pa_error"] = str(e)
    return out


def extract_metadata(image_path: str) -> dict:
    """
    Extract EXIF and image-format metadata from any supported image file.

    Returns a flat dict ready to be stored as signals["metadata"].
    All fields are present; missing values are None or False.
    """
    path = Path(image_path)
    result = {
        "has_exif":            False,
        "file_format":         path.suffix.upper().lstrip("."),
        "software_tag":        None,
        "camera_make":         None,
        "camera_model":        None,
        "date_time_original":  None,
        "date_time_digitized": None,
        "image_width":         None,
        "image_height":        None,
        "color_space":         None,
        "file_size_bytes":     None,
        "file_size_kb":        None,
        "metadata_flags":      [],
        "metadata_error":      None,
        "raw_exif_count":      0,
    }

    # C2PA / Content Credentials (optional, graceful when lib absent).
    c2pa_info = check_c2pa(image_path)
    result.update(c2pa_info)

    # File size — used to detect social-media recompression (WhatsApp etc.)
    try:
        size_bytes = path.stat().st_size
        result["file_size_bytes"] = size_bytes
        result["file_size_kb"] = round(size_bytes / 1024.0, 1)
    except Exception:
        size_bytes = None

    try:
        img = Image.open(image_path)
        result["image_width"]  = img.width
        result["image_height"] = img.height
        result["color_space"]  = img.mode

        # ── Try EXIF (works on JPEG, TIFF, some PNG with exif chunk) ──────────
        exif_data = {}
        try:
            raw_exif = img.getexif()
            if raw_exif:
                exif_data = {TAGS.get(k, str(k)): v for k, v in raw_exif.items()}
                result["has_exif"]       = True
                result["raw_exif_count"] = len(exif_data)
        except Exception:
            pass

        # ── Also check PNG info dict (may carry metadata even without EXIF) ──
        png_info = {}
        if hasattr(img, "info") and img.info:
            png_info = img.info

        # ── Extract key fields ────────────────────────────────────────────────
        result["software_tag"]        = (exif_data.get("Software")
                                          or png_info.get("Software")
                                          or png_info.get("software"))
        result["camera_make"]         = exif_data.get("Make")
        result["camera_model"]        = exif_data.get("Model")
        result["date_time_original"]  = exif_data.get("DateTimeOriginal")
        result["date_time_digitized"] = exif_data.get("DateTimeDigitized")

        # Clean up string fields
        for field in ("software_tag", "camera_make", "camera_model",
                      "date_time_original", "date_time_digitized"):
            v = result[field]
            if isinstance(v, bytes):
                result[field] = v.decode("utf-8", errors="replace").strip()
            elif isinstance(v, str):
                result[field] = v.strip() or None

        # ── Forensic flag logic ───────────────────────────────────────────────
        flags = []
        fmt = result["file_format"]
        # Fold the C2PA claim_generator into the software string so the AI/editing
        # keyword checks also see the (stronger, signed) provenance declaration.
        sw  = " ".join(filter(None, [
            (result["software_tag"] or ""),
            (result.get("c2pa_claim_generator") or ""),
        ])).lower()

        # EXIF absence flags
        if not result["has_exif"]:
            if fmt in ("JPG", "JPEG"):
                flags.append("MISSING_EXIF_ON_JPEG")
            elif fmt == "PNG":
                flags.append("MISSING_EXIF_ON_PNG")

        # No camera hardware data — consistent with AI generation or screengrab
        if not result["camera_make"] and not result["camera_model"]:
            flags.append("NO_CAMERA_DATA")

        # AI generation software signature
        if sw and any(kw in sw for kw in AI_SOFTWARE_KEYWORDS):
            flags.append("AI_GENERATOR_SIGNATURE")

        # Editing software signature
        if sw and any(kw in sw for kw in EDITING_SOFTWARE_KEYWORDS):
            flags.append("EDITING_SOFTWARE_DETECTED")

        # C2PA / Content Credentials present — distinct, signed provenance flag.
        if result.get("c2pa_present"):
            flags.append("C2PA_MANIFEST_PRESENT")

        # Timestamp mismatch
        dto = result["date_time_original"]
        dtd = result["date_time_digitized"]
        if dto and dtd and dto != dtd:
            flags.append("TIMESTAMP_MISMATCH")

        # ── Social-media (WhatsApp) recompression ─────────────────────────────
        # WhatsApp re-encodes shared photos as JPEG, stripping EXIF down to
        # nothing (or a handful of orientation/size tags) and compressing the
        # file well under ~500KB. A JPEG with little/no EXIF AND a small file
        # size is consistent with this benign social-media pipeline rather than
        # malicious tampering, so we flag it to soften the metadata penalty.
        WHATSAPP_MAX_BYTES = 500 * 1024   # 500 KB
        WHATSAPP_MAX_EXIF  = 4            # "minimal EXIF" threshold
        minimal_exif = (not result["has_exif"]) or result["raw_exif_count"] <= WHATSAPP_MAX_EXIF
        if (fmt in ("JPG", "JPEG")
                and minimal_exif
                and size_bytes is not None
                and size_bytes < WHATSAPP_MAX_BYTES):
            flags.append("POSSIBLE_WHATSAPP_RECOMPRESSION")

        result["metadata_flags"] = flags

    except Exception as e:
        result["metadata_error"] = str(e)

    return result

