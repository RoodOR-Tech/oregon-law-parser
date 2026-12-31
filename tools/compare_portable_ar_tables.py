"""Compare hash-verified official annual A/R table rows to portable reports.

The comparison is a machine cross-check, not legal certification. ADD,
uncodified-law, ORCP and constitutional entries are not direct ORS actions.
An unrecognized table line blocks complete coverage of that year.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re

import pdfplumber

from parser.cache import digest
from stage_portable_ar_sources import inspect_header

ORS = r"\d{1,3}[A-Z]?\.\d{3,4}"
COLUMN_HEADER = re.compile(r"\(1\)\s*\(2\)\s*\(3\)\s*\(4\)\s*\(5\)")
NEXT_TABLE = re.compile(r"OREGON RULES OF CIVIL PROCEDURE|SECTIONS IN UNCODIFIED LAW|CONSTITUTIONAL PROVISIONS", re.I)
DIRECT = re.compile(rf"^(?:({ORS})\s+)?([AR])\s+c\.\s*(\d+)\s+§\s*(\d+[A-Za-z]?)\s+\((HB|SB|BM)\s+(\d+)\)\s*(?:E\*?)?$")
RANGE_START = re.compile(rf"^(?:Ch\.\s*\d+[A-Z]?|{ORS})\s+to\s*\)$")
ADD = re.compile(r"^(?:[\dA-Z.\s)]+|Ch\.\s*\d+[A-Z]?\s*\)?)?\s*Add\s+c\.\s*\d+\s+(?:§|\(BM\s+\d+\)\s*$)")


def normalize_columns(columns):
    """Keep row provenance and only inherit a direct target from an adjacent row."""
    refs, additions, unresolved = [], [], []
    target = None
    pending_range = None
    for page, column, lines in columns:
        started = False
        for line in lines:
            line = line.strip()
            if COLUMN_HEADER.fullmatch(line):
                started = True
                continue
            if not started or not line:
                continue
            evidence = dict(page=page, column=column, raw_line=line)
            m = DIRECT.fullmatch(line)
            if m:
                if pending_range:
                    unresolved.append(dict(pending_range, reason="range prefix not closed by ADD"))
                    pending_range = None
                if m[1]:
                    target = m[1]
                if target:
                    refs.append(dict(evidence, affected_ors_section=target,
                                     action_type="AMEND" if m[2] == "A" else "REPEAL",
                                     session_law_chapter=int(m[3]), session_law_section=m[4].lower(),
                                     bill_number=f"{'Ballot Measure' if m[5]=='BM' else m[5]} {m[6]}"))
                else:
                    unresolved.append(dict(evidence, reason="missing continuation target"))
            elif RANGE_START.fullmatch(line):
                if pending_range:
                    unresolved.append(dict(pending_range, reason="range prefix not closed by ADD"))
                pending_range = evidence
                target = None
            elif ADD.match(line):
                additions.append(dict(evidence, range_prefix=pending_range))
                pending_range = None
                target = None
            else:
                unresolved.append(dict(evidence, reason="unsupported table row"))
                target = None
                if pending_range:
                    unresolved.append(dict(pending_range, reason="range prefix not closed by ADD"))
                    pending_range = None
        if not started:
            unresolved.append(dict(page=page, column=column, reason="missing table column header"))
            target = None
    if pending_range:
        unresolved.append(dict(pending_range, reason="range prefix not closed by ADD"))
    return dict(references=refs, additions=additions, unresolved=unresolved)


def normalize_pdf(path, source):
    path = Path(path)
    data = path.read_bytes()
    if digest(data) != source["sha256"]:
        raise ValueError("reference table digest mismatch")
    year = source["year"]
    if source["special_session"] != 0:
        raise ValueError("only regular-session A/R tables are supported")
    inspect_header(data, year)
    columns = []
    with pdfplumber.open(path) as pdf:
        for i, page in enumerate(pdf.pages):
            full = page.extract_text() or ""
            if NEXT_TABLE.search(full):
                break
            if year == 2020:
                # The regular-session combined table of three laws is one
                # physical page with a single A/R column below the bill list.
                if len(pdf.pages) != 1:
                    raise ValueError("unexpected 2020 combined table layout")
                columns.append((i+1, 1, full.splitlines()))
                continue
            mid = page.width / 2
            for j, box in enumerate([(0, 0, mid, page.height),
                                     (mid, 0, page.width, page.height)]):
                columns.append((i+1, j+1, (page.crop(box).extract_text() or "").splitlines()))
    result = normalize_columns(columns)
    return dict(year=year, source_url=source["source_url"], source_sha256=source["sha256"],
                direct_table_pages=sorted({p for p, _, _ in columns}), **result)


def reconcile_year(table, report):
    refs = defaultdict(list)
    for row in table["references"]:
        refs[row["session_law_chapter"]].append(row)
    counts, issues = Counter(), []
    chapters = set()
    all_unique = True
    for doc in report["documents"]:
        record = doc["record"]
        ch = record["session_law_chapter"]
        if record["session_year"] != table["year"] or record["special_session"] != 0 or ch in chapters:
            raise ValueError("duplicate or wrong-session document in campaign")
        chapters.add(ch)
        row = dict(year=table["year"], chapter=ch, source_url=record["source_url"],
                   source_sha256=doc.get("sha256"), document_status=doc["status"])
        expected = refs[ch]
        summary = doc.get("summary")
        if not summary:
            row["status"] = "document_unparsed"
        elif summary["identity"] != ["session", table["year"], 0, ch]:
            row["status"] = "document_identity_mismatch"
        else:
            # Reviewed controls from older reports use unique target sets.
            # New reports preserve individual act-section references.
            if "direct_action_references" in summary:
                def key(a):
                    return (a["action_type"], a["affected_ors_section"], a["session_law_section"].lower())
                actual_set = Counter(key(a) for a in summary["direct_action_references"])
                expected_set = Counter(key(a) for a in expected)
                row["granularity"] = "act_section"
                all_unique = False
            else:
                actual_set = Counter({("AMEND", t): 1 for t in summary["amended"]} |
                                     {("REPEAL", t): 1 for t in summary["repealed"]})
                expected_set = Counter({(a["action_type"], a["affected_ors_section"]): 1 for a in expected})
                row["granularity"] = "unique_target_only"
            row["missing"] = list((expected_set - actual_set).elements())
            row["unexpected"] = list((actual_set - expected_set).elements())
            bills = {r["bill_number"] for r in expected}
            row["expected_bills"] = sorted(bills)
            row["actual_bill"] = summary["bill_number"]
            if bills and bills != {summary["bill_number"]}:
                row["status"] = "bill_mismatch"
            elif row["missing"] or row["unexpected"]:
                row["status"] = "reference_difference"
            elif not expected:
                row["status"] = "no_direct_table_evidence"
            else:
                row["status"] = "exact_reference_match"
        counts[row["status"]] += 1
        if row["status"] not in {"exact_reference_match", "no_direct_table_evidence"}:
            issues.append(row)
    absent = sorted(set(refs) - chapters)
    return dict(year=table["year"], statuses=dict(counts), reference_chapters_missing_from_report=absent,
                references=len(table["references"]), unrecognized_lines=len(table["unresolved"]),
                comparison_granularity="unique_target_only" if all_unique else "act_section_or_mixed",
                issues=issues, certification_claim=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ar-sources", required=True)
    p.add_argument("--artifacts", required=True)
    p.add_argument("--output", required=True)
    args = p.parse_args()
    root, batches, output = Path(args.ar_sources), Path(args.artifacts), Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((root / "ar-source-manifest.json").read_text())
    years = manifest.get("expected_years")
    actual_years = [s["year"] for s in manifest["sources"]]
    if (manifest["schema_version"] != 1 or not isinstance(years, list) or not years
            or len(set(years)) != len(years) or sorted(years) != sorted(actual_years)):
        raise ValueError("invalid or incomplete table source manifest")
    results, failures = [], []
    for source in manifest["sources"]:
        year = source["year"]
        try:
            if source["status"] != "staged":
                raise ValueError("reference table not staged")
            if Path(source["file"]).name != source["file"]:
                raise ValueError("invalid source filename")
            table = normalize_pdf(root / source["file"], source)
            (output / f"{year}-ar-rows.json").write_text(json.dumps(table, indent=2, ensure_ascii=False))
            reports = [p for folder in (batches / str(year), batches / f"portable-validation-{year}")
                       for p in folder.glob("*/report.json")]
            if len(reports) != 1:
                raise ValueError("missing or ambiguous annual validation report")
            document_report = json.loads(reports[0].read_text())
            if (document_report["edition_year"] != year
                    or document_report["expected_documents"] != len(document_report["documents"])
                    or document_report.get("duplicate_identities")):
                raise ValueError("incomplete or ambiguous annual validation report")
            result = reconcile_year(table, document_report)
            results.append(result)
            print(json.dumps({k:v for k,v in result.items() if k!="issues"}),flush=True)
        except (OSError, ValueError, KeyError, TypeError) as error:
            failures.append(dict(year=year,error=str(error)))
    totals = Counter()
    for r in results:
        totals.update(r["statuses"])
    report = dict(schema_version=1, results=results, failures=failures, statuses=dict(totals),
                  reference_rows=sum(r["references"] for r in results),
                  all_normalized_without_unrecognized_lines=not failures and bool(results)
                    and all(not r["unrecognized_lines"] for r in results),
                  certification_claim=False)
    (output / "ar-comparison.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(json.dumps({k:v for k,v in report.items() if k!="results"}, indent=2))
    return 0 if report["all_normalized_without_unrecognized_lines"] and not any(r["issues"] or r["reference_chapters_missing_from_report"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
