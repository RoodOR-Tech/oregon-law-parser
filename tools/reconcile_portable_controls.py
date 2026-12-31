"""Compare portable batch results to frozen, independently reviewed direct actions.

Do not infer correctness from parse success; do not compare changed source bytes
to pinned expectations. Effective dates, ADD actions, and text are not assessed.
"""
from collections import Counter, defaultdict
import json
from pathlib import Path
import re

PARSED = {"parsed", "review_required", "expectation_mismatch"}


def reconcile(root, campaign, manifests):
    root = Path(root)
    years = {row["year"] for row in campaign["years"]}
    by_identity = defaultdict(list)
    errors = []
    if not campaign["report_integrity_passed"]:
        errors.append("campaign report integrity failed; comparisons are incomplete")
    else:
        for year in sorted(years):
            reports = [p for folder in (root / str(year), root / f"portable-validation-{year}")
                       for p in folder.glob("*/report.json")]
            if len(reports) != 1:
                errors.append(f"{year}: expected exactly one report")
                continue
            for doc in json.loads(reports[0].read_text(encoding="utf-8"))["documents"]:
                record = doc["record"]
                by_identity[(record["session_year"], record["special_session"],
                             record["session_law_chapter"])].append(doc)

    rows = []
    for manifest_path in manifests:
        path = Path(manifest_path)
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if manifest.get("schemaVersion") != 1 or not manifest.get("documents"):
            raise ValueError(f"{path}: expected a nonempty version-1 reviewed manifest")
        seen = set()
        for control in manifest["documents"]:
            if control.get("reviewStatus") != "independently-reviewed":
                raise ValueError(f"{path}: unreviewed control {control.get('id')}")
            exp = control["expected"]
            # Older reviewed manifests encode special-session ordinals in
            # the document ID and URL rather than expected.specialSession.
            # Never compare those controls against regular-session chapters.
            code = re.fullmatch(r"(\d{4})(?:s(\d+))?orlaw(\d{4})", control["id"], re.I)
            if not code:
                raise ValueError(f"{path}: unsupported control ID {control['id']}")
            special = int(code[2] or 0)
            ident = (exp["year"], special, exp["chapter"])
            if (int(code[1]) != exp["year"] or int(code[3]) != exp["chapter"]
                    or exp.get("specialSession", special) != special):
                raise ValueError(f"{path}: contradictory control identity {control['id']}")
            if ident in seen:
                raise ValueError(f"{path}: duplicate control identity {ident}")
            seen.add(ident)
            digest = control["sourceSha256"]
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError(f"{path}: invalid source pin for {control['id']}")
            row = dict(manifest=path.name, id=control["id"], identity=list(ident),
                       source_url=control["sourceUrl"], expected_sha256=digest)
            rows.append(row)
            if ident[0] not in years or ident[1] != 0:
                row["status"] = "out_of_scope"
                continue
            candidates = by_identity.get(ident, [])
            if len(candidates) != 1:
                row["status"] = "missing_or_ambiguous_document"
                continue
            doc = candidates[0]
            row.update(actual_sha256=doc.get("sha256"), document_status=doc["status"],
                       actual_source_url=doc["record"]["source_url"])
            # Oregon's published filenames vary in casing across manifests.
            # This is NOT an equivalence claim about different bytes: the
            # exact pinned SHA-256 is still mandatory below.
            if row["actual_source_url"].lower() != row["source_url"].lower():
                row["status"] = "source_url_mismatch"
                continue
            if doc["status"] == "acquisition_failed":
                row["status"] = "acquisition_failed"
                continue
            if row["actual_sha256"] != digest:
                row["status"] = "source_hash_mismatch"
                continue
            if doc["status"] not in PARSED:
                row["status"] = "parse_failed"
                continue
            summary = doc["summary"]
            bill_type = {"BallotMeasure": "Ballot Measure"}.get(exp["bill"]["billType"], exp["bill"]["billType"])
            expected_bill = f"{bill_type} {exp['bill']['billNumber']}"
            row["expected_bill"] = expected_bill
            row["actual_bill"] = summary["bill_number"]
            row["identity_match"] = summary["identity"] == ["session", *ident]
            row["differences"] = {}
            for action in ("amended", "repealed"):
                expected = set(exp["affectedSections"][action])
                actual = set(summary[action])
                row["differences"][action] = dict(missing=sorted(expected - actual),
                                                   unexpected=sorted(actual - expected))
            exact = (row["actual_bill"] == expected_bill and row["identity_match"]
                     and not any(v for diff in row["differences"].values() for v in diff.values()))
            row["status"] = "exact_match" if exact else "expectation_mismatch"

    counts = Counter(row["status"] for row in rows)
    in_scope = len(rows) - counts["out_of_scope"]
    return dict(schema_version=1, scope="regular-session bill identity and unique direct amended/repealed ORS sets only",
                statuses=dict(counts), controls=len(rows), in_scope=in_scope,
                compared=counts["exact_match"] + counts["expectation_mismatch"],
                errors=errors, controls_gate_passed=bool(in_scope and not errors
                                                        and counts["exact_match"] == in_scope),
                rows=rows, certification_claim=False)


def markdown(report):
    counts = report["statuses"]
    lines = ["## Independent reviewed controls", "",
             f"- In-scope controls: {report['in_scope']}",
             f"- Hash-matched comparisons: {report['compared']}",
             f"- Exact bill and direct action-set matches: {counts.get('exact_match', 0)}",
             f"- Compared expectation mismatches: {counts.get('expectation_mismatch', 0)}",
             f"- Source hash mismatches (not compared): {counts.get('source_hash_mismatch', 0)}",
             f"- Out-of-scope controls: {counts.get('out_of_scope', 0)}"]
    for status, count in sorted(counts.items()):
        if status not in {"exact_match", "expectation_mismatch", "source_hash_mismatch", "out_of_scope"}:
            lines.append(f"- {status}: {count}")
    lines += ["", f"Reviewed controls gate: **{'PASS' if report['controls_gate_passed'] else 'NOT PASSED'}**",
              "No source pin was changed. Effective dates, ADD actions and replacement text were not checked.",
              "See control-reconciliation.json for precise differences and coverage gaps."]
    lines.extend(f"- {error}" for error in report["errors"])
    return "\n".join(lines) + "\n"
