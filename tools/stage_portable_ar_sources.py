#!/usr/bin/env python3
"""Acquire and inventory independent annual Oregon Laws amendment/repeal tables.

This stages public reference material, not reviewed expectations. It intentionally
does not normalize rows or assert that any parser output has been verified.
"""
import argparse
from io import BytesIO
import json
from pathlib import Path
import re

import pdfplumber

from parser.cache import Cache, atomic_write, digest

BASE = "https://www.oregonlegislature.gov/bills_laws/lawsstatutes/"
# Historical publications use different filenames. The first three are
# identified in the Legislature's published reference tables. The 2020
# foreword describes a combined enacted-bills/A-R publication; probe only
# a bounded list of plausible official filenames and require printed identity
# plus an actual ORS amendment/repeal heading before accepting any candidate.
HISTORICAL = {
    2016: [BASE + "2016R1ar.pdf"],
    2017: [BASE + "2017ar.pdf"],
    2018: [BASE + "2018ar.pdf"],
    2020: [BASE + "2020Tables.pdf", BASE + "2020ar.pdf",
           "https://www.oregonlegislature.gov/AutoPubs/artables2020R1.pdf",
           "https://www.oregonlegislature.gov/AutoPubs/enact2020R1.pdf"],
}


def source_candidates(year):
    return HISTORICAL.get(year, [BASE + f"{year}OrLawAR.pdf"])


def inspect_header(data, year):
    if not data.startswith(b"%PDF"):
        raise ValueError("source is not a PDF")
    with pdfplumber.open(BytesIO(data)) as pdf:
        if not pdf.pages:
            raise ValueError("PDF has no pages")
        header = " ".join((pdf.pages[0].extract_text() or "").split())
        # Verify the printed session identity and table type rather than trusting
        # a guessed URL or substituting a different year/special session.
        if not re.search(rf"\bOREGON\s+LAWS\s+{year}\s+REGULAR\s+SESSION\b", header, re.I):
            raise ValueError("expected regular-session year not established by printed header")
        table_heading = r"\bORS\s+SECTIONS\s+AMENDED\s*,\s*REPEALED\s+OR\s+[^A-Za-z]*ADDED\s+TO\b"
        # The Legislature identifies 2020 as a combined publication. Its
        # first page may be the enacted-bills table; the ORS table must still
        # have its own heading within the following few pages.
        if not re.search(table_heading, header, re.I):
            later = []
            if year == 2020:
                later = [" ".join((page.extract_text() or "").split()) for page in pdf.pages[1:8]]
            if not any(re.search(table_heading, text, re.I)
                       and not re.search(r"\b(?:FIRST|SECOND|THIRD|1ST|2ND|3RD)\s+SPECIAL\s+SESSION\b", text, re.I)
                       for text in later):
                raise ValueError("expected ORS amendment/repeal table heading not found")
        return len(pdf.pages)


def stage(years, cache, output):
    years = list(years)
    if not years or len(set(years)) != len(years):
        raise ValueError("expected a nonempty roster of distinct years")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for year in years:
        candidates = source_candidates(year)
        row = dict(year=year, special_session=0, source_url=candidates[0], attempts=[])
        rows.append(row)
        for url in candidates:
            attempt = dict(source_url=url)
            row["attempts"].append(attempt)
            try:
                data = cache.get(url)
                sha = digest(data)
                attempt.update(sha256=sha, bytes=len(data))
                # Preserve exact acquired bytes even if printed identity is wrong.
                name = sha + (".pdf" if data.startswith(b"%PDF") else ".bin")
                atomic_write(output / name, data)
                attempt["file"] = name
                attempt["pages"] = inspect_header(data, year)
                attempt["status"] = "staged"
                row.update(attempt)
                break
            except Exception as error:
                # A candidate is never silently substituted or treated as
                # zero references; preserve failures and try the next URL.
                attempt.update(status="failed", error=f"{type(error).__name__}: {error}")
                row.update(status="failed", error=attempt["error"])
        if row["status"] == "staged":
            row.pop("error", None)
        print(json.dumps(row), flush=True)
    staged = sum(row["status"] == "staged" for row in rows)
    report = dict(schema_version=1, expected_years=list(years), staged_tables=staged,
                  acquisition_complete=staged == len(rows), sources=rows,
                  reference_rows_reviewed=False, certification_claim=False)
    atomic_write(output / "ar-source-manifest.json",
                 json.dumps(report, indent=2, ensure_ascii=False).encode("utf-8"))
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--from-year", type=int, required=True)
    p.add_argument("--to-year", type=int, required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--cache", default=".ors-cache/ar-tables")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--refresh", action="store_true")
    args = p.parse_args()
    if not 1999 <= args.from_year <= args.to_year <= 2199 or args.to_year - args.from_year > 9:
        p.error("select at most ten consecutive years, starting in 1999 or later")
    report = stage(range(args.from_year, args.to_year + 1),
                   Cache(args.cache, offline=args.offline, refresh=args.refresh),
                   args.output)
    return 0 if report["acquisition_complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
