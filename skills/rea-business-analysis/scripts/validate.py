"""Validate report structure and references. No network or target access."""
import argparse
import json
import re
from pathlib import Path


def validate(data):
    errors = []
    if not isinstance(data, dict):
        return ["Root must be an object"]
    def required(obj, key, where):
        if not isinstance(obj.get(key), str) or not obj[key].strip():
            errors.append(f"{where}: missing {key}")
    scope = data.get("scope")
    if not isinstance(scope, dict):
        errors.append("Missing scope object")
    else:
        for key in ("target", "authorization", "environment"):
            required(scope, key, "scope")
        for key in ("allowed_origins", "roles", "exclusions"):
            if not isinstance(scope.get(key), list) or not all(isinstance(x, str) for x in scope[key]):
                errors.append(f"scope: {key} must be a string list")
    indexes = {}
    for group, prefix in (("modules", "M"), ("evidence", "E"), ("claims", "C"), ("unknowns", "U")):
        rows = data.get(group)
        idx = indexes[group] = {}
        if not isinstance(rows, list):
            errors.append(f"{group}: must be a list")
            continue
        for row in rows:
            if not isinstance(row, dict):
                errors.append(f"{group}: entry must be an object")
                continue
            ident = row.get("id")
            if not isinstance(ident, str) or not re.fullmatch(prefix + r"-\d{3,}", ident):
                errors.append(f"{group}: invalid id {ident!r}")
                continue
            if ident in idx:
                errors.append(f"Duplicate id {ident}")
            idx[ident] = row
    mods, evidence, claims, unknowns = (indexes[k] for k in ("modules", "evidence", "claims", "unknowns"))
    for mid, row in mods.items():
        for key in ("name", "coverage"):
            required(row, key, mid)
        if row.get("status") not in ("PARTIAL", "BLOCKED", "COMPLETE"):
            errors.append(f"{mid}: invalid status")
        if row.get("status") == "COMPLETE" and not any(c.get("module_id") == mid and c.get("status") == "VERIFIED" for c in claims.values()):
            errors.append(f"{mid}: COMPLETE requires a verified claim")
    for eid, row in evidence.items():
        for key in ("kind", "locator", "observation", "scope"):
            required(row, key, eid)
    def module_ref(row, ident):
        mid = row.get("module_id")
        if not isinstance(mid, str) or mid not in mods:
            errors.append(f"{ident}: unknown module")
    for uid, row in unknowns.items():
        module_ref(row, uid)
        required(row, "question", uid)
    for cid, row in claims.items():
        module_ref(row, cid)
        required(row, "statement", cid)
        status = row.get("status")
        if status not in ("VERIFIED", "INFERRED", "UNKNOWN", "DESIGN"):
            errors.append(f"{cid}: invalid status")
        refs = row.get("evidence_ids")
        if not isinstance(refs, list):
            errors.append(f"{cid}: evidence_ids must be a list")
            refs = []
        for ref in refs:
            if not isinstance(ref, str) or ref not in evidence:
                errors.append(f"{cid}: missing evidence {ref!r}")
        if status in ("VERIFIED", "INFERRED") and not refs:
            errors.append(f"{cid}: evidence required")
        if status == "INFERRED":
            required(row, "reasoning", cid)
        if status == "UNKNOWN":
            uid = row.get("unknown_id")
            if not isinstance(uid, str) or uid not in unknowns or unknowns[uid].get("module_id") != row.get("module_id"):
                errors.append(f"{cid}: linked unknown in same module required")
    checkpoint = data.get("checkpoint")
    if not isinstance(checkpoint, dict):
        errors.append("Missing checkpoint object")
    else:
        nxt = checkpoint.get("next_module")
        if nxt is not None and (not isinstance(nxt, str) or nxt not in mods):
            errors.append("checkpoint: unknown next_module")
        if not isinstance(checkpoint.get("notes"), str):
            errors.append("checkpoint: notes must be text")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    try:
        errors = validate(json.loads(args.report.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        errors = [str(exc)]
    if errors:
        print("FAIL:\n" + "\n".join(errors))
        return 1
    print("PASS: structure and references only. Manual evidence review required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
