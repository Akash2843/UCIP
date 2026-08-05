"""
engines/functional_outcome/ — the Functional Outcome Validation Engine
(FOVE) and its siblings (Regression Intelligence, ...).

Design reference: this package's architecture was reviewed and approved
across three conversation turns before any code was written here — see
project chat history for the full 12-question design (FOVE) and the
9-engine overlap-resolution architecture (Confidence Engine / Learning
Substrate as shared infrastructure; Regression Intelligence, Functional
Anomaly, Content Presence, Root Cause Analysis as consumers).

Implementation order (smallest, lowest-risk, most foundational first):
  1. confidence.py     — shared scoring contract (this step)
  2. baseline_store.py — append-only cross-run outcome ledger (this step)
  3. regression.py      — Regression Intelligence Engine (this step)
  4. report.py           — self-contained report section (this step)
  5. state_capture.py + oracles/ (FOVE proper) — later step
  6. Functional Anomaly Engine, Content Presence Engine — later steps
  7. Root Cause Analysis Engine, Learning Substrate's relationship
     schema (Business Behaviour Learning) — later steps, once (5)/(6)
     exist to produce findings worth correlating
"""
