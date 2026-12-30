"""Test search and answers on a file of questions with known pages.

    python -m caselens.evaluate_answers docs/questions.csv

The file has the columns question, document, page. page counts from the start of
the PDF; several right pages are written 3;4. For a question the sources cannot
answer, document is "unanswerable" and page is empty.

Questions are never printed or saved: misses are listed by line number, so a
held-out file stays private. Every run is recorded in the knowledge base log.
"""

import argparse
import csv
import hashlib
import io
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import mysql.connector

from caselens.answers import KEPT_ANSWERS, MIN_WORDS, PROMPT_SHA256, keep, make_answer
from caselens.config import load_settings
from caselens.custody import KNOWLEDGE_LOG, CustodyLog, TamperError, interruption
from caselens.db import connect
from caselens.importer import ANCHOR_DIR
from caselens.knowledge import CURRENT, SOURCES, KnowledgeBase
from caselens.ollama import OPTIONS, BadReply, Ollama, Unavailable
from caselens.parse import safe
from caselens.version import software_version

EVALUATION = "KB_EVALUATION"
COLUMNS = ["question", "document", "page"]
UNANSWERABLE = "unanswerable"


@dataclass(frozen=True)
class Question:
    line: int
    text: str
    document: str | None  # None: the sources cannot answer it
    pages: frozenset = frozenset()


def read_questions(data, documents):
    """Check the whole file first. Problems name lines, never the questions."""
    try:
        reader = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
        rows = [(reader.line_num, [v.strip() for v in row]) for row in reader if row]
    except UnicodeDecodeError:
        raise ValueError("the questions file is not UTF-8 text") from None
    except csv.Error as error:
        raise ValueError(f"the questions file is broken CSV: {error}") from None
    if not rows or rows[0][1] != COLUMNS:
        raise ValueError(f"the first line must be {','.join(COLUMNS)}")
    known = {d.document: d for d in documents}
    questions, seen, problems = [], set(), []
    for line, row in rows[1:]:
        if len(row) != 3 or not row[0]:
            problems.append(f"line {line}: needs a question, a document and a page")
            continue
        text, document, page = row
        if text in seen:
            problems.append(f"line {line}: this question is there twice")
        seen.add(text)
        if document == UNANSWERABLE:
            if page:
                problems.append(f"line {line}: an unanswerable question has no page")
            questions.append(Question(line, text, None))
            continue
        pages = [p.strip() for p in page.split(";")]
        if document not in known:
            problems.append(f"line {line}: that document is not approved")
        elif not all(p.isascii() and p.isdigit() and 1 <= int(p) <= known[document].pages
                     for p in pages):
            problems.append(f"line {line}: that document has no such page")
        else:
            questions.append(Question(line, text, document, frozenset(map(int, pages))))
    if problems:
        raise ValueError("\n".join(problems))
    if not questions:
        raise ValueError("the file has no questions")
    return questions


def _places(items):
    """Where search results or quotes come from, as text for the list of misses."""
    return ", ".join(dict.fromkeys(f"{r.document.document} p{r.page}" for r in items)) or "none"


def run(base, model, path, folder, actor):
    """Ask every question. Return (path of the saved report, its text)."""
    data = Path(path).read_bytes()
    documents = [d for d in base.documents() if d.status == CURRENT]
    if any(d.problem for d in documents):
        raise ValueError("a current document failed its check; nothing was run")
    questions = read_questions(data, documents)
    used, started = model.identify(), datetime.now(timezone.utc)
    version = software_version()

    found_page = right_quote = also_other = not_found = 0
    misses = []
    for q in questions:
        found = base.search(q.text)
        try:
            answer = make_answer(base, model, q.text, found)
        except BadReply:
            answer = None
        if answer and (answer.model, answer.digest) != used:
            raise Unavailable("the model changed during the run; run it again")
        quoted = [quote.result for quote in answer.quotes] if answer else []
        given = "no usable reply" if answer is None else f"quoted: {_places(quoted)}"
        if q.document is None:
            if answer and not quoted:
                not_found += 1
            else:
                misses.append(f"  line {q.line}: unanswerable; {given}")
            continue

        def right(result):
            return result.document.document == q.document and result.page in q.pages

        in_search, in_answer = any(map(right, found.results)), any(map(right, quoted))
        found_page += in_search
        right_quote += in_answer
        also_other += in_answer and not all(map(right, quoted))
        if not in_answer:
            pages = ";".join(map(str, sorted(q.pages)))
            misses.append(f"  line {q.line}: expected {q.document} p{pages};"
                          f" search found: {_places(found.results)}; {given}")
    if [d for d in base.documents() if d.status == CURRENT] != documents:
        raise ValueError("the approved documents changed during the run; run it again")

    answerable = sum(q.document is not None for q in questions)
    lines = [
        "CaseLens knowledge base: search and answers on a file of questions",
        f"run: {started:%Y-%m-%d %H:%M:%S} UTC",
        f"software commit: {version}",
        f"model: {used.name}, digest {used.digest}",
        f"model options: {json.dumps(OPTIONS)}",
        f"prompt SHA-256: {PROMPT_SHA256}",
        f"questions file SHA-256: {hashlib.sha256(data).hexdigest()}",
        "documents:",
        *(f"  {d.document}, version {d.version}, SHA-256 {d.sha256}" for d in documents),
        "",
        f"{len(questions)} questions: {answerable} answerable,"
        f" {len(questions) - answerable} unanswerable",
        "Answerable:",
        f"  right page among the pages found: {found_page} of {answerable}",
        f"  verified quote from the right page: {right_quote} of {answerable}",
        f"  of those, with a quote from another page too: {also_other}",
        "Unanswerable:",
        f"  correctly not found: {not_found} of {len(questions) - answerable}",
        "", "Misses, by line of the questions file:" if misses else "Misses: none", *misses,
        "",
        f"A verified quote is {MIN_WORDS} words or more, word for word in its passage. That does"
        " not show that it answers the question. The model's summaries are not checked or"
        " counted.", ""]
    text = "\n".join(safe(line) for line in lines)
    saved = keep(base.log, folder, EVALUATION, "evaluations", ".txt", text.encode("utf-8"),
                 started, actor)
    return saved, text


def main(argv=None):
    parser = argparse.ArgumentParser(description="Test answers on a file of questions.")
    parser.add_argument("questions", help="CSV file: question,document,page")
    parser.add_argument("--actor", default="owner")
    args = parser.parse_args(argv)
    conn = connect(load_settings())
    try:
        log = CustodyLog(conn, KNOWLEDGE_LOG, ANCHOR_DIR)
        settled = log.recover()
        if settled:
            print(interruption(settled))
        base = KnowledgeBase(log, SOURCES)
        saved, text = run(base, Ollama(), args.questions, KEPT_ANSWERS, args.actor)
    except (TamperError, Unavailable, ValueError, OSError, mysql.connector.Error) as error:
        print("Nothing was reported:")
        print("\n".join(safe(line) for line in str(error).splitlines()))
        return 1
    finally:
        conn.close()
    print(text)
    print(f"saved to {saved}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
