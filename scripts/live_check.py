"""The owner's live check (Step 9, section 7; Step 10d; Step 11): the app's
model path on the sample, with the owner's own key.

    python scripts/live_check.py --expect-head <step11 head> --out <results.jsonl>

It drafts an explanation for each of the sample's 8 breaks, as the
Reconciliation page's Draft explanations does, through src/model_call.py,
the one function that makes the app's model calls: one call per break. The
system prompt is Step 10a's: it holds the rule against new arithmetic.

For each call it writes one JSON line to --out, as soon as the call ends
(Step 11c), so a later call that fails or crashes leaves the lines of the
calls already made: the model asked for and the model served, the stop
reason, the effort, the input and output tokens, the failure code if any,
the figure check's flags on the draft (its explanation and its follow-up),
the input files' SHA-256, the text (exactly the draft the app would show
for that break, as {"explanation": ..., "follow_up": ...}; or null for a
failure) and the seconds the call took, to one decimal place (Step 9g).

Then (Step 11) it asks for one redraft of the break that holds INV-2214,
"redraft INV-2214", with the note in REDRAFTS, as the page's Redraft with
this note asks (streamlit_app/lib/redraft.py): that break alone, its draft
given in the reply form the app reads, {"explanation": ..., "follow_up":
...} (draft_reply, Step 11c), checked as the first was. Its line also holds
its note, its attribution flag (or null) and the SHA-256 of the draft it
came from, as one text (draft_text), as parent_sha256. A first draft of
that break that fails leaves nothing to redraft, so no redraft is asked
for.

It writes no key, no request id and no model text beyond what the app
itself shows (a flag quotes the words it flags, as the app's box does). It
writes nothing else, anywhere: no PDF and no audit line.

Before anything is sent it checks that the clone is on branch step11, at
the head given, with no change to a tracked file; and that --out is outside
the clone. The key is read from ANTHROPIC_API_KEY only, and no .env file is
read. The client is built for https://api.anthropic.com with no retries,
whatever ANTHROPIC_BASE_URL says.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

API_URL = "https://api.anthropic.com"
BRANCH = "step11"
APP = "P5"
# The redraft call (Step 11): the reference of the break redrafted, the
# call's name and its note, exactly
REDRAFTS = [
    ("INV-2214", "redraft INV-2214", "The supplier confirmed by email that the "
                                     "cash book amount was keyed wrong."),
]
NOTE_BY = "The owner (live check)"


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                          check=True).stdout.strip()


def head_problems(expected_head: str) -> list[str]:
    """What stops the check before anything is sent: another branch, another
    head, or a change to a tracked file."""
    problems = []
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    if branch != BRANCH:
        problems.append("the clone is on {}, not {}".format(branch, BRANCH))
    head = _git("rev-parse", "HEAD")
    if head != expected_head:
        problems.append("the head is {}, not {}".format(head, expected_head))
    if _git("status", "--porcelain", "--untracked-files=no"):
        problems.append("a tracked file has changed")
    return problems


def out_problem(out: Path):
    """The results file must sit outside the clone."""
    try:
        out.resolve().relative_to(ROOT)
    except ValueError:
        return None
    return "the results file is inside the clone"


def _no_env_file():
    """The app's command line calls load_dotenv(); here it reads nothing, so
    the key and every setting come from the environment the launcher set."""
    import dotenv
    dotenv.load_dotenv = lambda *args, **kwargs: False


def build_client():
    """The owner's key from the environment only; api.anthropic.com, no retries."""
    import anthropic
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise SystemExit("ANTHROPIC_API_KEY is not set. Nothing was sent.")
    return anthropic.Anthropic(api_key=key, base_url=API_URL, max_retries=0)


def _call_name(brk) -> str:
    """The break's type and its references, as the sign-off lists them."""
    refs = ", ".join(dict.fromkeys(
        r.reference for r in brk.side_a_records + brk.side_b_records if r.reference))
    return "{} {}".format(brk.break_type.value, refs).strip()


def _line(call, result, code, flags, input_files, text, seconds) -> dict:
    """One call's line: text is what the app shows for it (None for a
    failure), seconds the call's elapsed time."""
    from src import figures
    return {
        "app": APP, "call": call,
        "model_asked": result.model, "model_served": result.served_by,
        "stop_reason": result.stop_reason, "effort": result.effort,
        "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
        "code": code,
        "flags": None if flags is None else figures.flag_records(flags),
        "input_files": input_files,
        "text": text,
        "seconds": round(seconds, 1),
    }


def _write(out: Path, line: dict) -> dict:
    """One call's line, added to out as soon as its call ends (Step 11c).
    Returns the line."""
    with open(out, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(line) + "\n")
    return line


def _redraft_lines(client, state, drafts, input_files, out: Path) -> list[dict]:
    """The redraft of one break (Step 11), asked with its note as the page
    asks, never retried, its line written to out as its call ends. drafts is
    each break's first draft, by its stable key, for the breaks whose first
    call gave one; the model is given it in the reply form the app reads
    (Step 11c)."""
    from datetime import datetime, timezone
    from src import figures, lineage
    from src.model_call import ModelCallFailed
    from src.review_note import Note, attribution_flag
    from src.step5_narrate import (
        SYSTEM_PROMPT, _build_ai_prompt, draft_from, draft_reply, draft_text,
    )
    from streamlit_app.lib import redraft
    a_label, b_label = state.side_a_label, state.side_b_label
    lines = []
    for reference, call, said in REDRAFTS:
        found = [brk for brk in state.breaks if brk.stable_break_key in drafts and any(
            r.reference == reference for r in brk.side_a_records + brk.side_b_records)]
        if not found:
            continue
        brk = found[0]
        draft = draft_text(drafts[brk.stable_break_key])
        note = Note(NOTE_BY, said, datetime.now(timezone.utc))
        _, _, result, seconds = redraft.ask(
            client, SYSTEM_PROMPT, _build_ai_prompt(brk, a_label, b_label),
            draft_reply(drafts[brk.stable_break_key]), note)
        code, flags, text, attribution = result.code, None, None, None
        if result.ok:
            try:
                new = draft_from(result)
            except ModelCallFailed as exc:
                code = exc.code
            except (ValueError, KeyError, IndexError, AttributeError, TypeError):
                code = "unreadable_reply"
            else:
                text = {"explanation": new.explanation, "follow_up": new.follow_up}
                flags = figures.check_draft(new, brk, a_label, b_label)
                attribution = attribution_flag(draft_text(new), note)
        line = _line(call, result, code, flags, input_files, text, seconds)
        line.update({"note": note.text, "attribution": attribution,
                     "parent_sha256": lineage.text_sha256(draft)})
        lines.append(_write(out, line))
    return lines


def run(client, out: Path) -> list[dict]:
    """Each break's draft, then the redraft of one break, one line per call,
    each written to out as its call ends. Returns the lines."""
    from config import BANK_STATEMENT_FILE, CASH_BOOK_FILE, TOLERANCE_ABS, TOLERANCE_REL
    from src import figures
    from src.model_call import ModelCallFailed, call_model
    from src.step1_load import load
    from src.step2_validate import validate
    from src.step3_match import match
    from src.step4_classify import classify
    from src.step5_narrate import SYSTEM_PROMPT, _build_ai_prompt, draft_from

    state = load(str(BANK_STATEMENT_FILE), str(CASH_BOOK_FILE))
    state = classify(match(validate(state), tolerance=TOLERANCE_ABS,
                           tolerance_rel=TOLERANCE_REL))
    a_label, b_label = state.side_a_label, state.side_b_label

    lines, drafts = [], {}
    for brk in state.breaks:
        started = time.monotonic()
        result = call_model(client, system=SYSTEM_PROMPT,
                            user=_build_ai_prompt(brk, a_label, b_label))
        seconds = time.monotonic() - started
        code, figure_flags, text = result.code, None, None
        if result.ok:
            try:
                draft = draft_from(result)
            except ModelCallFailed as exc:
                code = exc.code
            except (ValueError, KeyError, IndexError, AttributeError, TypeError):
                # The reply arrived but was not the JSON asked for, as narrate() reads it
                code = "unreadable_reply"
            else:
                # The draft as shown: its explanation and its follow-up
                text = {"explanation": draft.explanation, "follow_up": draft.follow_up}
                figure_flags = figures.check_draft(draft, brk, a_label, b_label)
                drafts[brk.stable_break_key] = draft
        lines.append(_write(out, _line(_call_name(brk), result, code, figure_flags,
                                       state.input_files, text, seconds)))
    lines += _redraft_lines(client, state, drafts, state.input_files, out)
    return lines


def main(argv=None) -> int:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("--expect-head", required=True)
    args.add_argument("--out", required=True, type=Path)
    opts = args.parse_args(argv)
    _no_env_file()
    problems = head_problems(opts.expect_head)
    if out_problem(opts.out):
        problems.append(out_problem(opts.out))
    if problems:
        print("[STOP] Nothing was sent: {}.".format("; ".join(problems)))
        return 2
    lines = run(build_client(), opts.out)
    for line in lines:
        print("[OK] {}: {}, stop reason {}, {} flag(s)".format(
            line["call"], line["code"] or "a reply",
            line["stop_reason"], len(line["flags"] or [])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
