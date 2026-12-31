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

The **Portable session validation** GitHub Actions workflow runs the 2016–2018
validation matrix when the workflow file changes in a pull request and offers a manual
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

## First 2016 baseline: observed findings

On the corrected run at commit `785ae50c` (Actions run 53008926663),
all 124 planned sources were acquired, 123 parsed, and 12 documents
remained in the review queue. Chapter 13 failed duplicate-section
checking because it contains a ratified interstate compact with its own
twelve internal section headings. The bundled public regression fixture
`fixtures/2016orlaw0013.pdf` pins source SHA-256
`09b288205f5308a26830582b755e6e4cf702aa06c2f1b1002b012f1d0218a7bd`
([official PDF](https://www.oregonlegislature.gov/bills_laws/lawsstatutes/2016orlaw0013.pdf)).
The corrected parser recognizes ten outer act sections and six direct
AMEND actions (sections 3–8, including two versions of ORS 688.201).
It requires a matching compact title, sequential internal captions, and
an explicit closing ratification; ambiguous numbering still fails.
The compact text is retained as embedded-instrument evidence.

The following are preliminary scope assessments of the unresolved diagnostics
from that run, **not independent certification or automatic waivers**.
The original source-hash-verified PDFs and document checkpoints are in the
run artifact. The strict review gate remains unchanged.

| Chapter | Act section | Evidence to reconcile |
| --- | --- | --- |
| 3 | 8 | Direct repeal plus a license transition provision. |
| 30 | 10 | Application of an already-amended requirement to school determinations. |
| 33 | 26 | Applicability dates, federal-law coordination, retroactivity and amended tax returns. |
| 44 | 1 | Reporting on agency rules adopted, amended or repealed. |
| 48 | 4 | Rulemaking authority referencing an already-amended ORS provision. |
| 52 | 6 | Urban growth boundary amendment by rule, not direct amendment of cited ORS. |
| 59 | 11 | Delayed local regulatory authority under an amended ORS. |
| 79 | 2 | Applicability to amended/restated contracts. |
| 82 | 57 | Appropriation adjustment and reference to amended federal law. |
| 96 | 1 | Property-tax incentive continuity after local ordinance or resolution changes. |
| 99 | 15 | Two direct ORS repeals recovered; separate session-law repeal retained. |
| 112 | 1 | Property-tax exemption referring to amended local ordinances or resolutions. |

The next live matrix adds 2017 and 2018. Keep the ten-year campaign
separate from ORS-edition validation and independently reviewed legal controls.
