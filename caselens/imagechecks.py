"""Scores for an added image from the copied ForensiX model, with what is known about its errors.

The score is shown with two settings, strict and loose, and how often each was wrong when ForensiX
measured it. It is no pass or fail and no flag. Nothing here reads or keeps a location.
"""

from caselens import forensix

# From ForensiX's docs/PHASE27_EMBEDDED_IMAGE_PROBE.md: 400 unchanged and 400 changed photographs of
# the public CASIA v2 set, with the model file that forensix.py insists on.
PHOTOS = 400
SETTINGS = (  # name, rule, key, unchanged ones above it, changed ones above it
    ("Strict", "score above 0.8, and model confidence above 0.85", "above_strict", 2, 43),
    ("Loose", "score above 0.6", "above_loose", 63, 326))
SCORE = ("The score is a number from the model between 0 and 1. It is not the chance that this image was"
         " changed.")
MEANING = ("Above a setting does not show that the image was changed, and not above one does not show that"
           " it was not: of 400 changed photographs, the strict setting missed 357 and the loose one"
           " missed 74.")
MEASURED = ("Measured by ForensiX on photographs of the public CASIA v2 set, not on this case's images. Its"
            " model was trained on pictures from the same set, so the real error rates may be higher."
            " Pictures made by an AI, and pictures sent through a chat app, were not measured here.")
UNLIKE = "The measured error rates are for photographs, and they do not apply to this image: {}."
FIELDS = {"file_format": "Format", "camera_make": "Camera make", "camera_model": "Camera model",
          "software_tag": "Software", "date_time_original": "Taken, as stored",
          "date_time_digitized": "Digitised, as stored"}
STORED = ("These are only what the file says about itself. They can be missing, wrong or changed. A location"
          " in the file is not shown or recorded.")


def check(data, ending):
    """The scores and listed metadata of one image, ready to be recorded."""
    found = forensix.run(forensix.IMAGE, [(data, ending)])[0]
    if found.get("error"):
        raise ValueError(found["error"])
    return {**found, "model_sha256": forensix.MODEL_SHA256, "forensix": forensix.SOURCE}


def rate(number):
    return f"{number} of {PHOTOS} ({number / PHOTOS:.1%})"


def rows(result):
    """[(setting, rule, where this image is, unchanged ones above it, changed ones above it), ...]"""
    return [(name, rule, "above this setting" if result[key] else "not above this setting",
             rate(unchanged), rate(changed)) for name, rule, key, unchanged, changed in SETTINGS]


def metadata(result):
    stored = result["metadata"]
    size = f"{stored['image_width']} x {stored['image_height']} pixels"
    return [["Size", size]] + [[name, stored[key] or "not stored"] for key, name in FIELDS.items()]
