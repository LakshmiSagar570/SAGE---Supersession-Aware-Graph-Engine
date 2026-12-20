"""Phase 4D e2e case runs against a REAL Neo4j (2026-12-20).

Runs every frozen e2e fixture case through the real Stage 1-6 pipeline
against a live Neo4j, one case at a time on a wiped graph, and records
what Stage 3 detected, what Stage 5 resolved, and what the graph holds.

RULE-only extraction (stage_1.extract), so no model call and no spend.
Each case's sources get distinct source_ids so a two-document case is a
real two-source conflict, not one source contradicting itself.

Usage:  NEO4J_PASSWORD=... PYTHONPATH=. python verification/run_phase4d_e2e_cases.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from contracts.fact_schema import Fact, Source, SourceID, SourceType
from contracts.stage_io import Stage6Input
from sage.pipeline.stage_1.extract import extract
from sage.pipeline.stage_2.temporal import enrich_temporally
from sage.pipeline.stage_3.detect import detect_contradictions
from sage.pipeline.stage_4.authority import infer_authority
from sage.pipeline.stage_5.resolve import resolve_contradictions
from sage.pipeline.stage_6.materialize import materialize
from sage.pipeline.stage_6.neo4j_client import Neo4jClient
from sage.pipeline.stage_6.queries import CREATE_CONSTRAINTS

CASES = {
    "A_new_fact": ["case_a_new_fact.txt"],
    "B_headquarters_update": ["case_b_headquarters_update_v1.txt", "case_b_headquarters_update_v2.txt"],
    "C_conflict_two_sources": ["case_c_conflict_source_1.txt", "case_c_conflict_source_2.txt"],
    "D_cfo_appointment_update": ["case_d_cfo_v1.txt", "case_d_cfo_v2.txt"],
    "E_winner_supersession": ["case_e_winner_supersession_v1.txt", "case_e_winner_supersession_v2.txt"],
}
FIXTURES = Path("fixtures/e2e")
OUT = Path("verification/results/phase4d_e2e_cases_record.json")


def run_case(client: Neo4jClient, name: str, files: list[str]) -> dict:
    facts: list[Fact] = []
    for fn in files:
        text = (FIXTURES / fn).read_text()
        source = Source(source_id=SourceID(fn), name=fn,
                        source_type=SourceType.DOCUMENT, locator=str(FIXTURES / fn))
        facts.extend(extract(text, source))

    enriched = enrich_temporally(facts)
    contradictions = detect_contradictions(enriched)
    assessments = infer_authority(enriched, contradictions)
    resolutions = resolve_contradictions(enriched, contradictions, assessments)

    client.run_in_transaction([("MATCH (n) DETACH DELETE n", {})])
    out = materialize(Stage6Input(facts=enriched, contradictions=contradictions,
                                  authority_assessments=assessments,
                                  resolutions=resolutions), client)
    graph = client.run_read_query(
        "MATCH (f:Fact) WITH count(f) AS facts "
        "MATCH (c:ContradictionSet) WITH facts, count(c) AS contradictions "
        "MATCH (r:Resolution) WITH facts, contradictions, count(r) AS resolutions "
        "OPTIONAL MATCH ()-[s:SUPERSEDES]->() "
        "RETURN facts, contradictions, resolutions, count(s) AS supersedes_edges"
    )
    record = {
        "case": name, "files": files, "facts": len(facts),
        "fact_triples": [[f.subject, f.predicate, f.object, f.effective_from.isoformat()]
                         for f in facts],
        "contradictions": [{"type": c.conflict_type.value,
                            "facts": [str(i) for i in c.conflicting_fact_ids]}
                           for c in contradictions],
        "resolutions": [{"outcome": r.outcome.value,
                         "winner": str(r.winner_fact_id) if r.winning_fact_id else None,
                         "superseded": [str(i) for i in r.superseded_fact_ids]}
                        for r in resolutions],
        "stage6": out.model_dump(mode="json"),
        "graph": graph[0] if graph else {},
    }
    return record


def main() -> None:
    password = os.environ["NEO4J_PASSWORD"]
    client = Neo4jClient(password=password)
    client.verify_connectivity()
    client.create_constraints(CREATE_CONSTRAINTS)

    records = []
    for name, files in CASES.items():
        rec = run_case(client, name, files)
        records.append(rec)
        print(f"{name:<28} facts={rec['facts']} contradictions={len(rec['contradictions'])} "
              f"resolutions={len(rec['resolutions'])} graph={rec['graph']}")
        for r in rec["resolutions"]:
            print(f"    resolution: {r['outcome']} winner={r['winner']} superseded={r['superseded']}")
    client.close()

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"neo4j": "neo4j-community-4.4.44", "cases": records}, indent=2, default=str))
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
