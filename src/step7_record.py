# =============================================================================
# step7_record.py: Layer 8: Audit Record and PDF Report
# =============================================================================
#
# Responsibilities:
#   - record():            write the JSONL audit record and PDF report
#   - build_pdf_bytes():   generate the PDF reconciliation report in memory
#   - _audit_record():     build the audit record dict for serialisation
#
# Core rule: every figure in the report is computed deterministically
# by tested Python code. The AI commentary (where present) is advisory
# text only. The human sign-off is the final authority.
#
# Knows about: the full reconciliation state, ReportLab, PDF layout,
#   Decimal arithmetic, audit serialisation
# Does NOT know about: how records were loaded, how matches were found,
#   or how the AI drafted its explanations
# =============================================================================

from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

from config import EFFORT
from src import figures, lineage
from src.review_note import EARLIER_HEADING, NOTE_HEADING
from src.signoff import SignOff, pdf_name, pdf_status_line
from src.state import (
    BreakType, MatchType, ReconciliationState, ResolutionType,
)
from src.step6_resolve import adjusted_part

# ── Shared theme palette ────────────────────────────────────────────

DARK_BLUE  = colors.HexColor("#1A3A5C")
MID_BLUE   = colors.HexColor("#2D6A9F")
LIGHT_BLUE = colors.HexColor("#EAF2FB")
BODY_DARK  = colors.HexColor("#222222")
MUTED      = colors.HexColor("#898781")
RULE       = colors.HexColor("#D3D1C7")
GREEN      = colors.HexColor("#1D6B0F")
AMBER      = colors.HexColor("#854F0B")
AMBER_BG   = colors.HexColor("#FAEEDA")
FLAG_RED   = colors.HexColor("#A32D2D")
NEAR_WHITE = colors.HexColor("#FBFAF7")
GREEN_BG   = colors.HexColor("#E8F5E9")
GREY_BG    = colors.HexColor("#F0F0EE")

_BREAK_BADGE = {
    BreakType.AMOUNT_MISMATCH:        (AMBER_BG, "#854F0B"),
    BreakType.REFERENCE_MISMATCH:     (LIGHT_BLUE, "#2D6A9F"),
    BreakType.UNMATCHED:              (colors.HexColor("#FFF0F0"), "#A32D2D"),
    BreakType.MANY_TO_ONE_SUGGESTION: (colors.HexColor("#EDE7F6"), "#5E35B1"),
}

PAGE_W = A4[0] - 4 * cm

# ── Paragraph styles ────────────────────────────────────────────────

S_TITLE = ParagraphStyle("Title", fontName="Helvetica-Bold", fontSize=16,
                         textColor=DARK_BLUE, leading=20)
S_H2 = ParagraphStyle("H2", fontName="Helvetica-Bold", fontSize=11,
                       textColor=DARK_BLUE, leading=14, spaceBefore=14)
S_BODY = ParagraphStyle("Body", fontName="Helvetica", fontSize=9,
                        textColor=BODY_DARK, leading=12)
S_BODY_INDENT = ParagraphStyle("BodyIndent", fontName="Helvetica", fontSize=9,
                                textColor=BODY_DARK, leading=12, leftIndent=14)
S_SMALL = ParagraphStyle("Small", fontName="Helvetica", fontSize=7,
                         textColor=MUTED, leading=9)
S_NUM = ParagraphStyle("Num", fontName="Helvetica", fontSize=9,
                       textColor=BODY_DARK, leading=12, alignment=TA_RIGHT)
S_HDR = ParagraphStyle("Hdr", fontName="Helvetica-Bold", fontSize=8,
                       textColor=DARK_BLUE, leading=10)
S_HDR_R = ParagraphStyle("HdrR", fontName="Helvetica-Bold", fontSize=8,
                          textColor=DARK_BLUE, leading=10, alignment=TA_RIGHT)
S_COMPRISING = ParagraphStyle("Comprising", fontName="Helvetica-Oblique",
                               fontSize=8, textColor=MUTED, leading=10)
S_STATUS = ParagraphStyle("Status", fontName="Helvetica-Bold", fontSize=10,
                          textColor=DARK_BLUE, leading=13)


def _pdf_safe(text: str) -> str:
    """Text for a Paragraph, with &, < and > escaped, so a reviewer's name
    prints as typed and is never read as markup."""
    return escape(text)


def _row_text(text: str) -> str:
    """A draft's words in its break's row, escaped as the row's open
    explanation always has been (Step 11c)."""
    return text.replace("&", "&amp;").replace("<", "&lt;")


# The default of build_pdf_bytes' signoff: a PDF the web page did not ask
# for (the CLI's record()), printed as it always was.
NOT_ON_THE_WEB = object()


def _note_cell(note) -> str:
    """A break's reviewer's note in its row of the breaks table (Step 11):
    the heading, the note's text with its line breaks, then who added it
    and when. The reviewer's words are printed in the standard fonts'
    characters (pdf_name) and escaped. Nothing when the break has no note."""
    if note is None:
        return ""
    text = _pdf_safe(pdf_name(note.text)).replace("\n", "<br/>")
    return ('<br/><font size="7"><b>{}</b><br/>{}<br/>'
            '<font color="#898781">{}</font></font>').format(
                _pdf_safe(NOTE_HEADING), text, _pdf_safe(pdf_name(note.line)))


def _audit_record(state: ReconciliationState, *,
                  tolerance_abs: float = 0.02,
                  tolerance_rel: float = 0) -> dict:
    """Build the audit record dict for one reconciliation run.

    Finance context: the audit record captures the full state of the
    reconciliation at a point in time: totals, matches, breaks with
    their resolutions, and the resolved position. It is append-only
    (each run adds a line) so the history of review is preserved.
    """
    now = datetime.now(timezone.utc).isoformat()
    matches_summary = []
    for m in state.matches:
        matches_summary.append({
            "type": m.match_type.value,
            "side_a": [r.reference for r in m.side_a_records],
            "side_b": [r.reference for r in m.side_b_records],
            "difference": m.difference,
        })

    breaks_summary = []
    flags_seen = []
    for b in state.breaks:
        entry = {
            "break_type": b.break_type.value,
            "stable_break_key": b.stable_break_key,
            "side_a_refs": [r.reference for r in b.side_a_records],
            "side_b_refs": [r.reference for r in b.side_b_records],
            "side_a_amount": b.side_a_amount,
            "side_b_amount": b.side_b_amount,
            "difference": b.difference,
        }
        draft = state.drafts.get(b.stable_break_key)
        if draft:
            entry["explanation"] = draft.explanation
            entry["follow_up"] = draft.follow_up
            # Step 9: who wrote the draft, and the figure check's flags on it
            entry["drafted_by"] = draft.model if draft.source == "model" else "template"
            flags = figures.check_draft(draft, b, state.side_a_label,
                                        state.side_b_label)
            entry["figure_check"] = figures.flag_records(flags)
            flags_seen.extend(flags)

        res = state.resolutions.get(b.stable_break_key)
        if res:
            entry["resolution"] = {
                "type": res.resolution_type.value,
                "text": res.reviewer_text,
                "adjustment_amount": res.adjustment_amount,
                "adjustment_side": res.adjustment_side,
                "timestamp": res.timestamp,
                "figures_hash": res.figures_hash,
            }
        breaks_summary.append(entry)

    # The model that served the run's model drafts, if any (Step 9a)
    served = sorted({d.model for d in state.drafts.values()
                     if d.source == "model" and d.model})
    return {
        "run_id": now,
        "reconciliation_id": state.reconciliation_id,
        "side_a_label": state.side_a_label,
        "side_b_label": state.side_b_label,
        "side_a_records": len(state.side_a),
        "side_b_records": len(state.side_b),
        "side_a_total": state.side_a_total,
        "side_b_total": state.side_b_total,
        "raw_difference": state.raw_difference,
        "resolved_position": state.resolved_position,
        "matched_count": state.matched_count,
        "break_counts": state.break_counts,
        "tolerance_abs": tolerance_abs,
        "tolerance_rel": tolerance_rel,
        "problems": len(state.problems),
        "matches": matches_summary,
        "breaks": breaks_summary,
        # Step 9: the model and effort of the model drafts (None when every
        # draft is a template); each input file with the SHA-256 of its raw
        # bytes; and the figure check's flags on every draft, with the
        # SHA-256 of the check that ran
        "model": served[0] if served else None,
        "effort": EFFORT if served else None,
        "input_files": dict(state.input_files),
        **figures.figure_check_record(flags_seen),
    }


def result_text(state: ReconciliationState, *, tolerance_abs: float = 0.02,
                tolerance_rel: float = 0) -> str:
    """The result as one text: the audit record without its run time, as
    the PDF prints it. The web sign-off's fingerprint is its SHA-256, and a
    sign-off record keeps that hash as signed_text_sha256 (Step 9c)."""
    record = _audit_record(state, tolerance_abs=tolerance_abs,
                           tolerance_rel=tolerance_rel)
    del record["run_id"]
    return json.dumps(record, sort_keys=True, default=str)


def build_pdf_bytes(state: ReconciliationState, *,
                    signoff=NOT_ON_THE_WEB,
                    tolerance_abs: float = 0.02,
                    tolerance_rel: float = 0,
                    notes=None,
                    earlier=None,
                    flags=None,
                    redrafted=None) -> bytes:
    """Build the PDF reconciliation report in memory.

    Finance context: this is the formal deliverable. The report shows a
    status banner (reconciled, reconciled with open items, or working
    copy), the remaining unexplained headline number, the full
    reconciliation statement (raw difference through to resolved
    position), and a break-by-break detail table with resolutions. A
    controller files this report as evidence that the reconciliation was
    performed.

    signoff is the web page's sign-off (src/signoff.py): None for a DRAFT
    or a SignOff for a FINAL (a live run, or the worked example signed by
    its sample reviewer). Only then does the PDF carry its status line near
    the top, and a FINAL the reviewer's name and time. Left at its default
    (the CLI's record()), the PDF prints as it always has.

    notes (Step 11) is the web page's reviewer's notes, {break key: Note}
    from src/review_note.py: each prints under its break, in the breaks
    table, in the DRAFT and the FINAL PDF alike. The drafts in state are
    then the ones the reviewer signs (or would sign now); earlier, when it
    lists any, is every other draft of a break's explanation (the page's
    labels on lib/redraft.py's earlier), printed after the breaks table
    under EARLIER_HEADING, each marked not signed. flags, when given, is
    each break's flags as the page shows them, {break key: [Flag]}: a
    redraft used carries its attribution flag; left at None, the figure
    check's on each draft, as before. redrafted (Step 11c), when given, is
    the keys of the breaks whose current draft is a redraft the reviewer
    used: each such row prints that draft in full, its explanation and its
    follow-up, whether the break is open or decided. Left at None, every row
    prints as before.
    """
    notes = notes or {}
    redrafted = redrafted or set()

    # ── Compute figures (matching the web position panel) ────────────
    def _dec(v):
        return v if isinstance(v, Decimal) else Decimal(str(v))

    timing = adjust = dismiss = investigate = unresolved = Decimal("0")
    confirmed_m2o = Decimal("0")
    part_adjusted = 0       # adjusted breaks with part of the difference left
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
            if part != diff:
                part_adjusted += 1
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

    remaining = investigate + unresolved
    open_count = sum(
        1 for b in state.breaks
        if state.resolutions.get(b.stable_break_key) is None
        or state.resolutions[b.stable_break_key].resolution_type
           == ResolutionType.INVESTIGATE
    ) + part_adjusted

    # ── Status ───────────────────────────────────────────────────────
    on_the_web = signoff is not NOT_ON_THE_WEB
    live = signoff if on_the_web else None     # the web's SignOff, or None
    signed = live is not None
    if signed and open_count == 0:
        banner_text = "RECONCILED"
        banner_bg, banner_fg = GREEN_BG, GREEN
    elif signed:
        n_word = f"{open_count} OPEN ITEM" + ("S" if open_count != 1 else "")
        banner_text = f"RECONCILED WITH {n_word}"
        banner_bg, banner_fg = AMBER_BG, AMBER
    else:
        banner_text = "WORKING COPY, NOT YET SIGNED OFF"
        banner_bg, banner_fg = GREY_BG, MUTED

    remaining_hex = "#1D6B0F" if remaining == 0 else "#854F0B"
    remaining_fg = GREEN if remaining == 0 else AMBER

    s_banner = ParagraphStyle(
        "s_banner", fontName="Helvetica-Bold", fontSize=13,
        textColor=banner_fg, alignment=TA_CENTER, leading=17)
    s_hl_label = ParagraphStyle(
        "s_hl_label", fontName="Helvetica", fontSize=8,
        textColor=MUTED, alignment=TA_CENTER, leading=10)
    s_hl_num = ParagraphStyle(
        "s_hl_num", fontName="Helvetica-Bold", fontSize=18,
        textColor=remaining_fg, alignment=TA_CENTER, leading=22)

    # ── Page footer ──────────────────────────────────────────────────
    side_label = f"{state.side_a_label} vs {state.side_b_label}"

    def _footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(RULE)
        canvas.setLineWidth(0.5)
        canvas.line(2 * cm, 1.6 * cm, A4[0] - 2 * cm, 1.6 * cm)
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(2 * cm, 1.1 * cm, side_label)
        canvas.drawRightString(
            A4[0] - 2 * cm, 1.1 * cm, f"Page {doc.page}")
        canvas.restoreState()

    # ── Story ────────────────────────────────────────────────────────
    story = []
    now = datetime.now(timezone.utc).strftime("%d %B %Y %H:%M UTC")

    # Title block
    story.append(Paragraph("Reconciliation Report", S_TITLE))
    story.append(Spacer(1, 4))
    story.append(Paragraph(side_label, S_BODY))
    story.append(Paragraph(f"Generated: {now}", S_SMALL))
    if on_the_web:
        story.append(Spacer(1, 8))
        story.append(Paragraph(_pdf_safe(pdf_status_line(live)), S_STATUS))
    story.append(Spacer(1, 14))

    # ── TIER 1: status banner ────────────────────────────────────────
    banner = Table(
        [[Paragraph(banner_text, s_banner)]],
        colWidths=[PAGE_W],
    )
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), banner_bg),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ("BOX", (0, 0), (-1, -1), 0.5, banner_fg),
    ]))
    story.append(banner)
    story.append(Spacer(1, 12))

    # ── TIER 1: remaining unexplained headline ───────────────────────
    hl = Table([
        [Paragraph("Remaining unexplained", s_hl_label)],
        [Paragraph(f"{remaining:,.2f}", s_hl_num)],
    ], colWidths=[PAGE_W * 0.4])
    hl.hAlign = "CENTER"
    hl.setStyle(TableStyle([
        ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
    ]))
    story.append(hl)
    story.append(Spacer(1, 18))

    # ── TIER 2: reconciliation statement ─────────────────────────────
    story.append(Paragraph("Reconciliation Statement", S_H2))
    story.append(Spacer(1, 6))

    COL_L = PAGE_W * 0.62
    COL_R = PAGE_W * 0.38

    def _lbl(text, bold=False, indent=False):
        s = S_BODY_INDENT if indent else S_BODY
        return Paragraph(f"<b>{text}</b>" if bold else text, s)

    def _val(v, bold=False, color=None):
        t = f"{v:,.2f}"
        if bold:
            t = f"<b>{t}</b>"
        if color:
            t = f'<font color="{color}">{t}</font>'
        return Paragraph(t, S_NUM)

    rec_data = [
        [_lbl(f"{state.side_a_label} total"),
         _val(state.side_a_total)],
        [_lbl(f"{state.side_b_label} total"),
         _val(state.side_b_total)],
        [_lbl("Raw difference (A - B)", bold=True),
         _val(state.raw_difference, bold=True)],
        ["", ""],
        [_lbl("Adjustments applied", indent=True),
         _val(-adjust)],
        [_lbl("Items dismissed", indent=True),
         _val(-dismiss)],
        [_lbl("Confirmed many-to-one matches", indent=True),
         _val(-confirmed_m2o)],
        [_lbl("Resolved position", bold=True),
         _val(state.resolved_position, bold=True)],
        ["", ""],
        [Paragraph("<i>Comprising:</i>", S_COMPRISING), ""],
        [_lbl("Timing differences (outstanding)", indent=True),
         _val(timing)],
        [_lbl("Under investigation", indent=True),
         _val(investigate)],
        [_lbl("Not yet resolved", indent=True),
         _val(unresolved)],
        [_lbl("Tolerance absorbed in matches", indent=True),
         _val(tol_absorbed)],
        [Paragraph(
             f'<b><font color="{remaining_hex}">'
             f'Remaining unexplained</font></b>', S_BODY),
         _val(remaining, bold=True, color=remaining_hex)],
    ]

    rec_table = Table(rec_data, colWidths=[COL_L, COL_R])
    rec_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LINEBELOW", (0, 1), (-1, 1), 0.5, RULE),
        ("LINEBELOW", (0, 6), (-1, 6), 0.5, RULE),
        ("TOPPADDING", (0, 3), (-1, 3), 1),
        ("BOTTOMPADDING", (0, 3), (-1, 3), 1),
        ("TOPPADDING", (0, 8), (-1, 8), 1),
        ("BOTTOMPADDING", (0, 8), (-1, 8), 1),
        ("LINEABOVE", (0, 14), (-1, 14), 1.5, RULE),
        ("TOPPADDING", (0, 14), (-1, 14), 5),
        ("BOTTOMPADDING", (0, 14), (-1, 14), 5),
    ]))
    story.append(rec_table)
    story.append(Spacer(1, 18))

    # ── TIER 2: breaks detail ────────────────────────────────────────
    if state.breaks:
        story.append(Paragraph("Breaks", S_H2))
        story.append(Spacer(1, 6))

        BK_COLS = [PAGE_W * 0.15, PAGE_W * 0.18, PAGE_W * 0.18,
                   PAGE_W * 0.12, PAGE_W * 0.37]

        _BRK_LABEL = {
            BreakType.AMOUNT_MISMATCH: "Amount mismatch",
            BreakType.REFERENCE_MISMATCH: "Ref. mismatch",
            BreakType.UNMATCHED: "Unmatched",
            BreakType.MANY_TO_ONE_SUGGESTION: "Many-to-one",
        }
        _RES_LABEL = {
            ResolutionType.ACCEPT_AS_TIMING: "Timing",
            ResolutionType.ADJUST: "Adjusted",
            ResolutionType.INVESTIGATE: "Investigate",
            ResolutionType.DISMISS: "Dismissed",
            ResolutionType.CONFIRM_MATCH: "Confirmed",
        }

        brk_rows = [[
            Paragraph("Type", S_HDR),
            Paragraph("Side A", S_HDR),
            Paragraph("Side B", S_HDR),
            Paragraph("Difference", S_HDR_R),
            Paragraph("Resolution", S_HDR),
        ]]
        per_cell = []

        for i, brk in enumerate(state.breaks):
            ri = i + 1
            bg, fg_hex = _BREAK_BADGE.get(
                brk.break_type, (LIGHT_BLUE, "#2D6A9F"))

            type_text = _BRK_LABEL.get(
                brk.break_type,
                brk.break_type.value.replace("_", " ").title())

            a_refs = (", ".join(r.reference for r in brk.side_a_records)
                      or "(none)")
            b_refs = (", ".join(r.reference for r in brk.side_b_records)
                      or "(none)")

            res = state.resolutions.get(brk.stable_break_key)
            if res:
                rl = _RES_LABEL.get(
                    res.resolution_type,
                    res.resolution_type.value.replace("_", " ").title())
                parts = [f"<b>{rl}</b>"]
                if res.reviewer_text:
                    safe = (res.reviewer_text
                            .replace("&", "&amp;").replace("<", "&lt;"))
                    parts.append(
                        f'<br/><font size="7" color="#898781">'
                        f'<i>{safe}</i></font>')
                if res.adjustment_amount is not None:
                    parts.append(
                        f'<br/><font size="7" color="#898781">'
                        f'Adj: {res.adjustment_amount:,.2f}'
                        f' ({res.adjustment_side})</font>')
                cell = "".join(parts)
            else:
                draft = state.drafts.get(brk.stable_break_key)
                if draft:
                    safe = (draft.explanation
                            .replace("&", "&amp;").replace("<", "&lt;"))
                    cell = (f'<b>Open</b><br/>'
                            f'<font size="7" color="#898781">'
                            f'<i>{safe}</i></font>')
                else:
                    cell = "<b>Open</b>"
            # Step 11c: a redraft used is the draft signed, so its row prints
            # it in full: a decided break's explanation after the decision,
            # an open break's after Open as before, then the follow-up
            draft = state.drafts.get(brk.stable_break_key)
            if brk.stable_break_key in redrafted and draft is not None:
                if res:
                    cell += (f'<br/><font size="7" color="#898781">'
                             f'<i>{_row_text(draft.explanation)}</i></font>')
                cell += (f'<br/><font size="7" color="#898781">Suggested follow-up: '
                         f'{_row_text(draft.follow_up)}</font>')
            # Step 11: the break's reviewer's note, under it
            res_cell = Paragraph(
                cell + _note_cell(notes.get(brk.stable_break_key)), S_BODY)

            brk_rows.append([
                Paragraph(
                    f'<font color="{fg_hex}"><b>{type_text}</b></font>',
                    S_BODY),
                Paragraph(a_refs, S_BODY),
                Paragraph(b_refs, S_BODY),
                _val(brk.difference),
                res_cell,
            ])

            per_cell.append(("BACKGROUND", (0, ri), (0, ri), bg))
            if i % 2 == 1:
                per_cell.append(
                    ("BACKGROUND", (1, ri), (-1, ri), NEAR_WHITE))

        brk_styles = [
            ("BACKGROUND", (0, 0), (-1, 0), LIGHT_BLUE),
            ("TEXTCOLOR", (0, 0), (-1, 0), DARK_BLUE),
            ("LINEBELOW", (0, 0), (-1, 0), 0.75, DARK_BLUE),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ] + per_cell

        for i in range(len(state.breaks)):
            brk_styles.append(
                ("LINEBELOW", (0, i + 1), (-1, i + 1), 0.25, RULE))

        brk_table = Table(brk_rows, colWidths=BK_COLS, repeatRows=1)
        brk_table.setStyle(TableStyle(brk_styles))
        story.append(brk_table)
        story.append(Spacer(1, 18))

    # ── The drafts not signed (Step 11): each with its break and its
    # label, then its text and its flags, or the line that says none
    if earlier:
        story.append(Paragraph(_pdf_safe(EARLIER_HEADING), S_H2))
        story.append(Spacer(1, 4))
        for item in earlier:
            story.append(Paragraph("<b>{}</b>, {}".format(
                _pdf_safe(item["label"]), _pdf_safe(item["status"])), S_BODY))
            for para in item["text"].split("\n\n"):
                if para.strip():
                    story.append(Paragraph(
                        _pdf_safe(para.strip()).replace("\n", "<br/>"), S_SMALL))
            for line in item["flags"] or [figures.NOTHING_TO_FLAG]:
                story.append(Paragraph(_pdf_safe(line), S_SMALL))
            story.append(Spacer(1, 6))
        story.append(Spacer(1, 10))

    # ── The figure check on the drafts (Step 9b) ─────────────────────
    if state.drafts:
        story.append(Paragraph(figures.BOX_TITLE, S_H2))
        story.append(Spacer(1, 4))
        flags_by_break = figures.check_drafts(state) if flags is None else flags
        for line in figures.box_lines(figures.all_flags(flags_by_break)):
            story.append(Paragraph(_pdf_safe(line), S_BODY))
        story.append(Spacer(1, 10))

    # ── The input files, each with the first 12 characters of its SHA-256
    # (Step 9c); the audit record carries them in full
    if state.input_files:
        story.append(Paragraph("Input files", S_H2))
        story.append(Spacer(1, 4))
        for path, sha in state.input_files.items():
            story.append(Paragraph("{}  SHA-256 {}".format(
                _pdf_safe(path), lineage.short(sha)), S_BODY))
        story.append(Spacer(1, 10))

    # ── TIER 3: sign-off, governance, metadata ───────────────────────
    sign_items = []
    sign_items.append(Paragraph("Sign-off", S_H2))
    sign_items.append(Spacer(1, 6))

    if live is not None:
        # The rule's own signed line, with the name as the PDF fonts print it
        named = SignOff(pdf_name(live.name), live.signed_at)
        sign_items.append(Paragraph(_pdf_safe(named.line), S_BODY))
    else:
        s_muted = ParagraphStyle(
            "s_sign_muted", fontName="Helvetica-Oblique",
            fontSize=9, textColor=MUTED, leading=12)
        sign_items.append(Paragraph(
            "Working copy, not yet signed off.", s_muted))

    # The review sentence states the real state, never more than happened.
    items = f"{open_count} open item" + ("s" if open_count != 1 else "")
    if signed and open_count == 0:
        review = (": a human reviewer resolved every break and signed off "
                  "the result.")
    elif signed:
        review = f": a human reviewer signed off the result with {items}."
    elif open_count:
        review = (f". This is a working copy, {items}, not yet signed off "
                  "by a reviewer.")
    else:
        review = ". This is a working copy, not yet signed off by a reviewer."

    sign_items.append(Spacer(1, 14))
    sign_items.append(Paragraph(
        "This reconciliation was prepared using the Reconciliation and "
        "Tie-Out Assistant. All matching, classification, and arithmetic "
        "is computed deterministically in tested Python code. "
        "AI commentary (where present) is advisory only" + review,
        S_SMALL,
    ))
    sign_items.append(Spacer(1, 6))
    sign_items.append(Paragraph(
        f"Generated: {now}  |  "
        f"Tolerance: {tolerance_abs:.2f} (absolute)"
        f"{', ' + f'{tolerance_rel:.4%} (relative)' if tolerance_rel else ''}  |  "
        f"Clean matches: {state.matched_count}  |  "
        f"Breaks: {len(state.breaks)}",
        S_SMALL,
    ))

    story.append(KeepTogether(sign_items))

    # ── Build ────────────────────────────────────────────────────────
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=2 * cm, rightMargin=2 * cm,
        topMargin=2 * cm, bottomMargin=2 * cm,
    )
    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()


def record(state: ReconciliationState,
           output_dir: Path | str = "output", *,
           tolerance_abs: float = 0.02,
           tolerance_rel: float = 0) -> ReconciliationState:
    """Write the audit record and PDF report.

    Finance context: the reconciliation report is an audit artefact. It
    must show the complete trail from raw difference to resolved position,
    with every break itemised and every resolution attributed to a human
    reviewer. The report is not a summary; it is the formal record that
    the reconciliation was performed, reviewed, and signed off. The JSONL
    audit log is the machine-readable counterpart, designed for re-run
    detection and historical queries. The PDF is the human-readable
    counterpart, formatted for filing.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Audit record
    audit = _audit_record(state, tolerance_abs=tolerance_abs,
                          tolerance_rel=tolerance_rel)
    audit_path = output_dir / "audit_log.jsonl"
    class _Enc(json.JSONEncoder):
        def default(self, obj):
            if isinstance(obj, Decimal):
                return float(obj)
            return super().default(obj)

    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(audit, cls=_Enc) + "\n")
    print(f"  [OK] Audit record appended: {audit_path}")

    # PDF report
    pdf_bytes = build_pdf_bytes(state, tolerance_abs=tolerance_abs,
                                tolerance_rel=tolerance_rel)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    pdf_path = output_dir / f"reconciliation_report_{ts}.pdf"
    pdf_path.write_bytes(pdf_bytes)
    print(f"  [OK] PDF report: {pdf_path} ({len(pdf_bytes) / 1024:.1f} KB)")

    return state
