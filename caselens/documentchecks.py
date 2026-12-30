"""Indicators in an added document, found by the copied ForensiX code. Shown as indicators only.

Each one is a fact about how the file is built, with an ordinary cause beside it. ForensiX gives them a
strength and forms a verdict. Neither is shown, because no error rate was measured for them.
"""

from caselens import forensix

MEANING = ("An indicator is something unusual in how the file is built. It does not show that anyone changed"
           " the document, and most have ordinary causes. How often they are wrong was not measured for CaseLens.")
NONE = ("No indicator was found by the parts that ran. That does not show that the document is unchanged:"
        " many changes leave nothing that these checks can see.")
PICTURES = ("Pictures inside the document were not checked, and signatures were not verified. A picture can"
            " be added as an image of its own.")
PICTURES_PART = "embedded_image_analysis"  # switched off in caselens_run.py
DAMAGE = "A damaged or incomplete copy, or a program that wrote it badly."
NO_CAUSE = "ForensiX's notes give no ordinary cause. Damage or a faulty program was not ruled out."
WORDS = {  # what it is, an ordinary cause
    "INCREMENTAL_UPDATES_PRESENT": (
        "The PDF has more than one end mark, as when a later save is added to its end.",
        "Ordinary editing, filling in a form, signing, or saving for fast web view."),
    "UPDATE_AFTER_SIGNATURE": (
        "Something was added to the PDF after its newest signature.",
        "A comment or a form field filled in later does this. The signature does not cover it."),
    "REDACTION_OVERLAY_PATTERN": (
        "A later save drew a filled box over a page that was already there.",
        "Blacking out, highlighting or a stamp does this. What is under the box may still be in the file."),
    "PRODUCER_FAMILY_MISMATCH": (
        "The two places where a PDF names its program name programs of different makers.",
        "A PDF made in one program and saved or converted in another."),
    "XMP_MODIFIED_AFTER_INFO_MODDATE": (
        "The PDF holds two change dates, and the one in its XMP data is later.",
        "Many programs update only one of the two."),
    "INFO_MODDATE_AFTER_XMP_MODIFIED": (
        "The PDF holds two change dates, and the one in its XMP data is earlier.",
        "Many programs update only one of the two."),
    "MOD_DATE_BEFORE_CREATION_DATE": (
        "The stored change date is before the creation date.",
        "A wrong computer clock, or a program that sets the creation date again."),
    "MALFORMED_DATE_FIELD": ("A stored date cannot be read as a date.",
                             "A program that writes dates in its own way."),
    "MULTIPLE_SUBSET_TAGS_FOR_SAME_FONT": (
        "One font was put into the PDF more than once, by separate steps.",
        "Joining PDFs, filling in a template, or converting the file."),
    "MULTIPLE_SUBSET_TAGS_ON_ONE_PAGE": (
        "One page uses the same font from separate steps.",
        "Filling in a template or adding a stamp or page number."),
    "MIXED_SUBSET_AND_FULL_EMBEDDING": (
        "One font is in the PDF both whole and in part.", "Joining PDFs made by different programs."),
    "PAGE_COUNT_MISMATCH": ("The number of pages the PDF states is not the number found.",
                            "A program that counts wrongly. Most readers never notice."),
    "MALFORMED_KIDS_ENTRY": ("The PDF's list of pages holds something that is not a page.", DAMAGE),
    "PAGE_TREE_CYCLE": ("The PDF's list of pages refers back to itself.", NO_CAUSE),
    "CONTENT_STREAM_MISSING_OBJECT": ("A page points to content that is not in the file.", DAMAGE),
    "CONTENT_STREAM_UNDECODABLE": ("The content of a page cannot be unpacked.", DAMAGE),
    "PART_ABSENT_FROM_CENTRAL_DIRECTORY": (
        "The file holds a part that is missing from its own list of parts, so programs do not show it.",
        NO_CAUSE),
    "DUPLICATE_PART_NAME": ("Two parts of the file have the same name, and programs show only one.", NO_CAUSE),
    "PACKAGE_RELATIONSHIPS_MISSING": ("The table that says where the document starts is missing.", DAMAGE),
    "CONTENT_TYPES_PART_MISSING": ("The table that names the type of each part is missing.", DAMAGE),
    "CONTENT_TYPES_PART_UNREADABLE": ("The table that names the type of each part cannot be read.", DAMAGE),
    "ORPHANED_RELATIONSHIP_TARGET": ("The file refers to a part that is not in it.", DAMAGE),
    "UNREFERENCED_PART": ("The file holds a part that nothing in it refers to.",
                          "A program that removed something and left its data behind."),
    "MAIN_PART_UNREADABLE": ("The main part of the document cannot be read.", DAMAGE),
    "CONTENT_TYPE_WITHOUT_PART": ("The file names the type of a part that is not in it.",
                                  "A program that removed a part and did not tidy its lists."),
    "UNDECLARED_PART_CONTENT_TYPE": ("The file holds a part whose type it does not name.", DAMAGE),
    "RID_NUMBERING_GAP": ("A number is missing from the file's internal numbering.",
                          "Deleting a picture or a link does this."),
    "MODIFIED_BEFORE_CREATED": ("The stored change date is before the creation date.",
                                "A wrong computer clock, or a template with its own dates."),
    "EDITING_TIME_EXCEEDS_DOCUMENT_LIFETIME": (
        "The stored editing time is longer than the time since the document was created.",
        "A copy saved under a new name, or a wrong computer clock."),
    "ZIP_ENTRY_TIMESTAMPS_INCONSISTENT": ("Parts of the file carry different times.",
                                          "A program that keeps the times of parts it did not change."),
    "ZIP_ENTRY_PREDATES_DOCUMENT_CREATION": (
        "A part of the file is older than the document's creation date.",
        "A template, or a program that keeps old times."),
    "RSID_NOT_IN_SESSION_TABLE": (
        "Some text carries an editing number that the document's own list does not have.",
        "Text that another program put in, or a list that was cleaned."),
    "DOCUMENT_PART_UNREADABLE": ("The text of the document cannot be read.", DAMAGE),
    "ISOLATED_PARAGRAPH_SESSION": ("One paragraph was written in an editing session of its own.",
                                   "Ordinary editing, such as adding a line later."),
    "NONZERO_DATA_AFTER_FINAL_EOF": (
        "The workbook holds data after its end mark, which programs do not show.", NO_CAUSE),
    "RECORD_LENGTH_EXCEEDS_STREAM": ("A record says it is longer than the data that is there.", DAMAGE),
    "UNTERMINATED_SUBSTREAM": ("A part of the workbook has no end mark.", DAMAGE),
    "UNDEFINED_SUBSTREAM_TYPE": ("A part of the workbook has a type that the format does not have.", DAMAGE),
    "WORKBOOK_GLOBALS_NOT_FIRST": ("The parts of the workbook are not in the usual order.", DAMAGE),
    "CONTENT_STREAM_ABSENT_OR_EMPTY": ("The part that should hold the content is missing or empty.", DAMAGE),
    "CONTENT_STREAM_NOT_RECOGNISABLE": ("The content is not in the form that this format uses.", DAMAGE),
    "CONTENT_STREAM_INTERNALLY_INCONSISTENT": (
        "The sizes that the content states do not fit the data that is there.", DAMAGE),
    "ORPHANED_SECTOR_CHAIN": ("The file holds stored data that none of its parts names.", NO_CAUSE),
    "DIRECTORY_ENTRY_POINTS_AT_FREE_SECTOR": (
        "A part of the file points to space that is marked as unused.", NO_CAUSE),
    "SECTOR_CLAIMED_BY_MULTIPLE_ENTRIES": ("Two parts of the file claim the same stored data.", NO_CAUSE),
    "ENTRY_UNREACHABLE_FROM_DIRECTORY_TREE": (
        "A part of the file cannot be reached through its own list.", "A fault in the program that wrote it."),
    "UNDEFINED_DIRECTORY_ENTRY_TYPE": ("A part of the file has a type that the format does not have.",
                                       DAMAGE),
    "STREAM_CHAIN_UNTERMINATED": ("The stored data of a part has no end.", DAMAGE),
    "CHAIN_LENGTH_DISAGREES_WITH_DECLARED_SIZE": (
        "A part's stated size does not fit the space it uses.", "Some programs reserve more than they need."),
}


def check(data, ending):
    """The indicators of one document, ready to be recorded."""
    found = forensix.run(forensix.DOCUMENT, [(data, ending)])[0]
    if found.get("error"):
        raise ValueError(found["error"])
    return {"format": found["format"], "modules": found["modules"],
            "indicators": {part: flags for part, flags in found["indicators"].items()
                           if part != PICTURES_PART},
            "forensix": forensix.SOURCE}


def rows(result):
    """[(what it is, an ordinary cause), ...] for each indicator, once."""
    names = dict.fromkeys(name for flags in result["indicators"].values() for name in flags)
    return [WORDS.get(name, (f"{name} (no explanation is written for it yet)", "Not known here."))
            for name in names]


def not_done(result):
    """The parts that gave no answer, which is not the same as finding nothing."""
    return [name.replace("_", " ") for name, state in result["modules"].items()
            if state != "DONE" and name != PICTURES_PART]
