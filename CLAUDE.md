# CaseLens

Evidence analysis workbench for cyber forensics. Final-year research prototype, one developer. Deadline: 13 January 2027.

## Stack
Python 3.11+, MySQL 8, mysql-connector-python, pytest, tzdata, Streamlit, OpenCV only for reading video frames, numpy for holding them. No LLM for this deadline. Ask before adding anything else.

## Scope
Build: custody and hashing, one timeline with clock correction, rule-based contradiction typer, speed claim check, one Streamlit screen, evaluation script.
Proposed only, do not build: LLM answers, 3D scene, guide agent, roles, phase gates, report builder, automatic tracking, CARLA, optional modules.

## Rules
- Never output guilt or innocence.
- Simulated data only, labelled on screen. Never invent results.
- Claim no legal or standards compliance.
- Every event has a time range or is explicitly marked unknown (start_time and end_time both NULL, treated as GAP; never invent a range), plus source file, source line and module.
- Custody log is append-only and hash-chained. Call it tamper-evident, not tamper-proof.
- Secrets live in .env. Never print or commit them.
- Never commit data, case files, database dumps, keys or .env.

## Git
- One feature per commit, only after its tests pass. Then push to origin main.
- No "Co-Authored-By" lines, "Generated with Claude Code" text or other AI attribution in commit messages.
- Never force push.