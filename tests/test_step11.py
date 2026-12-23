"""Step 11 on Project 5: the reviewer's note on the live reconciliation of
the Reconciliation page, one per break, line by line (the brief's section 6).

Stage 1, the note: a note box under each open break's explanation and
follow-up (the many-to-one suggestion has none); the refusals and the
cleaning on the page; the saved note with its line; a resolved break's note
in the Resolved list, read only; the notes held on the page until sign-off,
then the sign-off record (reviewer_notes, notes_replaced,
signed_note_sha256); a note clears nothing; the note in its break's row of
the DRAFT and the FINAL PDF, once; read only after sign-off; a new result
(new tolerances, or a new set of drafts) has no note, while deciding a
break or a sign-off reset keeps them.

No test reaches the network or needs a key: a fake client plays the model.
"""

import hashlib

from src import lineage
from src.review_note import (
    NOTE_EMPTY_REFUSAL, NOTE_HEADING, NOTE_LIMIT, NOTE_MEANS, NOTE_NAME_REFUSAL,
    NOTE_SIGNED_REFUSAL, clean_note,
)
from src.signoff import when_text
from src.state import BreakType
from streamlit_app.lib.note_box import note_html
from tests import step9_fakes as fakes
from tests.test_pipeline import _pdf_text, downloads  # noqa: F401  (a fixture)
from tests.test_step9 import (  # noqa: F401  (the stand-in key fixture)
    OUTCOMES, ROOT, SEEDED_FLAG, BreakClient, _boxes, _inv_2214, _live, _page,
    _sample, _sign, _stand_in_key_accepted,
)

# The shared parts, the same bytes in all five projects (section 2)
SHARED = {
    "src/review_note.py":
        "0928d09a595311a625f48fc05a2d217dd31486831ff66c8c566b5b3bc86c9629",
    "tests/test_review_note.py":
        "b2fc1e7fbb597ed82eae8f2a0832a380c01b65b1d9751b9a15de385ed2485a3d",
    "src/lineage.py":
        "b3af93b4a8d261c982bc81f8d18db9fda561811609c445af54d0a0d94958f599",
    "streamlit_app/lib/note_box.py":
        "667b6f5cab32e1dcac8d3ca1a060ffefc20744d3d30ea4c0309c4154fffd67b7",
}
NOTE = "The supplier confirmed by email that the cash book amount was keyed wrong."
LABEL = "**{}**".format(NOTE_HEADING)
REFUSALS = (NOTE_NAME_REFUSAL, NOTE_EMPTY_REFUSAL, NOTE_SIGNED_REFUSAL)

_STATE = _sample()
# Every break but the many-to-one suggestion takes a note, in break order
OPEN = [b.stable_break_key for b in _STATE.breaks
        if b.break_type != BreakType.MANY_TO_ONE_SUGGESTION]
(M2O,) = [b.stable_break_key for b in _STATE.breaks
          if b.break_type == BreakType.MANY_TO_ONE_SUGGESTION]
INV = _inv_2214(_STATE).stable_break_key
# Another open break: the first that is not INV-2214's
OTHER = next(key for key in OPEN if key != INV)


def _name(at, name):
    at.text_input(key="p5_reviewer").input(name).run()


def _add(at, key, text, name=None):
    """Writes the break's note (set_value, so a note over the limit still
    reaches the page) and presses its Add note."""
    if name is not None:
        _name(at, name)
    at.text_area(key="p5_note_text_" + key).set_value(text).run()
    at.button(key="p5_add_note_" + key).click().run()
    assert not at.exception, at.exception


def _notes(at):
    return at.session_state["p5_notes"]


def _markdown(at):
    return [m.value for m in at.tabs[1].markdown]


def _areas(at):
    return [a for a in at.tabs[1].text_area if (a.key or "").startswith("p5_note_text_")]


def _add_buttons(at):
    return [b for b in at.button if (b.key or "").startswith("p5_add_note_")]


def _refusals(at):
    return [w.value for w in at.tabs[1].warning if w.value in REFUSALS]


def _captions(at):
    return [c.value for c in at.tabs[1].caption]


def _under(at, key):
    """The markdown under a break's note heading, to the next element of
    the card: the note that stands, or whatever comes next."""
    values = _markdown(at)
    labels = [i for i, v in enumerate(values) if v == LABEL]
    return values[labels[OPEN.index(key)] + 1]


def _squeezed(text):
    return "".join(text.split())


def _rows(at):
    return at.session_state["recon_audit"]


def _decide(at, key, text="Asked the supplier for the invoice."):
    """Marks the break for investigation, as its Mark for investigation
    button locks it (set in session state: AppTest keeps a card's
    Resolution radio after the page's st.rerun)."""
    from src.step6_resolve import _resolution_from_choice
    (brk,) = [b for b in _STATE.breaks if b.stable_break_key == key]
    resolutions = dict(at.session_state["p5_resolutions"])
    resolutions[key] = _resolution_from_choice("I", text, None, brk)
    at.session_state["p5_resolutions"] = resolutions
    at.run()
    assert not at.exception, at.exception


class Test11Shared:
    def test_line1_the_shared_files_are_the_series_bytes(self):
        for rel, sha in SHARED.items():
            assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == sha, rel


class Test11Stage1TheNote:
    def test_a_note_box_under_each_open_breaks_explanation(self, monkeypatch):
        at = _live(BreakClient(), monkeypatch)
        values = _markdown(at)
        narratives = [i for i, v in enumerate(values) if 'class="sc-narrative"' in v]
        assert len(narratives) == len(OPEN) == 7
        # Each draft, its box (the follow-up is a caption between), then the
        # break's note heading
        assert [values[i + 2] for i in narratives] == [LABEL] * 7
        assert values.count(LABEL) == 7
        assert _captions(at).count(NOTE_MEANS) == 7
        assert [(a.key, a.label, a.max_chars, a.value) for a in _areas(at)] == [
            ("p5_note_text_" + key, "Note", NOTE_LIMIT, "") for key in OPEN]
        assert [(b.key, b.label, b.disabled) for b in _add_buttons(at)] == [
            ("p5_add_note_" + key, "Add note", False) for key in OPEN]
        # The many-to-one suggestion shows its pairing and takes no note
        assert M2O not in OPEN
        assert NOTE_SIGNED_REFUSAL not in _captions(at)
        assert _notes(at) == {}

    def test_line3_the_refusals_on_the_page(self, monkeypatch):
        at = _live(BreakClient(), monkeypatch)
        # No name, then a name of control characters only
        for name in ("", "\x07\x1b "):
            _add(at, INV, NOTE, name=name)
            assert _refusals(at) == [NOTE_NAME_REFUSAL]
            assert _notes(at) == {}
        # An empty note, then one of control characters only
        for text in ("   \n  ", "\x00\x07\x1b"):
            _add(at, INV, text, name="A. Reviewer")
            assert _refusals(at) == [NOTE_EMPTY_REFUSAL]
            assert _notes(at) == {}
        assert at.session_state["p5_notes_replaced"] == []
        assert "recon_audit" not in at.session_state
        assert not [v for v in _markdown(at) if "sc-review-note" in v]

    def test_line3_the_cleaning_on_the_page(self, monkeypatch):
        at = _live(BreakClient(), monkeypatch)
        raw = "  \x07Line one\n\nLine\ttwo \x1b  "
        _add(at, INV, raw, name="A. Reviewer")
        note = _notes(at)[INV]
        assert note.text == clean_note(raw) == "Line one\n\nLinetwo"
        assert not _refusals(at)
        # A note over the limit is cut at NOTE_LIMIT characters
        _add(at, INV, "x" * (NOTE_LIMIT + 1))
        assert _notes(at)[INV].text == "x" * NOTE_LIMIT

    def test_line4_a_saved_note_shows_under_its_break_with_its_line(self, monkeypatch):
        at = _live(BreakClient(), monkeypatch)
        _add(at, INV, NOTE, name="A. Reviewer")
        note = _notes(at)[INV]
        assert (note.by, note.text) == ("A. Reviewer", NOTE)
        assert note.line == "Added by A. Reviewer on {}.".format(when_text(note.at))
        assert _under(at, INV) == note_html(note)
        assert _markdown(at).count(note_html(note)) == 1
        # The other breaks have no note, and their boxes are as they were
        assert list(_notes(at)) == [INV]
        assert [a.value for a in _areas(at) if a.key != "p5_note_text_" + INV] == [""] * 6
        assert not [b for b in _add_buttons(at) if b.disabled]

    def test_a_resolved_break_shows_its_note_read_only(self, monkeypatch):
        at = _live(BreakClient(), monkeypatch)
        _add(at, INV, NOTE, name="A. Reviewer")
        note = _notes(at)[INV]
        _decide(at, INV)
        # Deciding a break keeps its note, shown under it in the Resolved
        # list, with no box and no Add note
        assert _notes(at) == {INV: note}
        (resolved,) = [e for e in at.tabs[1].expander if e.label.startswith("Resolved (")]
        assert note_html(note) in [m.value for m in resolved.markdown]
        assert _markdown(at).count(note_html(note)) == 1
        assert [a.key for a in _areas(at)] == [
            "p5_note_text_" + key for key in OPEN if key != INV]
        assert [b.key for b in _add_buttons(at)] == [
            "p5_add_note_" + key for key in OPEN if key != INV]
        # The Many-to-one suggestion confirmed on the page keeps it too
        next(b for b in at.button if (b.key or "").startswith("m2o_confirm_")).click().run()
        assert not at.exception
        assert _notes(at) == {INV: note}

    def test_line5_the_record_holds_the_notes_in_break_order(self, monkeypatch):
        at = _live(BreakClient(), monkeypatch)
        first_key, last_key = OPEN[0], OPEN[-1]
        # Added last break first, then replaced
        _add(at, last_key, "A first note.", name="A. Reviewer")
        first = _notes(at)[last_key]
        _add(at, first_key, "The bank's timing.")
        on_first = _notes(at)[first_key]
        _add(at, last_key, NOTE)
        on_last = _notes(at)[last_key]
        assert _under(at, last_key) == note_html(on_last)
        replaced = [dict({"break": last_key}, **first.record())]
        assert at.session_state["p5_notes_replaced"] == replaced
        # Held on the page until sign-off: no row before
        assert "recon_audit" not in at.session_state
        _sign(at)
        (row,) = _rows(at)
        assert row["status"] == "final"
        assert list(row["reviewer_notes"]) == [first_key, last_key]
        assert row["reviewer_notes"] == {first_key: on_first.record(),
                                         last_key: on_last.record()}
        assert row["reviewer_notes"][last_key] == {
            "text": NOTE, "by": "A. Reviewer", "at": on_last.at.isoformat(),
            "sha256": lineage.text_sha256(NOTE)}
        assert row["notes_replaced"] == replaced
        assert replaced[0]["break"] == last_key and replaced[0]["text"] == "A first note."
        assert row["signed_note_sha256"] == lineage.text_sha256(
            "{}: The bank's timing.\n{}: {}".format(first_key, last_key, NOTE))
        assert row["signed_text_sha256"] == at.session_state["p5_signed_for"]

    def test_line5_without_a_note_both_are_null(self, monkeypatch):
        at = _live(BreakClient(), monkeypatch)
        _sign(at)
        (row,) = _rows(at)
        assert row["status"] == "final"
        assert row["reviewer_notes"] is None and row["signed_note_sha256"] is None
        assert row["notes_replaced"] == []

    def test_line6_a_note_clears_nothing(self, monkeypatch):
        def run(with_note):
            at = _live(BreakClient(seeded=True), monkeypatch)
            if with_note:
                _add(at, INV, "This explains the 27.00 the figure check flags.",
                     name="A. Reviewer")
                _add(at, OTHER, "And this one.")
                assert list(_notes(at)) == [INV, OTHER]
            else:
                _name(at, "A. Reviewer")
            values = _markdown(at)
            shown = values[values.index("##### Sign-off"):], _boxes(values)
            _sign(at)
            (row,) = _rows(at)
            return (shown, row["acknowledged_flags"], row["acknowledged_at_sign_off"],
                    row["signed_text_sha256"])

        without, with_note = run(False), run(True)
        assert with_note == without
        assert without[1] == [SEEDED_FLAG] and without[2]

    def test_line7_the_pdf_holds_the_note_once_in_draft_and_final(self, monkeypatch,
                                                                  downloads):
        at = _live(BreakClient(), monkeypatch)
        draft = _pdf_text(downloads(at, "Download the DRAFT PDF"))
        assert _squeezed(NOTE_HEADING) not in _squeezed(draft)
        _add(at, INV, NOTE + "\nA second line.", name="Zo\u00eb \u674e")
        note = _notes(at)[INV]
        line = "Added by Zo\u00eb ? on {}.".format(when_text(note.at))

        def holds_it_once(pdf):
            # Compared without spaces: the table wraps the note in its cell
            pdf = _squeezed(pdf)
            for part in (NOTE_HEADING, note.text, line):
                assert pdf.count(_squeezed(part)) == 1, part
            # In INV-2214's row, under its explanation
            assert (pdf.index("INV-2214") < pdf.index(_squeezed(NOTE_HEADING))
                    < pdf.index(_squeezed(note.text)) < pdf.index(_squeezed(line)))

        draft = _pdf_text(downloads(at, "Download the DRAFT PDF"))
        assert "DRAFT: not signed off" in draft
        holds_it_once(draft)
        _sign(at)
        final = _pdf_text(downloads(at, "Download the FINAL PDF"))
        assert "FINAL" in final and "DRAFT: not signed off" not in final
        holds_it_once(final)

    def test_line8_after_signoff_the_notes_cannot_change(self, monkeypatch):
        at = _live(BreakClient(), monkeypatch)
        _add(at, INV, NOTE, name="A. Reviewer")
        note = _notes(at)[INV]
        _sign(at)
        # Read only: the note stands, every box to write one is gone, and
        # each Add note is disabled with the refusal as its caption
        assert _under(at, INV) == note_html(note)
        assert not _areas(at)
        assert [(b.key, b.disabled) for b in _add_buttons(at)] == [
            ("p5_add_note_" + key, True) for key in OPEN]
        assert _captions(at).count(NOTE_SIGNED_REFUSAL) == 7
        # And the rule refuses a press that lands anyway
        at.button(key="p5_add_note_" + INV).click().run()
        assert not at.exception
        assert _refusals(at) == [NOTE_SIGNED_REFUSAL]
        assert _notes(at)[INV] is note and list(_notes(at)) == [INV]
        (row,) = _rows(at)
        assert row["reviewer_notes"] == {INV: note.record()}
        assert row["notes_replaced"] == []

    def test_line8_a_signoff_reset_keeps_the_notes(self, monkeypatch):
        at = _live(BreakClient(), monkeypatch)
        _add(at, INV, NOTE, name="A. Reviewer")
        note = _notes(at)[INV]
        _sign(at)
        # A decision after sign-off: a new DRAFT, the note stands and can be
        # changed again
        next(b for b in at.button if (b.key or "").startswith("m2o_confirm_")).click().run()
        assert not at.exception
        assert "p5_signed_off" not in at.session_state
        assert _notes(at) == {INV: note}
        assert _under(at, INV) == note_html(note)
        assert not [b for b in _add_buttons(at) if b.disabled]
        assert NOTE_SIGNED_REFUSAL not in _captions(at)
        _sign(at)
        new, old = _rows(at)
        assert new["reviewer_notes"] == old["reviewer_notes"] == {INV: note.record()}

    def test_line9_new_tolerances_are_a_new_result_with_no_note(self, monkeypatch):
        at = _live(BreakClient(), monkeypatch)
        _add(at, INV, "A first note.", name="A. Reviewer")
        _add(at, INV, NOTE)
        at.number_input(key="tol_abs").set_value(0.03).run()
        assert not at.exception
        assert _notes(at) == {} and at.session_state["p5_notes_replaced"] == []
        assert LABEL in _markdown(at)
        assert not [v for v in _markdown(at) if "sc-review-note" in v]
        assert at.text_area(key="p5_note_text_" + INV).value == ""
        assert at.text_input(key="p5_reviewer").value == "A. Reviewer"
        assert "recon_audit" not in at.session_state

    def test_line9_a_new_set_of_drafts_is_a_new_result_with_no_note(self, monkeypatch):
        # The template's drafts, then Draft explanations
        at = _page(BreakClient(), monkeypatch)
        _add(at, INV, NOTE, name="A. Reviewer")
        assert list(_notes(at)) == [INV]
        at.button(key="btn_draft").click().run()
        assert not at.exception
        assert _notes(at) == {}
        assert at.text_area(key="p5_note_text_" + INV).value == ""
        # (Draft explanations ends its run with st.rerun, as before Step 11,
        # so the name box below it is emptied; noticed, not changed here)

    def test_line9_try_again_is_a_new_result_with_no_note(self, monkeypatch):
        failing = next(o for o in OUTCOMES if isinstance(o[1], BaseException))
        at = _live(fakes.RecordingClient(failing[1]), monkeypatch)
        assert at.session_state["p5_ai_failure"] == failing[2]
        _add(at, INV, NOTE, name="A. Reviewer")
        assert list(_notes(at)) == [INV]
        # Try again clears every draft: a new result, whose breaks have no
        # note
        at.button(key="btn_draft_retry").click().run()
        assert not at.exception
        assert _notes(at) == {}
        assert not [v for v in _markdown(at) if "sc-review-note" in v]
        assert at.text_area(key="p5_note_text_" + INV).value == ""

    def test_line9_try_again_on_a_signed_result_it_leaves_unchanged(self, monkeypatch,
                                                                   downloads):
        # Every draft the template's, signed, then Try again: the result is
        # the same, so the sign-off stands, and the notes signed with it
        failing = next(o for o in OUTCOMES if isinstance(o[1], BaseException))
        at = _live(fakes.RecordingClient(failing[1]), monkeypatch)
        _add(at, INV, NOTE, name="A. Reviewer")
        note = _notes(at)[INV]
        _sign(at)
        at.button(key="btn_draft_retry").click().run()
        assert not at.exception
        assert "p5_signed_off" in at.session_state
        assert _notes(at) == {INV: note}
        assert _under(at, INV) == note_html(note)
        final = _squeezed(_pdf_text(downloads(at, "Download the FINAL PDF")))
        assert final.count(_squeezed(NOTE)) == 1
        (row,) = _rows(at)
        assert row["reviewer_notes"] == {INV: note.record()}


class TestEverything:
    def test_no_key_prefix_in_this_file(self):
        prefix = "-".join(("sk", "ant"))
        assert prefix not in (ROOT / "tests" / "test_step11.py").read_text(encoding="utf-8")
