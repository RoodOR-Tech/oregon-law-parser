#!/usr/bin/env python3
"""Aggregate independent portable session validation artifacts; fail closed."""
import argparse
from collections import Counter
import json
from pathlib import Path

from reconcile_portable_controls import reconcile, markdown as controls_markdown

STATUSES = ("parsed", "review_required", "expectation_mismatch", "parse_failed", "acquisition_failed")
PARSED = {"parsed", "review_required", "expectation_mismatch"}


def summarize(root, expected):
    """Return a complete or explicitly incomplete campaign, without certification."""
    root = Path(root)
    years, issues, errors, fingerprints = [], [], [], set()
    total = Counter()
    for year, count in sorted(expected.items()):
        row = {"year": year, "expected": count, "report_received": False}
        years.append(row)
        folders = [d for d in (root / f"portable-validation-{year}", root / str(year)) if d.is_dir()]
        reports = [p for d in folders for p in d.glob("*/report.json")]
        if len(reports) != 1:
            errors.append(f"{year}: expected exactly one document report, found {len(reports)}")
            continue
        try:
            report = json.loads(reports[0].read_text(encoding="utf-8"))
            documents = report["documents"]
            statuses = Counter(d["status"] for d in documents)
            fingerprint = report["parser_fingerprint"]
            if (report["edition_year"] != year or report["expected_documents"] != count
                    or len(documents) != count or not set(statuses) <= set(STATUSES)
                    or report["statuses"] != dict(statuses)
                    or not isinstance(fingerprint, str) or not fingerprint):
                raise ValueError("inconsistent report roster, statuses, or fingerprint")
            acquired = count - statuses["acquisition_failed"]
            parsed = sum(statuses[s] for s in PARSED)
            if report["acquired_documents"] != acquired or report["parsed_documents"] != parsed:
                raise ValueError("reported acquisition/parse counts disagree with checkpoints")
            operational = acquired == count and parsed == count and not report["duplicate_identities"]
            review = operational and not statuses["review_required"] and not statuses["expectation_mismatch"]
            if (report["operational_gate_passed"] != operational or report["review_gate_passed"] != review
                    or report["certification_claim"] is not False):
                raise ValueError("reported gates disagree with checkpoint counts")
            zero_actions = report["zero_action_documents"]
            duplicates = report["duplicate_identities"]
            if (not isinstance(zero_actions, list) or not isinstance(duplicates, list)
                    or len({d["record"]["source_url"] for d in documents}) != count
                    or any(d["record"]["kind"] != "session" or d["record"]["session_year"] != year
                           or d["parser_fingerprint"] != fingerprint for d in documents)):
                raise ValueError("inconsistent document identity, fingerprint or zero-action/duplicate list")
            queue = []
            for document in documents:
                if document["status"] == "parsed":
                    continue
                queue.append(dict(year=year, status=document["status"],
                                  source_url=document["record"]["source_url"],
                                  sha256=document.get("sha256"),
                                  error=document.get("error"),
                                  mismatches=document.get("mismatches"),
                                  diagnostics=[d for d in document.get("summary", {}).get("diagnostics", [])
                                               if d["disposition"] == "review_required"]))
            for duplicate in duplicates:
                queue.append(dict(year=year, status="duplicate_identity", identity=duplicate))
        except (OSError, KeyError, TypeError, ValueError) as error:
            errors.append(f"{year}: {error}")
            continue
        fingerprints.add(fingerprint)
        row.update(report_received=True, acquired=acquired, parsed=parsed,
                   statuses={s: statuses[s] for s in STATUSES},
                   operational_gate_passed=operational, review_gate_passed=review,
                   zero_action_count=len(zero_actions),
                   duplicate_identity_count=len(duplicates))
        issues.extend(queue)
        total.update(statuses)

    if len(fingerprints) > 1:
        errors.append("completed reports contain different parser/runtime fingerprints")
    reported = sum(y["expected"] for y in years if y["report_received"])
    all_reported = bool(years) and all(y["report_received"] for y in years)
    integrity = all_reported and not errors
    operational = integrity and all(y.get("operational_gate_passed") for y in years)
    review = integrity and all(y.get("review_gate_passed") for y in years)
    return dict(schema_version=1, expected_documents=sum(expected.values()), reported_documents=reported,
                acquired_documents=sum(y.get("acquired", 0) for y in years),
                parsed_documents=sum(y.get("parsed", 0) for y in years),
                statuses={s: total[s] for s in STATUSES}, years=years, unresolved=issues,
                report_integrity_errors=errors, parser_fingerprints=sorted(fingerprints),
                all_reports_received=all_reported, report_integrity_passed=integrity, operational_gate_passed=operational,
                review_gate_passed=review, certification_claim=False)


def markdown(report):
    lines = ["# Portable session validation campaign", "",
             f"**Planned:** {report['expected_documents']:,} · **Reported:** {report['reported_documents']:,} · "
             f"**Acquired:** {report['acquired_documents']:,} · **Parsed:** {report['parsed_documents']:,}",
             "", "| Year | Planned | Acquired | Parsed | Review | Parse fail | Acquisition fail | Operational | Strict review |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |"]
    for y in report["years"]:
        if not y["report_received"]:
            lines.append(f"| {y['year']} | {y['expected']} | — | — | — | — | — | Missing/invalid | Missing/invalid |")
            continue
        status = y["statuses"]
        lines.append(f"| {y['year']} | {y['expected']} | {y['acquired']} | {y['parsed']} | "
                     f"{status['review_required']+status['expectation_mismatch']} | {status['parse_failed']} | "
                     f"{status['acquisition_failed']} | {'Pass' if y['operational_gate_passed'] else 'Fail'} | "
                     f"{'Pass' if y['review_gate_passed'] else 'Fail'} |")
    lines += ["", f"Operational gate: **{'PASS' if report['operational_gate_passed'] else 'FAIL'}**",
              f"Strict review gate: **{'PASS' if report['review_gate_passed'] else 'FAIL'}**",
              "", "Full legal certification is not claimed. See campaign-report.json for the combined unresolved queue."]
    if report["report_integrity_errors"]:
        lines += ["", "## Missing or inconsistent results"] + [f"- {e}" for e in report["report_integrity_errors"]]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifacts", required=True)
    parser.add_argument("--plans", default="operations")
    parser.add_argument("--years", required=True, help="JSON array of expected session years")
    parser.add_argument("--output", required=True)
    parser.add_argument("--control-manifest", action="append", default=[],
                        help="independently reviewed, source-pinned manifest; repeat for additional controls")
    args = parser.parse_args()
    years = json.loads(args.years)
    if (not isinstance(years, list) or not years or any(type(y) is not int for y in years)
            or len(set(years)) != len(years)):
        parser.error("years must be a nonempty list of distinct integer years")
    expected = {}
    for year in years:
        plan = json.loads((Path(args.plans) / f"{year}-session-plan.json").read_text(encoding="utf-8"))
        if (plan["sessionYear"] != year or plan["expectedDocuments"] != plan["lastChapter"] - plan["firstChapter"] + 1
                or plan["expectedDocuments"] < 1):
            parser.error(f"invalid session plan for {year}")
        expected[year] = plan["expectedDocuments"]
    report = summarize(args.artifacts, expected)
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    summary = markdown(report)
    controls_ok = True
    if args.control_manifest:
        try:
            controls = reconcile(args.artifacts, report, args.control_manifest)
        except (OSError, KeyError, TypeError, ValueError) as error:
            # Preserve the valid operational summary even if the independent
            # comparison cannot be run. Never imply that absent controls pass.
            controls = dict(schema_version=1, statuses={}, controls=0, in_scope=0,
                            compared=0, errors=[str(error)], rows=[],
                            controls_gate_passed=False, certification_claim=False)
        (output / "control-reconciliation.json").write_text(
            json.dumps(controls, indent=2, ensure_ascii=False), encoding="utf-8")
        summary += "\n" + controls_markdown(controls)
        controls_ok = controls["controls_gate_passed"]
        report["controls_gate_passed"] = controls_ok
        report["controls_report"] = "control-reconciliation.json"
    else:
        report["controls_gate_passed"] = None
    (output / "campaign-report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (output / "campaign-summary.md").write_text(summary, encoding="utf-8")
    print(summary, end="")
    return 0 if report["review_gate_passed"] and controls_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
