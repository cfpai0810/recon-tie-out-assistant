# =============================================================================
# src/figures.py: the figures a break's draft is checked against (Step 9b)
# =============================================================================
# The figure check (src/checks.py, P7's check, copied byte for byte) reads the
# digits, units, signs and direction words in a draft and flags any that the
# figures Python computed do not support. It flags for the reviewer: it never
# blocks and never changes a sentence. It reads every draft the same way,
# the model's and the template's, explanation and follow-up alike.
#
# This module builds those figures for one break, from the break the engine
# found, never from the draft's text: each side's amount, as the prompt and
# the break table give it (signed, and as a size); each record's amount on
# that side; the number of records on each side; and the difference, side A
# less side B (signed, and as a size). A side's figures carry the side's
# label ("Bank Statement", "Cash Book"), as the drafts name the sides; the
# difference carries the name "difference". No name is an ordinary short
# word.
#
# The labels are the break's references, dates and descriptions, the
# entity's name and the period's name. They are masked before the check
# reads a draft, so the digits in "INV-2214" or "Card takings 29 Jun" are
# never read as figures.
#
# A reconciliation has no comparator the check knows (budget, last year or
# forecast), so no figure here carries one: the numbers in a draft are
# checked, and its direction words have nothing to be judged against.
# =============================================================================

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from config import CURRENCY_CODE, ENTITY_NAME, PERIOD_NAME
from src.checks import COUNT, MONEY, Figure, Flag, check_text
from src.hashing import file_sha256

CHECKS_FILE = Path(__file__).with_name("checks.py")

# Words the check would match in ordinary prose: no figure may be named one
SHORT_WORDS = ("a", "an", "as", "at", "by", "in", "is", "it", "of", "on", "or",
               "the", "to")

DIFFERENCE = "difference"

NOTHING_TO_FLAG = "The figure check found nothing to flag."
BOX_TITLE = "Figures and words to check"


@dataclass(frozen=True)
class BreakFigures:
    """The figures and labels one break's draft is checked against."""
    figures: tuple
    labels: tuple
    currency: str = CURRENCY_CODE


class _Builder:
    def __init__(self):
        self.figures: list[Figure] = []
        self._seen: set[Figure] = set()

    def add(self, name, value, unit=MONEY):
        name = " ".join(str(name or "").split())
        if not name or name.lower() in SHORT_WORDS or value is None:
            return
        figure = Figure(name, Decimal(str(value)), unit)
        if figure not in self._seen:
            self._seen.add(figure)
            self.figures.append(figure)

    def amount(self, name, value):
        """An amount, signed and as a size."""
        self.add(name, value)
        self.add(name, abs(Decimal(str(value))))


def build(brk, side_a_label, side_b_label) -> BreakFigures:
    """The figures and labels for one break (src/state.py's Break)."""
    b = _Builder()
    labels = []
    for label, amount, records in (
            (side_a_label, brk.side_a_amount, brk.side_a_records),
            (side_b_label, brk.side_b_amount, brk.side_b_records)):
        b.amount(label, amount)
        b.add(label, len(records), COUNT)
        for r in records:
            b.amount(label, r.signed_amount)
            labels.extend([r.reference, str(r.date), r.description])
    b.amount(DIFFERENCE, brk.difference)
    labels.extend([ENTITY_NAME, PERIOD_NAME])
    seen, kept = set(), []
    for label in labels:
        label = " ".join(str(label or "").split())
        if label and label not in seen:
            seen.add(label)
            kept.append(label)
    return BreakFigures(tuple(b.figures), tuple(kept))


def check(text, run: BreakFigures) -> list[Flag]:
    """The figure check over one draft text: the flags, in order. The text is
    never changed. strict_names is left at its default, False."""
    return check_text(text or "", run.figures, currency=run.currency,
                      labels=run.labels)


def check_draft(draft, brk, side_a_label, side_b_label) -> list[Flag]:
    """The figure check over one break's draft: its explanation, then its
    follow-up, each as its own text."""
    run = build(brk, side_a_label, side_b_label)
    return check(draft.explanation, run) + check(draft.follow_up, run)


def check_drafts(state) -> dict:
    """{stable break key: the flags on its draft} for every drafted break."""
    return {brk.stable_break_key: check_draft(
                state.drafts[brk.stable_break_key], brk,
                state.side_a_label, state.side_b_label)
            for brk in state.breaks if brk.stable_break_key in state.drafts}


def flag_records(flags) -> list[dict]:
    """The flags as the audit line and the sign-off record keep them."""
    return [{"kind": f.kind, "text": f.text, "figure": f.figure,
             "reason": f.reason} for f in flags]


def all_flags(flags_by_break) -> list[Flag]:
    """Every flag of a run, break by break, in the order given."""
    return [flag for flags in flags_by_break.values() for flag in flags]


def checks_sha256() -> str:
    """SHA-256 of src/checks.py, the check that ran."""
    return file_sha256(CHECKS_FILE)


def figure_check_record(flags) -> dict:
    """The audit line's figure_check and checks_sha256."""
    return {"figure_check": flag_records(flags), "checks_sha256": checks_sha256()}


def box_lines(flags) -> list[str]:
    """The lines of the "Figures and words to check" box: one per flag, giving
    its own reason; or the one line that says nothing was flagged."""
    return [f.reason for f in flags] or [NOTHING_TO_FLAG]
