"""Written for CaseLens, not part of ForensiX: run the copied pipelines and write plain values.

    python -I caselens_run.py job.json result.json

It returns only the fields named here. ForensiX also forms a verdict and an overall score and reads
the whole EXIF block. None of that is passed on, so no verdict and no location can reach CaseLens.
Network access is switched off, and memory is limited, before anything of ForensiX is imported.
"""

import ctypes
import json
import logging
import os
import socket
import sys
from pathlib import Path


def _no_network(*_args, **_kwargs):
    raise OSError("network access is switched off here")


for name in ("connect", "connect_ex", "sendto", "bind"):
    setattr(socket.socket, name, _no_network)
socket.create_connection = socket.getaddrinfo = _no_network

MEMORY = 4 * 1024 ** 3  # bytes, so a small file that unpacks to a huge one cannot fill the computer


def limit_memory(most):
    """Put this process in a Windows job with a memory limit. Past it, an allocation fails."""
    class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("times", ctypes.c_int64 * 2), ("flags", ctypes.c_uint32),
                    ("working_set", ctypes.c_size_t * 2), ("processes", ctypes.c_uint32),
                    ("affinity", ctypes.c_size_t), ("classes", ctypes.c_uint32 * 2),
                    ("io", ctypes.c_uint64 * 6), ("process_memory", ctypes.c_size_t),
                    ("job_memory", ctypes.c_size_t), ("peaks", ctypes.c_size_t * 2)]
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = kernel.GetCurrentProcess.restype = ctypes.c_void_p
    job = ctypes.c_void_p(kernel.CreateJobObjectW(None, None))
    limits = Limits(flags=0x100, process_memory=most)  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
    if not (kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and kernel.AssignProcessToJobObject(job, ctypes.c_void_p(kernel.GetCurrentProcess()))):
        raise OSError("the memory limit could not be set")  # so nothing is read without it


# ForensiX writes its verdict on every file to a log on disk. Nothing may leave but the result below.
logging.disable(logging.CRITICAL)
logging.FileHandler = lambda *_args, **_kwargs: logging.NullHandler()

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["FORENSIX_CNN_DEVICE"] = "cpu"  # the graphics card stays free, and every run is the same
os.environ["FORENSIX_EMBEDDED_IMAGE_ANALYSIS"] = "0"  # pictures are checked only when added themselves

# What is read from an image's metadata. GPS is not in the list, so it is never passed on.
METADATA = ("file_format", "image_width", "image_height", "has_exif", "camera_make", "camera_model",
            "software_tag", "date_time_original", "date_time_digitized", "metadata_error")
STRICT, LOOSE = "CNN_HIGH_CONFIDENCE_FORGED", "CNN_FORGED_PROBABILITY"  # detector.py's own two


def image(path):
    from document_pipeline.embedded_image_analysis import (
        MIN_IMAGE_EDGE_PX, PHOTOGRAPHIC_FREQ_BAND, PHOTOGRAPHIC_NOISE_BLOCK_CV_FLOOR)
    from image_pipeline.detector import analyze_image

    found = analyze_image(path, save_heatmap=False)
    if found.get("error"):
        return {"error": "the image could not be read"}  # its own words can name the folder
    signals = found["signals"]
    if not signals.get("cnn_model_loaded"):
        return {"error": "the image model could not be used"}
    metadata = {k: signals["metadata"].get(k) for k in METADATA}
    strict = STRICT in found["flags"]
    frequency, grain = signals.get("freq_high_ratio"), signals.get("noise_block_cv")
    low, high = PHOTOGRAPHIC_FREQ_BAND
    edge = min(metadata["image_width"] or 0, metadata["image_height"] or 0)
    # The published error rates are for photographs, so it is said when an image is not like one.
    unlike = ("it is smaller than %d pixels" % MIN_IMAGE_EDGE_PX if edge < MIN_IMAGE_EDGE_PX else
              "its fine detail is not like a photograph's"
              if frequency is None or not low <= frequency <= high else
              "it has no camera grain, like a drawing or a screenshot"
              if grain is None or grain < PHOTOGRAPHIC_NOISE_BLOCK_CV_FLOOR else "")
    return {"score": signals["cnn_score"], "confidence": signals["cnn_confidence"],
            "above_strict": strict, "above_loose": strict or LOOSE in found["flags"],
            "frequency": frequency, "grain": grain, "unlike_photograph": unlike,
            "metadata": {k: v if v is None or isinstance(v, (bool, int, float)) else str(v)[:200]
                         for k, v in metadata.items()}}


def document(path):
    from core.document_pipeline_runner import analyze_document, module_states

    found = analyze_document(path, skip_llm=True)
    if found.report is None:
        return {"error": "the document could not be read"}
    return {"format": found.format_family,
            "indicators": {module: list(flags) for module, flags in found.flags_by_module.items()},
            "modules": module_states(found)}


def main(job, output):
    limit_memory(MEMORY)
    asked = json.loads(Path(job).read_text(encoding="utf-8"))
    work = {"image": image, "document": document}[asked["task"]]
    results = []
    for path in asked["files"]:
        try:
            results.append(work(path))
        except Exception as error:  # one bad file must not cost the others their result
            results.append({"error": type(error).__name__})
    Path(output).write_text(json.dumps(results), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:3])
