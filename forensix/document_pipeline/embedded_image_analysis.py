"""embedded_image_analysis.py — Phase 27. The pictures a document carries.

ONE MODULE FOR ALL THREE FORMATS, and that is the design decision worth arguing
first, because every prior module in this package is per-format.

The EXTRACTION is per-format and genuinely different in each: a ZIP entry named
by a relationship, a PDF image XObject behind a filter chain, an OfficeArt blip
record inside a CFBF stream. The FINDING is not. "This document carries an image
the forgery classifier calls spliced" is one statement, it has one strength, and
it comes from one classifier. Three per-format modules would mean the same flag
name and the same threshold written down three times, and a future re-measurement
of that threshold would have to find all three. `metadata_backends.py` is the
precedent already in this package: one vocabulary at the top level, per-format
readers underneath, and the format-specific part reduced to the smallest thing it
can be.

Each format's aggregator registers this under the module name
`embedded_image_analysis` in its own MODULE_ORDER, so `flags_by_module` gains a
normal entry and `verdict_classifier` needs no change at all — which is the whole
point of translating into the existing vocabulary rather than building a second
one.

WHAT THIS MODULE IS NOT
-----------------------
It is not a second arbitration system. It does not weigh findings, it does not
combine images, and it does not produce a verdict. It runs the image pipeline
that already exists, unmodified, on each extracted image, and translates that
pipeline's OWN published flags into one of this package's four strength words.
Everything after that is `verdict_classifier`'s existing max.

It does not modify anything in `image_pipeline/`. It calls `analyze_image` with
the same arguments the CLI does.

THE GATE, AND WHY IT IS THE CNN FLAGS AND NOTHING ELSE
-------------------------------------------------------
Three candidate inputs were measured over n=800 real photographs (CASIA v2,
400 authentic + 400 tampered) plus n=40 untampered non-photographic images.
Full numbers in docs/PHASE27_EMBEDDED_IMAGE_PROBE.md; the reasons, here:

  the detector's verdict string    REJECTED. `TAMPERED` fired 0/800. A branch
      keyed on it would be dead code. Worse in the other direction: the detector
      answered `AI_GENERATED` on 28/40 untampered logos, charts and screenshots,
      because a flat logo is smooth, carries no EXIF and names no camera. Reading
      `detection["verdict"]` would have put an AI-generation finding on most
      ordinary business documents.

  the authenticity score          REJECTED, and this one is structural rather
      than empirical. 15% of that blend is a metadata component, and an
      extracted image has no metadata BY CONSTRUCTION — being pulled out of a ZIP
      entry or a blip record is what removes it. Measured: no-EXIF and
      no-camera-data on 355/400 CASIA `Au/` JPEGs and 40/40 non-photographic
      images. On that corpus the component ends up separating the classes by file
      format and editing-software tag, which is exactly the artifact Phase 16
      caught when `ai_pattern_analyst`'s entire apparent gain turned out to be
      decided by the Photoshop tag.

  the ELA signals                 NOT AVAILABLE. `HIGH_ELA_SUSPICION` and
      `MODERATE_ELA_SUSPICION` fired 0/800 — a fourth and larger draw of Phase
      16's finding that the ELA thresholds fire on 0/128 real images. This module
      must not claim ELA contributes to an embedded-image finding, because
      measurably it never does.

  the CNN flags                   USED. `detector.py` already publishes two, at
      thresholds this module does not choose and must not restate:
      `CNN_HIGH_CONFIDENCE_FORGED` (cnn_score > 0.8 AND cnn_confidence > 0.85)
      and `CNN_FORGED_PROBABILITY` (cnn_score > 0.6). Measured:

        gate                          FPR photo   FPR non-photo   sensitivity
        CNN_HIGH_CONFIDENCE_FORGED    0.0050      0.0000          0.1075
        CNN_FORGED_PROBABILITY        0.1575      0.0000          0.8150

      They are strictly nested — every image raising the first raises the second
      — so the two-tier mapping below has no overlap to resolve.

THE MAPPING, DERIVED
---------------------
  CNN_HIGH_CONFIDENCE_FORGED -> EMBEDDED_IMAGE_TAMPERING_LIKELY   -> high
  CNN_FORGED_PROBABILITY     -> EMBEDDED_IMAGE_TAMPERING_POSSIBLE -> low

`high` for the first is a real change to what this package escalates on, and it
is signed off rather than assumed. It is also the FIRST `high` flag in the
document pipeline derived from a statistical classifier rather than a structural
contradiction: every other one — MODIFIED_BEFORE_CREATED, PAGE_TREE_CYCLE,
SECTOR_CLAIMED_BY_MULTIPLE_ENTRIES, UPDATE_AFTER_SIGNATURE — is an impossibility
or a self-contradiction with no benign cause at all, where this one has a
measured 0.5% false-positive rate per photograph. That difference is recorded
here rather than smoothed over: if a later draw moves 0.0050, this flag's
strength should move with it, and the number to re-run is
`evaluation/embedded_image_gate_calibration.py`.

`low` for the second, NOT `medium`, and this is the one place the mapping is a
judgement rather than a consequence. At a per-image FPR of 0.1575, a document is
not one draw — it is one per image:

    images    P(at least one false finding)
      1            0.147
      3            0.380
      5            0.550
     10            0.797

`medium` would put FLAGGED_FOR_REVIEW on the majority of ordinary five-photo
documents. `verdict_classifier`'s own docstring says a MEDIUM flag is one where a
real benign cause exists and is common, and argues that escalating it would make
the tool stop being read at all; a flag that fires on more than half of clean
multi-image documents is past that line, not at it. `low` -> NOTED says precisely
the true thing: recorded for completeness, on its own not evidence of tampering.
Multiplicity does not compound the verdict itself — `_worst_strength` is a max —
but it does decide how often the flag appears, and that is what this choice is
about.

THE APPLICABILITY GUARD, AND THE MEASUREMENT THAT FORCED IT
------------------------------------------------------------
The gate above is necessary and NOT sufficient. The CNN was trained on
photographs, and a document is full of things that are not photographs. The
first calibration measured 40 untampered non-photographic images — logos,
charts, screenshots, icons, scanned text — and found 0/40 false fires, which
looked like a clean bill of health. It was not: every one of those 40 is FLAT
and HARD-EDGED, and the corpus contained nothing with continuous tone. Real
documents are full of continuous-tone content that is not a photograph.

RE-MEASURED over a corpus built along exactly that axis:

  population        n    CNN_HIGH   what it is
  photo_authentic  300     0.0133   CASIA Au, real photographs
  photo_tampered   300     0.1167   CASIA Tp, real splices — the sensitivity
  nonphoto_flat     40     0.0000   the original 40. Flat, hard-edged
  nonphoto_vector   64     0.0000   clip-art, infographics, line charts, diagrams
  nonphoto_smooth   48     0.3333   gradient slides, mesh gradients, soft-shadow UI
  procedural        40     0.7250   this repo's own synthetic fixture texture

ONE IN THREE gradient-background slides raised the HIGH gate. That is not a
tail case — gradient backgrounds and soft-shadowed vector art are what modern
slide decks and reports are made of, and the flag they raise escalates a
document to TAMPER_SUSPECTED on its own.

WHAT WAS RULED OUT, WITH DATA
  a higher CNN confidence floor. REJECTED, and it fails in the direction that
      matters. Among high-gate firings the FALSE population sits at the TOP of
      the score range and the true one at the bottom: procedural scores
      0.910-0.9999 (median 0.994) against photo_tampered's 0.850-0.956 (median
      0.901). Raising the floor to 0.95 keeps 3 of 35 true detections while
      leaving 25 of 29 procedural false fires in place. The classifier is not
      uncertain about this content; it is confidently wrong about it, so no
      threshold on its own output can separate the two.
  demoting `high` to `medium`. REJECTED as a non-fix. It changes the WORD a
      false fire produces, not whether it fires: the same 16 of 48 gradient
      slides still raise a flag and still move the badge. And it withdraws the
      feature's whole point, because medium alone never escalates — that is
      verdict_classifier's deliberate rule. It leaves the false positives and
      removes the true escalations.

WHAT WAS CHOSEN: CORROBORATION FROM GENUINELY INDEPENDENT SIGNALS, which is
this project's established shape — one signal alone is not enough, two findings
of the same kind are not corroboration of each other, and a second signal from a
different extractor is a different thing entirely.

Both signals come from `noise_analyzer` and BOTH are already computed for every
image, so this costs nothing and introduces no new detector. They are
independent of the CNN in the way that matters: they are statistics of the
pixels, not learned opinions about them.

  AXIS 1 — SPECTRUM.  `freq_high_ratio`, the fraction of DCT energy in the
  high-frequency bands. A photograph has a characteristic spectral slope: most
  energy at low frequencies, a long thin high-frequency tail from sensor noise
  and fine detail. Too LITTLE is a smooth synthetic gradient; too MUCH is white
  noise. Neither is a photograph.

    population        min      p5     med     max    inside [0.20, 0.53]
    photo_authentic  0.158   0.244   0.351   0.525        297/300 = 0.990
    photo_tampered   0.158   0.225   0.343   0.607        286/300 = 0.953
    nonphoto_smooth  0.102   0.109   0.214   0.267         28/ 48 = 0.583
    procedural       0.534   0.547   0.570   0.607          0/ 40 = 0.000

  AXIS 2 — GRAIN.  `noise_block_cv`, block-to-block variation in local noise
  level. A rendered vector graphic has none, because it has no sensor noise to
  vary. This catches the population axis 1 cannot: line charts, clip-art and
  soft-shadow UI, whose spectra sit INSIDE the photographic band.

    population        min      p5     med     p95
    photo_authentic  0.000   0.291   0.645   0.928
    photo_tampered   0.000   0.287   0.634   1.000
    nonphoto_vector  0.000   0.000   0.000   0.000   <- exactly zero, all 64
    procedural       0.119   0.122   0.134   0.154

  The vector and photographic populations are DISJOINT — vector art is exactly
  0.0000 throughout and photographs have a 5th percentile of 0.287 — so the
  0.15 floor sits in an empty gap rather than cutting through a distribution.

BOTH ARE REQUIRED, and neither alone would do. Axis 1 alone leaves the LOW gate
firing on 29 of 64 vector images; axis 2 alone would admit gradient art whose
grain happens to be non-zero. They catch different populations, which is what
makes them worth having as two conditions rather than one.

MEASURED EFFECT of requiring both before EITHER gate contributes:

                              no guard   axis 1   axis 1 + axis 2
  true positives, high gate     35/35    34/35        34/35
  true positives, low gate    242/242   234/242      233/242
  false fires, nonphoto_vector  29/64     29/64         0/64
  false fires, nonphoto_smooth  32/48     16/48         0/48
  false fires, procedural (hi)  29/40      0/40         0/40
  false fires, photo_authentic  41/300    40/300       39/300

The second axis costs ONE further low-gate true detection and removes every
remaining non-photographic false fire on both gates. That is the trade it was
adopted on.

THE BOUNDS ARE PLATEAUS, NOT CLIFFS, which is the check that says they were not
fitted. For axis 1, every combination of lo in {0.18, 0.20} and hi in
{0.50, 0.53} gives an identical result; the result only degrades outside that
block (at hi=0.56 ten procedural false fires return, at lo=0.22 three true
detections are lost). For axis 2, every floor in [0.05, 0.20] gives an identical
false-positive result and differs by at most one true positive.

WHAT THE GUARD DOES NOT FIX, stated rather than discovered later:
  It does not touch the ~1.3% false-positive rate on real photographs. That is
    the CNN being wrong about content it WAS trained on, it is the number the
    `high` strength was derived from in the first place, and it is out of this
    guard's scope by construction.
  It does not detect AI-generated illustration. Measured on CIFAKE's FAKE split
    the spectral band lets 99.5% through — but CIFAKE is 32x32, every image is
    below this module's own MIN_IMAGE_EDGE_PX floor and never reaches the
    classifier here, and 32x32 is a poor proxy for AI art arriving at document
    resolution. No corpus of the latter was available to measure, so nothing is
    claimed about it. THIS IS THE LARGEST KNOWN GAP IN THIS FEATURE.
  It is a check on the IMAGE, not on the classifier's reasoning. An image that
    passes both axes and is still misjudged is not caught by anything here.

A SUPPRESSED FINDING IS RECORDED, NEVER DROPPED. `ImageFinding.suppressed_flag`
carries what WOULD have been raised, and the informational marker says the
classifier was not applicable. Silently discarding the CNN's answer would make
this guard invisible in exactly the runs where it changed the outcome.

BYTE-EXACTNESS IS RECORDED, NOT ACTED ON
-----------------------------------------
`ExtractedImage.byte_exact` says whether the bytes handed to the classifier are
the file the document stores, or a reconstruction. OOXML parts and OfficeArt
blips are always exact. A PDF `DCTDecode` XObject is exact — measured
byte-identical, same SHA. A PDF `FlateDecode` XObject is NOT: the pixels are
exact but the container, its EXIF and its JPEG history were discarded by the
writer, so anything derived from compression history is measuring our own
re-encode.

It is recorded and shown, and it does NOT change the strength. Making it a
second gate would be the second arbitration system this design exists to avoid,
and the gate it would modify is the CNN, which is a pixel-domain classifier —
the pixels ARE exact in both cases. The honest statement is "here is what was
measured and here is what it was measured on", not a silent discount.

WHAT IT REFUSES TO READ
------------------------
An image it cannot decode faithfully is recorded as unreadable and raises
nothing. A file we could not read is not a finding about the document — the same
rule `_blocking_error` applies to a module error. Out of scope, and why, in the
probe document: JPXDecode, JBIG2Decode, CCITTFaxDecode, RunLengthDecode, and any
raw bitmap whose colour space or bit depth would have to be guessed.

COST, MEASURED IN COLD PROCESSES
---------------------------------
The number that matters is the FIRST document a user analyses; by the second,
torch is resident. Each row is a separate process, `analyze_document(skip_llm=1)`,
with the switch off and on:

    case              OFF (s)   ON (s)    delta
    docx, no images     0.028    0.040   +0.012
    docx, 1 image       0.030    2.853   +2.823
    docx, 5 images      0.029    3.015   +2.986
    docx, 10 images     0.029    3.211   +3.182
    pdf, no images      0.117    0.117   +0.000
    pdf, 1 image        0.122    2.906   +2.784

Two facts follow, and they decide the default:

  A DOCUMENT WITH NO IMAGES PAYS NOTHING. +12ms and +0ms. That is the lazy
  import doing its job — `image_pipeline.detector`, and therefore torch, is
  reached only after an image has been extracted.

  THE COST IS ALMOST ALL FIXED, NOT PER-IMAGE. ~2.8s is the one-time
  torch + CUDA + resnet18 load; the MARGINAL cost is (3.182 - 2.823) / 9 = ~40ms
  per image. Ten images cost 3.2s, and the 64-image ceiling would cost ~5.4s.

SO IT IS ON BY DEFAULT AND THERE IS NO CHECKBOX. An opt-in for a 2.8s check is
an opt-in nobody ticks, and the finding it would gate is the one this module
exists for. The comparison that settles it: the LLM panel costs 82-133s per
image and IS opt-out-able through a control, because five-minute waits need a
user's consent; three seconds do not. `FORENSIX_EMBEDDED_IMAGE_ANALYSIS=0` is
there for batch harnesses that want the old timing back, and it is an env var
rather than a control for the same reason `FORENSIX_ENABLE_FULL_PANEL` is one.

SEQUENTIAL, AND OPT-OUTABLE
----------------------------
No threading. The whole package is sequential and several suites fail on any
concurrency primitive appearing in it.

`FORENSIX_EMBEDDED_IMAGE_ANALYSIS=0` turns it off, with the same
unset-means-default semantics as `FORENSIX_ENABLE_FULL_PANEL`. See the measured
costs above for why the default is on and why there is no control for it.
"""

import hashlib
import io
import os
import posixpath
import struct
import tempfile
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

# ─────────────────────────────────────────────────────────────────────────────
# The vocabulary
# ─────────────────────────────────────────────────────────────────────────────

# Per-flag strength, in the four words verdict_classifier already understands.
# See the module docstring for how each was derived; neither is a guess.
EMBEDDED_IMAGE_SIGNAL_STRENGTH: Dict[str, str] = {
    # The classifier's most confident statement. Measured FPR 0.0050 per
    # photograph, 0.0000 on non-photographic content.
    "EMBEDDED_IMAGE_TAMPERING_LIKELY": "high",
    # The classifier's weaker statement. Measured FPR 0.1575 per photograph —
    # common enough that it must not drive the badge. See the docstring.
    "EMBEDDED_IMAGE_TAMPERING_POSSIBLE": "low",
}

# Ordered weakest to strongest, as everywhere else in this package.
STRENGTH_ORDER = ("informational", "low", "medium", "high")

# The strongest strength this module can emit — what its findings can EVER be
# worth, which is what each aggregator's signal_strength_by_module publishes.
# DERIVED, so a re-measurement that moves a flag's strength cannot leave a stale
# ceiling behind in three separate aggregators.
EMBEDDED_IMAGE_CEILING = max(EMBEDDED_IMAGE_SIGNAL_STRENGTH.values(),
                             key=STRENGTH_ORDER.index)

# The image pipeline's OWN flags, and which of ours each produces. This module
# does not restate the thresholds behind them; detector.py owns those.
_GATE_FLAGS: Tuple[Tuple[str, str], ...] = (
    ("CNN_HIGH_CONFIDENCE_FORGED", "EMBEDDED_IMAGE_TAMPERING_LIKELY"),
    ("CNN_FORGED_PROBABILITY", "EMBEDDED_IMAGE_TAMPERING_POSSIBLE"),
)

# The band of `freq_high_ratio` within which the CNN's opinion is admissible.
# DERIVED, and the derivation is in the docstring: a photograph's DCT energy is
# neither concentrated at low frequencies (a smooth synthetic gradient) nor
# dominated by high ones (white noise). Both bounds sit in the middle of a
# measured plateau rather than at a cliff.
PHOTOGRAPHIC_FREQ_BAND = (0.20, 0.53)

# The SECOND axis: block-to-block variation in local noise level. A rendered
# vector graphic has none — measured EXACTLY 0.0000 across all 64 clip-art,
# infographic, line-chart and diagram images — because it has no sensor noise to
# vary. Real photographs have a 5th percentile of 0.287. The two populations are
# disjoint and this floor sits in the empty gap between them.
PHOTOGRAPHIC_NOISE_BLOCK_CV_FLOOR = 0.15

# Raised when a CNN finding was suppressed because the image is not something
# the classifier was trained to judge. Informational: it is a statement about
# the READING, not a finding about the document.
EMBEDDED_IMAGE_CLASSIFIER_NOT_APPLICABLE = \
    "EMBEDDED_IMAGE_CLASSIFIER_NOT_APPLICABLE"

# Fixed output order, so two runs over one file produce identical output.
_FLAG_ORDER = ("EMBEDDED_IMAGE_TAMPERING_LIKELY",
               "EMBEDDED_IMAGE_TAMPERING_POSSIBLE")

# Informational markers. None of these ever contributes to a verdict — same
# contract as biff_extractor.FORMAT_IS_NOT_BIFF and
# doc_content_audit.FORMAT_IS_NOT_WORD_OR_POWERPOINT.
FORMAT_HAS_NO_EMBEDDED_IMAGE_READER = "FORMAT_HAS_NO_EMBEDDED_IMAGE_READER"
NO_EMBEDDED_IMAGES = "NO_EMBEDDED_IMAGES"
EMBEDDED_IMAGE_UNREADABLE = "EMBEDDED_IMAGE_UNREADABLE"
EMBEDDED_IMAGE_ANALYSIS_DISABLED = "EMBEDDED_IMAGE_ANALYSIS_DISABLED"

ENV_TOGGLE = "FORENSIX_EMBEDDED_IMAGE_ANALYSIS"

# Default: ON. A document with no images pays nothing (see the docstring), and a
# check that is off by default is a check nobody runs.
DEFAULT_ENABLED = True

# The longest edge of the thumbnail kept for display. Same figure and the same
# reason as core.pipeline.THUMB_MAX_PX: the UI is never handed a
# full-resolution image, and the downscale happens on the analysis thread.
THUMBNAIL_MAX_PX = 300

# A hostile package could declare a great many images. Bounded because each one
# costs a real classifier call.
MAX_IMAGES = 64

# Below this, an "image" is an icon, a bullet or a rule. The CNN resizes to its
# own input and would score it, but a 16x16 divider is not evidence about a
# document and the classifier has never been measured on one.
MIN_IMAGE_EDGE_PX = 64

_ZIP_MAGIC = b"PK\x03\x04"
_CFBF_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_PDF_MAGIC = b"%PDF-"

# PIL format -> the suffix analyze_image accepts. detector.SUPPORTED_FORMATS is
# keyed on the file suffix, so an extracted image has to be written under one it
# recognises or it is refused before it is read.
_SUFFIX_FOR_FORMAT = {"JPEG": ".jpg", "PNG": ".png", "BMP": ".bmp",
                      "TIFF": ".tiff", "WEBP": ".webp", "GIF": ".png"}


# ─────────────────────────────────────────────────────────────────────────────
# Output shapes
# ─────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ExtractedImage:
    """One image recovered from a document, and where it came from.

    `origin` is the document's OWN name for the location — an OPC part name, a
    PDF object number, a CFBF stream and offset — so a finding can be traced back
    to the file without re-running the extraction.
    """
    index: int
    origin: str
    image_format: Optional[str] = None
    width: int = 0
    height: int = 0
    byte_count: int = 0
    # True when the bytes analysed ARE the bytes the document stores. False for a
    # PDF raw bitmap, which is pixel-exact but no longer a file. See the
    # docstring — this is recorded and shown, and never changes a strength.
    byte_exact: bool = True
    sha256: Optional[str] = None
    encoding_note: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return dict(index=self.index, origin=self.origin,
                    image_format=self.image_format, width=self.width,
                    height=self.height, byte_count=self.byte_count,
                    byte_exact=self.byte_exact, sha256=self.sha256,
                    encoding_note=self.encoding_note)


@dataclass
class ImageFinding:
    """What the image pipeline said about one extracted image.

    Carries the classifier's numbers verbatim. `flag` is the ONLY translated
    value, and it is None when neither gate fired — an image that was examined
    and found unremarkable is a result, not an absence.
    """
    image: ExtractedImage
    cnn_score: Optional[float] = None
    cnn_confidence: Optional[float] = None
    cnn_label: Optional[str] = None
    detection_flags: List[str] = field(default_factory=list)
    detection_verdict: Optional[str] = None
    flag: Optional[str] = None
    strength: Optional[str] = None
    # The spectral statistic the applicability guard reads, kept so a reader can
    # see WHY a finding was or was not admitted rather than being told only the
    # outcome.
    freq_high_ratio: Optional[float] = None
    noise_block_cv: Optional[float] = None
    classifier_applicable: Optional[bool] = None
    # What the CNN said that this module REFUSED to pass on. Recorded, never
    # dropped: a guard that is invisible in the runs where it changed the answer
    # is a guard nobody can audit.
    suppressed_flag: Optional[str] = None
    detection_error: Optional[str] = None
    # A PIL image, for display only. NOT serialised — asdict() would walk into
    # it — and never read by anything that decides.
    thumbnail: Any = field(default=None, repr=False, compare=False)
    # The CNN's attention map, generated ONLY for an image that actually raised
    # a flag. Display only, never serialised, never read by anything that
    # decides. See `_attention_map` for why it is not generated for the other
    # two outcomes.
    gradcam_overlay: Any = field(default=None, repr=False, compare=False)

    def to_dict(self) -> Dict[str, Any]:
        return dict(image=self.image.to_dict(), cnn_score=self.cnn_score,
                    cnn_confidence=self.cnn_confidence, cnn_label=self.cnn_label,
                    detection_flags=list(self.detection_flags),
                    detection_verdict=self.detection_verdict, flag=self.flag,
                    strength=self.strength,
                    freq_high_ratio=self.freq_high_ratio,
                    noise_block_cv=self.noise_block_cv,
                    classifier_applicable=self.classifier_applicable,
                    suppressed_flag=self.suppressed_flag,
                    # THE REASON TRAVELS WITH THE REFUSAL. It was previously
                    # written only into `report.informational`, as prose with
                    # the origin glued to the front — so a consumer holding one
                    # finding could see THAT the guard fired and not WHY, and
                    # had to parse a sentence to recover it. Present only when
                    # something was actually suppressed: an unsuppressed
                    # finding has no failing axis, and a null here would invite
                    # a reader to look for one.
                    why_not_photographic=(_why_not_photographic(self)
                                          if self.suppressed_flag else None),
                    detection_error=self.detection_error)


@dataclass
class EmbeddedImageReport:
    """What one document's embedded images say. No verdict, no score."""
    path: str
    # False for a format with no reader here, and for a run with the analysis
    # switched off. Distinguishes "no signal exists here" from "looked and found
    # nothing" — the distinction rsid_discontinuity.applicable and
    # doc_content_audit.applicable both draw.
    applicable: bool = False
    format_family: Optional[str] = None
    images_found: int = 0
    images_analysed: int = 0
    findings: List[ImageFinding] = field(default_factory=list)
    unreadable: List[str] = field(default_factory=list)
    embedded_image_flags: List[str] = field(default_factory=list)
    informational: List[str] = field(default_factory=list)
    embedded_image_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return dict(path=self.path, applicable=self.applicable,
                    format_family=self.format_family,
                    images_found=self.images_found,
                    images_analysed=self.images_analysed,
                    findings=[f.to_dict() for f in self.findings],
                    unreadable=list(self.unreadable),
                    embedded_image_flags=list(self.embedded_image_flags),
                    informational=list(self.informational),
                    embedded_image_error=self.embedded_image_error)


# ─────────────────────────────────────────────────────────────────────────────
# The switch
# ─────────────────────────────────────────────────────────────────────────────

def analysis_enabled() -> bool:
    """Is embedded-image analysis on for this run?

    UNSET means the default. Only an explicitly falsy value turns it off — the
    same semantics, and the same reading, as
    reasoning_engine's FORENSIX_ENABLE_FULL_PANEL.
    """
    raw = (os.getenv(ENV_TOGGLE, "") or "").strip().lower()
    if raw == "":
        return DEFAULT_ENABLED
    return raw not in ("0", "false", "off", "no")


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def analyze_embedded_images(path: str,
                            container: Optional[Any] = None
                            ) -> EmbeddedImageReport:
    """Extract every embedded image and run the image pipeline on each.

    Never raises. `container` lets the legacy aggregator hand over the CFBF it
    has already parsed rather than paying for a second full read — the same
    optional second parameter, for the same reason, as
    `doc_content_audit.audit_document_content`. It is ignored for the other two
    families, which is what lets one function slot into all three aggregators'
    existing `_run` guards unchanged.
    """
    report = EmbeddedImageReport(path=path)

    if not analysis_enabled():
        report.informational.append(EMBEDDED_IMAGE_ANALYSIS_DISABLED)
        return report

    try:
        family = _family_of(path)
    except OSError as e:
        report.embedded_image_error = "%s: %s" % (type(e).__name__, e)
        return report

    report.format_family = family
    if family is None:
        report.informational.append(FORMAT_HAS_NO_EMBEDDED_IMAGE_READER)
        return report

    report.applicable = True

    try:
        if family == "legacy_binary":
            candidates = _legacy_images(path, container)
        else:
            candidates = _EXTRACTORS[family](path)
    except Exception as e:                                   # noqa: BLE001
        # The extraction failing is a problem with the READING, not a finding
        # about the document. Same placement as a module's own recorded error.
        report.embedded_image_error = "%s: %s" % (type(e).__name__, e)
        return report

    accepted, rejected = _filter(candidates)
    report.images_found = len(accepted)
    report.unreadable = rejected
    if rejected:
        report.informational.append(EMBEDDED_IMAGE_UNREADABLE)
        report.informational.extend(rejected)

    if not accepted:
        report.informational.append(NO_EMBEDDED_IMAGES)
        return report

    _classify(report, accepted)
    _raise_flags(report)
    return report


# ─────────────────────────────────────────────────────────────────────────────
# Routing — by content, like everything else in this package
# ─────────────────────────────────────────────────────────────────────────────

def _family_of(path: str) -> Optional[str]:
    """Which extractor owns this file. Magic bytes, never the extension.

    Deliberately a local read rather than an import of
    core.document_pipeline_runner.detect_format: `document_pipeline` imports
    nothing from `core`, and this module is not the place to start.
    """
    with open(path, "rb") as fh:
        head = fh.read(8)
    if head.startswith(_PDF_MAGIC):
        return "pdf"
    if head.startswith(_ZIP_MAGIC):
        return "ooxml"
    if head.startswith(_CFBF_MAGIC):
        return "legacy_binary"
    return None


# ─────────────────────────────────────────────────────────────────────────────
# OOXML — relationship-declared image parts
# ─────────────────────────────────────────────────────────────────────────────

# The relationship type that means "this part is a picture in the document".
# Checked by SUFFIX because the namespace prefix differs between the
# officeDocument and the strict-conformance vocabularies.
_IMAGE_REL_SUFFIX = "/image"


def _ooxml_images(path: str) -> List[Tuple[str, bytes]]:
    """Every part a relationship declares to be an image.

    BY RELATIONSHIP TYPE, not by a `*/media/*` name match, and the difference is
    not cosmetic. Word and PowerPoint both write `docProps/thumbnail.jpeg` — a
    rendering of the document produced by the writer, not content carried inside
    it. Its relationship Type is `.../thumbnail`, so this excludes it while a
    path match on `media/` would have to special-case it, and would still accept
    the next writer-generated preview that happens to land under `media/`.

    `resolve_target` is reused from relationship_graph_audit rather than
    reimplemented. The three writers emit three different Target forms — plain,
    parent-relative and package-absolute, measured — and a fourth resolver here
    would be a fourth chance to get that wrong.
    """
    from document_pipeline.ooxml.relationship_graph_audit import (
        owner_of_rels_part, resolve_target)
    import xml.etree.ElementTree as ET

    out: List[Tuple[str, bytes]] = []
    with zipfile.ZipFile(path) as z:
        names = {i.filename for i in z.infolist()}
        wanted: List[str] = []
        for info in z.infolist():
            if not info.filename.endswith(".rels"):
                continue
            try:
                root = ET.fromstring(z.read(info))
            except Exception:                                # noqa: BLE001
                # An unreadable .rels is relationship_graph_audit's finding to
                # make, not this module's. Skipping it here loses images, never
                # invents them.
                continue
            source = owner_of_rels_part(info.filename)
            for element in root:
                rel_type = (element.get("Type") or "").rstrip("/")
                if not rel_type.endswith(_IMAGE_REL_SUFFIX):
                    continue
                if (element.get("TargetMode") or "").lower() == "external":
                    # A linked image lives outside the package. There is nothing
                    # here to analyse and following the URL would make a forensic
                    # tool fetch a remote resource.
                    continue
                target = resolve_target(source, element.get("Target") or "")
                if target in names and target not in wanted:
                    wanted.append(target)

        for part in wanted:
            out.append((part, z.read(part)))
    return out


# ─────────────────────────────────────────────────────────────────────────────
# PDF — image XObjects
# ─────────────────────────────────────────────────────────────────────────────

def _pdf_images(path: str) -> List[Tuple[str, bytes]]:
    """Every `/Subtype /Image` XObject reachable from a page's resources.

    Read through pypdf, which is already how this package's modules 3, 4 and 6
    reach a PDF's resolved final state, and which resolves hybrid-reference and
    object-stream files natively.

    `/Filter` IS A CHAIN. Measured on reportlab output: a JPEG arrives as
    `[/ASCII85Decode, /DCTDecode]`, not `/DCTDecode`. pypdf's `get_data()`
    applies the whole chain and hands back raw samples in both cases, which
    discards the original JPEG file even when the file was right there — so the
    terminal filter is read first and a DCT stream is taken through pypdf's
    decoded-up-to-DCT path instead.
    """
    from pypdf import PdfReader

    out: List[Tuple[str, bytes]] = []
    reader = PdfReader(path)
    seen = set()
    for page_index, page in enumerate(reader.pages):
        try:
            resources = page.get("/Resources")
            xobjects = resources.get_object().get("/XObject") if resources else None
        except Exception:                                    # noqa: BLE001
            continue
        if xobjects is None:
            continue
        try:
            xobjects = xobjects.get_object()
        except Exception:                                    # noqa: BLE001
            continue
        for name in list(xobjects.keys()):
            try:
                obj = xobjects[name].get_object()
            except Exception:                                # noqa: BLE001
                continue
            if str(obj.get("/Subtype")) != "/Image":
                continue
            key = (page_index, str(name))
            if key in seen:
                continue
            seen.add(key)
            origin = "page %d %s" % (page_index + 1, name)
            out.append((origin, _pdf_image_bytes(obj)))
    return out


def _pdf_image_bytes(obj: Any) -> Any:
    """Recover one image XObject as a file, or say why not.

    Returns bytes for something PIL can open, or a `_Unreadable` carrying the
    reason. Two cases are supported and they are not equivalent:

      DCTDecode    the stream IS a JPEG file. Measured byte-identical to the
                   image that went in, same SHA. Nothing is reconstructed.
      FlateDecode  raw samples. A PNG is built from them, which is pixel-exact
                   and is NOT the original file — recorded as byte_exact=False.

    Everything else is refused rather than guessed at. See the module docstring.
    """
    filters = obj.get("/Filter")
    if filters is None:
        chain = []
    elif isinstance(filters, list):
        chain = [str(f) for f in filters]
    else:
        chain = [str(filters)]
    terminal = chain[-1] if chain else None

    if terminal == "/DCTDecode":
        # `get_data()` applies the transport filters and STOPS at DCTDecode,
        # because pypdf has no JPEG decoder — which is exactly what is wanted
        # here. MEASURED on reportlab output: a `[/ASCII85Decode, /DCTDecode]`
        # stream of 26552 raw bytes comes back as 21243 bytes opening with FFD8,
        # byte-identical to the JPEG that went in, same SHA.
        try:
            data = obj.get_data()
        except Exception as e:                               # noqa: BLE001
            return _Unreadable("DCTDecode stream would not decode: %s" % e)
        if data[:2] != b"\xff\xd8":
            return _Unreadable("DCTDecode stream did not decode to a JPEG")
        return data

    if terminal in ("/FlateDecode", "/LZWDecode", None):
        colour = str(obj.get("/ColorSpace"))
        bits = int(obj.get("/BitsPerComponent", 8) or 8)
        mode = {"/DeviceRGB": "RGB", "/DeviceGray": "L", "/DeviceCMYK": "CMYK"}.get(colour)
        if mode is None or bits != 8:
            return _Unreadable(
                "raw bitmap with colour space %s at %d bits per component — "
                "reconstructing it would mean guessing the colour mapping"
                % (colour, bits))
        width, height = int(obj.get("/Width", 0)), int(obj.get("/Height", 0))
        try:
            samples = obj.get_data()
        except Exception as e:                               # noqa: BLE001
            return _Unreadable("stream would not decode: %s" % e)
        expected = width * height * len(mode)
        if len(samples) != expected:
            return _Unreadable(
                "raw bitmap is %d bytes but %dx%d %s needs %d"
                % (len(samples), width, height, mode, expected))
        from PIL import Image
        image = Image.frombytes(mode, (width, height), samples)
        buffer = io.BytesIO()
        image.convert("RGB").save(buffer, "PNG")
        return _Reconstructed(buffer.getvalue(),
                              "raw %s samples re-encoded losslessly as PNG; the "
                              "document does not store an image FILE here"
                              % mode)

    return _Unreadable("unsupported encoding %s" % terminal)


# ─────────────────────────────────────────────────────────────────────────────
# Legacy binary — OfficeArt blip records
# ─────────────────────────────────────────────────────────────────────────────

# MS-ODRAW OfficeArtBlip record types, and how many 16-byte UIDs each
# recInstance carries before the one-byte tag. Raster only: the metafile blips
# (0xF01A EMF, 0xF01B WMF, 0xF01C PICT) are vector drawings, not photographs,
# and the classifier has nothing to say about them.
_BLIP_TYPES: Dict[int, Tuple[bytes, Dict[int, int]]] = {
    0xF01D: (b"\xff\xd8\xff", {0x46A: 1, 0x46B: 2}),          # JPEG
    0xF01E: (b"\x89PNG\r\n\x1a\n", {0x6E0: 1, 0x6E1: 2}),     # PNG
    0xF02A: (b"\xff\xd8\xff", {0x6E2: 1, 0x6E3: 2}),          # JPEG, CMYK
}

# BIFF records that carry drawing data, and the continuation record that extends
# any of them. See _drawing_buffers for why this matters.
_MSODRAWINGGROUP, _MSODRAWING, _CONTINUE = 0x00EB, 0x00EC, 0x003C

# Where each format's pictures live. `Workbook` is BIFF-framed and must be
# reassembled first; the other two are plain byte heaps.
_LEGACY_STREAMS = ("Data", "Pictures", "Workbook", "PowerPoint Document")
_BIFF_FRAMED = ("Workbook", "Book")


def _legacy_images(path: str,
                   container: Optional[Any] = None) -> List[Tuple[str, bytes]]:
    """Every OfficeArt raster blip in a CFBF container.

    ONE RULE FOR ALL THREE FORMATS, which the probe established rather than
    assumed: real Word, PowerPoint and Excel output all store a picture as the
    same `OfficeArtBlip` record, and in all three the payload starts 25 bytes
    after the record header with `recLen = prefix + payload`.

    THE `.xls` CASE IS NOT THE OTHER TWO. Excel fragments the blip across
    `MsoDrawingGroup` records every 8224 bytes, so taking `recLen` bytes straight
    out of the `Workbook` stream yields a payload with BIFF record headers
    spliced through it — measured, 13062 of 21243 bytes differ from the original,
    and PIL opens the result without complaint. A corrupted image scored by the
    CNN would manufacture findings out of a framing bug, which is why the
    reassembly below is not an optimisation.
    """
    from document_pipeline.legacy.cfbf_parser import parse_cfbf, read_stream

    if container is None:
        container = parse_cfbf(path)
    if not container.is_cfbf:
        return []

    out: List[Tuple[str, bytes]] = []
    for entry in container.entries:
        if entry.type_name != "stream" or entry.name not in _LEGACY_STREAMS:
            continue
        raw = read_stream(container, entry)
        if entry.name in _BIFF_FRAMED:
            buffers = _drawing_buffers(raw)
        else:
            buffers = [raw]
        for buffer_index, buffer in enumerate(buffers):
            for offset, payload in _scan_blips(buffer):
                out.append(("%s stream, blip at offset %d%s"
                            % (entry.name, offset,
                               "" if entry.name not in _BIFF_FRAMED
                               else " of drawing buffer %d" % buffer_index),
                            payload))
    return out


def _drawing_buffers(raw: bytes) -> List[bytes]:
    """Reassemble each run of BIFF drawing records into one contiguous buffer.

    A blip larger than a BIFF record's 8224-byte payload limit is split across
    consecutive `MsoDrawingGroup`/`MsoDrawing`/`Continue` records. Concatenating
    their BODIES — headers dropped — restores the byte stream the OfficeArt
    records were written into. Measured: recovers the original JPEG exactly.
    """
    buffers: List[bytes] = []
    current: Optional[bytearray] = None
    offset = 0
    while offset + 4 <= len(raw):
        record_type, length = struct.unpack_from("<HH", raw, offset)
        if offset + 4 + length > len(raw):
            break
        body = raw[offset + 4:offset + 4 + length]
        if record_type in (_MSODRAWINGGROUP, _MSODRAWING):
            if current is None:
                current = bytearray()
            current += body
        elif record_type == _CONTINUE and current is not None:
            current += body
        elif current is not None:
            buffers.append(bytes(current))
            current = None
        offset += 4 + length
    if current is not None:
        buffers.append(bytes(current))
    return buffers


def _scan_blips(raw: bytes):
    """Yield `(offset, payload)` for every OfficeArt raster blip in `raw`.

    A SCAN, and validated three ways so that a chance header match inside
    compressed data cannot become an image: the declared `recLen` must fit the
    buffer, the payload must open with the format's magic bytes, and the caller
    must be able to decode it. The recInstance must also be one this module
    knows, which is what says whether the payload starts after one UID or two.
    """
    offset, end = 0, len(raw)
    while offset + 8 <= end:
        version_instance, record_type, record_length = struct.unpack_from(
            "<HHI", raw, offset)
        spec = _BLIP_TYPES.get(record_type)
        if spec is None or record_length == 0 or offset + 8 + record_length > end:
            offset += 1
            continue
        magic, uid_counts = spec
        uids = uid_counts.get(version_instance >> 4)
        if uids is None:
            offset += 1
            continue
        prefix = 16 * uids + 1
        if record_length <= prefix:
            offset += 1
            continue
        payload = raw[offset + 8 + prefix:offset + 8 + record_length]
        if not payload.startswith(magic):
            offset += 1
            continue
        yield offset, payload
        offset += 8 + record_length


_EXTRACTORS = {"ooxml": _ooxml_images, "pdf": _pdf_images,
               "legacy_binary": _legacy_images}


# ─────────────────────────────────────────────────────────────────────────────
# Validation and classification
# ─────────────────────────────────────────────────────────────────────────────

class _Unreadable:
    """An image candidate that could not be recovered faithfully."""

    def __init__(self, reason: str):
        self.reason = reason


class _Reconstructed(bytes):
    """Bytes that are pixel-exact but are NOT the file the document stores."""

    def __new__(cls, data: bytes, note: str):
        self = super().__new__(cls, data)
        self.note = note
        return self


def _filter(candidates) -> Tuple[List[Tuple[str, Any, bytes]], List[str]]:
    """Keep what PIL will open and what is big enough to mean anything.

    The decoder is the last of the three validations: a record header that
    matched by chance, or a stream that decoded to the wrong thing, does not
    survive being opened.
    """
    from PIL import Image

    accepted: List[Tuple[str, Any, bytes]] = []
    rejected: List[str] = []
    for origin, data in candidates:
        if isinstance(data, _Unreadable):
            rejected.append("%s: %s" % (origin, data.reason))
            continue
        try:
            image = Image.open(io.BytesIO(data))
            image.load()
        except Exception as e:                               # noqa: BLE001
            rejected.append("%s: not a decodable image (%s)" % (origin, e))
            continue
        if max(image.size) < MIN_IMAGE_EDGE_PX:
            rejected.append("%s: %dx%d is below the %dpx floor — an icon or a "
                            "rule, not evidence"
                            % (origin, image.size[0], image.size[1],
                               MIN_IMAGE_EDGE_PX))
            continue
        accepted.append((origin, image, data))
        if len(accepted) >= MAX_IMAGES:
            rejected.append("stopped after %d images; a document declaring more "
                            "than that is not analysed exhaustively" % MAX_IMAGES)
            break
    return accepted, rejected


def _classify(report: EmbeddedImageReport, accepted) -> None:
    """Run the image pipeline over each accepted image, unmodified.

    `analyze_image` takes a PATH, so the bytes are written to a scratch file
    under a suffix `detector.SUPPORTED_FORMATS` accepts. The directory is torn
    down when this returns: an extracted image is evidence about the document,
    not an artefact to leave on disk, and writing them somewhere durable would
    make a read-only analysis start producing files.

    The import is HERE, not at module scope. A document with no embedded images
    never reaches this function, so it never imports torch — which is what makes
    the no-images case free.
    """
    from image_pipeline.detector import analyze_image

    with tempfile.TemporaryDirectory(prefix="forensix_embedded_") as scratch:
        for index, (origin, image, data) in enumerate(accepted):
            note = getattr(data, "note", None)
            extracted = ExtractedImage(
                index=index, origin=origin, image_format=image.format,
                width=image.size[0], height=image.size[1], byte_count=len(data),
                byte_exact=note is None,
                sha256=hashlib.sha256(data).hexdigest(),
                encoding_note=note)

            finding = ImageFinding(image=extracted,
                                   thumbnail=_thumbnail(image))
            suffix = _SUFFIX_FOR_FORMAT.get(image.format or "", ".png")
            target = os.path.join(scratch, "embedded_%d%s" % (index, suffix))
            try:
                with open(target, "wb") as fh:
                    fh.write(data)
                detection = analyze_image(target, save_heatmap=False)
            except Exception as e:                           # noqa: BLE001
                finding.detection_error = "%s: %s" % (type(e).__name__, e)
                report.findings.append(finding)
                continue

            if detection.get("error"):
                finding.detection_error = str(detection.get("error"))
                report.findings.append(finding)
                continue

            signals = detection.get("signals", {}) or {}
            finding.cnn_score = signals.get("cnn_score")
            finding.cnn_confidence = signals.get("cnn_confidence")
            finding.cnn_label = signals.get("cnn_label")
            finding.detection_flags = list(detection.get("flags", []) or [])
            finding.detection_verdict = detection.get("verdict")
            # From noise_analyzer, already computed for every image. The guard
            # reads a signal a DIFFERENT extractor produced, which is the whole
            # reason it counts as corroboration rather than as the CNN checking
            # its own work.
            finding.freq_high_ratio = signals.get("freq_high_ratio")
            finding.noise_block_cv = signals.get("noise_block_cv")
            finding.classifier_applicable = photographically_plausible(
                finding.freq_high_ratio, finding.noise_block_cv)
            finding.flag, finding.strength, finding.suppressed_flag = _translate(
                finding.detection_flags, finding.freq_high_ratio,
                finding.noise_block_cv)
            if finding.flag:
                finding.gradcam_overlay = _attention_map(target)
            report.findings.append(finding)
            report.images_analysed += 1


def photographically_plausible(freq_high_ratio: Optional[float],
                               noise_block_cv: Optional[float] = None) -> bool:
    """Is this image one the forgery classifier was trained to judge?

    An admissibility test on TWO INDEPENDENT AXES, not a content classifier. It
    answers the narrow question the guard needs and nothing broader.

      SPECTRUM   `freq_high_ratio` must sit inside the band real photographs
                 occupy. Too little high-frequency energy is a smooth synthetic
                 gradient; too much is white noise.
      GRAIN      `noise_block_cv` must be above the floor. A rendered graphic
                 has no block-to-block noise variation at all, because it has no
                 sensor noise to vary.

    BOTH are required, and they catch different populations — the spectrum
    catches gradient art and procedural texture, the grain catches line charts
    and vector illustration whose spectra look photographic. Neither alone is
    sufficient; that is why both are here.

    `None` on either axis is treated as NOT plausible, deliberately: the guard
    exists because an unguarded high finding escalates a document on its own,
    and a missing measurement is not permission to skip the check. Same
    direction verdict_classifier takes an undeclared strength.

    `noise_block_cv` defaults to None so a caller testing the spectral axis
    alone must say so explicitly rather than get a silent pass.
    """
    if freq_high_ratio is None or noise_block_cv is None:
        return False
    low, high = PHOTOGRAPHIC_FREQ_BAND
    if not low <= float(freq_high_ratio) <= high:
        return False
    return float(noise_block_cv) >= PHOTOGRAPHIC_NOISE_BLOCK_CV_FLOOR


def _translate(detection_flags: List[str],
               freq_high_ratio: Optional[float] = None,
               noise_block_cv: Optional[float] = None
               ) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """One image's detection flags -> at most one document flag.

    Returns `(flag, strength, suppressed_flag)`. Exactly one of `flag` and
    `suppressed_flag` is ever set.

    THE WHOLE OF THE TRANSLATION IS HERE, which is what lets a test drive the
    design decision at one seam rather than through a document.

    The gates are strictly nested by construction — `CNN_HIGH_CONFIDENCE_FORGED`
    requires `cnn_score > 0.8` and `CNN_FORGED_PROBABILITY` requires
    `cnn_score > 0.6` — so the FIRST match in `_GATE_FLAGS` is the strongest one
    and there is nothing to arbitrate. Returning at most one flag per image is
    deliberate: an image is one observation, and letting it raise two would make
    a per-image finding look like corroboration of itself.

    THE GUARD APPLIES TO BOTH GATES, not only to `high`. It is an applicability
    condition on the classifier, not a severity adjustment: if the CNN's opinion
    about this image is inadmissible, it is inadmissible at either strength.
    Measured cost on the low gate, 242 -> 234 true detections.
    """
    for detection_flag, document_flag in _GATE_FLAGS:
        if detection_flag in detection_flags:
            if not photographically_plausible(freq_high_ratio, noise_block_cv):
                return None, None, document_flag
            return (document_flag,
                    EMBEDDED_IMAGE_SIGNAL_STRENGTH[document_flag], None)
    return None, None, None


def _why_not_photographic(finding: "ImageFinding") -> str:
    """Which axis refused this image, and the number it read.

    Names the FAILING axis rather than reciting both, because a reader following
    up needs to know what to look at. "Not photographic" without a number is an
    opinion; with one it is a measurement they can check.
    """
    freq, grain = finding.freq_high_ratio, finding.noise_block_cv
    low, high = PHOTOGRAPHIC_FREQ_BAND
    if freq is None:
        return "its high-frequency energy was not measured"
    if not low <= freq <= high:
        side = "below" if freq < low else "above"
        detail = ("a smooth synthetic gradient rather than a photograph"
                  if freq < low else "dominated by noise rather than by a scene")
        return ("its high-frequency energy %.4f is %s the photographic band "
                "%.2f-%.2f, i.e. %s" % (freq, side, low, high, detail))
    if grain is None:
        return "its noise variation was not measured"
    return ("its block-to-block noise variation %.4f is below the %.2f floor, "
            "i.e. it carries no sensor grain — the signature of a rendered "
            "graphic rather than a captured image"
            % (grain, PHOTOGRAPHIC_NOISE_BLOCK_CV_FLOOR))


def _attention_map(source: Any):
    """The CNN's Grad-CAM overlay for one embedded image. Display only.

    `source` is anything `generate_gradcam` accepts — a path or a PIL image —
    and is passed straight through. `_classify` hands it the scratch file; a
    caller that only has the decoded image can hand it that.

    ONLY FOR AN IMAGE THAT ACTUALLY RAISED A FLAG, and the other two outcomes
    are deliberate omissions rather than oversights:

      an unremarkable image  has nothing to explain. Generating an attention map
          for every picture in a document would cost a backward pass each and
          show the reader a heat overlay on content that produced no finding,
          which reads as evidence of something.
      a SUPPRESSED finding   is one where this module decided the classifier's
          opinion was inadmissible. Rendering what drove an opinion we refused
          to count would dignify it as analysis — the reader would be looking at
          a picture of reasoning the module has just said not to trust.

    So the overlay appears exactly where a reader needs it: beside a finding
    that is actually contributing to the document's verdict.

    NO NEW RENDER PATH. `generate_gradcam` is the same function core.pipeline
    calls for the image pipeline's own GRADCAM view, called with
    `output_path=None` so nothing is written to disk — an embedded image is
    evidence about a document, not an artefact to leave behind. The UI displays
    it through `_show_image`, the helper HEATMAP, GRADCAM and the drawer preview
    already share. LIVE PROCESS's tab logic is not involved and is not touched.

    Never raises and never fails a scan: an overlay is a display nicety, and the
    finding stands without it.
    """
    try:
        from image_pipeline.gradcam import generate_gradcam

        result = generate_gradcam(image_input=source, output_path=None)
        if result.get("error"):
            return None
        return _thumbnail_of(result.get("overlay"))
    except Exception:                                        # noqa: BLE001
        return None


def _thumbnail_of(image):
    """Bound an overlay the same way a thumbnail is bounded."""
    if image is None:
        return None
    return _thumbnail(image)


def _thumbnail(image):
    """A display copy, bounded on the longest edge. Never full resolution."""
    try:
        copy = image.copy()
        copy.thumbnail((THUMBNAIL_MAX_PX, THUMBNAIL_MAX_PX))
        return copy.convert("RGB")
    except Exception:                                        # noqa: BLE001
        return None


def _raise_flags(report: EmbeddedImageReport) -> None:
    """Collect the per-image flags into the module's flag list.

    DEDUPLICATED, and in a fixed order. Two images raising the same flag is one
    kind of finding seen twice, not a stronger finding — `verdict_classifier`
    takes a max over strengths and would be unaffected either way, but a repeated
    flag name in `flags_by_module` invites exactly the `len(flags)` arithmetic
    this package refuses everywhere else.
    """
    raised = {f.flag for f in report.findings if f.flag}
    report.embedded_image_flags = [f for f in _FLAG_ORDER if f in raised]

    # A REFUSAL IS REPORTED. These never contribute to a verdict — they are
    # informational — but a run where the classifier said "forged" and this
    # module declined to pass it on must say so, or the guard is invisible
    # exactly where it mattered.
    suppressed = [f for f in report.findings if f.suppressed_flag]
    if suppressed:
        report.informational.append(EMBEDDED_IMAGE_CLASSIFIER_NOT_APPLICABLE)
        for finding in suppressed:
            report.informational.append(
                "%s: the classifier raised %s, but %s — this image is not "
                "something the forgery classifier was trained to judge, so its "
                "opinion was not counted"
                % (finding.image.origin, finding.suppressed_flag,
                   _why_not_photographic(finding)))

    if not raised and report.images_analysed and not suppressed:
        report.informational.append(
            "%d embedded image(s) analysed; the forgery classifier raised "
            "nothing on any of them" % report.images_analysed)
