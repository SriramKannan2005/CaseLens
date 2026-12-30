"""
document_pipeline.legacy — Phase 22. Pre-2007 Microsoft binary formats.
========================================================================
.doc, .xls and .ppt are not ZIP containers and share no code with
document_pipeline/ooxml/. They are Compound File Binary Format (CFBF, also
called OLE2): a small FAT filesystem inside a single file, with a directory
tree of 128-byte entries, a sector allocation table, and a second parallel
allocation table for streams below a size cutoff.

  cfbf_parser.py           shared sector-chain reader. Infrastructure, emits
                           no flags and makes no findings.
  biff_extractor.py        BIFF8 record parsing for .xls
  ole_stream_audit.py      orphaned stream and sector detection — a tamper
                           signal native to this format
  legacy_forensic_report.py  aggregation, same shape as the PDF and OOXML reports
"""
