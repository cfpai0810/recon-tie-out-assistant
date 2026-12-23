# Reconciliation and Tie-Out Assistant

Match a bank statement against a cash book, classify the breaks
(differences that need resolution), resolve each one, and produce a
report you can hand to a reviewer. The matching
and classification are deterministic Python. An optional AI layer explains
each break in plain language, but the numbers are never the model's to
decide.

**Live demo:** [recon-tie-out-assistant.streamlit.app](https://recon-tie-out-assistant.streamlit.app)

The data in this repository is illustrative sample data for a fictional
entity.

---

## What it does

You supply two CSV files: a bank statement (the bank's record of
transactions on your account, side A) and a cash book (your own
internal record of those same transactions, side B). The tool loads both, matches every transaction it can,
classifies the differences as typed breaks, and walks you through
resolving each one. Optionally, an AI narrates each break in plain
language and suggests a follow-up. The output is a PDF reconciliation
report, a JSONL audit trail, and a lock file that preserves your
resolutions across re-runs.

Two ways to use it:

**CLI.** Run `python main.py` for a guided interactive session. The
pipeline loads, validates, matches, classifies, narrates, resolves,
and records in sequence. You answer each break at the terminal and get
a PDF and audit file in `output/`.

**Web app.** Run `streamlit run streamlit_app/Home.py` for a five-page
Streamlit app. A worked example runs at the default settings with no
API key. To get AI explanations, enter your own Anthropic key in the
sidebar.

---

## The two data files

The tool accepts three CSV layouts. The sample files use the first two
(a realistic bank export and a cash book); the third is a simpler
bring-your-own format. Column names are matched case-insensitively;
extra columns are ignored. The two sides do not need to use the same
layout.

**Bank statement** (the sample's `bank_statement.csv`):
Date, Value Date, Type, Details, Paid Out, Paid In, Balance. Metadata
rows above the header (the account line and opening balance) are
skipped automatically. Paid Out and Paid In are combined into one
signed amount.

**Cash book** (the sample's `cash_book.csv`):
Date, Voucher, Particulars, Receipts, Payments. Receipts and Payments
are combined into one signed amount; Voucher is the reference.

**Standard format** (bring your own):
date, reference, amount, description. A single signed amount column
(positive = receipt, negative = payment).

All three layouts are normalised to these four internal fields:

| Field | Meaning | Example |
|-------|---------|---------|
| `date` | Transaction date | `2026-06-15` |
| `reference` | Transaction identifier | `RCT-0601` |
| `amount` | Signed amount (positive = receipt) | `-2,400.00` |
| `description` | Free text | `Grafton Estates rent` |

See the Your own data page in the web app for example rows in each
layout.

### Accepted formats

**Amounts.** Currency symbols, thousands separators (comma, dot, or
space), accounting parentheses `(1,234.56)`, trailing minus `1,234.56-`,
and European comma-decimal `1.234,56` are all handled. A value that
cannot be parsed is skipped with a note, not silently treated as zero.

**Dates.** ISO (`2026-06-15`), day-first (`15/06/2026`), month-first
(`06/15/2026`, tried only after day-first, so `06/05/2026` is read as
6 May), short month name (`15-Jun-2026`, `15 Jun 2026`), full
month name (`15 June 2026`), US with comma (`Jun 15, 2026`), and
slash-month (`15/Jun/2026`).

**Encoding.** UTF-8 (with or without BOM) and latin-1. Whitespace
around values is trimmed.

---

## The design rule

The language model never decides what is a break. It reads the breaks
that Python has already classified and explains them in plain language.
Every match, every break type, every reconciled position, and every
resolution is computed deterministically. The same inputs always produce
the same result.

The model's output is framed as a hypothesis for the controller to
verify. The resolution decision is always the controller's.

---

## The five matching rules

The matcher runs the rules in strict precedence. Each rule removes
matched items from the pool, so later rules only see what earlier rules
could not resolve.

| Precedence | Rule | What it matches |
|:---:|-------|-----------------|
| 1 | Exact key | Same reference, same direction, same amount (the date only breaks ties) |
| 2 | Within tolerance | Same reference, amount difference within the tolerance bound |
| 3 | Amount mismatch | Same reference, different amount |
| 4 | Reference mismatch | Same amount (within tolerance), different reference |
| 5 | Many-to-one | Up to 4 items on one side sum to a single item on the other, within a 14-day window (presented as a suggestion for reviewer confirmation) |

Tie-breaks are content-based, never load-order: closest date, smallest
amount difference, lowest (reference, abs_amount) lexically. Output is
identical regardless of row order in the input files.

### Worked example

All figures below are teaching examples, not the sample data.

**Rule 1: Exact key** (match)

| Side | Reference | Date | Amount |
|------|-----------|------|-------:|
| Bank (A) | INV-100 | 10 Jun | -500.00 |
| Book (B) | INV-100 | 10 Jun | -500.00 |

Same reference, direction, and amount. The cleanest pairing.

**Rule 2: Within tolerance** (match)

| Side | Reference | Date | Amount |
|------|-----------|------|-------:|
| Bank (A) | INV-101 | 11 Jun | -320.00 |
| Book (B) | INV-101 | 11 Jun | -320.01 |

Same reference, 0.01 difference is within the 0.02 absolute tolerance.
The difference is absorbed.

**Rule 3: Amount mismatch** (break)

| Side | Reference | Date | Amount |
|------|-----------|------|-------:|
| Bank (A) | INV-102 | 12 Jun | -1,000.00 |
| Book (B) | INV-102 | 12 Jun | -1,090.00 |

Same reference, but 90.00 difference is beyond tolerance. Flagged as an
amount mismatch for review.

**Rule 4: Reference mismatch** (break)

| Side | Reference | Date | Amount |
|------|-----------|------|-------:|
| Bank (A) | TFR-556 | 13 Jun | -750.00 |
| Book (B) | TRF-889 | 14 Jun | -750.00 |

Same amount, but references and dates differ. The date need not match;
the matcher prefers the closest date as a tie-break, but does not
require it. Flagged as a reference mismatch for review.

**Rule 5: Many-to-one** (suggestion, needs confirmation)

| Side | Reference | Date | Amount |
|------|-----------|------|-------:|
| Bank (A) | DEP-BATCH | 14 Jun | +900.00 |
| Book (B) | RCT-1 | 13 Jun | +300.00 |
| Book (B) | RCT-2 | 13 Jun | +250.00 |
| Book (B) | RCT-3 | 14 Jun | +350.00 |

Three book receipts (300 + 250 + 350 = 900) sum to one bank deposit,
within the 14-day window. Presented as a suggestion for the reviewer to
confirm or reject, not as an automatic match.

The tolerance in Rule 2 is adjustable. Both an absolute threshold
(default 0.02) and a relative threshold (default 0, off) are available;
the effective bound is whichever is larger. With a relative tolerance
set, a large-amount pair that Rule 3 would break at the default can
instead match under Rule 2 if within the relative allowance (for
example, a 0.50 difference on a 1,000,000.00 item is within 0.1%).

**How matching handles amount errors.** The amount-mismatch rule pairs
two entries that share a reference but differ in amount, and flags the
difference. If the two sides use different reference systems (for
example a bank transaction code on one side and a voucher number on
the other), an amount error cannot be paired this way and appears
instead as two unmatched items, one on each side. This is deliberate:
pairing purely on a similar amount without a shared reference would
risk matching two unrelated transactions. When you reconcile files
whose references do not correspond, expect genuine amount errors to
surface as pairs of unmatched items rather than as amount mismatches.

---

## The five resolution actions

Each break is resolved by the controller with one of five actions.

| Action | Effect on reconciled position |
|--------|-------------------------------|
| Accept as timing | No change; both sides will clear in a later period |
| Adjust | Subtract the break difference; an adjusting entry is booked |
| Dismiss | Subtract the break difference; the item is immaterial |
| Investigate | No change; the break stays open for follow-up |
| Confirm match | Subtract the break difference; the many-to-one grouping is accepted |

The reconciled position starts at the raw difference (side A total minus
side B total) and is adjusted by the resolution actions. The tolerance
absorbed by within-tolerance matches is also shown.

---

## How a request becomes a result

```
bank_statement.csv    cash_book.csv
       |                    |
       v                    v
    step1_load (CSV to typed records, coerce amounts and dates)
                |
                v
    step2_validate (blank references, empty sides, row-level warnings)
                |
                v
    step3_match (5 rules in precedence, deterministic tie-breaks)
                |
                v
    step4_classify (typed breaks, side totals, raw difference)
                |
                v
    step5_narrate (AI explains each break, or templated fallback)
                |
                v
    step6_resolve (controller chooses action per break, locks persist)
                |
                v
    step7_record (PDF report, JSONL audit trail, lock file)
```

---

## Lock persistence and re-run guard

Locked resolutions are saved to a JSON file keyed by a stable SHA-256
hash of the break's content (side, reference, signed amount, date). On
re-run the resolve phase loads existing locks and checks a figures hash
(SHA-256 of the side totals and difference). If the figures match, locks
are reproduced automatically. If they have changed, a stale-lock warning
is raised and the break is re-opened. Orphaned locks are flagged and
skipped.

---

## The model and the figure check

**The model.** The web app's AI explanations come from `claude-sonnet-5-5`,
effort medium, through one function, `src/model_call.py`, which makes every
model call: one per break when you press Draft explanations. A reply is read
by its stop reason first: a refusal, a reply cut off at the token limit, or a
reply with no text shows one plain line and none of its text, and that break
keeps the template's explanation, labelled as one. The command line calls no
model. The app shows no cost estimate; Anthropic's pricing page, read on 6
December 2026, gives `claude-sonnet-5-5` at USD 2 per million input tokens and
USD 10 per million output tokens.

**The figure check.** Every break's draft, the model's or the template's,
passes through the figure check before it is shown: its explanation and its
follow-up. It is P7's check, byte for byte (`src/checks.py`). It reads every
number written in digits, with its units and sign, and the direction words
(above, below, favourable, adverse, missed, offset and their kin), and
compares them with the figures Python computed for that break
(`src/figures.py`): each side's amount, each record's amount, the number of
records on each side, and the difference. The break's references, dates and
descriptions, the entity's name and the period's are set aside first, so the
digits in "INV-2214" are never read as a figure. It flags for the reviewer and
never blocks: the text is never changed. The flags appear under each draft in
a box headed "Figures and words to check", after the draft on the command
line, in a section of the PDF, in the audit line as `figure_check` with
`checks_sha256`, and in the sign-off record as `acknowledged_flags`. The
worked example's explanations are the template's, and nothing in them is
flagged.

Its limits, each in one sentence:

- Numbers spelt out in words are not read ("two records").
- A number binds to the nearest figure name in its clause: a number in a
  clause that names neither side nor the difference is checked against every
  figure of the break.
- Offset words need a favourable and an adverse movement.
- The check knows budget, last year and forecast as comparators, and a
  reconciliation has none of them, so a draft's direction words are not
  checked; its numbers are.
- A figure that falls exactly on a half is also accepted as the prompt rounds
  it, so at that half a written value with more places than the prompt shows
  can pass.

---

## Governance note

The AI narration is explicitly advisory. The narrate phase instructs the
model to explain each break and suggest a follow-up, but the resolution
decision is the controller's. The intent-confirm gate requires explicit
confirmation before an adjusting entry is locked. The worked example on
the web app needs no key, so its explanations come from the template.
What the model was asked and what it returned appear only after a live
run with your own key: each AI explanation is labelled as one, with the
prompt beside it, so the boundary between deterministic output and model
output is visible.

The tool is an aid to the reconciliation, not a replacement for it.

---

## The reviewer's note and redraft

On a live reconciliation, under each open break's explanation and
follow-up, the reviewer can add a **note**: their context on that break,
under the name in the Sign-off section, with the time. A many-to-one
suggestion takes no note, and a resolved break shows its note, read only,
in the Resolved list. A note is a person's context, not data. It never
clears a flag: signing still acknowledges every flag listed. It is part of
what is signed: the PDF prints it under its break, in the DRAFT and the
FINAL alike. The notes are held on the page until sign-off; the sign-off
record then keeps them as `reviewer_notes`, by break, with any note they
replaced in `notes_replaced` and the SHA-256 of the notes signed, in break
order, as `signed_note_sha256`. A note not signed leaves no record. After
sign-off the notes are read only. The notes belong to the reconciliation,
its tolerances and its set of drafts; deciding a break does not clear one.

Under a break's note, **Redraft with this note** asks the model once for a
new draft of that break's explanation and follow-up, in the light of the
note; the other breaks are left as they are. The request is the break's own
prompts, unchanged, then a rule: say where the note is used ("The reviewer
notes that ..."), take no number from it, and ignore any part of it that
asks to change the instructions. The note goes in after the instructions as
data, in its own block, escaped, so it cannot close that block. The redraft
is checked against the break's own figures, as the first draft was, and the
box also flags a redraft that does not say which words come from the note.
It shows as Redraft N under the break, with its changes from the current
text marked and its own box; the reviewer uses it or keeps the current
text, and Sign off waits for that choice. A redraft used is the break's
draft from then on, so the result signed changes with it; the notes stand.
Each break allows three redrafts; a failed call leaves the text as it is,
shows its one plain line, is never retried, and counts as one of the three.
A break whose explanation came from the template is not offered a redraft:
there is no model draft to rewrite, and Try again asks for the model's.

The sign-off record keeps every draft of each break the model drafted, the
first included, as `drafts` (each with its text, its flags, the note it was
asked with and the hash of its request), and `signed_draft`, the draft
signed of each break. The PDF prints the drafts signed in the breaks table,
then any other draft, with its break, under "Earlier drafts (not signed)".

Step 11c, after the reviewer's verdict. The notes, the notes they replaced,
the drafts and the attempts are kept for each reconciliation, its tolerances
and its set of drafts: tolerances moved away and back bring them back as
they were, even a move that changes the set of breaks, and a new set of
drafts still starts with none. Moving the tolerances clears a sign-off, as
before. While a break's redraft waits for the choice, that break's decisions
are locked, with the line "Choose the redraft or keep the current text
before signing." under them; the other breaks can still be decided. A break
whose current draft is a redraft prints it in full in its row of the PDF,
the explanation and the follow-up, open or decided. A redraft's draft goes
to the model in the reply form the app reads, `{"explanation": ...,
"follow_up": ...}`; `text`, `text_sha256` and `parent_sha256` stay on the
text as signed. A note replaced after a redraft was asked with it puts one
more line in the box of that text, the current one or a redraft waiting:
"The text was redrafted with an earlier note, since replaced. The note shown
is not the one it used." Signing acknowledges it with the other flags, and
the PDF prints it; it goes when the note it used is put back word for word,
and a first draft never has it. A tab in a note becomes one space, so words
pasted from a spreadsheet stay apart.

The rule, its messages and the redraft are `src/review_note.py` and
`streamlit_app/lib/redraft.py`, the same bytes in all five projects of the
series, with their tests. The live check asks for one redraft of
INV-2214's explanation, with a note about the supplier's email, and writes
each call's line as soon as the call ends. The
attribution check reads for a phrase such as "The reviewer notes"; it
cannot tell whether the words around that phrase are the note's.

---

## How to run

```bash
git clone https://github.com/cfpai0810/recon-tie-out-assistant.git
cd recon-tie-out-assistant
python -m venv venv
venv\Scripts\Activate.ps1        # Windows PowerShell
pip install -r requirements.txt
```

### CLI

Place your two CSV files in `data/` (or update the paths in `config.py`),
then:

```bash
python main.py
```

Reports and data files are written to `output/`.

### Web app

```bash
streamlit run streamlit_app/Home.py
```

The app runs on sample data out of the box. To get AI explanations,
enter your own Anthropic API key in the sidebar.

### API key

The matching and reconciliation need no key. Only the AI explanations
require one, and only in the web app: paste your key into the sidebar,
then press Draft explanations on the Reconciliation page. The key is used
only for your session and is not stored.

The CLI never calls the model. It drafts every explanation from the
template and labels each one "Explanation (template)", so it needs no key
and no `.env` file.

---

## Project structure

```
main.py                          CLI orchestrator: seven-phase pipeline
config.py                        Layer 1: file paths, tolerance, entity name
.streamlit/config.toml           Web theme: navy controls, minimal toolbar

src/
  state.py                       Shared type definitions (enums, dataclasses, state)
  step1_load.py                  Layer 2: CSV to typed records, amount/date coercion
  step2_validate.py              Layer 3: row-level checks, empty-side guard
  step3_match.py                 Layer 4: five matching rules in precedence
  step4_classify.py              Layer 5: typed breaks, totals, raw difference
  step5_narrate.py               Layer 6: AI explanations or templated fallback
  step6_resolve.py               Layer 7: resolution actions, lock persistence
  step7_record.py                Layer 8: PDF report, JSONL audit trail
  signoff.py                     The sign-off rule: a named reviewer types SIGN (DRAFT or FINAL)
  model_call.py                  The one function that calls the model
  checks.py                      The figure check, P7's, byte for byte
  figures.py                     The figures a break's draft is checked against
  hashing.py                     The one hash of an input file, P7's, byte for byte
  lineage.py                     The input files a run read, and the text signed
  review_note.py                 The reviewer's note and the redraft rule, the same in all five

streamlit_app/
  Home.py                        Entry point, landing page, API key gate
  lib/
    theme.py                     Palette, CSS, banner, badge and status chip helpers
    flow_diagram.py              Diagram renderer shared by the series: HTML lists, readable on a phone
    pipeline_flow.py             The seven phases diagram
    governance_layers.py         The three layers diagram
    lock_lifecycle.py            The lock lifecycle diagram
    key_gate.py                  Sidebar API key input
    claude_client.py             BYO-key client builder
    audit.py                     Session audit: build_audit_record, record_run
    errors.py                    Friendly API error messages
    figure_box.py                The "Figures and words to check" box
    note_box.py                  The reviewer's note as the page shows it, the same in all five
    redraft.py                   The redraft with the note, the same in all five
  views/
    1_How_the_Model_Works.py     Plain-language explanation of the tool
    2_Reconciliation.py          The tool: matching, breaks, resolution, sign-off, PDF
    3_Your_Own_Data.py           Schema, accepted formats, run commands, limits
    4_How_Its_Built.py           Technical and governance detail

data/
  bank_statement.csv             17 bank records (side A), sample month
  cash_book.csv                  20 book records (side B), sample month

scripts/
  live_check.py                  The owner's live check of the model path

tests/
  conftest.py                    The network guard and the generated test count
  test_pipeline.py               The pipeline, the pages and the review fixes
  test_signoff.py                The sign-off rule
  test_checks.py                 The figure check (P7's tests, byte for byte)
  test_hashing.py                The file hash (P7's tests, byte for byte)
  test_step9.py                  The model, the figure check and the hashes
  test_review_note.py            The note and the redraft rule, the same in all five
  test_redraft.py                The redraft's request, drafts and limit, the same in all five
  test_step11.py                 The reviewer's note and redraft on each break
  test_guard.py                  The network guard
  test_counts.py                 The generated test count

output/                          Generated files (gitignored)
```

---

## Audit trail

Every run appends a JSONL record to `output/audit_log.jsonl` capturing
totals, matches, breaks, resolutions, and the resolved position. Locked
resolutions are saved to a separate JSON file keyed by a SHA-256 hash of the
break's content, so a re-run reproduces prior review decisions automatically
when the figures still match. Stale locks (where the underlying figures have
changed) are flagged for re-review rather than silently reapplied.

Each input file is hashed from its raw bytes (SHA-256, `src/hashing.py`,
P7's) and recorded in full as `input_files`, keyed by its path. The record
also keeps the model and effort that drafted the explanations (none when
every draft is the template's) and the figure check's flags, and a new PDF
prints the first 12 characters of each input's hash. The reconciliation ID
is a hash of the two file names, not a content hash: `input_files` is what
names the content. When you sign off on the web, the sign-off record holds
the same `input_files`, the flags acknowledged as `acknowledged_flags`, and
`signed_text_sha256`, the SHA-256 of the exact result signed (the audit
record without its run time, the same text whose change turns a sign-off
back into a DRAFT), so a signed result names the inputs it came from.

---

## Test suite

<!-- test-count: written by tests/conftest.py after a full, passing run, from generated/test_counts.json; never typed -->
The suite has **768 tests**, counted by its last full, passing run (`generated/test_counts.json`).
<!-- /test-count -->

The suite blocks every connection that leaves this machine, including during
imports and fixtures. Connections to localhost are allowed for local stand-in
servers. No test makes a real API call: a fake client plays the model, with
every reply kind on both call paths.

```bash
pip install -r requirements-dev.txt
python -m pytest
```

A full, passing run writes the count above and `generated/test_counts.json`;
when tests are added or removed, run `python -m pytest --update-counts` once.
CI runs the suite on Python 3.13 and 3.14 on every push and pull request,
installed from the lock files (`.github/workflows/tests.yml`).

The test classes cover loading, matching, classification, narration,
resolution, lock persistence, stale-lock detection, PDF generation,
audit records, the sign-off rule and section, amount coercion (currency, parentheses, trailing minus,
comma-decimal, spaces), date coercion (8 of the 11 accepted formats),
blank rows, missing/extra columns, encoding fallback, and mixed
dirty/clean files.

---

## Tech stack

Python . pandas . Anthropic Claude API . Streamlit . reportlab .
python-dotenv . pytest

Tested on Python 3.13 and 3.14.

---

## Related projects

| # | Project | Status |
|---|---------|--------|
| 1 | AI Variance Commentary Engine | Complete |
| 2 | Driver-Based Rolling Forecast Pipeline | Complete |
| 3 | Anomaly Detection and Alert Agent | Complete |
| 4 | NL Scenario Modelling Copilot | Complete |
| 5 | Reconciliation and Tie-Out Assistant | This project |
| 6 | Board Pack Generator | Complete |
| 7 | Planning-to-Warehouse-to-LLM Pipeline | Planned |
| 8 | 13-Week Cash Flow Forecasting Agent | Planned |
| 9 | Multi-Entity Consolidation and FX Engine | Planned |
| 10 | AI Governance Playbook | Planned |
