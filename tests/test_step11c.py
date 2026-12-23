"""Step 11c on Project 5: the fix round after the reviewer's verdict on Step
11 (records/step11/VERDICT_STEP11_23DEC.md, section 3), finding by finding.

S11-1: while a break's redraft waits, that break's decisions are locked,
with CHOOSE_FIRST under them; the other breaks can still be decided. S11-2:
the notes, the replaced notes, the drafts and the attempts are kept for each
reconciliation, so tolerances moved away and back bring them back; a new set
of drafts still starts with none. S11-3: the earlier-note flag, for a used
and for a waiting redraft once its note is replaced, on the page, in what
signing acknowledges and in the PDF; never for a first draft, a redraft
whose note stands, or a note put back word for word. S11-4: the PDF prints
a redraft used in full in its break's row, open or decided. S11-5: the
model is given the draft in the reply form the page reads, on the page and
in the live check. S11-7: a tab in a note becomes one space. S11-8: the live
check writes each line as its call ends.

The flag's words are written out here, not imported, so that each test
stands alone on a head without them. No test reaches the network or needs a
key: a fake client plays the model.
"""

import json

import pytest

from decimal import Decimal

from config import BANK_STATEMENT_FILE, CASH_BOOK_FILE, TOLERANCE_REL
from src.model_call import CallResult
from src.review_note import CHOOSE_FIRST, MAX_REDRAFTS, REDRAFT_LIMIT_REFUSAL
from src.step1_load import load
from src.step2_validate import validate
from src.step3_match import match
from src.step4_classify import classify
from src.step5_narrate import draft_from
from streamlit_app.lib import redraft
from tests import step9_fakes as fakes
from tests.test_pipeline import _pdf_text, downloads  # noqa: F401  (a fixture)
from tests.test_step9 import (  # noqa: F401  (the stand-in key fixture)
    CALLS, KEY_PREFIX, OUTCOMES, ROOT, _git_says, _live_check, _page, _sign,
    _stand_in_key_accepted,
)
from tests.test_step11 import (
    FIRST, FIRST_EXPLANATION, FROM_THE_NOTE, INV, NOTE, OPEN, OTHER, REDRAFT,
    UNATTRIBUTED, NoteClient, _add, _captions, _chain, _decide, _keep, _markdown,
    _narrative, _narratives, _notes, _redraft, _rows, _squeezed, _text, _use, _warnings,
    _with,
)

EARLIER_NOTE_FLAG = ("The text was redrafted with an earlier note, since replaced. The "
                     "note shown is not the one it used.")
FLAG_RECORD = {"kind": "earlier_note", "text": "", "figure": None,
               "reason": EARLIER_NOTE_FLAG}
REPLACED = "Disregard: the supplier has not replied yet."
FIRST_FOLLOW_UP = "Agree the entry with its source document."
# The tolerance boxes, each moved away from its default and back. The last
# changes the set of breaks: at 80.00, INV-2214's difference of 72.00 is
# within tolerance, so its break goes while the tolerance is away
AWAY = [("tol_abs", 0.03), ("tol_rel_pct", 0.5), ("tol_abs", 80.0)]


def _boxes(at):
    """Every "Figures and words to check" box on the live tab, in order."""
    return [v for v in _markdown(at) if "sc-figure-check" in v]


def _flagged(at):
    """How many of those boxes carry the earlier-note flag."""
    return sum(EARLIER_NOTE_FLAG in box for box in _boxes(at))


def _waiting_box(at):
    values = _markdown(at)
    start = values.index("**Redraft {}**".format(redraft.waiting(_chain(at))["n"] - 1))
    return values[start + 3]


def _final(at, downloads):  # noqa: F811
    return _squeezed(_pdf_text(downloads(at, "Download the FINAL PDF")))


def _away_and_back(at, key, value):
    """Moves one tolerance box to value, then back to where it was."""
    box = at.number_input(key=key)
    was = box.value
    box.set_value(value).run()
    assert not at.exception, at.exception
    assert at.number_input(key=key).value == value
    at.number_input(key=key).set_value(was).run()
    assert not at.exception, at.exception


def _the_draft(request):
    """Exactly what stands between <draft> and </draft> in a redraft's
    request, read by the page's own parser."""
    user = request["messages"][0]["content"]
    inside = user.split("<draft>\n", 1)[1].split("\n</draft>", 1)[0]
    new = draft_from(CallResult(model="m", effort="e", text=inside))
    return {"explanation": new.explanation, "follow_up": new.follow_up}


def _decisions(at, key):
    """A break's decision controls as the page draws them at first: the
    Resolution choice, the timing reason and Accept as timing."""
    return [at.radio(key="action_" + key), at.selectbox(key="timing_pre_" + key),
            at.button(key="apply_t_" + key)]


def _decided_by_its_button(at, key):
    """Presses the break's Accept as timing, as the reviewer would, and
    returns whether the break is then decided. The page ends that run with
    st.rerun, and AppTest then keeps the decided card's widgets in its tree,
    though the page no longer draws them (a browser drops them); a later
    run of the same AppTest can trip on them. So a test that goes on to sign
    decides the break as the other page tests do (test_step11's _decide)."""
    at.button(key="apply_t_" + key).click().run()
    assert not at.exception, at.exception
    return key in at.session_state["p5_resolutions"]


class Test11cS1TheDecisionsWait:
    def test_a_waiting_redraft_locks_its_break_decisions_only(self, monkeypatch):
        at, client = _with(monkeypatch, REDRAFT)
        _add(at, INV, NOTE, name="A. Reviewer")
        assert not any(c.disabled for c in _decisions(at, INV))
        _redraft(at)
        assert redraft.waiting(_chain(at)) is not None
        # The break's decisions are locked, with the line under them; another
        # break's are not
        assert all(c.disabled for c in _decisions(at, INV))
        assert not any(c.disabled for c in _decisions(at, OTHER))
        assert _captions(at).count(CHOOSE_FIRST) == 2
        # A press that lands anyway decides nothing
        assert not _decided_by_its_button(at, INV)
        assert at.button(key="p5_use_redraft_" + INV).label == redraft.USE
        # Choose: the decisions are free again, and the break is decided
        _use(at)
        assert not any(c.disabled for c in _decisions(at, INV))
        assert CHOOSE_FIRST not in _captions(at)
        assert _decided_by_its_button(at, INV)

    def test_another_break_can_be_decided_while_one_waits(self, monkeypatch):
        at, client = _with(monkeypatch, REDRAFT)
        _add(at, INV, NOTE, name="A. Reviewer")
        _redraft(at)
        assert all(c.disabled for c in _decisions(at, INV))
        assert _decided_by_its_button(at, OTHER)
        assert INV not in at.session_state["p5_resolutions"]
        assert redraft.waiting(_chain(at)) is not None

    def test_choose_then_decide_the_break_and_sign(self, monkeypatch):
        at, client = _with(monkeypatch, REDRAFT)
        _add(at, INV, NOTE, name="A. Reviewer")
        _redraft(at)
        assert at.button(key="apply_t_" + INV).disabled
        assert at.button(key="btn_signoff").disabled
        _use(at)
        assert not at.button(key="apply_t_" + INV).disabled
        _decide(at, INV)
        assert not at.button(key="btn_signoff").disabled
        _sign(at)
        (row,) = _rows(at)
        assert row["resolutions"] == 1
        assert row["signed_draft"][INV] == 2 and len(row["drafts"][INV]) == 2


class Test11cS2AwayAndBack:
    @pytest.mark.parametrize("key,value", AWAY)
    def test_away_and_back_leaves_everything_as_it_was(self, monkeypatch, key, value):
        again = dict(REDRAFT, follow_up="Correct the cash book entry.")
        at, client = _with(monkeypatch, REDRAFT, again)
        _add(at, INV, "A first note.", name="A. Reviewer")
        _add(at, INV, NOTE)
        _add(at, OTHER, "The bank's timing.")
        _redraft(at)
        _use(at)
        _redraft(at)
        notes = dict(_notes(at))
        replaced = list(at.session_state["p5_notes_replaced"])
        chain = [dict(entry) for entry in _chain(at)]
        shown = _narratives(at)
        waiting = _waiting_box(at)
        assert len(replaced) == 1 and len(chain) == 3
        assert shown[OPEN.index(INV)] == _narrative(REDRAFT["explanation"])
        _away_and_back(at, key, value)
        # The note, the current text, the drafts and the attempts, exactly
        assert _notes(at) == notes
        assert at.session_state["p5_notes_replaced"] == replaced
        assert [dict(entry) for entry in _chain(at)] == chain
        assert _narratives(at) == shown
        assert _waiting_box(at) == waiting
        assert redraft.attempts(_chain(at)) == 2
        # The signed record holds every draft and every note
        _keep(at)
        _sign(at)
        (row,) = _rows(at)
        assert row["reviewer_notes"] == {k: n.record() for k, n in notes.items()}
        assert row["notes_replaced"] == replaced
        assert [d["text"] for d in row["drafts"][INV]] == [
            FIRST, _text(REDRAFT), _text(again)]
        assert row["signed_draft"][INV] == 2

    def test_a_tolerance_that_changes_the_breaks_and_back(self, monkeypatch):
        def keys(tol_abs):
            state = classify(match(validate(load(str(BANK_STATEMENT_FILE),
                                                 str(CASH_BOOK_FILE))),
                                   tolerance=Decimal(tol_abs), tolerance_rel=TOLERANCE_REL))
            return [b.stable_break_key for b in state.breaks]

        # The set of breaks at 80.00 is another: INV-2214's break is not in it
        assert INV in keys("0.02") and INV not in keys("80.00")
        assert [k for k in keys("80.00") if k not in keys("0.02")] == []
        at, client = _with(monkeypatch, REDRAFT)
        _add(at, INV, NOTE, name="A. Reviewer")
        _add(at, OTHER, "The bank's timing.")
        _redraft(at)
        notes, chain = dict(_notes(at)), [dict(entry) for entry in _chain(at)]
        shown, waiting = _narratives(at), _waiting_box(at)
        calls = len(client.requests)
        at.number_input(key="tol_abs").set_value(80.0).run()
        assert not at.exception, at.exception
        # Another reconciliation: none of the notes, and no INV-2214 to redraft
        assert _notes(at) == {}
        assert "p5_redraft_" + INV not in {b.key for b in at.button}
        assert len(_narratives(at)) < len(shown)
        at.number_input(key="tol_abs").set_value(0.02).run()
        assert not at.exception, at.exception
        assert _notes(at) == notes
        assert [dict(entry) for entry in _chain(at)] == chain
        assert _narratives(at) == shown and _waiting_box(at) == waiting
        # The redraft still waits, so Sign off is still refused; no call made
        assert at.button(key="btn_signoff").disabled
        assert len(client.requests) == calls

    def test_a_fourth_attempt_is_still_refused_after_away_and_back(self, monkeypatch):
        at, client = _with(monkeypatch, REDRAFT, UNATTRIBUTED, FROM_THE_NOTE)
        _add(at, INV, NOTE, name="A. Reviewer")
        for _ in range(MAX_REDRAFTS):
            _redraft(at)
            _keep(at)
        assert at.button(key="p5_redraft_" + INV).disabled
        calls = len(client.requests)
        _away_and_back(at, *AWAY[0])
        assert redraft.attempts(_chain(at)) == MAX_REDRAFTS
        assert at.button(key="p5_redraft_" + INV).disabled
        assert REDRAFT_LIMIT_REFUSAL in _captions(at)
        _redraft(at)
        assert REDRAFT_LIMIT_REFUSAL in _warnings(at)
        assert len(client.requests) == calls

    def test_a_new_set_of_drafts_still_starts_with_none(self, monkeypatch):
        # A note on the template's drafts, then Draft explanations: the new
        # set has no note, and away and back does not bring the old one
        at = _page(NoteClient(), monkeypatch)
        _add(at, INV, NOTE, name="A. Reviewer")
        at.button(key="btn_draft").click().run()
        assert not at.exception
        assert _notes(at) == {}
        _away_and_back(at, *AWAY[0])
        assert _notes(at) == {}

    def test_try_again_still_starts_with_none(self, monkeypatch):
        # A note before any drafts; drafts that fail; Try again: the drafts
        # it clears are a set of their own, not the one before any was made
        failing = next(o for o in OUTCOMES if isinstance(o[1], BaseException))
        at = _page(fakes.RecordingClient(failing[1]), monkeypatch)
        _add(at, INV, NOTE, name="A. Reviewer")
        at.button(key="btn_draft").click().run()
        assert _notes(at) == {}
        at.button(key="btn_draft_retry").click().run()
        assert not at.exception
        assert _notes(at) == {}


class Test11cS3TheEarlierNoteFlag:
    def test_a_used_redraft_whose_note_is_replaced(self, monkeypatch, downloads):  # noqa: F811
        at, _ = _with(monkeypatch, REDRAFT)
        _add(at, INV, NOTE, name="A. Reviewer")
        _redraft(at)
        _use(at)
        assert _flagged(at) == 0
        _add(at, INV, REPLACED)
        # The break's box and the Sign-off section's
        assert _flagged(at) == 2
        _sign(at)
        (row,) = _rows(at)
        assert FLAG_RECORD in row["acknowledged_flags"]
        assert _final(at, downloads).count(_squeezed(EARLIER_NOTE_FLAG)) == 1

    def test_a_waiting_redraft_whose_note_is_replaced(self, monkeypatch, downloads):  # noqa: F811
        at, _ = _with(monkeypatch, REDRAFT)
        _add(at, INV, NOTE, name="A. Reviewer")
        _redraft(at)
        assert EARLIER_NOTE_FLAG not in _waiting_box(at)
        _add(at, INV, REPLACED)
        assert EARLIER_NOTE_FLAG in _waiting_box(at)
        assert _flagged(at) == 1
        _use(at)
        _sign(at)
        (row,) = _rows(at)
        assert FLAG_RECORD in row["acknowledged_flags"]
        assert _final(at, downloads).count(_squeezed(EARLIER_NOTE_FLAG)) == 1

    def test_not_while_its_note_stands_nor_once_it_is_put_back(self, monkeypatch,
                                                              downloads):  # noqa: F811
        at, _ = _with(monkeypatch, REDRAFT)
        _add(at, INV, NOTE, name="A. Reviewer")
        _redraft(at)
        _use(at)
        _add(at, INV, REPLACED)
        assert _flagged(at) == 2
        _add(at, INV, NOTE)
        assert _flagged(at) == 0
        _sign(at)
        (row,) = _rows(at)
        assert FLAG_RECORD not in row["acknowledged_flags"]
        assert _squeezed(EARLIER_NOTE_FLAG) not in _final(at, downloads)

    def test_line6_with_a_first_draft_a_note_changes_nothing_in_the_box(self, monkeypatch):
        at, _ = _with(monkeypatch)
        boxes = _boxes(at)
        _add(at, INV, NOTE, name="A. Reviewer")
        assert _boxes(at) == boxes
        _add(at, INV, REPLACED)
        assert _boxes(at) == boxes
        assert _flagged(at) == 0


class Test11cS4TheRowPrintsTheRedraft:
    def test_an_open_break(self, monkeypatch, downloads):  # noqa: F811
        at, _ = _with(monkeypatch, REDRAFT)
        _add(at, INV, NOTE, name="A. Reviewer")
        _redraft(at)
        _use(at)
        _sign(at)
        final = _final(at, downloads)
        assert final.count(_squeezed(REDRAFT["explanation"])) == 1
        assert final.count(_squeezed("Suggested follow-up: " + REDRAFT["follow_up"])) == 1

    def test_a_decided_break(self, monkeypatch, downloads):  # noqa: F811
        at, _ = _with(monkeypatch, REDRAFT)
        _add(at, INV, NOTE, name="A. Reviewer")
        _redraft(at)
        _use(at)
        _decide(at, INV)
        _sign(at)
        (row,) = _rows(at)
        assert row["resolutions"] == 1 and row["signed_draft"][INV] == 2
        final = _final(at, downloads)
        assert final.count(_squeezed(REDRAFT["explanation"])) == 1
        assert final.count(_squeezed("Suggested follow-up: " + REDRAFT["follow_up"])) == 1

    def test_with_no_redraft_the_rows_print_as_before(self, monkeypatch, downloads):  # noqa: F811
        # A decided break prints its decision, an open one Open and its
        # explanation, and no row its follow-up, as at 64447d7
        at, _ = _with(monkeypatch)
        _add(at, INV, NOTE, name="A. Reviewer")
        _decide(at, INV)
        _sign(at)
        final = _final(at, downloads)
        assert _squeezed(FIRST_EXPLANATION) not in final
        assert "Suggestedfollow-up" not in final
        assert final.count(_squeezed("most likely a timing or keying difference")) == 7


class Test11cS5TheDraftInTheRequest:
    def test_on_the_page_a_first_draft_and_a_used_redraft(self, monkeypatch):
        at, client = _with(monkeypatch, REDRAFT, UNATTRIBUTED)
        _add(at, INV, NOTE, name="A. Reviewer")
        _redraft(at)
        assert _the_draft(client.requests[-1]) == {
            "explanation": FIRST_EXPLANATION, "follow_up": FIRST_FOLLOW_UP}
        _use(at)
        _redraft(at)
        assert _the_draft(client.requests[-1]) == REDRAFT
        # The record keeps the text as signed
        assert _chain(at)[2]["parent_sha256"] == _chain(at)[1]["text_sha256"]
        assert _chain(at)[1]["text"] == _text(REDRAFT)

    def test_in_the_live_check(self, tmp_path, monkeypatch):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        check = _live_check()
        monkeypatch.setattr(check, "_git", _git_says())
        client = NoteClient(REDRAFT)
        monkeypatch.setattr(check, "build_client", lambda: client)
        out = tmp_path / "results.jsonl"
        assert check.main(["--expect-head", "1" * 40, "--out", str(out)]) == 0
        lines = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
        assert _the_draft(client.requests[-1]) == lines[0]["text"] == {
            "explanation": FIRST_EXPLANATION, "follow_up": FIRST_FOLLOW_UP}


class Test11cS7ATab:
    def test_a_tab_pasted_into_the_note_is_one_space(self, monkeypatch):
        at, _ = _with(monkeypatch)
        _add(at, INV, "Q3\tbudget\t120 is the figure.", name="A. Reviewer")
        assert _notes(at)[INV].text == "Q3 budget 120 is the figure."


class Test11cS8TheLiveCheck:
    def test_a_crash_on_the_last_call_leaves_the_earlier_lines(self, tmp_path,
                                                               monkeypatch):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        check = _live_check()
        monkeypatch.setattr(check, "_git", _git_says())
        client = NoteClient(RuntimeError("unexpected"))
        monkeypatch.setattr(check, "build_client", lambda: client)
        out = tmp_path / "results.jsonl"
        with pytest.raises(RuntimeError, match="unexpected"):
            check.main(["--expect-head", "1" * 40, "--out", str(out)])
        assert len(client.requests) == 9
        raw = out.read_text(encoding="utf-8")
        lines = [json.loads(line) for line in raw.splitlines()]
        assert [line["call"] for line in lines] == CALLS
        assert raw.count(KEY_PREFIX) == 0


class Test11cDocs:
    def test_the_readme_says_what_changed(self):
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        for words in ("Step 11c", "kept for each reconciliation",
                      "away and back bring them back",
                      "even a move that changes the set of breaks",
                      "a new set of drafts still starts with none",
                      "that break's decisions are locked", '"' + CHOOSE_FIRST + '"',
                      "prints it in full in its row of the PDF",
                      '`{"explanation": ..., "follow_up": ...}`',
                      '"' + EARLIER_NOTE_FLAG + '"', "put back word for word",
                      "A tab in a note becomes one space",
                      "writes each call's line as soon as the call ends"):
            assert words in readme, words

    def test_how_its_built_says_what_changed(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(ROOT / "streamlit_app" / "views" / "4_How_Its_Built.py"),
                               default_timeout=60).run()
        assert not at.exception
        text = " ".join(" ".join(m.value for m in at.markdown).split())
        for words in ("kept for each reconciliation",
                      "even a move that changes which breaks there are",
                      "that break cannot be decided",
                      "in the reply form the app reads", "prints a redraft used in full",
                      "redrafted with an earlier note", "put back word for word"):
            assert words in text, words
