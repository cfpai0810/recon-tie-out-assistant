# =============================================================================
# views/2_Reconciliation.py: the reconciliation surface
# =============================================================================
# Phase D: AI explanations (key-gated, conversation-style), the Sign-off
# section (the rule in src/signoff.py, after Project 6), and the
# reconciliation-report PDF download. All deterministic matching and
# resolution controls from Phase C remain unchanged.
#
# Step 11: the reviewer's note, one per break (the rule in src/review_note.py).
# Under each open break's explanation and follow-up, a note puts the
# reviewer's context on the record, under the name in the Sign-off section; a
# resolved break shows its note in the Resolved list. The notes belong to the
# reconciliation they were written for (its tolerances and its set of drafts),
# are part of what is signed, never clear a flag, and are read only once the
# result is signed.
#
# Step 11, the redraft: under a break's saved note, Redraft with this note asks
# the model again for that break alone, with the break's own prompt, its
# current explanation and follow-up, and the note (lib/redraft.py). The other
# breaks are untouched. The redraft waits for Use the redraft or Keep the
# current text, and Sign off waits with it. A redraft used is the break's
# draft from then on, so the result's fingerprint changes; the notes stand,
# as they belong to the reconciliation, not to a draft. A break whose
# explanation came from the template is not offered a redraft
# (TEMPLATE_NO_REDRAFT).
#
# Step 11c: the notes, the replaced notes, the drafts and the attempts are
# kept for each reconciliation, so tolerances moved away and back bring them
# back; a new set of drafts still starts with none. While a break's redraft
# waits, its decisions are locked (CHOOSE_FIRST). A text redrafted with a note
# since replaced carries the earlier-note flag. The PDF prints a redraft used
# in full in its break's row. The model is given the draft in the reply form
# the page reads (draft_reply).
# =============================================================================

import copy
import hashlib
import html as _html
import json
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import streamlit as st
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from streamlit_app.lib.theme import (
    header_html, inject_css, break_badge_html, resolution_badge_html,
    status_chip_html, DARK_BLUE, MUTED, RULE,
)
from streamlit_app.lib.key_gate import render_key_gate
from streamlit_app.lib.errors import friendly_message, model_failure_message
from streamlit_app.lib.audit import record_run
from streamlit_app.lib.figure_box import figure_box_html
from streamlit_app.lib.note_box import note_html
from streamlit_app.lib import redraft
from config import (
    BANK_STATEMENT_FILE, CASH_BOOK_FILE, ENTITY_NAME, MODEL, TOLERANCE_ABS,
    TOLERANCE_REL, DATA_DIR,
)
from src.step1_load import load, load_raw_table
from src.step2_validate import validate
from src.step3_match import match
from src.step4_classify import classify
from src.step6_resolve import (
    _resolution_from_choice, compute_resolved_position, _figures_hash,
    adjusted_part, adjustment_refusal,
)
from src.step5_narrate import (
    SYSTEM_PROMPT, draft_from, draft_reply, draft_text, narrate, _build_ai_prompt,
    _templated_draft,
)
from src.step7_record import build_pdf_bytes, result_text
from src import figures, lineage
from src.signoff import SCOPE_NOTE, WORD_HELP, WORD_LABEL, SignOff, sign_off
from src.review_note import (
    CHOOSE_FIRST, NOTE_HEADING, NOTE_LIMIT, NOTE_MEANS, NOTE_SIGNED_REFUSAL,
    add_note, diff_html,
)
from src.state import Break, BreakType, MatchType, ResolutionType, Resolution


# -- CSS ----------------------------------------------------------------------
st.markdown(inject_css(), unsafe_allow_html=True)

# -- Header -------------------------------------------------------------------
st.markdown(header_html(
    "Reconciliation",
    "Match the bank statement against the cash book, classify breaks, "
    "and resolve each difference with a clear audit trail."),
    unsafe_allow_html=True)

# -- Key gate (sidebar) -------------------------------------------------------
client = render_key_gate()
st.session_state["live_client"] = client


# =============================================================================
# DATA LOAD
# =============================================================================

@st.cache_data
def _load_sample():
    return load(str(BANK_STATEMENT_FILE), str(CASH_BOOK_FILE))


@st.cache_data
def _reconcile(file_a, file_b, tolerance_abs=None, tolerance_rel=None):
    if tolerance_abs is None:
        tolerance_abs = TOLERANCE_ABS
    if tolerance_rel is None:
        tolerance_rel = TOLERANCE_REL
    state = load(file_a, file_b)
    state = validate(state)
    state = match(state, tolerance=tolerance_abs, tolerance_rel=tolerance_rel)
    state = classify(state)
    return state


try:
    loaded_state = _load_sample()
except ValueError as exc:
    st.error("Could not load the data files: {}".format(exc))
    st.stop()


# =============================================================================
# INPUT TABLES
# =============================================================================

_MESSY_BANK = DATA_DIR / "messy_bank.csv"
_MESSY_BOOK = DATA_DIR / "messy_book.csv"


def _render_inputs():
    """The sample files as read, and the messy pair: the top of "Run it
    yourself", above the tolerance inputs."""
    st.markdown("#### {}, June 2026".format(ENTITY_NAME))
    st.caption(
        "Two different real-world formats: a bank statement export and a cash "
        "book. The tool maps each into a common shape to reconcile across "
        "the difference.")

    col_a, col_b = st.columns(2)

    _raw_cols_a, _raw_rows_a = load_raw_table(str(BANK_STATEMENT_FILE))
    _raw_cols_b, _raw_rows_b = load_raw_table(str(CASH_BOOK_FILE))

    with col_a:
        st.markdown("**{}** ({} rows)".format(
            loaded_state.side_a_label, len(_raw_rows_a)))
        if _raw_rows_a:
            st.dataframe(
                pd.DataFrame(_raw_rows_a, columns=_raw_cols_a),
                width="stretch",
                hide_index=True,
                height=530,
            )

    with col_b:
        st.markdown("**{}** ({} rows)".format(
            loaded_state.side_b_label, len(_raw_rows_b)))
        if _raw_rows_b:
            st.dataframe(
                pd.DataFrame(_raw_rows_b, columns=_raw_cols_b),
                width="stretch",
                hide_index=True,
                height=530,
            )

    if loaded_state.problems:
        n_good = len(loaded_state.side_a) + len(loaded_state.side_b)
        st.warning(
            "{} row(s) could not be read and were skipped. "
            "The reconciliation will run on the {} rows that were "
            "successfully read.".format(
                len(loaded_state.problems), n_good))
        with st.expander("Skipped rows"):
            for p in loaded_state.problems:
                st.text("Side {}, row {}: {} ({})".format(
                    p.side, p.row_number, p.message, p.column))

    if _MESSY_BANK.exists() and _MESSY_BOOK.exists():
        with st.expander("Messy data sample (Tier 2 edge cases)"):
            st.caption(
                "A second pair of files with heavier formatting: pound, "
                "dollar, and euro currency symbols, European comma-decimal "
                "notation, trailing minus signs, accounting parentheses in "
                "debit/credit columns, leading plus signs, padded whitespace, "
                "space-separated thousands, and extra chrome rows.")
            _mc_a, _mr_a = load_raw_table(str(_MESSY_BANK))
            _mc_b, _mr_b = load_raw_table(str(_MESSY_BOOK))
            mc1, mc2 = st.columns(2)
            with mc1:
                st.markdown("**Messy bank** ({} rows)".format(len(_mr_a)))
                if _mr_a:
                    st.dataframe(
                        pd.DataFrame(_mr_a, columns=_mc_a),
                        width="stretch",
                        hide_index=True,
                    )
            with mc2:
                st.markdown("**Messy book** ({} rows)".format(len(_mr_b)))
                if _mr_b:
                    st.dataframe(
                        pd.DataFrame(_mr_b, columns=_mc_b),
                        width="stretch",
                        hide_index=True,
                    )
            if st.button("Reconcile messy data", key="btn_reconcile_messy"):
                try:
                    messy_state = _reconcile(str(_MESSY_BANK), str(_MESSY_BOOK))
                    st.success(
                        "Loaded: {} bank rows, {} book rows. "
                        "{} clean matches, {} breaks, raw difference {:,.2f}.".format(
                            len(messy_state.side_a), len(messy_state.side_b),
                            messy_state.matched_count, len(messy_state.breaks),
                            messy_state.raw_difference))
                except ValueError as exc:
                    st.error("Could not reconcile: {}".format(exc))

    st.markdown("---")


# =============================================================================
# SHARED HELPERS
# =============================================================================

def _render_summary(state):
    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown(
            '<div class="sc-metric">'
            '<div class="label">{} total</div>'
            '<div class="value">{:,.2f}</div>'
            '</div>'.format(state.side_a_label, state.side_a_total),
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            '<div class="sc-metric">'
            '<div class="label">{} total</div>'
            '<div class="value">{:,.2f}</div>'
            '</div>'.format(state.side_b_label, state.side_b_total),
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            '<div class="sc-metric">'
            '<div class="label">Raw difference (A − B)</div>'
            '<div class="value">{:,.2f}</div>'
            '</div>'.format(state.raw_difference),
            unsafe_allow_html=True,
        )

    st.write("")

    n_breaks = len(state.breaks)
    bc = state.break_counts

    m2o_count = bc.get("many_to_one_suggestion", 0)
    non_m2o_breaks = n_breaks - m2o_count

    match_parts = ["{} clean matches".format(state.matched_count)]
    if m2o_count:
        match_parts.append("{} many-to-one suggestion{}".format(
            m2o_count, "s" if m2o_count != 1 else ""))
    if non_m2o_breaks == 0 and m2o_count == 0:
        match_parts.append("no breaks")
    elif non_m2o_breaks > 0:
        break_parts = []
        for bt_val, label in [
            ("amount_mismatch", "amount mismatch"),
            ("reference_mismatch", "reference mismatch"),
            ("unmatched", "unmatched"),
        ]:
            count = bc.get(bt_val, 0)
            if count:
                break_parts.append("{} {}".format(
                    count, label if count == 1 else label + "es"
                    if bt_val != "unmatched" else label))
        match_parts.append("{} break{}: {}".format(
            non_m2o_breaks, "s" if non_m2o_breaks != 1 else "",
            ", ".join(break_parts)))

    st.markdown("**{}.**".format(". ".join(match_parts)))


def _render_break_transactions(brk, state):
    if brk.side_a_records and brk.side_b_records:
        ca, cb = st.columns(2)
        with ca:
            st.markdown("**Side A** ({})".format(state.side_a_label))
            for r in brk.side_a_records:
                st.text("{} {} {:>12,.2f}\n{}".format(
                    r.date, r.reference, r.signed_amount, r.description))
        with cb:
            st.markdown("**Side B** ({})".format(state.side_b_label))
            for r in brk.side_b_records:
                st.text("{} {} {:>12,.2f}\n{}".format(
                    r.date, r.reference, r.signed_amount, r.description))
    elif brk.side_a_records:
        st.markdown("**Side A** ({})".format(state.side_a_label))
        for r in brk.side_a_records:
            st.text("{} {} {:>12,.2f}\n{}".format(
                r.date, r.reference, r.signed_amount, r.description))
        st.caption("No counterpart on side B ({}).".format(state.side_b_label))
    elif brk.side_b_records:
        st.markdown("**Side B** ({})".format(state.side_b_label))
        for r in brk.side_b_records:
            st.text("{} {} {:>12,.2f}\n{}".format(
                r.date, r.reference, r.signed_amount, r.description))
        st.caption("No counterpart on side A ({}).".format(state.side_a_label))

    fig_parts = []
    if brk.side_a_records:
        fig_parts.append("A: {:,.2f}".format(brk.side_a_amount))
    if brk.side_b_records:
        fig_parts.append("B: {:,.2f}".format(brk.side_b_amount))
    fig_parts.append("Difference: {:,.2f}".format(brk.difference))
    st.caption(" | ".join(fig_parts))


def _render_position_panel(state):
    def _dec(v):
        return v if isinstance(v, Decimal) else Decimal(str(v))

    timing = adjust = dismiss = investigate = unresolved = Decimal("0")
    confirmed_m2o = Decimal("0")
    left_after_adjust = Decimal("0")
    for brk in state.breaks:
        diff = _dec(brk.difference)
        res = state.resolutions.get(brk.stable_break_key)
        if res is None:
            unresolved += diff
        elif res.resolution_type == ResolutionType.ACCEPT_AS_TIMING:
            timing += diff
        elif res.resolution_type == ResolutionType.ADJUST:
            # An adjustment removes only the amount booked; the rest is open.
            part = adjusted_part(brk, res)
            adjust += part
            unresolved += diff - part
            left_after_adjust += abs(diff - part)
        elif res.resolution_type == ResolutionType.DISMISS:
            dismiss += diff
        elif res.resolution_type == ResolutionType.CONFIRM_MATCH:
            confirmed_m2o += diff
        elif res.resolution_type == ResolutionType.INVESTIGATE:
            investigate += diff

    tol_absorbed = round(sum(
        (_dec(m.difference) for m in state.matches
         if m.match_type == MatchType.TOLERANCE),
        Decimal("0"),
    ), 2)

    resolved_position = compute_resolved_position(state)

    def _row(label, value, indent=False, bold=False, bt=False, bb=False):
        s1 = "padding:5px 0;"
        s2 = "padding:5px 0; text-align:right; font-feature-settings:'tnum' 1;"
        if indent:
            s1 += " padding-left:16px;"
        if bold:
            s1 += " font-weight:600;"
            s2 += " font-weight:600;"
        if bt:
            s1 += " border-top:2px solid {};".format(RULE)
            s2 += " border-top:2px solid {};".format(RULE)
        if bb:
            s1 += " border-bottom:1px solid {};".format(RULE)
            s2 += " border-bottom:1px solid {};".format(RULE)
        return ('<tr><td style="{}">{}</td>'
                '<td style="{}">{:,.2f}</td></tr>'.format(
                    s1, label, s2, value))

    section_hdr = (
        '<tr><td colspan="2" style="padding:10px 0 4px; font-style:italic;'
        ' color:{};">Comprising:</td></tr>'.format(MUTED))

    html_rows = [
        _row("Raw difference (A − B)", state.raw_difference,
             bold=True, bb=True),
        _row("Adjustments applied", -adjust, indent=True),
        _row("Items dismissed", -dismiss, indent=True),
        _row("Confirmed many-to-one matches", -confirmed_m2o, indent=True),
        _row("Resolved position", resolved_position, bold=True, bt=True),
        section_hdr,
        _row("Timing differences (outstanding)", timing, indent=True),
        _row("Under investigation", investigate, indent=True),
        _row("Not yet resolved", unresolved, indent=True),
        _row("Tolerance absorbed in matches", tol_absorbed, indent=True),
    ]

    table = (
        '<table style="width:100%; max-width:500px; border-collapse:collapse;'
        ' font-family:Inter,sans-serif;">'
        + "".join(html_rows) + '</table>')
    st.markdown(table, unsafe_allow_html=True)

    n_resolved = sum(
        1 for b in state.breaks
        if b.stable_break_key in state.resolutions)
    n_total = len(state.breaks)

    # Investigate is a decision but not a resolution: those items stay open,
    # as the PDF and the sign-off line count them (_open_item_count).
    n_investigating = sum(
        1 for b in state.breaks
        if (state.resolutions.get(b.stable_break_key) is not None
            and state.resolutions[b.stable_break_key].resolution_type
            == ResolutionType.INVESTIGATE))

    if n_total == 0:
        st.success("No breaks. The two sides match.")
    elif n_resolved == n_total and n_investigating:
        st.info("All breaks have a decision, but {} item{} {} still under "
                "investigation.".format(
                    n_investigating, "s" if n_investigating != 1 else "",
                    "are" if n_investigating != 1 else "is"))
    elif n_resolved == n_total and left_after_adjust:
        st.info("All breaks resolved, but {:,.2f} is still unexplained: an "
                "adjustment removes only the amount it books.".format(
                    left_after_adjust))
    elif n_resolved == n_total and _open_item_count(state) == 0:
        st.success("All breaks resolved. The difference is fully explained.")
    else:
        still = n_total - n_resolved
        st.info("{} of {} break{} resolved. {} still to resolve.".format(
            n_resolved, n_total, "s" if n_total != 1 else "", still))


def _open_item_count(state):
    """Breaks still open, counted as the PDF report counts its open items: no
    resolution yet, under investigation, or adjusted by less than the break."""
    return len(_open_items(state))


def _open_items(state):
    """The open breaks themselves, in the page's order (see _open_item_count)."""
    items = []
    for brk in state.breaks:
        res = state.resolutions.get(brk.stable_break_key)
        if res is None or res.resolution_type == ResolutionType.INVESTIGATE:
            items.append(brk)
        elif (res.resolution_type == ResolutionType.ADJUST
              and adjusted_part(brk, res) != Decimal(str(brk.difference))):
            items.append(brk)
    return items


# =============================================================================
# RESOLUTION STATE (session-scoped)
# =============================================================================

_RES_KEY = "p5_resolutions"
_PENDING_KEY = "p5_pending_adjust"
_DRAFTS_KEY = "p5_ai_drafts"
_PROMPTS_KEY = "p5_ai_prompts"
_FAILURE_KEY = "p5_ai_failure"
_REJECTED_M2O_KEY = "p5_rejected_m2o"

# The Sign-off section: the sign-off that stands (a SignOff), the result it
# was signed for (a fingerprint), the two boxes, and the last refusal
_SIGNED_OFF_KEY = "p5_signed_off"
_SIGNED_FOR_KEY = "p5_signed_for"
_REVIEWER_KEY = "p5_reviewer"
_SIGN_KEY = "p5_sign"
_REFUSAL_KEY = "p5_signoff_refusal"

# The reviewer's notes (Step 11), one per break: the notes that stand
# ({break key: Note}), the notes they replaced, the reconciliation they were
# written for, each break's note box and last refusal, and the count of the
# sets of drafts made this session; and (Step 11c) the notes, replaced notes,
# redrafts and their parts of every other reconciliation seen, by its scope
_NOTES_KEY = "p5_notes"
_NOTES_REPLACED_KEY = "p5_notes_replaced"
_NOTES_FOR_KEY = "p5_notes_for"
_NOTE_TEXT_PREFIX = "p5_note_text_"
_NOTE_REFUSAL_PREFIX = "p5_note_refusal_"
_DRAFTS_RUN_KEY = "p5_drafts_run"
_KEPT_KEY = "p5_kept_by_scope"
# The redrafts (Step 11), per break: each break's drafts, the first (the
# model's) included, as lib/redraft.py builds them ({break key: drafts});
# each redraft's explanation and follow-up ({break key: {n: Draft}}); and a
# break's last redraft failure and refused press, each shown once
_REDRAFTS_KEY = "p5_redrafts"
_REDRAFT_PARTS_KEY = "p5_redraft_parts"
_REDRAFT_FAILED_PREFIX = "p5_redraft_failed_"
_REDRAFT_REFUSED_PREFIX = "p5_redraft_refused_"
# What is kept for each reconciliation (Step 11c), and what each starts with
_KEPT = ((_NOTES_KEY, dict), (_NOTES_REPLACED_KEY, list), (_REDRAFTS_KEY, dict),
         (_REDRAFT_PARTS_KEY, dict))
# Under a break's Redraft with this note: an explanation from the template,
# and no key in the sidebar
TEMPLATE_NO_REDRAFT = ("This explanation came from the template, not the model. "
                       "A redraft rewrites the model's own draft, so it is not "
                       "offered here.")
NO_KEY_FOR_REDRAFT = "Paste your API key in the sidebar to ask for a redraft."
DIFF_CAPTION = ("The changes from the current text: removed words are struck "
                "through, added words are underlined.")

if _RES_KEY not in st.session_state:
    st.session_state[_RES_KEY] = {}
if _PENDING_KEY not in st.session_state:
    st.session_state[_PENDING_KEY] = None
if _REJECTED_M2O_KEY not in st.session_state:
    st.session_state[_REJECTED_M2O_KEY] = {}


def _decompose_m2o(brk):
    """Decompose a many-to-one suggestion into individual unmatched breaks."""
    breaks = []
    for r in brk.side_a_records:
        breaks.append(Break(
            break_type=BreakType.UNMATCHED,
            side_a_records=[r],
            side_b_records=[],
            side_a_amount=r.signed_amount,
            side_b_amount=Decimal("0"),
            difference=r.signed_amount,
        ))
    for r in brk.side_b_records:
        breaks.append(Break(
            break_type=BreakType.UNMATCHED,
            side_a_records=[],
            side_b_records=[r],
            side_a_amount=Decimal("0"),
            side_b_amount=r.signed_amount,
            difference=round(-r.signed_amount, 2),
        ))
    return breaks


def _apply_m2o_rejections(state):
    """Replace rejected many-to-one suggestions with individual unmatched breaks."""
    rejected = st.session_state.get(_REJECTED_M2O_KEY, {})
    if not rejected:
        return state
    new_breaks = []
    for brk in state.breaks:
        if brk.stable_break_key in rejected:
            new_breaks.extend(rejected[brk.stable_break_key])
        else:
            new_breaks.append(brk)
    state.breaks = new_breaks
    state.break_counts = {}
    for b in state.breaks:
        state.break_counts[b.break_type.value] = (
            state.break_counts.get(b.break_type.value, 0) + 1)
    return state


def _apply_session_resolutions(state):
    state.resolutions = dict(st.session_state[_RES_KEY])
    state.resolved_position = compute_resolved_position(state)
    return state


def _lock_resolution(key, resolution):
    st.session_state[_RES_KEY][key] = resolution


# =============================================================================
# AI EXPLANATIONS (Phase D)
# =============================================================================

def _get_draft(brk, state):
    """Return (draft, is_ai) from session-stored AI drafts or templated."""
    ai_drafts = st.session_state.get(_DRAFTS_KEY, {})
    if brk.stable_break_key in ai_drafts:
        draft = ai_drafts[brk.stable_break_key]
        return draft, draft.source == "model"
    return _templated_draft(brk, state.side_a_label, state.side_b_label), False


def _used_redraft(brk):
    """The break's redraft the reviewer used, as its entry in the break's
    drafts (Step 11); None when the current draft is the first."""
    chain = st.session_state.get(_REDRAFTS_KEY, {}).get(brk.stable_break_key)
    if chain and redraft.current(chain)["n"] > 1:
        return redraft.current(chain)
    return None


def _live_draft(brk, state):
    """(draft, is_ai) on the live reconciliation (Step 11): as _get_draft,
    but a redraft the reviewer used is the break's draft from then on. The
    worked example reads _get_draft, as before."""
    entry = _used_redraft(brk)
    if entry is not None:
        return st.session_state[_REDRAFT_PARTS_KEY][brk.stable_break_key][entry["n"]], True
    return _get_draft(brk, state)


def _break_flags(brk, state):
    """A live break's flags, as its box shows them and signing acknowledges
    them: a redraft used gives its own, its attribution flag included, and
    the earlier-note flag when its note has since been replaced (Step 11c,
    lib/redraft.py's flags_shown); any other draft, the figure check's on
    it."""
    entry = _used_redraft(brk)
    if entry is not None:
        return redraft.flags_shown(
            entry, st.session_state.get(_NOTES_KEY, {}).get(brk.stable_break_key))
    return figures.check_draft(_live_draft(brk, state)[0], brk,
                               state.side_a_label, state.side_b_label)


def _flags_by_break(state):
    """{break key: its flags} for every drafted break, in break order, as
    figures.check_drafts gives them, with a redraft used's own (Step 11)."""
    return {brk.stable_break_key: _break_flags(brk, state)
            for brk in state.breaks if brk.stable_break_key in state.drafts}


def _draft_explanations(state, client, tolerance_abs=None, tolerance_rel=None):
    """Call the real narrate phase; store drafts and prompts in session."""
    narrate_state = _reconcile(
        str(BANK_STATEMENT_FILE), str(CASH_BOOK_FILE),
        tolerance_abs=tolerance_abs, tolerance_rel=tolerance_rel)
    narrate_state = narrate(narrate_state, client)
    # A new set of drafts is a new result: its breaks start with no note
    st.session_state[_DRAFTS_RUN_KEY] = st.session_state.get(_DRAFTS_RUN_KEY, 0) + 1
    st.session_state[_DRAFTS_KEY] = dict(narrate_state.drafts)
    st.session_state[_FAILURE_KEY] = narrate_state.narration_failure
    prompts = {}
    for brk in narrate_state.breaks:
        prompts[brk.stable_break_key] = _build_ai_prompt(
            brk, narrate_state.side_a_label, narrate_state.side_b_label)
    st.session_state[_PROMPTS_KEY] = prompts


def _model_draft(brk):
    """The break's first draft, when the model wrote it; None when it came
    from the template or nothing was drafted."""
    draft = st.session_state.get(_DRAFTS_KEY, {}).get(brk.stable_break_key)
    return draft if draft is not None and draft.source == "model" else None


def _chain(brk, state):
    """The break's drafts (Step 11): for a break the model drafted, the
    model's draft first, then each redraft; None for any other break, and
    for a many-to-one suggestion, which takes no note. Started the first
    time it is asked for."""
    first = _model_draft(brk)
    if first is None or brk.break_type == BreakType.MANY_TO_ONE_SUGGESTION:
        return None
    chains = st.session_state.setdefault(_REDRAFTS_KEY, {})
    key = brk.stable_break_key
    if key not in chains:
        prompt = st.session_state.get(_PROMPTS_KEY, {}).get(key, "")
        # narrate() keeps no call's tokens or seconds: None on record
        chains[key] = [redraft.first_draft(
            draft_text(first), figures.flag_records(figures.check_draft(
                first, brk, state.side_a_label, state.side_b_label)),
            system=SYSTEM_PROMPT, user=prompt, model_asked=MODEL,
            model_served=first.model, input_tokens=None, output_tokens=None)]
        st.session_state.setdefault(_REDRAFT_PARTS_KEY, {})[key] = {1: first}
    return chains[key]


def _waits(brk):
    """True while a redraft of this break waits for the reviewer's choice
    (Step 11c): the break's decisions are then locked."""
    chain = st.session_state.get(_REDRAFTS_KEY, {}).get(brk.stable_break_key)
    return bool(chain) and redraft.waiting(chain) is not None


def _redrafted(state):
    """The keys of the breaks whose current draft is a redraft the reviewer
    used (Step 11c): the PDF prints it in full in the break's row."""
    return {brk.stable_break_key for brk in state.breaks
            if _used_redraft(brk) is not None}


def _waiting_anywhere():
    """True while a redraft waits for the reviewer's choice on any break."""
    return any(redraft.waiting(chain) is not None
               for chain in st.session_state.get(_REDRAFTS_KEY, {}).values())


def _redraft(brk, state, note):
    """One redraft of the break's current draft with its note (Step 11),
    this break alone, never retried: a reply that is not the JSON asked for
    is unreadable_reply; one that is, is checked as the first draft was. The
    model is given the current draft in that same JSON (Step 11c,
    draft_reply); the record keeps its text as signed. Returns the failure
    code, or None."""
    key = brk.stable_break_key
    chain = _chain(brk, state)
    parent = redraft.current(chain)
    shown = st.session_state[_REDRAFT_PARTS_KEY][key][parent["n"]]
    system, user, result, seconds = redraft.ask(
        client, SYSTEM_PROMPT, st.session_state.get(_PROMPTS_KEY, {}).get(key, ""),
        draft_reply(shown), note)
    text = figure_check = outcome = None
    if result.ok:
        try:
            new = draft_from(result)
        except (ValueError, KeyError, IndexError, AttributeError, TypeError):
            outcome = "unreadable_reply"
        else:
            text = draft_text(new)
            figure_check = figures.flag_records(figures.check_draft(
                new, brk, state.side_a_label, state.side_b_label))
    entry = redraft.redraft_entry(
        chain, parent_text=parent["text"], note=note, system=system, user=user,
        result=result, seconds=seconds, text=text, figure_check=figure_check,
        outcome=outcome)
    chain.append(entry)
    if text is not None:
        st.session_state[_REDRAFT_PARTS_KEY][key][entry["n"]] = new
    return None if text is not None else entry["outcome"]


def _press_redraft(brk, state, signed):
    """A break's Redraft with this note (on_click). It runs before the page
    is drawn, as Sign off does, so the boxes below it keep what was typed in
    them. The rule decides first: a press on a refused button is refused,
    and nothing is sent. Then one call, never retried."""
    ss = st.session_state
    key = brk.stable_break_key
    chain = _chain(brk, state)
    note = ss.get(_NOTES_KEY, {}).get(key)
    if chain is None:
        why = TEMPLATE_NO_REDRAFT
    else:
        why = redraft.refusal(signed=signed, note=note, drafts=chain)
    if why is None and _waiting_anywhere():
        why = CHOOSE_FIRST
    if why is None and client is None:
        why = NO_KEY_FOR_REDRAFT
    if why is not None:
        ss[_REDRAFT_REFUSED_PREFIX + key] = why
        return
    with st.spinner("Asking the model for a redraft..."):
        ss[_REDRAFT_FAILED_PREFIX + key] = _redraft(brk, state, note)


def _choose(brk, state, n, use):
    """A break's Use the redraft, or Keep the current text (on_click). The
    choice is never undone; a further redraft can be asked for, up to the
    limit."""
    redraft.choose(_chain(brk, state), n, use)


def _render_waiting(brk, state):
    """The break's redraft waiting for the reviewer's choice, as Redraft N
    (its attempt): its explanation and follow-up, its changes from the
    current text, its own box (with the earlier-note flag once its note is
    replaced, Step 11c), and Use the redraft or Keep the current text."""
    key = brk.stable_break_key
    chain = _chain(brk, state)
    entry = None if chain is None else redraft.waiting(chain)
    if entry is None:
        return
    new = st.session_state[_REDRAFT_PARTS_KEY][key][entry["n"]]
    st.markdown("**Redraft {}**".format(entry["n"] - 1))
    st.markdown('<div class="sc-narrative">{}</div>'.format(
        _html.escape(new.explanation)), unsafe_allow_html=True)
    st.caption("Suggested follow-up: {}".format(new.follow_up))
    st.caption(DIFF_CAPTION)
    st.markdown("<div class='sc-redraft-diff'>{}</div>".format(
        diff_html(redraft.current(chain)["text"], entry["text"]).replace("$", "&#36;")),
        unsafe_allow_html=True)
    st.markdown(figure_box_html(redraft.flags_shown(
        entry, st.session_state.get(_NOTES_KEY, {}).get(key))), unsafe_allow_html=True)
    use, keep = st.columns(2)
    use.button(redraft.USE, key="p5_use_redraft_" + key, type="primary",
               on_click=_choose, args=(brk, state, entry["n"], True))
    keep.button(redraft.KEEP, key="p5_keep_text_" + key, on_click=_choose,
                args=(brk, state, entry["n"], False))


def _break_words(brk):
    """A break as the outstanding list names it: its type and references."""
    refs = ", ".join(dict.fromkeys(
        r.reference for r in brk.side_a_records + brk.side_b_records
        if r.reference))
    return "{} {}".format(_BREAK_WORDS[brk.break_type], refs).strip()


def _drafts_record(state):
    """The drafts on the sign-off record (Step 11): each break the model
    drafted, in break order, with every draft, and the draft signed; None
    for both when the model drafted none."""
    chains = [(brk.stable_break_key, _chain(brk, state)) for brk in state.breaks]
    chains = [(key, chain) for key, chain in chains if chain is not None]
    if not chains:
        return None, None
    return ({key: redraft.records(chain) for key, chain in chains},
            {key: redraft.current(chain)["n"] for key, chain in chains})


def _earlier(state):
    """Every draft not signed, break by break, as the PDF lists them, each
    labelled with its break (Step 11)."""
    items = []
    for brk in state.breaks:
        chain = _chain(brk, state)
        if chain is None:
            continue
        for item in redraft.earlier(chain, redraft.current(chain)["n"]):
            items.append(dict(item, label="{}, {}".format(
                _break_words(brk), item["label"])))
    return items


def _render_explanation(brk, state):
    """Render the explanation section on a break card with governance."""
    draft, is_ai = _live_draft(brk, state)
    if is_ai:
        st.caption("AI explanation")
    else:
        st.caption("Templated explanation")
    st.markdown(
        '<div class="sc-narrative">{}</div>'.format(
            _html.escape(draft.explanation)),
        unsafe_allow_html=True)
    st.caption("Suggested follow-up: {}".format(draft.follow_up))
    # Step 9b: the figure check's flags on this draft, the model's or the
    # template's; the draft itself is never changed. A redraft used (Step
    # 11) shows its own, with its attribution flag
    st.markdown(figure_box_html(_break_flags(brk, state)), unsafe_allow_html=True)
    if is_ai:
        prompts = st.session_state.get(_PROMPTS_KEY, {})
        prompt = prompts.get(brk.stable_break_key)
        if prompt:
            with st.expander("What the model was asked"):
                st.code(prompt, language=None)


# =============================================================================
# THE REVIEWER'S NOTES (Step 11), one per break
# =============================================================================

def _notes_scope(tolerance_abs, tolerance_rel):
    """The reconciliation the notes belong to: its tolerances and its set of
    drafts. New tolerances, or a new set of drafts (Draft explanations, or
    Try again, which clears them), are another result. Deciding a break does
    not change it, nor does using a redraft. Step 11c: the set of drafts is
    the count of sets made and whether one is on screen, so the drafts
    cleared by Try again are a set of their own, never the one before any
    was drafted."""
    return (str(tolerance_abs), str(tolerance_rel),
            st.session_state.get(_DRAFTS_RUN_KEY, 0), _DRAFTS_KEY in st.session_state)


def _standing_notes(scope, signed=False):
    """The notes that stand for this reconciliation, {break key: Note}. Run
    before the breaks are drawn. On moving to another reconciliation, the
    notes, the replaced notes and the redrafts of the one left are kept for
    it, and the other's are brought back, or none for one not seen before
    (Step 11c); the note boxes are cleared. A new set of drafts is never seen
    before, so it starts with none. While a sign-off stands for the result on
    screen (signed), its notes stand too: Try again on a run whose drafts all
    came from the template gives the same result, still signed, and the
    notes signed with it."""
    ss = st.session_state
    if ss.get(_NOTES_FOR_KEY) != scope and signed and _NOTES_KEY in ss:
        ss[_NOTES_FOR_KEY] = scope
    if ss.get(_NOTES_FOR_KEY) != scope:
        kept = ss.setdefault(_KEPT_KEY, {})
        if _NOTES_FOR_KEY in ss:
            kept[ss[_NOTES_FOR_KEY]] = {key: ss.get(key, start())
                                        for key, start in _KEPT}
        back = kept.pop(scope, {})
        for key, start in _KEPT:
            ss[key] = back.get(key, start())
        for key in [k for k in ss if str(k).startswith(_NOTE_TEXT_PREFIX)]:
            del ss[key]
        ss[_NOTES_FOR_KEY] = scope
    return ss[_NOTES_KEY]


def _notes_in_order(state):
    """The notes that stand, as (break key, Note), in break order."""
    notes = st.session_state.get(_NOTES_KEY, {})
    return [(brk.stable_break_key, notes[brk.stable_break_key])
            for brk in state.breaks if brk.stable_break_key in notes]


def _notes_text(pairs):
    """The text the sign-off record's signed_note_sha256 is the hash of: one
    "{break key}: {text}" line per note, in break order; None for no note."""
    if not pairs:
        return None
    return "\n".join("{}: {}".format(key, note.text) for key, note in pairs)


def _shown(state):
    """The state with every break's draft as the page shows it, the AI's or
    the template's, as the Sign-off section reads it. A copy: the state on
    screen is not changed."""
    shown = copy.copy(state)
    shown.drafts = dict(state.drafts, **{
        brk.stable_break_key: _live_draft(brk, state)[0] for brk in state.breaks})
    return shown


def _signed_for_now(state, tolerance_abs, tolerance_rel):
    """True when the sign-off that stands is for the result on screen; read
    before the breaks are drawn, whose notes are then read only."""
    if st.session_state.get(_SIGNED_OFF_KEY) is None:
        return False
    return st.session_state.get(_SIGNED_FOR_KEY) == _fingerprint(
        _shown(state), tolerance_abs, tolerance_rel)


def _add_note(key, signed):
    """A break's Add note button (on_click). The rule in src/review_note.py
    decides; the page keeps the note for its break. A note added again
    replaces the one before, which is kept in the replaced notes with its
    break key. The outstanding items, the box and what signing acknowledges
    do not change."""
    ss = st.session_state
    note, refusal = add_note(ss.get(_REVIEWER_KEY), ss.get(_NOTE_TEXT_PREFIX + key),
                             already_signed=signed)
    if refusal:
        ss[_NOTE_REFUSAL_PREFIX + key] = refusal
        return
    notes = ss.setdefault(_NOTES_KEY, {})
    replaced = notes.get(key)
    if replaced is not None:
        ss.setdefault(_NOTES_REPLACED_KEY, []).append(
            dict({"break": key}, **replaced.record()))
    notes[key] = note


def _render_break_note(brk, signed, state=None):
    """A break's Reviewer's note, under its explanation and follow-up: what
    a note is, the note that stands, then the box to write one, Add note,
    and Redraft with this note, with the redraft waiting for the reviewer's
    choice under it (Step 11). The name is the Sign-off section's. Read only
    once the result is signed."""
    key = brk.stable_break_key
    note = st.session_state.get(_NOTES_KEY, {}).get(key)
    refusal = st.session_state.pop(_NOTE_REFUSAL_PREFIX + key, None)
    failed = st.session_state.pop(_REDRAFT_FAILED_PREFIX + key, None)
    refused = st.session_state.pop(_REDRAFT_REFUSED_PREFIX + key, None)
    st.markdown("**{}**".format(NOTE_HEADING))
    st.caption(NOTE_MEANS)
    if note is not None:
        st.markdown(note_html(note), unsafe_allow_html=True)
    if not signed:
        st.text_area("Note", key=_NOTE_TEXT_PREFIX + key, max_chars=NOTE_LIMIT,
                     help="Added under the reviewer name in the Sign-off section "
                          "below. Adding a note again replaces it.")
    st.button("Add note", key="p5_add_note_" + key, on_click=_add_note,
              args=(key, signed), disabled=signed)
    # The redraft (Step 11): once the model has drafted, offered while no
    # redraft waits for this break's choice
    offered = state is not None and _DRAFTS_KEY in st.session_state
    chain = _chain(brk, state) if offered else None
    if offered and (chain is None or redraft.waiting(chain) is None):
        if chain is None:
            why = TEMPLATE_NO_REDRAFT
        else:
            why = redraft.refusal(signed=signed, note=note, drafts=chain)
        if why is None and _waiting_anywhere():
            why = CHOOSE_FIRST
        if why is None and client is None:
            why = NO_KEY_FOR_REDRAFT
        st.button(redraft.BUTTON, key="p5_redraft_" + key, disabled=why is not None,
                  on_click=_press_redraft, args=(brk, state, signed))
        if why is not None and why != NOTE_SIGNED_REFUSAL:
            st.caption(why)
    if signed:
        st.caption(NOTE_SIGNED_REFUSAL)
    for line in (refusal, refused):
        if line:
            st.warning(line)
    if failed:
        st.warning(model_failure_message(failed))
    if offered:
        _render_waiting(brk, state)


# =============================================================================
# WORKBENCH
# =============================================================================

def _render_workbench(state, signed=False):
    if not state.breaks:
        st.success("Reconciled, no breaks. Every transaction matched cleanly.")
        return

    open_breaks = [b for b in state.breaks
                   if b.stable_break_key not in state.resolutions]
    resolved_breaks = [b for b in state.breaks
                       if b.stable_break_key in state.resolutions]

    if open_breaks:
        st.markdown("**{} break{} to resolve**".format(
            len(open_breaks), "s" if len(open_breaks) != 1 else ""))
        for brk in open_breaks:
            _render_open_break(brk, state, signed)
    elif state.breaks:
        st.success("All breaks resolved.")

    if resolved_breaks:
        with st.expander("Resolved ({})".format(len(resolved_breaks)),
                         expanded=False):
            for brk in resolved_breaks:
                _render_resolved_compact(brk, state)


def _render_open_break(brk, state, signed=False):
    key = brk.stable_break_key

    if st.session_state[_PENDING_KEY] == key:
        _render_pending_confirm(brk, state)
        return

    with st.container(border=True):
        st.markdown(break_badge_html(brk.break_type.value),
                    unsafe_allow_html=True)
        _render_break_transactions(brk, state)

        if brk.break_type == BreakType.MANY_TO_ONE_SUGGESTION:
            _render_m2o_controls(brk, key, state)
            return

        _render_explanation(brk, state)
        # Step 11: the break's reviewer's note, and its redraft
        _render_break_note(brk, signed, state)

        # Step 11c: while the break's redraft waits for the reviewer's
        # choice, its decisions are locked, with the line that says why; the
        # other breaks can still be decided
        locked = _waits(brk)
        action = st.radio(
            "Resolution",
            ["Accept as timing", "Adjust", "Investigate", "Dismiss"],
            key="action_{}".format(key),
            horizontal=True,
            disabled=locked,
        )

        if action == "Accept as timing":
            _controls_timing(brk, key, locked)
        elif action == "Adjust":
            _controls_adjust(brk, key, locked)
        elif action == "Investigate":
            _controls_investigate(brk, key, locked)
        elif action == "Dismiss":
            _controls_dismiss(brk, key, locked)
        if locked:
            st.caption(CHOOSE_FIRST)


def _controls_timing(brk, key, locked=False):
    presets = [
        "Deposit in transit",
        "Outstanding cheque",
        "In-transit transfer",
        "End-of-month cutoff",
        "Other",
    ]
    reason = st.selectbox("Reason", presets, key="timing_pre_{}".format(key),
                          disabled=locked)
    if reason == "Other":
        reason = st.text_input(
            "Describe the timing difference",
            key="timing_txt_{}".format(key),
            disabled=locked,
        ) or "Timing difference"
    if st.button("Accept as timing", key="apply_t_{}".format(key),
                 disabled=locked) and not locked:
        res = _resolution_from_choice("T", reason, None, brk)
        if res:
            _lock_resolution(key, res)
            st.rerun()


def _controls_adjust(brk, key, locked=False):
    amount = st.number_input(
        "Adjustment amount",
        value=float(brk.difference),
        key="adj_amt_{}".format(key),
        format="%.2f",
        disabled=locked,
    )
    desc = st.text_input(
        "Description of the adjusting entry",
        key="adj_txt_{}".format(key),
        placeholder="What the adjusting entry is for",
        disabled=locked,
    ) or "Adjusting entry"
    if st.button("Apply adjustment", key="apply_a_{}".format(key),
                 disabled=locked) and not locked:
        refusal = adjustment_refusal(amount, brk)
        if refusal:
            st.error(refusal)
            return
        res = _resolution_from_choice("A", desc, amount, brk)
        if res:
            st.session_state[_PENDING_KEY] = key
            st.session_state["p5_pending_res_{}".format(key)] = res
            st.rerun()


def _render_pending_confirm(brk, state):
    key = brk.stable_break_key
    res = st.session_state.get("p5_pending_res_{}".format(key))
    if res is None:
        st.session_state[_PENDING_KEY] = None
        st.rerun()
        return

    with st.container(border=True):
        st.markdown(break_badge_html(brk.break_type.value),
                    unsafe_allow_html=True)
        _render_break_transactions(brk, state)

        st.warning(
            "**Confirm adjustment.** Book an entry of {:,.2f} to the "
            "{}: {}".format(
                res.adjustment_amount, state.side_b_label,
                res.reviewer_text))

        c1, c2 = st.columns(2)
        if c1.button("Confirm adjustment", key="confirm_{}".format(key),
                      type="primary"):
            _lock_resolution(key, res)
            st.session_state[_PENDING_KEY] = None
            del st.session_state["p5_pending_res_{}".format(key)]
            st.rerun()
        if c2.button("Cancel", key="cancel_{}".format(key)):
            st.session_state[_PENDING_KEY] = None
            del st.session_state["p5_pending_res_{}".format(key)]
            st.rerun()


def _controls_investigate(brk, key, locked=False):
    note = st.text_input(
        "Investigation note (optional)",
        key="inv_txt_{}".format(key),
        placeholder="What needs further investigation",
        disabled=locked,
    )
    if st.button("Mark for investigation", key="apply_i_{}".format(key),
                 disabled=locked) and not locked:
        text = note if note else "Marked for investigation"
        res = _resolution_from_choice("I", text, None, brk)
        if res:
            _lock_resolution(key, res)
            st.rerun()


def _controls_dismiss(brk, key, locked=False):
    presets = [
        "Immaterial rounding difference",
        "Known system variance",
        "Below investigation threshold",
        "Other",
    ]
    reason = st.selectbox("Reason", presets, key="dism_pre_{}".format(key),
                          disabled=locked)
    if reason == "Other":
        reason = st.text_input(
            "Describe why this break is immaterial",
            key="dism_txt_{}".format(key),
            disabled=locked,
        ) or "Dismissed as immaterial"
    if st.button("Dismiss", key="apply_d_{}".format(key),
                 disabled=locked) and not locked:
        res = _resolution_from_choice("D", reason, None, brk)
        if res:
            _lock_resolution(key, res)
            st.rerun()


def _render_m2o_controls(brk, key, state):
    st.info(
        "**Match suggestion.** The matcher found that the items on side B "
        "sum to the single item on side A (within tolerance and the "
        "14-day date window). Review the pairing and confirm or reject.")
    c1, c2 = st.columns(2)
    if c1.button("Confirm match", key="m2o_confirm_{}".format(key),
                  type="primary"):
        res = _resolution_from_choice(
            "C", "Many-to-one match confirmed by reviewer", None, brk)
        if res:
            _lock_resolution(key, res)
            st.rerun()
    if c2.button("Reject", key="m2o_reject_{}".format(key)):
        decomposed = _decompose_m2o(brk)
        st.session_state[_REJECTED_M2O_KEY][key] = decomposed
        if key in st.session_state[_RES_KEY]:
            del st.session_state[_RES_KEY][key]
        st.rerun()


def _render_resolved_compact(brk, state):
    key = brk.stable_break_key
    res = state.resolutions.get(key)
    if not res:
        return
    brk_badge = break_badge_html(brk.break_type.value)
    res_badge = resolution_badge_html(res.resolution_type.value)
    detail = _html.escape(res.reviewer_text)
    if res.adjustment_amount is not None:
        detail = "Adjusted {:,.2f} on {}. {}".format(
            res.adjustment_amount, state.side_b_label, detail)
    st.markdown("{} {} {}".format(brk_badge, res_badge, detail),
                unsafe_allow_html=True)
    # Step 11: the break's reviewer's note, as it stands
    note = st.session_state.get(_NOTES_KEY, {}).get(key)
    if note is not None:
        st.markdown(note_html(note), unsafe_allow_html=True)


# =============================================================================
# SIGN-OFF (after Project 6: the rule and its messages live in src/signoff.py)
# =============================================================================

_BREAK_WORDS = {
    BreakType.AMOUNT_MISMATCH: "Amount mismatch",
    BreakType.REFERENCE_MISMATCH: "Reference mismatch",
    BreakType.UNMATCHED: "Unmatched",
    BreakType.MANY_TO_ONE_SUGGESTION: "Many-to-one suggestion",
}


def _outstanding(state):
    """What is outstanding before sign-off: one line per open item, as
    _open_item_count counts them, then the amount left unexplained. Empty
    when nothing is outstanding. Nothing here blocks signing."""
    lines = []
    unexplained = Decimal("0")
    for brk in _open_items(state):
        diff = Decimal(str(brk.difference))
        res = state.resolutions.get(brk.stable_break_key)
        refs = ", ".join(dict.fromkeys(
            r.reference for r in brk.side_a_records + brk.side_b_records
            if r.reference))
        what = "{} {}".format(_BREAK_WORDS[brk.break_type], refs).strip()
        head = "{}, difference {:,.2f}: ".format(what, diff)
        if res is None:
            lines.append(head + "not yet resolved.")
            unexplained += diff
        elif res.resolution_type == ResolutionType.INVESTIGATE:
            lines.append(head + "under investigation.")
            unexplained += diff
        else:   # adjusted by less than the break
            part = adjusted_part(brk, res)
            lines.append(head + "adjusted {:,.2f}, {:,.2f} still unexplained.".format(
                part, diff - part))
            unexplained += diff - part
    if lines:
        lines.append("Remaining unexplained: {:,.2f}.".format(unexplained))
    return lines


def _fingerprint(state, tolerance_abs, tolerance_rel):
    """The result as the PDF prints it, as one hash: the tolerances, the
    matches, and every break with its decision and its explanation (the
    audit record without its run time). A sign-off stands only while this
    is unchanged."""
    text = result_text(state, tolerance_abs=tolerance_abs,
                       tolerance_rel=tolerance_rel)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sign_off(state, fingerprint, outstanding, links):
    """The Sign off button (on_click, as in Project 6). The rule decides; the
    page keeps the sign-off, the result it was signed for, and the audit row,
    with links (Step 9: every figure-check flag acknowledged, the input
    files, and the SHA-256 of the result signed; Step 11: the notes that
    stand, reviewer_notes, the notes they replaced, notes_replaced, and the
    SHA-256 of the notes, signed_note_sha256; the drafts of each break the
    model drafted, drafts, and the draft signed of each, signed_draft). A
    redraft waiting for the reviewer's choice is chosen first."""
    if _waiting_anywhere():
        st.session_state[_REFUSAL_KEY] = CHOOSE_FIRST
        return
    signed, refusal = sign_off(
        st.session_state.get(_REVIEWER_KEY), st.session_state.get(_SIGN_KEY),
        already_signed=_SIGNED_OFF_KEY in st.session_state)
    if refusal:
        st.session_state[_REFUSAL_KEY] = refusal
        return
    st.session_state[_SIGNED_OFF_KEY] = signed
    st.session_state[_SIGNED_FOR_KEY] = fingerprint
    record_run(state, signed, outstanding, links)


def _render_signoff(state, tolerance_abs, tolerance_rel):
    """The Sign-off section: DRAFT with the boxes and the button, or FINAL
    and read only. A result that changed after sign-off is a new DRAFT."""
    fingerprint = _fingerprint(state, tolerance_abs, tolerance_rel)
    signed = st.session_state.get(_SIGNED_OFF_KEY)
    if signed is not None and st.session_state.get(_SIGNED_FOR_KEY) != fingerprint:
        # The name stays filled in; SIGN must be typed again.
        del st.session_state[_SIGNED_OFF_KEY]
        del st.session_state[_SIGNED_FOR_KEY]
        st.session_state[_REVIEWER_KEY] = signed.name
        st.session_state[_SIGN_KEY] = ""
        signed = None
    refusal = st.session_state.pop(_REFUSAL_KEY, None)

    notes = _notes_in_order(state)
    waiting = _waiting_anywhere()
    st.markdown("##### Sign-off")
    st.markdown("Signing says you have reviewed the breaks and your decisions above.")
    pdf_bytes = build_pdf_bytes(state, signoff=signed,
                                tolerance_abs=tolerance_abs,
                                tolerance_rel=tolerance_rel, notes=dict(notes),
                                earlier=_earlier(state), flags=_flags_by_break(state),
                                redrafted=_redrafted(state))

    if signed is not None:
        st.markdown("{}&nbsp; {}".format(
            status_chip_html("final"), _html.escape(signed.line)),
            unsafe_allow_html=True)
        if refusal:
            st.warning(refusal)
        st.download_button("Download the FINAL PDF", data=pdf_bytes,
                           file_name="reconciliation_report.pdf",
                           mime="application/pdf", key="dl_pdf_live")
        st.caption(SCOPE_NOTE)
        return

    st.markdown(status_chip_html("draft"), unsafe_allow_html=True)
    outstanding = _outstanding(state)
    if outstanding:
        st.markdown("Outstanding before you sign:")
        st.markdown("\n".join("{}. {}".format(i, line) for i, line
                              in enumerate(outstanding[:-1], start=1)))
        st.markdown(outstanding[-1])
    else:
        st.markdown("Nothing is outstanding.")
    # Step 9b: the summary lists every flag the figure check raised on the
    # drafts, and a sign-off keeps them, with the input files and the hash
    # of the result signed (9c); a redraft used gives its own (Step 11), with
    # the earlier-note flag once its note is replaced (Step 11c)
    flags = figures.all_flags(_flags_by_break(state))
    st.markdown(figure_box_html(flags), unsafe_allow_html=True)
    links = lineage.signoff_links(
        flags=figures.flag_records(flags), input_files_used=state.input_files,
        signed_text=result_text(state, tolerance_abs=tolerance_abs,
                                tolerance_rel=tolerance_rel),
        note_text=_notes_text(notes))
    # Step 11: each break's note that stands, or None with no note, and the
    # notes they replaced
    links["reviewer_notes"] = ({key: note.record() for key, note in notes}
                               if notes else None)
    links["notes_replaced"] = list(st.session_state.get(_NOTES_REPLACED_KEY, []))
    # Step 11: each break's drafts, and the draft signed
    links["drafts"], links["signed_draft"] = _drafts_record(state)
    st.text_input("Reviewer name", key=_REVIEWER_KEY)
    st.text_input(WORD_LABEL, key=_SIGN_KEY, help=WORD_HELP)
    st.button("Sign off", key="btn_signoff", type="primary", on_click=_sign_off,
              args=(state, fingerprint, outstanding, links), disabled=waiting)
    if waiting:
        st.caption(CHOOSE_FIRST)
    st.caption(SCOPE_NOTE)
    if refusal:
        st.warning(refusal)
    st.download_button("Download the DRAFT PDF", data=pdf_bytes,
                       file_name="reconciliation_report.pdf",
                       mime="application/pdf", key="dl_pdf_live")


# =============================================================================
# WORKED EXAMPLE: pre-computed resolutions (all five types)
# =============================================================================

@st.cache_data
def _build_example_resolutions(breaks):
    resolutions = {}
    for brk in breaks:
        fh = _figures_hash(brk)
        if brk.break_type.value == "amount_mismatch":
            resolutions[brk.stable_break_key] = Resolution(
                resolution_type=ResolutionType.ADJUST,
                reviewer_text=(
                    "Correct Thornton Bakery invoice to 819.00 per "
                    "supplier credit note"),
                adjustment_amount=Decimal("72"),
                adjustment_side="B",
                timestamp="2026-06-30T15:00:00+00:00",
                figures_hash=fh,
            )
        elif brk.break_type.value == "reference_mismatch":
            resolutions[brk.stable_break_key] = Resolution(
                resolution_type=ResolutionType.DISMISS,
                reviewer_text=(
                    "Different reference formats for same transfer, "
                    "amounts agree, immaterial"),
                timestamp="2026-06-30T15:01:00+00:00",
                figures_hash=fh,
            )
        elif brk.break_type.value == "unmatched" and brk.side_a_records:
            ref = brk.side_a_records[0].reference
            if ref == "CHG-Q2":
                resolutions[brk.stable_break_key] = Resolution(
                    resolution_type=ResolutionType.INVESTIGATE,
                    reviewer_text=(
                        "Verify quarterly bank charge with account "
                        "manager"),
                    timestamp="2026-06-30T15:02:00+00:00",
                    figures_hash=fh,
                )
            else:
                resolutions[brk.stable_break_key] = Resolution(
                    resolution_type=ResolutionType.ADJUST,
                    reviewer_text="Record bank interest in cash book",
                    adjustment_amount=Decimal("12.15"),
                    adjustment_side="B",
                    timestamp="2026-06-30T15:06:00+00:00",
                    figures_hash=fh,
                )
        elif brk.break_type.value == "unmatched" and brk.side_b_records:
            ref = brk.side_b_records[0].reference
            if ref == "CHQ-1043":
                resolutions[brk.stable_break_key] = Resolution(
                    resolution_type=ResolutionType.ACCEPT_AS_TIMING,
                    reviewer_text=(
                        "Outstanding cheque, will clear next period"),
                    timestamp="2026-06-30T15:03:00+00:00",
                    figures_hash=fh,
                )
            elif ref == "RCT-DEL":
                resolutions[brk.stable_break_key] = Resolution(
                    resolution_type=ResolutionType.ACCEPT_AS_TIMING,
                    reviewer_text=(
                        "Delgado cheque lodged but not yet credited"),
                    timestamp="2026-06-30T15:04:00+00:00",
                    figures_hash=fh,
                )
            else:
                resolutions[brk.stable_break_key] = Resolution(
                    resolution_type=ResolutionType.ACCEPT_AS_TIMING,
                    reviewer_text=(
                        "Card takings banked after period end, "
                        "will clear next statement"),
                    timestamp="2026-06-30T15:05:00+00:00",
                    figures_hash=fh,
                )
        elif brk.break_type.value == "many_to_one_suggestion":
            resolutions[brk.stable_break_key] = Resolution(
                resolution_type=ResolutionType.CONFIRM_MATCH,
                reviewer_text=(
                    "Batch deposit confirmed: book items sum to "
                    "bank deposit within tolerance"),
                timestamp="2026-06-30T15:06:00+00:00",
                figures_hash=fh,
            )
    return resolutions


def _render_example_break(brk, state, res, draft, is_ai=False):
    with st.container(border=True):
        brk_badge = break_badge_html(brk.break_type.value)
        res_badge = resolution_badge_html(res.resolution_type.value)
        st.markdown("{} → {}".format(brk_badge, res_badge),
                    unsafe_allow_html=True)
        _render_break_transactions(brk, state)

        if is_ai:
            st.caption("AI explanation")
        else:
            st.caption("Templated explanation")
        st.markdown(
            '<div class="sc-narrative">{}</div>'.format(
                _html.escape(draft.explanation)),
            unsafe_allow_html=True)
        # Step 9b: the figure check's flags on this draft
        st.markdown(figure_box_html(figures.check_draft(
            draft, brk, state.side_a_label, state.side_b_label)),
            unsafe_allow_html=True)
        if is_ai:
            prompts = st.session_state.get(_PROMPTS_KEY, {})
            prompt = prompts.get(brk.stable_break_key)
            if prompt:
                with st.expander("What the model was asked"):
                    st.code(prompt, language=None)

        label = res.resolution_type.value.replace("_", " ").title()
        detail = _html.escape(res.reviewer_text)
        if res.adjustment_amount is not None:
            st.markdown(
                "**Resolution:** {} {:,.2f} on {}. {}".format(
                    label, res.adjustment_amount, state.side_b_label,
                    detail))
        else:
            st.markdown("**Resolution:** {}. {}".format(label, detail))


# =============================================================================
# TABS
# =============================================================================

# The worked example comes first and is selected on arrival, as in Project 6.
# Everything that belongs to a live run sits inside "Run it yourself".
tab_example, tab_live = st.tabs(["View a worked example", "Run it yourself"])


with tab_live:
    st.caption(
        "Run the matching and classification pipeline, then review and "
        "resolve each break. The AI explanations are optional and need an "
        "API key.")
    _render_inputs()

    tc1, tc2 = st.columns(2)
    with tc1:
        tol_abs_input = st.number_input(
            "Absolute tolerance",
            value=float(TOLERANCE_ABS),
            min_value=0.0,
            step=0.01,
            format="%.2f",
            key="tol_abs",
            help="Maximum absolute difference for a within-tolerance match. "
                 "0 means exact amounts only.",
        )
    with tc2:
        tol_rel_pct = st.number_input(
            "Relative tolerance %",
            value=float(TOLERANCE_REL) * 100,
            min_value=0.0,
            step=0.1,
            format="%.2f",
            key="tol_rel_pct",
            help="Percentage of the larger amount. 0 means off (absolute "
                 "only). The effective bound is whichever is larger.",
        )
    tol_abs_val = Decimal(str(tol_abs_input))
    tol_rel_val = Decimal(str(tol_rel_pct / 100)) if tol_rel_pct else Decimal("0")

    if tol_abs_input > 100:
        st.warning(
            "Absolute tolerance {:,.2f} is unusually large. Values above "
            "a few pounds risk matching unrelated transactions.".format(
                tol_abs_input))
    if tol_rel_pct > 1:
        st.warning(
            "Relative tolerance {:.2f}% is above 1%. On a reconciliation, "
            "this is unusually permissive and risks false matches on "
            "large amounts.".format(tol_rel_pct))

    reconcile_clicked = st.button("Reconcile", type="primary",
                                  key="btn_reconcile")
    if reconcile_clicked:
        st.session_state["reconciled"] = True

    if st.session_state.get("reconciled"):
        try:
            recon_state = _reconcile(
                str(BANK_STATEMENT_FILE), str(CASH_BOOK_FILE),
                tolerance_abs=tol_abs_val, tolerance_rel=tol_rel_val)
        except ValueError as exc:
            st.error("Could not reconcile: {}".format(exc))
            st.stop()
        recon_state = _apply_m2o_rejections(recon_state)
        recon_state = _apply_session_resolutions(recon_state)
        # Step 11: the notes for this reconciliation, and whether the result
        # on screen is signed (its notes are then read only)
        _signed_now = _signed_for_now(recon_state, float(tol_abs_val),
                                      float(tol_rel_val))
        _standing_notes(_notes_scope(tol_abs_val, tol_rel_val), _signed_now)

        st.markdown("##### Match summary")
        _render_summary(recon_state)

        tol_note = "Tolerance: {:.2f} (absolute)".format(float(tol_abs_val))
        if tol_rel_val:
            tol_note += ", {:.2f}% (relative)".format(float(tol_rel_val) * 100)
        st.caption(tol_note)

        st.markdown("---")

        st.markdown("##### Breaks")
        _render_workbench(recon_state, _signed_now)

        st.markdown("---")

        # -- AI explanations (Phase D) ------------------------------------
        st.markdown("##### AI explanations")
        if _DRAFTS_KEY in st.session_state:
            n_ai = sum(
                1 for brk in recon_state.breaks
                if _live_draft(brk, recon_state)[1])
            n_total = len(recon_state.breaks)
            failure = st.session_state.get(_FAILURE_KEY, "")
            if n_ai == n_total:
                st.success(
                    "AI explanations drafted for all {} breaks.".format(
                        n_total))
            else:
                if failure:
                    st.warning(model_failure_message(failure))
                    # Clears only the drafts and the failure: the reconciliation
                    # and the resolutions stay, so a retry needs no reload.
                    if st.button("Try again", key="btn_draft_retry"):
                        for k in (_DRAFTS_KEY, _PROMPTS_KEY, _FAILURE_KEY):
                            st.session_state.pop(k, None)
                        st.rerun()
                st.caption(
                    "The template drafted {} of the {} explanations below; "
                    "each is labelled.".format(n_total - n_ai, n_total))
        elif client:
            if st.button("Draft explanations", key="btn_draft"):
                with st.spinner(
                        "Drafting AI explanations for {} breaks...".format(
                            len(recon_state.breaks))):
                    try:
                        _draft_explanations(recon_state, client,
                                            tolerance_abs=tol_abs_val,
                                            tolerance_rel=tol_rel_val)
                        st.rerun()
                    except Exception as exc:
                        st.error(friendly_message(exc))
        else:
            st.info(
                "Paste an API key in the sidebar to draft AI "
                "explanations. The workbench uses templated "
                "explanations without a key.")

        st.markdown("---")

        st.markdown("##### Reconciled position")
        _render_position_panel(recon_state)

        st.markdown("---")

        # -- Sign-off and the PDF (Phase D) -------------------------------
        for brk in recon_state.breaks:
            draft, _ = _live_draft(brk, recon_state)
            recon_state.drafts[brk.stable_break_key] = draft

        _render_signoff(recon_state, float(tol_abs_val), float(tol_rel_val))

    else:
        st.info(
            "Click Reconcile to run the matching and classification "
            "pipeline on the sample data. No API key needed.")


with tab_example:
    st.caption(
        "A worked example on the sample data at the default settings. "
        "No API key needed. The matching is deterministic: the same "
        "input always produces the same result.")

    try:
        example_state = _reconcile(
            str(BANK_STATEMENT_FILE), str(CASH_BOOK_FILE))
    except ValueError as exc:
        st.error("Could not reconcile: {}".format(exc))
        st.stop()

    st.markdown("##### Match summary")
    _render_summary(example_state)

    st.markdown("---")

    st.markdown("##### Breaks: all five resolution types applied")

    example_resolutions = _build_example_resolutions(example_state.breaks)
    example_state.resolutions = example_resolutions
    example_state.resolved_position = compute_resolved_position(
        example_state)

    for brk in example_state.breaks:
        res = example_resolutions.get(brk.stable_break_key)
        draft, is_ai = _get_draft(brk, example_state)
        if res:
            _render_example_break(brk, example_state, res, draft, is_ai)

    st.markdown("---")

    st.markdown("##### Reconciled position")
    _render_position_panel(example_state)

    st.markdown("---")

    st.markdown("##### Reconciliation report")

    for brk in example_state.breaks:
        draft, _ = _get_draft(brk, example_state)
        example_state.drafts[brk.stable_break_key] = draft

    # Signed by the series' sample reviewer, as Project 6's example is
    example_pdf = build_pdf_bytes(example_state, signoff=SignOff(
        "A. Controller", datetime(2026, 6, 30, 15, 5, tzinfo=timezone.utc)))
    st.download_button(
        "Download example report (PDF)",
        data=example_pdf,
        file_name="reconciliation_report_example.pdf",
        mime="application/pdf",
        key="dl_pdf_example",
    )


st.divider()
st.caption("Sample data only. All figures are illustrative.")
