# Portable parser batch validation

This is a **separate validation campaign** for the Python parser in
`src/parser`. It does not inherit the Haskell parser's certification.
Existing gold, unseen-review and operational-plan files are not changed.

## Start with a local smoke test

From the repository root, in VS Code PowerShell or another shell:

```sh
python -m pip install -e ".[test,parquet]"
python -m pytest -q
python -m parser.cli validate --manifest tests/fixtures/manifest.json --output validation-output/smoke
```

Use a pinned manifest to validate ORS publications independently of sessions.
The validation command accepts session-only, chapter-only and mixed manifests;
it checks the supplied roster, not the completeness of an unknown publication.

## First historical session baseline

```sh
python -m parser.cli validate --session-plan operations/2016-session-plan.json --output validation-output/2016
```

The 2016 roster contains 124 chapter slots. Once this run is reviewed, expand
using the repository's existing operational plans:

```sh
python -m parser.cli validate --from-year 2016 --to-year 2025 --output validation-output/2016-2025
```

The checked-in plans enumerate 3,865 documents in those ten years. This is
coverage of those plans, not a claim that every special session, every ORS
edition or all historical source URLs are included. Older source layouts may
require additional independently established plans or pinned manifests. A plan
uses its documented URL pattern; unavailable or mismatched sources fail visibly
rather than being silently substituted. No external account or logs are needed.

The **Portable session validation** GitHub Actions workflow runs the 2016
baseline when the workflow file changes in a pull request and offers a manual
year-based matrix after it is present on the default branch. Its dispatch
default is the 2016 baseline; it uploads the reports and available hash-verified public source bytes for
failed/review-required documents even when the review gate fails. Use the local runner for persistent raw-source cache and checkpoint reuse.

## Independent reviewed controls

```sh
python -m parser.cli validate --gold-manifest gold/manifest.json --output validation-output/gold
```

This checks the reviewed bill and direct amended/repealed section sets against
the Python parser. Bundled fixtures are preferred when their independently pinned
hash matches; other sources must be acquired. Effective dates, full replacement
text, typography, and all metadata are **not** certified by this comparison.
Never change reviewed expectations to accommodate parser behavior.

## Resume and review

Run the same command again with the same output and cache paths. Per-document
checkpoints are stored in `YEAR-ROSTER_HASH/documents/`; every checkpoint records
the source digest, parser/runtime fingerprint, identity, summary or error, and
review status. Successful results are reused only when the same source bytes,
record and parser fingerprint are available. Parser-code/runtime changes force
reparsing; failed documents are retried. The original source cache is
`.ors-cache` by default. Add `--offline` to avoid network reads, or
`--refresh` to deliberately reacquire unpinned sources. Pinned sources still
must match their hash.

Inspect `validation-output/.../batch-report.json` for the aggregate and each
roster's `report.json` for exact source-level evidence:

- **Acquisition failed:** source unavailable or failed integrity check.
- **Parse failed:** missing or conflicting identity, unsupported layout or another
  parser exception.
- **Parsed:** parser completed; this is not proof of legal completeness.
- **Review required:** unsupported change language was retained for review.
- **Expectation mismatch:** source differs from a supplied reviewed expectation.
- **Duplicate identities:** two documents identify the same printed chapter.
- **Zero-action documents:** explicitly surfaced for independent reconciliation;
  some laws genuinely have no direct ORS actions.

The operational gate requires every source to be acquired and parsed with
unique identities. The review gate additionally rejects unresolved diagnostics
and expectation mismatches. Both gates deliberately set
`certification_claim: false`. They do not prove full legal accuracy.

## Publication contract

`run` still requires ORS chapters, whereas `validate` is a report-only command.
New databases include a `session_laws` registry for every parsed session-law
chapter even when it produces zero actions. Explicit `session_law_chapter` in
a manifest must match the printed source. Use a distinct special-session ordinal
where appropriate. The portable discovery path supplies explicit expected
chapter numbers.

SQLite and optional Parquet extraction now finish in staging before published
files are replaced. Individual file replacement is atomic; multiple output
paths cannot be replaced as a single filesystem transaction. The report pins
the database SHA-256 to detect mismatched publication. Prefer publishing to
a fresh per-run directory and promoting that directory only after independent
validation. The parser preserves visible line-end hyphens rather than guessing word spelling,
except for a narrow list of controlled legislative keywords (such as a
line-wrapped “re-pealed”). Other discretionary typesetting hyphens remain
an unresolved fidelity issue.
