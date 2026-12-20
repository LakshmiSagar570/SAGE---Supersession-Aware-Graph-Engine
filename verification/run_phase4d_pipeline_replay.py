"""Phase 4D end-to-end pipeline run against a REAL Neo4j (2026-12-20).

Purpose: execute the real Stage 1 -> Stage 6 path on the frozen 8-document
EDGAR fixture set against a live Neo4j instance, with no mocks and no
model spend, so the graph-write path is verified by execution rather
than by documentation.

Extraction is split by origin, honestly:
  * RULE  -- extract_as_candidates() runs for real on every document.
  * SEMANTIC -- REPLAYED from the frozen Step 13 record
    (verification/results/step13_edgar_hybrid_pass_record.json). No model
    is called. This is a replay of recorded output, not a fresh
    extraction, and must never be reported as a model result.

The replay candidate payloads are reconstructed from the record's
subject/predicate/object triples; source_span is rebuilt by locating the
object in the real fixture text, so validate_and_build_fact's exact
substring check still runs against the real document. The four recorded
rejections are reconstructed so their rejection reasons are reproduced.

Usage:  NEO4J_PASSWORD=... PYTHONPATH=. python verification/run_phase4d_pipeline_replay.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from contracts.fact_schema import Fact, Source, SourceID, SourceType
from contracts.stage_io import Stage6Input
from experiments.semantic_extraction.candidate import validate_and_build_fact
from experiments.semantic_extraction.semantic_extract import extract_semantic
from sage.pipeline.stage_1.extract_candidates import extract_as_candidates
from sage.pipeline.stage_2.temporal import enrich_temporally
from sage.pipeline.stage_3.detect import detect_contradictions
from sage.pipeline.stage_4.authority import infer_authority
from sage.pipeline.stage_5.resolve import resolve_contradictions
from sage.pipeline.stage_6.materialize import materialize
from sage.pipeline.stage_6.neo4j_client import Neo4jClient
from sage.pipeline.stage_6.queries import CREATE_CONSTRAINTS

FIXTURE_DIR = Path("fixtures/edgar")
RECORD = Path("verification/results/step13_edgar_hybrid_pass_record.json")
OUT = Path("verification/results/phase4d_pipeline_replay_record.json")


def span_for(text: str, needle: str) -> str:
    """Smallest whole line containing `needle`; the full text if none does."""
    for line in text.splitlines():
        if needle and needle in line:
            return line
    return text


def replay_candidates(docrec: dict) -> list[dict]:
    text = (FIXTURE_DIR / docrec["filename"]).read_text()
    items: list[dict] = []
    # The record lists RULE-origin facts first, then SEMANTIC's (Step 13's
    # script validates rule_candidates + semantic candidates in that order).
    # Only the SEMANTIC tail is replayed; RULE runs for real below.
    for f in docrec["facts"][docrec["rule_candidate_count"]:]:
        items.append({
            "subject": f["subject"], "predicate": f["predicate"], "object": f["object"],
            "effective_from_text": None, "llm_confidence": 1.0,
            "source_span": span_for(text, f["object"]),
        })
    for r in docrec["rejections"]:
        if r["reason"].endswith("UNVERIFIABLE_SOURCE_SPAN"):
            # Reproduce the recorded failure: a plausible-looking span that is
            # not an exact substring of the document (the source sentence is
            # "The Company's management, led by its Head of ...").
            span = (
                f"{r['subject']} has overall responsibility for identifying, "
                f"assessing and managing any material risks from {r['object']}."
            )
        else:
            span = span_for(text, r["subject"])
        items.append({
            "subject": r["subject"], "predicate": r["predicate"], "object": r["object"],
            "effective_from_text": None, "llm_confidence": 1.0, "source_span": span,
        })
    return items


def main() -> None:
    rec = json.loads(RECORD.read_text())
    password = os.environ["NEO4J_PASSWORD"]

    all_facts: list[Fact] = []
    per_doc: list[dict] = []
    for docrec in rec["per_document"]:
        filename = docrec["filename"]
        text = (FIXTURE_DIR / filename).read_text()
        source = Source(
            source_id=SourceID(filename), name=filename,
            source_type=SourceType.DOCUMENT, locator=str(FIXTURE_DIR / filename),
        )
        rule_cands = extract_as_candidates(text)
        payload = json.dumps(replay_candidates(docrec))
        sem = extract_semantic(text, lambda _t, p=payload: p)

        facts: list[Fact] = []
        rejected: list[dict] = []
        for cand in list(rule_cands) + list(sem.candidates):
            res = validate_and_build_fact(cand, text, source)
            if res.fact is not None:
                facts.append(res.fact)
            else:
                rejected.append({"origin": cand.origin.value, "subject": cand.subject,
                                 "predicate": cand.predicate, "object": cand.object,
                                 "reason": str(res.rejection_reason)})

        recorded = [(f["subject"], f["predicate"], f["object"]) for f in docrec["facts"]]
        produced = [(f.subject, f.predicate, f.object) for f in facts]
        per_doc.append({
            "filename": filename,
            "rule_candidates": len(rule_cands),
            "semantic_status": sem.status.value,
            "semantic_candidates": len(sem.candidates),
            "accepted": len(facts), "rejected": len(rejected),
            "matches_record_exactly": sorted(recorded) == sorted(produced),
            "rejection_reasons": [r["reason"] for r in rejected],
        })
        print(f"{filename:<52} RULE={len(rule_cands)} SEM={len(sem.candidates)} "
              f"accepted={len(facts)} rejected={len(rejected)} "
              f"matches_record={per_doc[-1]['matches_record_exactly']}")
        all_facts.extend(facts)

    print(f"\nTotal facts: {len(all_facts)} (record says {rec['total_facts_accepted']})")

    enriched = enrich_temporally(all_facts)
    contradictions = detect_contradictions(enriched)
    assessments = infer_authority(enriched, contradictions)
    resolutions = resolve_contradictions(enriched, contradictions, assessments)
    print(f"Stage2={len(enriched)} Stage3={len(contradictions)} "
          f"Stage4={len(assessments)} Stage5={len(resolutions)}")

    stage_input = Stage6Input(
        facts=enriched, contradictions=contradictions,
        authority_assessments=assessments, resolutions=resolutions,
    )
    client = Neo4jClient(password=password)
    client.verify_connectivity()
    client.create_constraints(CREATE_CONSTRAINTS)
    # Start from an empty graph so the counts below describe this run only.
    client.run_in_transaction([("MATCH (n) DETACH DELETE n", {})])
    first = materialize(stage_input, client)
    after_first = client.run_read_query("MATCH (f:Fact) RETURN count(f) AS facts")
    print("graph after run1:", after_first)
    second = materialize(stage_input, client)  # idempotency: MERGE keyed on stable IDs
    counts = client.run_read_query(
        "MATCH (f:Fact) WITH count(f) AS facts "
        "MATCH (s:Source) WITH facts, count(s) AS sources "
        "MATCH ()-[r]->() RETURN facts, sources, count(r) AS rels"
    )
    sample = client.run_read_query(
        "MATCH (f:Fact)-[:FROM_SOURCE]->(s:Source) "
        "RETURN f.subject AS subject, f.predicate AS predicate, f.object AS object, "
        "s.source_id AS source ORDER BY source, subject LIMIT 25"
    )
    client.close()

    out = {
        "neo4j": {"uri": os.environ.get("NEO4J_URI"), "server": "neo4j-community-4.4.44"},
        "per_document": per_doc,
        "totals": {"facts_in": len(all_facts), "stage2": len(enriched),
                   "stage3": len(contradictions), "stage4": len(assessments),
                   "stage5": len(resolutions)},
        "graph_after_first_run": after_first,
        "stage6_first_run": first.model_dump(mode="json"),
        "stage6_second_run": second.model_dump(mode="json"),
        "graph_counts": counts,
        "sample_edges": sample,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=2, default=str))
    print("stage6 run1:", first.model_dump(mode="json"))
    print("stage6 run2:", second.model_dump(mode="json"))
    print("graph counts:", counts)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
