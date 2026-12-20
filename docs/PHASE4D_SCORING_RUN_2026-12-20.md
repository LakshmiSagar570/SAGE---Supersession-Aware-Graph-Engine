# Phase 4D — scoring run, 2026-12-20

**Status: independent run, not committed.** Written by an external agent
working from a clean clone of this repository at `5c0acc8`. Nothing in
the repository was modified except three new files under `verification/`
and one new results record under `verification/results/`; no commit, no
push, no change to extraction, validation, contracts or stages.

This file exists because Phase 4D has a frozen ground truth
(`docs/PHASE4D_GROUND_TRUTH.md`) and a frozen scoring contract
(`docs/PHASE4D_IMPLEMENTATION_PLAN.md` 4D-1a / 4D-5) but no scored output
anywhere, so no precision or recall figure existed to cite. It now does.

## What was run, and where

* Environment: Python 3.12.16, `pydantic 2.14.4`, `pytest 9.2.0`,
  `neo4j` driver 6.4.1, package installed with `pip install -e .`.
* Database: **a real Neo4j Community 4.4.44 server** (Java 11), started
  locally, not a mock and not the driver's test double.
* Host: a sandbox, not a GitHub Codespace — a Codespace needs a sign-in
  to the repository owner's GitHub account, which was not taken. The code
  path exercised is identical (bolt + the official driver); the host is
  not part of the measurement.
* Model API: **not called.** No key was used and nothing was spent.

## 1. Test suite — measured, not quoted

| Condition | Result |
|---|---|
| No Neo4j, package installed (`pip install -e .`) | **357 passed, 9 skipped, 0 failed** (1.1 s) |
| Real Neo4j 4.4.44 running | **366 passed, 0 skipped, 0 failed** (8.7 s) |
| No Neo4j, package *not* installed | 13 collection errors (`ModuleNotFoundError: sage`), suite aborts |

* 266 `def test_` functions; 366 collected test items after
  parametrization. All 366 pass when Neo4j is reachable.
* Exactly **9 tests need a live service**: `tests/integration/test_stage6_neo4j.py`,
  skipped unless `NEO4J_PASSWORD` is set. Nothing else in the suite
  touches the network.
* The documents' figure of **"74 failed, 292 passed, 9 skipped, 9 errors"**
  is **not reproducible** here, in either direction: with the package
  installed the suite is green, and without it the run aborts at
  collection instead of producing 74 failures. **"384 passing tests" is
  also not reproducible**: the current tree collects 366, not 384. The
  74/292 split looks like a run where the package was not importable
  (same failure signature as the third row above), not a property of the
  code.

## 2. Phase 4D scoring — the number that was missing

Scored from the frozen Step 13 record
(`verification/results/step13_edgar_hybrid_pass_record.json`) against the
7 ground-truth claims in `docs/PHASE4D_GROUND_TRUTH.md`, using the frozen
six categories and the frozen STRICT / LENIENT formulas. Every
classification is in `verification/results/phase4d_scoring_record.json`,
one row per candidate. Which origin produced each accepted fact is not
stored in the record, so it is taken from the record's per-document
`rule_candidate_count` and Step 13's validation order (RULE candidates
first), which the Step 13 findings document confirms independently.

| Extractor | TP | TP-field-error | FP | OUT_OF_SCOPE | MISS | WRONG_REJECTION | P strict | R strict | F1 strict | P lenient | R lenient | F1 lenient |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| RULE | 1 | 1 | 0 | 0 | 5 | 0 | 1.000 | 0.143 | 0.250 | 1.000 | 0.286 | 0.444 |
| SEMANTIC | 6 | 1 | 1 | 9 | 0 | 0 | 0.857 | 0.857 | 0.857 | 0.875 | 1.000 | 0.933 |
| HYBRID raw | 7 | 2 | 1 | 9 | 0 | 0 | 0.875 | 0.778 | 0.824 | 0.900 | 1.000 | 0.947 |
| HYBRID dedup'd | 6 | 2 | 1 | 9 | 0 | 0 | 0.857 | 0.750 | 0.800 | 0.889 | 1.000 | 0.941 |

Denominator is 7 ground-truth claim instances across 8 documents (the
same Microsoft CEO claim appears in two separate documents).

* **Recall:** SEMANTIC recovered all 7 claims; RULE recovered 2 of 7.
* **Precision:** of the 17 SEMANTIC facts, 6 are clean TPs, 1 has a field
  error (Tenet, missing date), 1 is a false positive (David Stoll /
  "replacing"), and 9 are true but outside the tracked ontology.
* **Over-extraction rate: 9 of 19 accepted facts (47.4%)** are true
  statements that the frozen ontology does not score. That is the real
  cost of SEMANTIC's recall, and it is a category, not an error.
* **4 rejections, 0 wrong rejections.** All four concerned subjects with
  no ground-truth claim (the cybersecurity responsibility sentence, three
  `SUBJECT_EQUALS_OBJECT` fragments). 4D-4's concern — a rejection that is
  right for the wrong reason — does not arise here.
* **HYBRID vs RULE alone:** recall 0.750 vs 0.143 strict; the precision
  cost is one FP and 9 out-of-scope facts.

### Sensitivity the frozen artifact cannot settle

The frozen record stores subject / predicate / object / fact_id only — it
does **not** store `effective_from_text` or `effective_from`. The date
dimension therefore cannot be read off the artifact:

* Tenet is scored TP-with-field-error on the strength of the plan's own
  documented Step 13 raw output ("no date captured"). Note that Step 6's
  earlier recorded run *did* capture `1975` for the same sentence
  (`verification/results/step6_semantic_edgar_report.json`), so the
  model's date behaviour is not stable across runs.
* ICT and 8x8 dates are **unrecorded** and scored as correct with that
  caveat. If 8x8's candidate carried the press-release date — Step 6's
  run carried `July 24, 2002`, which Decision 3 says must not get
  exact-date credit — then HYBRID dedup'd becomes TP 5 / TP-error 3,
  strict P 0.833 / R 0.625 / F1 0.714.

Recording `effective_from_text` in the run record would close this gap.
That is a one-field change to the recording script, not a contract change.

## 3. Pipeline execution against a real Neo4j

`verification/run_phase4d_pipeline_replay.py`: RULE extraction runs for
real on all 8 documents; SEMANTIC is **replayed** from the frozen record
(no model call), and the replay reproduces the record exactly — same 19
facts, same 4 rejections with the same reasons, `matches_record=True` for
all 8 documents.

```text
Stage 2: 19 in, 19 out        Stage 3: 0 contradictions
Stage 4: 0 assessments        Stage 5: 0 resolutions
Stage 6: facts 19, sources 8, relationships 19 — COMMITTED
Second materialize() of the same input: still 19 facts / 8 sources / 19
edges (MERGE is idempotent on stable IDs; verified, not assumed)
```

## 4. Supersession machinery — where it actually breaks

`verification/run_phase4d_e2e_cases.py` runs every frozen e2e case
through Stage 1-6 on a wiped real graph:

| Case | Facts | Contradictions | Resolution |
|---|---|---|---|
| A new fact | 1 | 0 | — |
| B headquarters update (v1, v2) | 2 | 1 | UNRESOLVED |
| C conflict, two sources | 2 | 1 | UNRESOLVED |
| D CFO appointment update (v1, v2) | 2 | 1 | UNRESOLVED |
| E winner supersession (v1, v2) | 2 | 1 | UNRESOLVED |

Detection works on every two-source conflict (4 of 4). **Resolution
returns UNRESOLVED in all four**, including the case named for a winner.
The cause is the v0.1 policy, not a defect: Stage 4 scores authority by
`SourceType` only, so two `DOCUMENT` sources both score 0.80 and Stage 5
refuses to break an exact tie. As the case fixtures are all documents,
**no SUPERSEDES edge is reachable in the frozen case set as written.**

`verification/run_case_e.py` (the repository's own script, unmodified)
assigns DATABASE (1.00) to v1 and WEB (0.40) to v2, and does reach the
path. Verified in the graph, not from the printout:

```text
MATCH (r:Resolution)-[:WINNER]->(f:Fact)      -> winning_object  'Denver, Colorado'
MATCH (r:Resolution)-[:SUPERSEDES]->(f:Fact)  -> superseded_object 'Miami, Florida'
MATCH (r:Resolution)-[:RESOLVES]->(c)         -> type TEMPORAL_OVERLAP, outcome WINNER_SELECTED
```

So the machinery works end to end; what it lacks is any way to prefer one
document over another — no recency, no source rank within type. A
supersession engine whose resolution depends on `SourceType` alone cannot
resolve an update between two filings of the same type, which is exactly
the EDGAR scenario the project is built around.

## Commands

```bash
uv venv --python 3.12 && uv pip install "pydantic>=2.9" pytest neo4j openai
uv pip install -e .                       # tests import `sage`
PYTHONPATH=. pytest -q                    # 357 passed, 9 skipped
# with a real Neo4j 4.4.44 running and NEO4J_PASSWORD set:
PYTHONPATH=. pytest -q                    # 366 passed
PYTHONPATH=. python verification/run_phase4d_scoring.py
PYTHONPATH=. python verification/run_phase4d_pipeline_replay.py
PYTHONPATH=. python verification/run_phase4d_e2e_cases.py
PYTHONPATH=. python verification/run_case_e.py
```

## What this run does not establish

1. **No fresh SEMANTIC extraction.** The 19 facts are the frozen Step 13
   record's, replayed. The precision/recall table describes that recorded
   run; it is not an independent reproduction of the model's behaviour.
   Re-extracting needs a live model API (NVIDIA NIM), which costs money
   and was not spent.
2. **Date dimension partially unscorable** — see the sensitivity above.
3. **8 documents, 7 claims.** Small enough that one item moves recall by
   14 points. It is a defensible number for a CV line only with the
   sample size stated.
4. **Neo4j 4.4.44, not 5.x.** Constraints and MERGE syntax used here are
   valid on both, but the 5.x path was not executed.
5. **Host is not a Codespace** (see above).
