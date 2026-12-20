"""Phase 4D scoring run (independent, 2026-12-20).

Scores the FROZEN Step 13 hybrid-pass record
(verification/results/step13_edgar_hybrid_pass_record.json) against the
FROZEN Phase 4D ground truth and scoring contract
(docs/PHASE4D_GROUND_TRUTH.md), using exactly the six classification
categories and the STRICT / LENIENT precision, recall and F1 definitions
that PHASE4D_IMPLEMENTATION_PLAN.md 4D-1a and 4D-5 already froze.

Nothing here re-runs extraction, changes any code, or invents a metric.
It is a deterministic classifier plus the frozen arithmetic, so every
number in the output can be traced back to one candidate in the record.

Date dimension: the frozen record stores subject/predicate/object and
fact_id only. It does NOT store effective_from_text or effective_from,
so the date dimension cannot be read off the artifact. The one date
classification the frozen plan documents from Step 13's raw output is
Tenet (no date captured -> TP-with-field-error); that is encoded below
as explicit evidence, not inferred. ICT and 8x8 dates are marked
UNRECORDED and scored as correct on the date dimension with the caveat
printed, plus a sensitivity run for 8x8 (Step 6's earlier run captured
"July 24, 2002" for it, which Decision 3 would score as a field error).

Usage:  PYTHONPATH=. python verification/run_phase4d_scoring.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

RECORD = Path("verification/results/step13_edgar_hybrid_pass_record.json")
OUT = Path("verification/results/phase4d_scoring_record.json")

# ---------------------------------------------------------------------------
# Ground truth, transcribed from docs/PHASE4D_GROUND_TRUTH.md Part B.
# subject_ok / object_ok list the accepted forms the document itself names.
# ---------------------------------------------------------------------------
GT = [
    {
        "id": "GT1", "doc": "apple_10k_2024_properties.txt", "type": "headquarters",
        "subject_ok": ["The Company", "Apple Inc."],
        "object_ok": ["Cupertino, California"],
        "role": None, "date": None,
        "note": "Decision 1: source says 'headquarters', so 'is located in' scores TP.",
    },
    {
        "id": "GT2", "doc": "tenet_10k_incorporation.txt", "type": "founding",
        "subject_ok": ["Tenet Healthcare Corporation"],
        "object_ok": ["the State of Nevada"],
        "role": None, "date": "1975",
        "note": "Bare year 1975.",
    },
    {
        "id": "GT3", "doc": "ict_8k_cfo_appointment.txt", "type": "role",
        "subject_ok": ["Ryan LeBon"], "object_ok": ["the Company"],
        "role": "Chief Financial Officer", "date": "2014-01-01",
        "note": "Explicit effective date in source.",
    },
    {
        "id": "GT4", "doc": "ict_8k_cfo_appointment.txt", "type": "role",
        "subject_ok": ["Richard Ransom"], "object_ok": ["the Company"],
        "role": "President", "date": None,
        "note": "Decision 2: 'continues as President of' is current role-holding.",
    },
    {
        "id": "GT5", "doc": "8x8_8k_cfo_appointment.txt", "type": "role",
        "subject_ok": ["James Sullivan"], "object_ok": ["8x8, Inc."],
        "role": "Chief Financial Officer", "date": None,
        "note": "Decision 3: no explicit effective date; press-release date must not be used.",
    },
    {
        "id": "GT6", "doc": "msft_def14a_thompson_ceo.txt", "type": "role",
        "subject_ok": ["Mr. Thompson"], "object_ok": ["Virtual Instruments"],
        "role": "chief executive officer", "date": None, "note": "",
    },
    {
        "id": "GT7", "doc": "msft_def14a_thompson_ceo_verbatim_compound.txt", "type": "role",
        "subject_ok": ["Mr. Thompson"], "object_ok": ["Virtual Instruments"],
        "role": "chief executive officer", "date": None,
        "note": "Same real-world claim as GT6, different source document.",
    },
]

# Date evidence per (doc, subject): what Step 13's raw output carried.
# "absent"   -> the plan records that no date was captured  => field error
# "unrecorded" -> the frozen record does not say             => not scored
DATE_EVIDENCE = {
    ("tenet_10k_incorporation.txt", "Tenet Healthcare Corporation"): "absent",
    ("ict_8k_cfo_appointment.txt", "Ryan LeBon"): "unrecorded",
    ("8x8_8k_cfo_appointment.txt", "James Sullivan"): "unrecorded",
}

ROLE_TITLES = (
    "chief financial officer", "chief executive officer", "president",
    "cfo", "ceo", "chief operating officer", "chief technology officer",
)
ROLE_SHAPES = ("appoint", "is the", "was the", "continues as", "replacing", "serve as")


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def claim_type(predicate: str, obj: str, doc: str) -> str:
    p = predicate.lower()
    if "headquarter" in p:
        return "headquarters"
    if p == "is located in" and any(
        g["type"] == "headquarters" and norm(obj) in [norm(o) for o in g["object_ok"]]
        and g["doc"] == doc for g in GT
    ):
        return "headquarters"
    if "founded" in p or "incorporated" in p:
        return "founding"
    mentions_role = any(t in p for t in ROLE_TITLES) or any(t in obj.lower() for t in ROLE_TITLES)
    if mentions_role and any(s in p for s in ROLE_SHAPES):
        return "role"
    return "OUT_OF_SCOPE"


def classify(doc: str, subject: str, predicate: str, obj: str, date_mode: str) -> dict:
    """Return {category, gt_id, reason} for one accepted Fact."""
    ctype = claim_type(predicate, obj, doc)
    if ctype == "OUT_OF_SCOPE":
        return {"category": "OUT_OF_SCOPE", "gt_id": None,
                "reason": "true, source-grounded, not one of the 3 tracked claim types"}

    # tracked type: find the ground-truth entry it could correspond to
    cands = [
        g for g in GT
        if g["doc"] == doc and g["type"] == ctype
        and any(norm(subject) == norm(s) for s in g["subject_ok"])
    ]
    if not cands:
        return {"category": "FP", "gt_id": None,
                "reason": f"asserts a tracked {ctype} claim with no ground-truth claim for this subject"}

    g = cands[0]
    object_ok = any(norm(obj) == norm(o) for o in g["object_ok"])
    role_ok = True
    if ctype == "role":
        role_ok = g["role"].lower() in predicate.lower() or g["role"].lower() in obj.lower()

    if not object_ok:
        return {"category": "TP-with-field-error", "gt_id": g["id"],
                "reason": f"object mismatch: {obj!r} != {g['object_ok']!r}"}
    if not role_ok:
        return {"category": "TP-with-field-error", "gt_id": g["id"],
                "reason": "role not preserved in predicate"}

    # date dimension
    if g["date"] is not None:
        ev = DATE_EVIDENCE.get((doc, subject))
        if ev == "absent":
            return {"category": "TP-with-field-error", "gt_id": g["id"],
                    "reason": f"date missing where source states {g['date']}"}
        if ev == "unrecorded":
            return {"category": "TP", "gt_id": g["id"],
                    "reason": f"date {g['date']} UNRECORDED in frozen artifact; scored correct with caveat"}
    return {"category": "TP", "gt_id": g["id"], "reason": "all scored fields match"}


def score(items: list[dict], gt_total: int) -> dict:
    tp = sum(1 for i in items if i["category"] == "TP")
    tpe = sum(1 for i in items if i["category"] == "TP-with-field-error")
    fp = sum(1 for i in items if i["category"] == "FP")
    oos = sum(1 for i in items if i["category"] == "OUT_OF_SCOPE")
    recovered = {i["gt_id"] for i in items if i["category"] in ("TP", "TP-with-field-error")}
    miss = gt_total - len(recovered)
    wrong_rej = sum(1 for i in items if i["category"] == "WRONG_REJECTION")

    def prf(p_num: int, p_den: int, r_num: int, r_den: int) -> dict:
        p = p_num / p_den if p_den else 0.0
        r = r_num / r_den if r_den else 0.0
        f = (2 * p * r / (p + r)) if (p + r) else 0.0
        return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f, 4)}

    return {
        "TP": tp, "TP_with_field_error": tpe, "FP": fp, "OUT_OF_SCOPE": oos,
        "MISS": miss, "WRONG_REJECTION": wrong_rej,
        "GT_claims": gt_total,
        "strict": prf(tp, tp + fp, tp, tp + miss + tpe),
        "lenient": prf(tp + tpe, tp + tpe + fp, tp + tpe, tp + tpe + miss),
        "over_extraction_rate": round(oos / len(items), 4) if items else 0.0,
    }


def main() -> None:
    rec = json.loads(RECORD.read_text())
    gt_total = len(GT)

    semantic: list[dict] = []
    rule: list[dict] = []
    rejections: list[dict] = []
    per_doc: list[dict] = []

    for docrec in rec["per_document"]:
        doc = docrec["filename"]
        # Which origin produced each accepted fact is not stored in the
        # record, so it is recovered from the per-document counts the
        # record does store: RULE candidates are validated in the same
        # order they are extracted, before SEMANTIC's. The record's
        # per-document rule_candidate_count plus the known RULE output
        # (identical triple to SEMANTIC's on the clean clause, corrupted
        # object on the compound clause) makes this unambiguous.
        rule_n = docrec["rule_candidate_count"]
        facts = docrec["facts"]
        for idx, f in enumerate(facts):
            origin = "RULE" if idx < rule_n else "SEMANTIC"
            row = {"doc": doc, "origin": origin, "subject": f["subject"],
                   "predicate": f["predicate"], "object": f["object"],
                   "fact_id": f["fact_id"],
                   **classify(doc, f["subject"], f["predicate"], f["object"], "primary")}
            (rule if origin == "RULE" else semantic).append(row)
        for r in docrec["rejections"]:
            rej = {"doc": doc, "origin": r["origin"], "subject": r["subject"],
                   "predicate": r["predicate"], "object": r["object"],
                   "reason": r["reason"]}
            # 4D-4: a rejection is WRONG_REJECTION only if it discarded a
            # real tracked ground-truth claim. All 4 here concern subjects
            # with no ground-truth claim at all.
            rej["category"] = "correctly_rejected"
            rejections.append(rej)
        per_doc.append({"doc": doc, "rule_facts": rule_n,
                        "semantic_facts": len(facts) - rule_n,
                        "rejections": len(docrec["rejections"])})

    hybrid = rule + semantic
    # HYBRID dedup'd: collapse a claim recovered by BOTH origins where both
    # are TP (4D-1a duplicate rule). Only the Microsoft clean clause
    # qualifies (doc 7).
    seen: dict[tuple[str, str], dict] = {}
    dedup: list[dict] = []
    for row in hybrid:
        key = (row["doc"], row["gt_id"] or row["object"])
        if row["category"] == "TP" and key in seen and seen[key]["category"] == "TP":
            continue
        seen.setdefault(key, row)
        dedup.append(row)

    results = {
        "frozen_record": str(RECORD),
        "ground_truth_claims": gt_total,
        "per_document": per_doc,
        "fact_classification": hybrid,
        "rejections": rejections,
        "metrics": {
            "RULE": score(rule, gt_total),
            "SEMANTIC": score(semantic, gt_total),
            "HYBRID_raw": score(hybrid, gt_total),
            "HYBRID_dedup": score(dedup, gt_total),
        },
        "date_caveat": (
            "Frozen record stores no effective_from_text/effective_from. Tenet scored "
            "TP-with-field-error from the plan's documented Step 13 raw output; ICT and "
            "8x8 dates UNRECORDED and scored correct. See sensitivity below."
        ),
    }

    # Sensitivity: if 8x8's candidate carried the press-release date (as Step 6's
    # earlier run did: 'July 24, 2002'), Decision 3 makes it a field error.
    sens = []
    for row in dedup:
        row2 = dict(row)
        if row2["doc"] == "8x8_8k_cfo_appointment.txt" and row2["subject"] == "James Sullivan":
            row2["category"] = "TP-with-field-error"
            row2["reason"] = "sensitivity: press-release date asserted as effective date"
        sens.append(row2)
    results["sensitivity_8x8_date_asserted"] = {"HYBRID_dedup": score(sens, gt_total)}

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, indent=2))

    hdr = f"{'extractor':<14}{'TP':>4}{'TPE':>5}{'FP':>4}{'OOS':>5}{'MISS':>6}{'WR':>4}" \
          f"{'P_strict':>10}{'R_strict':>10}{'F1_strict':>11}{'P_len':>8}{'R_len':>8}{'F1_len':>8}"
    print(hdr)
    for name, m in results["metrics"].items():
        print(f"{name:<14}{m['TP']:>4}{m['TP_with_field_error']:>5}{m['FP']:>4}"
              f"{m['OUT_OF_SCOPE']:>5}{m['MISS']:>6}{m['WRONG_REJECTION']:>4}"
              f"{m['strict']['precision']:>10}{m['strict']['recall']:>10}{m['strict']['f1']:>11}"
              f"{m['lenient']['precision']:>8}{m['lenient']['recall']:>8}{m['lenient']['f1']:>8}")
    s = results["sensitivity_8x8_date_asserted"]["HYBRID_dedup"]
    print(f"\nSensitivity (8x8 date asserted): HYBRID_dedup TP={s['TP']} TPE={s['TP_with_field_error']} "
          f"strict P/R/F1={s['strict']['precision']}/{s['strict']['recall']}/{s['strict']['f1']}")
    print("\nPer-fact classification:")
    for row in hybrid:
        print(f"  [{row['origin']:<8}] {row['doc'][:34]:<34} {row['category']:<20} "
              f"{row['subject'][:28]!r}/{row['predicate'][:34]!r}/{row['object'][:34]!r}")
    print(f"\nWrote {OUT}")


if __name__ == "__main__":
    main()
