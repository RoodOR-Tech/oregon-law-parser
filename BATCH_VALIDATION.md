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

The **Portable session validation** GitHub Actions workflow runs the complete 2016–2025
validation matrix for the next historical wave when the workflow file changes in a pull request and offers a manual
year-based matrix after it is present on the default branch. Its dispatch
default is the 2016 baseline; it uploads the reports and available hash-verified public source bytes for
failed/review-required documents even when the review gate fails. The workflow
now persists acquired public source objects and URL metadata on a best-effort
basis, even if the strict gate fails. Reuse is a replay of previously acquired
bytes, not verification that URLs are still serving the same bytes; use the
manual refresh option to deliberately reacquire them. A cache may be evicted.
Every report retains source hashes and cache policy; the local runner remains
the durable option for source pinning and document-checkpoint reuse.

## Independent reviewed controls

```sh
python -m parser.cli validate --gold-manifest gold/manifest.json --output validation-output/gold
```

This checks the reviewed bill and direct amended/repealed section sets against
the Python parser. Bundled fixtures are preferred when their independently pinned
hash matches; other sources must be acquired. Effective dates, full replacement
text, typography, and all metadata are **not** certified by this comparison.
Never change reviewed expectations to accommodate parser behavior.

The ten-year campaign also checks its completed batch artifacts against the
frozen gold and unseen corpora. The workflow rebuilds the unseen manifest from
the original selection, reviewed records and source-hash registry. The aggregate
`control-reconciliation.json` lists exact bill and unique direct ORS target-set
matches, missing/unexpected targets, source mismatches and out-of-scope controls
separately. It checks regular sessions only; older manifests identify special
sessions in their IDs, so those are excluded rather than compared against
regular-session chapters of the same number. Differently cased source filenames
are accepted only with an identical pinned digest. A missing, ambiguous,
unparsed, or differently hashed in-scope control cannot pass the control gate.
A control gate with zero in-scope controls is not a pass. No source is
reacquired during reconciliation. The control gate is independent of both the
operational and unresolved-review gates and does not certify ADD actions,
effective dates, replacement text, or unreviewed documents.

## Independent annual amendment/repeal tables

The annual Oregon Laws A/R tables provide a second, independent index of
ORS target, change type, session-law chapter, and session-law section.
The report now retains every direct amendment/repeal reference in
`summary.direct_action_references`, including multiple amendments of the
same ORS within the same act. The older `amended` and `repealed` sets remain
for the frozen controls; unique sets alone cannot detect missing repeated
amendments.

Stage the original reference PDFs separately:

```sh
python tools/stage_portable_ar_sources.py --from-year 2016 --to-year 2025 --output ar-sources
```

The dedicated staging workflow uses only the official Oregon Legislature
publication filenames (including older variations) and preserves the exact downloaded bytes, digest,
printed-identity check, page count, and refusal/failure status per year.
Missing or ambiguous annual tables are not interpreted as zero references. The 2020 combined publication candidates are explicitly recorded and must pass printed identity and heading checks.
Acquisition alone does not normalize or independently review the tables.
The campaign runs a separate machine comparison of exact supported direct
A/R rows against document summaries. Additions and range prefixes remain
separate evidence; unrecognized rows, missing report chapters and reference
differences stay visible and block a complete comparison. Older reports
permit only unique-target comparisons; new reports support individual
act-section references. Chapters with no direct table evidence are
reported separately, not treated as independently verified. To replay
this comparison offline using downloaded artifacts:

```sh
python tools/compare_portable_ar_tables.py --ar-sources ar-sources --artifacts validation-output --output ar-comparison
```

The table scope and each raw row retain their source digest and page/column
location. Machine agreement is not legal certification, does not resolve
conditions or dates, and does not compare full amendment text.
The chapter 564 (2025) regression additionally compares all 48 direct
act-section references with the pinned independent 2025 A/R table, pages
12–13; it is a focused control, not a claim for the complete table.
The 2021 chapter 108 source is also pinned as a regression: the independent
table exposed a previously silent missing amendment to ORS 469.233; the
corrected extraction restores all seven references.

A table difference is a review lead, not authorization to discard an action.
For example, the pinned 2025 chapter 432 source contains explicit amendments
even though that chapter has no direct rows in the staged 2025 table. Retain
those actions. Conditional references to an existing same-act repeal may
also need separate treatment from the direct repeal itself; the current
comparison preserves both pending a reviewed semantic distinction.
The focused follow-up source manifest is
`operations/ar-review-chapter-evidence.json`; its hashes come from the
completed campaign, so later evidence acquisition cannot substitute bytes.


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


## Second historical wave: 2016 and 2018 findings

The first expanded run at `632a4d79` (Actions run 53010689989) confirmed
all 124/124 2016 sources acquired and parsed with unique identities (112 clean,
12 review-required). The operational gate passes; the strict review gate does
not. For 2018, all 122 sources were acquired, 121 parsed, 117 clean and four
review-required. Chapter 109 was the sole operational failure.

The source is [Oregon Laws 2018 chapter 109 (HB 4007)](https://www.oregonlegislature.gov/bills_laws/lawsstatutes/2018orlaw0109.pdf),
bundled in `fixtures/2018orlaw0109.pdf` at SHA-256
`b609464a3098b21055c0657743266d5880724c325cc6872a00b3d0e9e862957a`.
The publication explicitly notes that section 5 was deleted by amendment and
subsequent sections were not renumbered. The parser recognizes the bounded
documented gap, preserves the note, and produces ADD actions for sections
2, 3, 4, 6, 7 and 8 (not 5) plus direct AMEND actions for sections 10–12.
Unknown gaps still fail closed. A malformed control record also cannot
make an operational gate pass.

The 2018 review queue concerns four chapters: 15 (historical guest-ranch status),
61 (licensing-board transition), 64 (equipment-tax reporting and valuation),
and 101 (tax applicability and federal coordination). These preliminary scope
assessments do not waive the existing review gate.

The 2017 job subsequently finished at the same commit: 749 of 750 sources
acquired, 747 parsed, 718 clean, 29 review-required, two parse failures and
one HTTP 503 (chapter 74). Chapter 728 explicitly documents deleted section
11 in a list of new provisions. Chapter 2 is a voter-enacted measure
(Ballot Measure 99), with the ballot identity printed in the proclamation
footer and a title directing the act as a whole into ORS chapter 461.
The parser now recovers chapter 728's eight ADD actions and one AMEND, and
chapter 2's four ADD actions without inventing future ORS section numbers.
The official source bytes are pinned in fixtures:

- [2017 chapter 2](https://www.oregonlegislature.gov/bills_laws/lawsstatutes/2017orlaw0002.pdf):
  `23f0de9aeaacdf24df04a6c8b5d947ccdde821b48d748efd3059b83c30cf8153`.
- [2017 chapter 728](https://www.oregonlegislature.gov/bills_laws/lawsstatutes/2017orlaw0728.pdf):
  `cf9fe8f5a7781357fba0198b7099ab63b4c8cf6b24c48ce5da291b6f83e2884d`.

The next workflow tests all 3,865 planned chapter slots for 2016–2025 on a
single commit, including retrying the transient 2017 acquisition failure.
Previous results across different commits are discovery evidence, not an
all-years validation pass on final code.

## Gold/unseen source integrity

Previous legacy CI failed acquisition of 12 of 50 gold sources and 18 of 25
unseen sources because current downloaded bytes did not match the frozen
source hashes. The acquisition utility now refuses unpinned or mismatched
bytes before publishing fixtures, reports expected and actual SHA-256 plus
hash-match status, and optionally quarantines downloaded public revisions
under their actual digest. CI uploads this evidence separately. Existing
mismatched local fixtures are left untouched; reacquire original matching
bytes or independently re-review revised source before updating a corpus.
The expected labels and pinned hashes have not been changed.


## First full ten-year campaign: interim findings

Actions run [53013508274](https://github.com/RoodOR-Tech/oregon-law-parser/actions/runs/53013508274)
at commit `249bbebd` has reported nine of the ten planned years at the time of
this review. 2025 is still running. Historic operational results on that commit:

| Year | Planned/acquired | Parsed | Review-required | Parse failure |
| --- | ---: | ---: | ---: | ---: |
| 2016 | 124 | 124 | 12 | 0 |
| 2017 | 750 | 750 | 29 | 0 |
| 2018 | 122 | 122 | 4 | 0 |
| 2019 | 701 | 700 | 40 | 1 |
| 2020 | 3 | 3 | 0 | 0 |
| 2021 | 682 | 679 | 39 | 3 |
| 2022 | 119 | 119 | 11 | 0 |
| 2023 | 615 | 614 | 24 | 1 |
| 2024 | 115 | 115 | 10 | 0 |
| **Total** | **3,231** | **3,226** | **169** | **5** |

The 2017 transient acquisition failure was recovered. All five newly observed
parse failures have source-pinned offline regression coverage and now parse
locally: 2019 chapter 43 (codified compact), 2021 chapters 1 and 2 (initiative
mastheads), 2021 chapter 681 (express deletion note preceding a unit caption),
and 2023 chapter 1 (initiative preamble). The compact remains within a single
amendment replacement. Initiative scope stays in review where not established;
proclamation qualifications are retained as publication evidence, not a
determination of current legal effect.

Additional source-confirmed direct action recovery: 20 action rows in ten
previously review-required documents, including mutually exclusive and jointly
conditioned bill versions, an expressly printed date, mixed act/ORS repeals,
and direct amendments introduced by "as follows". Conditions are preserved,
not resolved. The full set of 174 available hash-verified public source PDFs
from these nine years was replayed locally: five structural failures recovered,
ten previously flagged summaries changed with additional actions, 159
previously flagged summaries identical, and no previously extracted direct
targets or action counts lost. The strict review gate is still open.

The following new, public-source fixtures pin the exact PDF bytes
identified in the live run. Additional 2021 mixed-instruction examples are
covered by focused grammar tests and the captured run evidence.

| Fixture | SHA-256 |
| --- | --- |
| 2017orlaw0297.pdf | 585237db8d380e1fb3344f48cfa2b8c59f08763244b727499f70ebcb2b64eac2 |
| 2019orlaw0043.pdf | d57db9f3cccecc8d14a2d49e654c4a92aab103f88ad7a1ac9437bc385a7f1428 |
| 2019orlaw0421.pdf | a34d1eb5ee544e988ecd4af72cf05d0ecd5cb859498e3cc08f255d0bcd5ecb4e |
| 2019orlaw0507.pdf | aacb611de75a91b8ef2b4d89461fb004b26248e6a248431d60ec014d9e457399 |
| 2021orlaw0001.pdf | c33c65a8447d552f2d4ffec4b2b26df150f0ba60b3f0ca45ac7440672db11172 |
| 2021orlaw0002.pdf | fac840c4c8fd3d62b67d734d58f8248401b00e071d10d6d45911880840b92297 |
| 2021orlaw0681.pdf | bf35a401bc46e0e62e7da5cb672689a093414d252c3f64cf486c3fd0171c1dda |
| 2023orlaw0001.pdf | 39b3be0f14dd587a8ae885cd60b5cd34a5a106390548b448503abe3051222e5d |

## Campaign-level report

The final job of the portable validation workflow collects all annual
document reports, reconciles counts against the operational plans, requires a
consistent parser/runtime fingerprint and builds `portable-campaign-summary`.
The artifact contains `campaign-report.json` (including the complete unresolved
queue and source hashes) and `campaign-summary.md`. The latter is also the
GitHub Actions job summary. Missing, inconsistent, or failed annual reports
cannot produce an all-years pass. This job runs even if the annual review
gate fails. The existing long-running matrix is not cancelled by the next push.

To build the same summary offline from downloaded artifacts:

```sh
python tools/summarize_portable_campaign.py --artifacts campaign-input --years '[2016,2017,2018,2019,2020,2021,2022,2023,2024,2025]' --output campaign-output
```

An operational pass is not a legal recall/precision certification. The
reviewed gold/unseen source integrity gates remain unchanged.
