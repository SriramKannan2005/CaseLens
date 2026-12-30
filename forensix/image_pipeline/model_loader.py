"""
model_loader.py — Singleton CNN model loader for ForensiX
----------------------------------------------------------
Loads the trained forgery-classification model from models/model.pt
exactly once and exposes a single predict() entry point used by the detector,
the GradCAM module, and the PDF report.

The architecture is reconstructed from checkpoint["architecture"] so the weights
load cleanly regardless of which backbone was trained:

  "resnet18":              torchvision resnet18, fc -> Dropout(0.4) + Linear(512, 2)
  "fast":                  FastCNN (copied from scripts/train_cnn.py)
  "efficientnet[_b0]":     efficientnet_b0, classifier -> Dropout(0.4) + Linear(in, 2)

Label convention (from checkpoint): {0: AUTHENTIC, 1: FORGED}, so
P(FORGED) = softmax(logits)[1].

Public API:
    predict(image_input)  -> dict (see below)
    get_model()           -> (model, device, meta)   # used by gradcam.py
    is_loaded()           -> bool

predict() return schema:
    {
      "cnn_score":      float,        # P(FORGED) 0.0-1.0
      "cnn_label":      str,          # "AUTHENTIC" | "FORGED" | "UNKNOWN"
      "cnn_confidence": float,        # max(softmax)
      "cnn_arch":       str,          # e.g. "resnet18"
      "cnn_val_acc":    float,        # e.g. 0.9589
      "cnn_error":      Optional[str] # None on success
    }
"""

import os
import threading
from pathlib import Path
from typing import Optional, Union, Tuple

import numpy as np
import torch
import torch.nn as nn
from PIL import Image
from torchvision import models
from torchvision import transforms as T

# Depth note: modules/image/ -> image_pipeline/ in the 2026-08-15 reorg, so the
# repo root is two hops up, not three. Weights moved to models/ in the same pass.
ROOT = Path(__file__).resolve().parent.parent
MODEL_PATH = ROOT / "models" / "model.pt"

_DEFAULT_MEAN = [0.485, 0.456, 0.406]
_DEFAULT_STD = [0.229, 0.224, 0.225]

# ── Module-level singletons ──────────────────────────────────────────────────
_MODEL: Optional[nn.Module] = None
_DEVICE: Optional[torch.device] = None
_META: Optional[dict] = None
_TRANSFORM: Optional[T.Compose] = None
_LOAD_ERROR: Optional[str] = None

# Guards the one-time _load() so concurrent first-callers (e.g. simultaneous
# requests once a Flask API fronts this) cannot both run torch.load +
# load_state_dict at once and race on the singletons.
_LOAD_LOCK = threading.Lock()


# ── Architectures ────────────────────────────────────────────────────────────

class FastCNN(nn.Module):
    """Compact 4-block CNN — must match scripts/train_cnn.py FastCNN exactly."""

    def __init__(self, img_size: int = 32):
        super().__init__()
        self.features = nn.Sequential(
            # Block 1 — 32->16
            nn.Conv2d(3, 32, 3, padding=1), nn.BatchNorm2d(32), nn.ReLU(),
            nn.Conv2d(32, 32, 3, padding=1), nn.BatchNorm2d(32), nn.ReLU(),
            nn.MaxPool2d(2),
            # Block 2 — 16->8
            nn.Conv2d(32, 64, 3, padding=1), nn.BatchNorm2d(64), nn.ReLU(),
            nn.Conv2d(64, 64, 3, padding=1), nn.BatchNorm2d(64), nn.ReLU(),
            nn.MaxPool2d(2),
            # Block 3 — 8->4
            nn.Conv2d(64, 128, 3, padding=1), nn.BatchNorm2d(128), nn.ReLU(),
            nn.Conv2d(128, 128, 3, padding=1), nn.BatchNorm2d(128), nn.ReLU(),
            nn.MaxPool2d(2),
            # Block 4 — 4->2
            nn.Conv2d(128, 256, 3, padding=1), nn.BatchNorm2d(256), nn.ReLU(),
            nn.MaxPool2d(2),
        )
        spatial = img_size // 16  # after 4 poolings
        self.classifier = nn.Sequential(
            nn.Flatten(),
            nn.Linear(256 * spatial * spatial, 512),
            nn.ReLU(),
            nn.Dropout(0.4),
            nn.Linear(512, 2),
        )

    def forward(self, x):
        return self.classifier(self.features(x))


def _build_architecture(architecture: str, img_size: int) -> nn.Module:
    """Reconstruct the model architecture so the checkpoint state_dict loads strictly."""
    arch = (architecture or "resnet18").lower()

    if arch == "resnet18":
        m = models.resnet18(weights=None)
        m.fc = nn.Sequential(nn.Dropout(0.4), nn.Linear(512, 2))
        return m

    if arch in ("efficientnet", "efficientnet_b0"):
        m = models.efficientnet_b0(weights=None)
        in_f = m.classifier[1].in_features
        m.classifier = nn.Sequential(nn.Dropout(0.4), nn.Linear(in_f, 2))
        return m

    if arch == "fast":
        return FastCNN(img_size)

    raise ValueError(f"Unknown architecture in checkpoint: {architecture!r}")


# ── Loader ───────────────────────────────────────────────────────────────────

def _resolve_device() -> torch.device:
    """Pick the CNN's device, honouring a FORENSIX_CNN_DEVICE override.

    Default is unchanged: CUDA when available, else CPU.

    The override exists because this process and Ollama share one 8GB GPU.

    PHASE 18 RE-MEASUREMENT — the figure previously quoted here was wrong, and it
    was wrong in the direction that makes people avoid the GPU unnecessarily.
    Measured on the RTX 4060 Laptop (8188 MiB) with nvidia-smi:

        baseline, nothing loaded                 1394 MiB
        + torch CUDA context                     1488 MiB   (context = ~94 MiB)
        + resnet18 predict                       1623 MiB
        + Grad-CAM                               1667 MiB   (+273 over baseline)
        after torch.cuda.empty_cache()           1659 MiB   (releases 8 MiB)

    So this process costs ~265 MiB while idle-but-initialised, NOT ~4.2GB. A real
    three-specialist panel peaks at 7600-7793 MiB of 8188 with the CNN on CUDA,
    i.e. it fits, with 400-600 MiB to spare. The Phase 10 hang that produced the
    4.2GB claim is not reproducible on current code; keep_alive=0 (provider.py)
    and the sequential specialist loop landed in the meantime and appear to have
    resolved it.

    empty_cache() still cannot help much, for a reason worth stating precisely:
    resnet18 only ever reserves ~140 MiB, and the remaining ~125 MiB is the CUDA
    context itself, which empty_cache() cannot free by design. Only never
    creating the context — this override — removes it.

    Set FORENSIX_CNN_DEVICE=cpu when you want that last ~265 MiB of headroom
    back: long full-panel batches on a card that is also driving a desktop.
    resnet18 on one 224x224 image costs ~20ms on CPU, nothing next to a ~40s
    specialist call, and the weights and arithmetic are identical — only the
    placement changes.
    """
    override = (os.getenv("FORENSIX_CNN_DEVICE") or "").strip().lower()
    if override in ("cpu", "cuda"):
        if override == "cuda" and not torch.cuda.is_available():
            return torch.device("cpu")
        return torch.device(override)
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def _load() -> bool:
    """Load model.pt into the module singletons. Returns True on success."""
    global _MODEL, _DEVICE, _META, _TRANSFORM, _LOAD_ERROR

    # Fast path (no lock) once loaded / permanently failed.
    if _MODEL is not None:
        return True
    if _LOAD_ERROR is not None:
        return False  # previous attempt failed — don't retry on every call

    with _LOAD_LOCK:
        # Re-check inside the lock: another thread may have finished loading
        # (or failed) while we were waiting.
        if _MODEL is not None:
            return True
        if _LOAD_ERROR is not None:
            return False

        if not MODEL_PATH.exists():
            _LOAD_ERROR = f"model.pt not found at {MODEL_PATH}"
            return False

        return _load_locked()


def _load_locked() -> bool:
    """Actual load body; runs with _LOAD_LOCK held."""
    global _MODEL, _DEVICE, _META, _TRANSFORM, _LOAD_ERROR
    try:
        _DEVICE = _resolve_device()
        checkpoint = torch.load(MODEL_PATH, map_location=_DEVICE, weights_only=False)

        if isinstance(checkpoint, dict) and "model_state_dict" in checkpoint:
            state_dict = checkpoint["model_state_dict"]
            architecture = checkpoint.get("architecture", "resnet18")
            img_size = int(checkpoint.get("img_size", 224))
            val_acc = float(checkpoint.get("val_acc", checkpoint.get("best_val_acc", 0.0)))
            norm = checkpoint.get("imagenet_norm") or {}
            label_conv = checkpoint.get("label_convention") or {"0": "AUTHENTIC", "1": "FORGED"}
        else:
            # Bare state_dict fallback
            state_dict = checkpoint
            architecture, img_size, val_acc = "resnet18", 224, 0.0
            norm, label_conv = {}, {"0": "AUTHENTIC", "1": "FORGED"}

        mean = norm.get("mean", _DEFAULT_MEAN)
        std = norm.get("std", _DEFAULT_STD)

        model = _build_architecture(architecture, img_size)
        model.load_state_dict(state_dict, strict=True)
        model.to(_DEVICE)
        model.eval()

        _MODEL = model
        _META = {
            "architecture": architecture,
            "img_size": img_size,
            "val_acc": val_acc,
            "mean": mean,
            "std": std,
            "label_convention": {str(k): str(v) for k, v in label_conv.items()},
        }
        _TRANSFORM = T.Compose([
            T.Resize((img_size, img_size)),
            T.ToTensor(),
            T.Normalize(mean, std),
        ])
        return True

    except Exception as e:  # noqa: BLE001 — surface any load failure to caller
        _LOAD_ERROR = f"Failed to load model.pt: {e}"
        _MODEL = None
        return False


def _to_pil(image_input: Union[str, Path, Image.Image, np.ndarray]) -> Image.Image:
    """Coerce any supported input into an RGB PIL.Image."""
    if isinstance(image_input, Image.Image):
        return image_input.convert("RGB")
    if isinstance(image_input, np.ndarray):
        return Image.fromarray(image_input.astype(np.uint8)).convert("RGB")
    if isinstance(image_input, (str, Path)):
        return Image.open(str(image_input)).convert("RGB")
    raise TypeError(f"Unsupported image_input type: {type(image_input)}")


# ── Public API ───────────────────────────────────────────────────────────────

def is_loaded() -> bool:
    return _load()


def get_model() -> Tuple[nn.Module, torch.device, dict]:
    """
    Return (model, device, meta) for downstream use (e.g. GradCAM).
    Raises RuntimeError if the model could not be loaded.
    """
    if not _load():
        raise RuntimeError(_LOAD_ERROR or "model not loaded")
    return _MODEL, _DEVICE, _META


def predict(image_input: Union[str, Path, Image.Image, np.ndarray]) -> dict:
    """
    Run the trained CNN on a single image.

    Args:
        image_input: PIL.Image, numpy ndarray, or path (str / Path) to an image.

    Returns:
        dict with cnn_score, cnn_label, cnn_confidence, cnn_arch, cnn_val_acc,
        cnn_error (see module docstring). On any failure returns a safe dict with
        cnn_score=0.5, cnn_label="UNKNOWN", cnn_confidence=0.0 and cnn_error set.
    """
    if not _load():
        return {
            "cnn_score": 0.5,
            "cnn_label": "UNKNOWN",
            "cnn_confidence": 0.0,
            "cnn_arch": "unknown",
            "cnn_val_acc": 0.0,
            "cnn_error": _LOAD_ERROR,
        }

    try:
        img = _to_pil(image_input)
        tensor = _TRANSFORM(img).unsqueeze(0).to(_DEVICE)

        with torch.no_grad():
            logits = _MODEL(tensor)
            probs = torch.softmax(logits, dim=1)[0]

        # Label convention: index 1 == FORGED, index 0 == AUTHENTIC
        forged_prob = float(probs[1].item())
        confidence = float(probs.max().item())
        pred_idx = int(probs.argmax().item())
        label = _META["label_convention"].get(str(pred_idx), "UNKNOWN")

        return {
            "cnn_score": round(forged_prob, 4),
            "cnn_label": label,
            "cnn_confidence": round(confidence, 4),
            "cnn_arch": _META["architecture"],
            "cnn_val_acc": round(_META["val_acc"], 4),
            "cnn_error": None,
        }

    except Exception as e:  # noqa: BLE001
        return {
            "cnn_score": 0.5,
            "cnn_label": "UNKNOWN",
            "cnn_confidence": 0.0,
            "cnn_arch": _META["architecture"] if _META else "unknown",
            "cnn_val_acc": _META["val_acc"] if _META else 0.0,
            "cnn_error": str(e),
        }
