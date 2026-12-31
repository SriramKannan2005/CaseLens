"""Scores for some frames of a video from the ForensiX image model. Experimental.

The model and its error rates are for photographs. Nobody measured them on video, whose compression
changes the fine detail that the model looks at. So they are switched off (FRAME_SCORES_ON in
filechecks.py) until they are measured on the owner's clips. If they are switched on, they stay on the
screen, frame by frame: no total, no flag, no summary and nothing in the report.
"""

from caselens import forensix, video
from caselens.filechecks import png

FRAMES = 12
LABEL = "Experimental, not measured on video"
MEANING = ("The image model was made for photographs. How often it is wrong on video frames is not known, so"
           " the error rates for images do not apply here. Video compression alone can change a score. Plain"
           " drawn frames that nobody had changed scored above both settings when this was built. A score"
           " says nothing about whether this video was changed.")
SAMPLED = ("Up to {} frames are scored, spread evenly from the first to the last. The other frames were not"
           " looked at.")
SETTINGS = "Strict: score above 0.8 and model confidence above 0.85. Loose: score above 0.6."


def sample(decoded):
    """The numbers of the frames to score, evenly spread, with the first and the last."""
    if decoded <= FRAMES:
        return list(range(decoded))
    return [round(n * (decoded - 1) / (FRAMES - 1)) for n in range(FRAMES)]


def check(data, facts):
    """The score of each sampled frame, ready to be recorded."""
    numbers = sample(facts["decoded"])
    pictures = video.read_some(data, numbers)
    found = forensix.run(forensix.IMAGE, [(png(pictures[n]), ".png") for n in numbers])
    if all(f.get("error") for f in found):
        raise ValueError("no frame could be scored")
    return {"frames": [{"frame": n, "seconds": facts["times"][n] if facts["times"] else None,
                        **{k: f.get(k) for k in ("score", "above_strict", "above_loose",
                                                 "unlike_photograph")}}
                       for n, f in zip(numbers, found)],
            "model_sha256": forensix.MODEL_SHA256, "forensix": forensix.SOURCE}


def rows(result):
    """[(frame, seconds, score, strict, loose, like a photograph), ...]"""
    def place(above):
        return "no score" if above is None else "above" if above else "not above"
    return [(f["frame"], f["seconds"], "no score" if f["score"] is None else f"{f['score']:.2f}",
             place(f["above_strict"]), place(f["above_loose"]),
             "no score" if f["score"] is None else
             f"no: {f['unlike_photograph']}" if f["unlike_photograph"] else "not ruled out")
            for f in result["frames"]]
