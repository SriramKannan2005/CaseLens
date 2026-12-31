"""A small own-experiment case for tests: a MOV file with chosen frame times.

The frames are made up, so these cases test the code and are not results.
"""

import json

from caselens.videowriter import mov_bytes

UNEVEN = [0, 33, 67, 100, 140, 167, 200, 290, 320, 353, 390, 420, 450, 490, 520]  # ms


def own_settings(**changes):
    return {"data_origin": "own experiment", "name": "Test clip",
            "speed_check": {"video": "clip.mov", "distance_m": 2.0, "distance_error_m": 0.05,
                            "claim_kmh_low": 10, "claim_kmh_high": 60}, **changes}


def write_own_case(folder, times_ms=UNEVEN, **changes):
    folder.mkdir()
    (folder / "clip.mov").write_bytes(mov_bytes(times_ms))
    (folder / "case.json").write_text(json.dumps(own_settings(**changes)), encoding="utf-8")
    return folder
