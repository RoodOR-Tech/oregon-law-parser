"""Resumable, document-level validation using the same parser as publication.

A complete parse is not legal certification. Manifest rosters and independently
reviewed expectations are kept separate, and unsupported actions remain visible.
"""
import json
import platform
from collections import Counter
from importlib.metadata import version
from pathlib import Path

from .cache import atomic_write, digest
from .discovery import validate_manifest
from .pipeline import parse_document
from .review import classify


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def write_json(path, value):
    atomic_write(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8"))


def parser_fingerprint():
    """Invalidate successful checkpoints when code or extraction runtime changes."""
    import parser
    import ors.tools
    files = {}
    for label, module in (("parser", parser), ("ors.tools", ors.tools)):
        for path in sorted(Path(module.__file__).parent.glob("*.py")):
            files[f"{label}/{path.name}"] = digest(path.read_bytes())
    environment = {"python": platform.python_version(), "pdfplumber": version("pdfplumber"),
                   "pdfminer.six": version("pdfminer.six")}
    return digest(canonical({"files": files, "environment": environment}))


def session_plan_manifest(path):
    """Use the existing operational roster, not inferred comparative-table maxima."""
    path = Path(path)
    plan = json.loads(path.read_text(encoding="utf-8"))
    year, first, last = (plan[k] for k in ("sessionYear", "firstChapter", "lastChapter"))
    special = plan.get("specialSession", 0)
    if (plan.get("schemaVersion") != 1 or type(year) is not int or
            type(first) is not int or type(last) is not int or not 1 <= first <= last or
            plan.get("expectedDocuments") != last - first + 1 or
            type(special) is not int or special < 0 or not plan.get("rangeReference")):
        raise ValueError(f"invalid operational session plan: {path}")
    pattern = plan["sourcePattern"]
    docs = [dict(kind="session", session_year=year, special_session=special,
                 session_law_chapter=n, source_url=pattern.format(year=year, chapter=n,
                                                                 special_session=special))
            for n in range(first, last + 1)]
    return dict(schema_version=1, edition_year=year, scope="operational-session-roster",
                session_key=f"{year}-special-{special}" if special else str(year),
                roster_reference=plan["rangeReference"], expected_documents=len(docs),
                documents=docs)


def plans_for_years(directory, first, last):
    if not 1800 <= first <= last <= 2199:
        raise ValueError("invalid year range")
    manifests = [session_plan_manifest(p) for p in sorted(Path(directory).glob("*-session-plan.json"))]
    selected = [m for m in manifests if first <= m["edition_year"] <= last]
    missing = set(range(first, last + 1)) - {m["edition_year"] for m in selected}
    if missing:
        raise ValueError(f"no operational plan for years {sorted(missing)}; supply an explicit roster")
    return selected


def gold_manifests(path):
    """Evaluate only reviewed direct actions and bill identity, not effective dates.

    Preserve the supplied gold file. Prefer a bundled fixture when available,
    but always enforce the independently pinned source hash.
    """
    path = Path(path).resolve()
    gold = json.loads(path.read_text(encoding="utf-8"))
    if gold.get("schemaVersion") != 1 or not gold.get("documents"):
        raise ValueError("invalid reviewed gold manifest")
    grouped = {}
    for item in gold["documents"]:
        if item.get("reviewStatus") != "independently-reviewed" or not item.get("sourceSha256"):
            raise ValueError(f"unreviewed or unpinned gold item: {item.get('id')}")
        expected = item["expected"]
        year = expected["year"]
        bill = expected["bill"]
        bill_type = {"BallotMeasure": "Ballot Measure"}.get(bill["billType"], bill["billType"])
        fixture = path.parent.parent / item.get("fixture", "")
        original_url = item["sourceUrl"]
        record = dict(kind="session", session_year=year, session_law_chapter=expected["chapter"],
                      source_url=fixture.as_uri() if fixture.is_file() else original_url,
                      sha256=item["sourceSha256"], authoritative_source_url=original_url,
                      expectation=dict(bill_number=f"{bill_type} {bill['billNumber']}",
                                       amended=expected["affectedSections"]["amended"],
                                       repealed=expected["affectedSections"]["repealed"]))
        # Gold sources sometimes include a separate special-session ordinal.
        if expected.get("specialSession") is not None:
            record["special_session"] = expected["specialSession"]
        grouped.setdefault(year, []).append(record)
    return [dict(schema_version=1, edition_year=year, scope="reviewed-direct-action-subset",
                 documents=records) for year, records in sorted(grouped.items())]


def summarize_document(record, data, year, cache_dir):
    parsed = parse_document(record, data, year, cache_dir)
    if record["kind"] == "chapter":
        return dict(identity=["chapter", year, parsed["printedChapterNumber"]],
                    section_count=len({s["sectionNumber"] for s in parsed["sections"]}),
                    version_count=len(parsed["sections"]), diagnostics=[])
    actions = parsed["actions"]
    for action in actions:
        for token in action["tokens"]:
            if action["raw_diff_text"][token["start"]:token["end"]] != token["text"]:
                raise ValueError("amendment token offset mismatch")
    return dict(identity=["session", parsed["session_year"], parsed["special_session"],
                          parsed["session_law_chapter"]],
                bill_number=parsed["bill_number"], clauses=parsed["clause_count"],
                action_count=len(actions),
                amended=sorted({a["affected_ors_section"] for a in actions if a["action_type"] == "AMEND"}),
                repealed=sorted({a["affected_ors_section"] for a in actions if a["action_type"] == "REPEAL"}),
                # The deduplicated sets above support legacy reviewed
                # controls, but cannot detect missed repeated amendments.
                # Retain every operative direct reference for A/R-table
                # comparison at the Oregon Laws chapter-and-section level.
                direct_action_references=[
                    dict(session_law_section=a["session_law_section"], action_type=a["action_type"],
                         affected_ors_section=a["affected_ors_section"], condition_text=a.get("condition_text"))
                    for a in actions if a["action_type"] in ("AMEND", "REPEAL")],
                added=sum(a["action_type"] == "ADD" for a in actions),
                diagnostics=[dict(d, **classify(d)) for d in parsed["diagnostics"]])


def validate_batch(manifest, cache, directory, log=lambda _: None, fingerprint=None):
    """Check every document and persist a checkpoint even after individual failures.

    Existing pinned source bytes are replayed when the parser changes. A success
    is reusable only with identical source bytes, contract and parser fingerprint.
    """
    manifest = validate_manifest(manifest, require_chapters=False)
    expected = manifest.get("expected_documents", len(manifest["documents"]))
    if type(expected) is not int or expected != len(manifest["documents"]):
        raise ValueError("manifest expected_sources count does not match roster")
    fingerprint = fingerprint or parser_fingerprint()
    directory = Path(directory)
    checkpoints = directory / "documents"
    results = []
    for record in manifest["documents"]:
        url, year = record["source_url"], manifest["edition_year"]
        key = digest(canonical({"edition_year": year, "record": record}))
        path = checkpoints / (key + ".json")
        previous = {}
        if path.exists():
            try:
                previous = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        result = {"record": record, "parser_fingerprint": fingerprint}
        try:
            pinned = record.get("sha256") or (None if cache.refresh else previous.get("sha256"))
            data = cache.get(url, pinned)
            result["sha256"] = digest(data)
            result["bytes"] = len(data)
        except Exception as error:
            # Preserve any prior source pin after a failed reacquisition.
            if previous.get("sha256"):
                result["sha256"] = previous["sha256"]
            result.update(status="acquisition_failed", error=f"{type(error).__name__}: {error}")
        else:
            if (not cache.refresh and previous.get("parser_fingerprint") == fingerprint
                    and previous.get("sha256") == result["sha256"]
                    and previous.get("record") == record
                    and previous.get("status") in ("parsed", "review_required", "expectation_mismatch")):
                result = previous
                log(f"Reused {url}")
            else:
                try:
                    summary = summarize_document(record, data, year, cache.root / "extracted")
                    expected_fields = record.get("expectation")
                    mismatches = {}
                    if expected_fields is not None:
                        for field, value in expected_fields.items():
                            actual = summary.get(field)
                            if field in ("amended", "repealed"):
                                value = sorted(set(value))
                            if actual != value:
                                mismatches[field] = {"expected": value, "actual": actual}
                    result["summary"] = summary
                    if mismatches:
                        result.update(status="expectation_mismatch", mismatches=mismatches)
                    elif any(d["disposition"] == "review_required" for d in summary["diagnostics"]):
                        result["status"] = "review_required"
                    else:
                        result["status"] = "parsed"
                except Exception as error:
                    result.update(status="parse_failed", error=f"{type(error).__name__}: {error}")
        write_json(path, result)
        results.append(result)
        log(f'{result["status"]}: {url}')
    # Detect duplicate printed identities even when no generated action collides.
    by_identity = {}
    for item in results:
        if "summary" in item:
            by_identity.setdefault(tuple(item["summary"]["identity"]), []).append(item["record"]["source_url"])
    duplicates = [{"identity": list(key), "sources": urls}
                  for key, urls in by_identity.items() if len(urls) > 1]
    statuses = Counter(r["status"] for r in results)
    parsed = sum(statuses[s] for s in ("parsed", "review_required", "expectation_mismatch"))
    acquisition_complete = not statuses["acquisition_failed"]
    operational_passed = acquisition_complete and not statuses["parse_failed"] and parsed == expected and not duplicates
    review_passed = operational_passed and not statuses["review_required"] and not statuses["expectation_mismatch"]
    reviewed_count = sum("expectation" in r["record"] for r in results)
    report = dict(schema_version=1, scope=manifest.get("scope", "manifest-roster"),
                  edition_year=manifest["edition_year"], session_key=manifest.get("session_key"),
                  roster_reference=manifest.get("roster_reference"),
                  parser_fingerprint=fingerprint, expected_documents=expected,
                  acquired_documents=expected-statuses["acquisition_failed"], parsed_documents=parsed,
                  statuses=dict(statuses), duplicate_identities=duplicates,
                  zero_action_documents=[r["record"]["source_url"] for r in results
                      if r.get("summary", {}).get("action_count") == 0],
                  reviewed_expectation_documents=reviewed_count,
                  operational_gate_passed=operational_passed, review_gate_passed=review_passed,
                  certification_claim=False, documents=results)
    write_json(directory / "report.json", report)
    return report


def validate_many(manifests, cache, output, log=lambda _: None):
    """Validate independent rosters, continuing across failed documents and batches."""
    output = Path(output)
    fingerprint = parser_fingerprint()
    reports = []
    # Stable roster-specific directories avoid mixing edition and session results.
    for manifest in manifests:
        key = digest(canonical(manifest))
        directory = output / f'{manifest["edition_year"]}-{key[:16]}'
        report = validate_batch(manifest, cache, directory, log, fingerprint)
        reports.append({k: v for k, v in report.items() if k != "documents"}
                       | {"report": str(directory / "report.json")})
    aggregate = dict(schema_version=1, parser_fingerprint=fingerprint, batches=reports,
                     expected_documents=sum(r["expected_documents"] for r in reports),
                     acquired_documents=sum(r["acquired_documents"] for r in reports),
                     parsed_documents=sum(r["parsed_documents"] for r in reports),
                     operational_gate_passed=bool(reports) and all(r["operational_gate_passed"] for r in reports),
                     review_gate_passed=bool(reports) and all(r["review_gate_passed"] for r in reports),
                     certification_claim=False)
    write_json(output / "batch-report.json", aggregate)
    return aggregate
