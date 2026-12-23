"""Step 9: the P7 engineering kit on Project 5, line by line.

9a  the model, claude-sonnet-5-5: one function makes every model call, the
    request it sends, and every reply kind on both call paths (narrate(),
    and the Reconciliation page's Draft explanations, which calls it); the
    command line drafts from the templates and calls no model;
9b  the figure check (src/checks.py, P7's, byte for byte) on each break's
    explanation and follow-up: the template drafts' flags (none), the
    seeded error, the box on the page and on the command line, the PDF, the
    audit line and the sign-off record;
9c  hash lineage: one hash of an input file, the input files in the audit,
    the outputs and the sign-off record;
9d  the lock files and CI (the network guard and the count are in
    test_guard.py and test_counts.py);
9e  the README and the How it's built page;
9g  the live check's text and seconds, and the words that were no longer
    true;
9h  the cost and time sentence built from the measured run, the sides'
    short names, and money figures also registered as the prompt writes
    them;
and the owner's live check (scripts/live_check.py), run with fakes only.

No test reaches the network or needs a key: a fake client plays the model.
"""

import ast
import json
import re
import shutil
from pathlib import Path

import anthropic
import pytest

from tests import step9_fakes as fakes
from tests.test_pipeline import _pdf_text, downloads  # noqa: F401  (a fixture)

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "streamlit_app"
RECON_PAGE = APP_DIR / "views" / "2_Reconciliation.py"

INPUTS = {
    "data/bank_statement.csv":
        "0fb51bf04ad0bb43da5fe224c7e760f22c6465801a12307b4df31a1809a9edb0",
    "data/cash_book.csv":
        "5d62d607df798308a2425244f4ad19a0003d5b1de551ef661d80b38eaf1c382a",
}
CHECKS_SHA256 = "cf4b2daa5505a420fd572e3c0780b1545396509b94f126d0f49a1d37d5428aba"
TEST_CHECKS_SHA256 = "b6d23f166d3c8120b3de365640bc412cc61d6a6682060ae6772c47f26b167adb"
HASHING_SHA256 = "c76f79d0ee93bb35e532085153c91cf52811dc79ac313d3a1a13748da907b9dd"

# The template drafts' flags, exactly (the brief's 9b.8): none, on any of
# the 8 breaks
EXAMPLE_FLAGS = []

# A model draft with no figure in it, for every reply kind: the same reply
# answers every break, so it names none of them
DRAFT = {"explanation": "The two sides record this item differently, most likely "
                        "a timing or keying difference.",
         "follow_up": "Agree the entry with its source document and correct the "
                      "side that is wrong."}
TEXT = json.dumps(DRAFT)
FIRST, SECOND = TEXT[:40], TEXT[40:]
OUTCOMES = fakes.every_outcome(TEXT, FIRST, SECOND)
IDS = [name for name, *_ in OUTCOMES]
REQUEST_KEYS = {"model", "max_tokens", "messages", "output_config", "system"}
SEEDED_REASON = "'27.00' matches no figure for difference."
SEEDED_FLAG = {"kind": "numeric", "text": "27.00", "figure": "difference",
               "reason": SEEDED_REASON}


class BreakClient:
    """Plays the model break by break: a draft that quotes the break's own
    difference, as its prompt gives it. With seeded set, the draft for
    INV-2214 says 27.00 instead of 72.00 (the brief's 9b.9)."""

    def __init__(self, seeded=False):
        self.messages = self
        self.requests = []
        self.seeded = seeded

    def create(self, **kwargs):
        self.requests.append(kwargs)
        prompt = kwargs["messages"][0]["content"]
        difference = re.search(r"Difference \(A - B\): (\S+)", prompt).group(1)
        if self.seeded and "INV-2214" in prompt:
            difference = "27.00"
        return fakes.reply([fakes.text_block(json.dumps({
            "explanation": "The two sides show a difference of {}, most likely a "
                           "timing or keying difference.".format(difference),
            "follow_up": "Agree the entry with its source document."}))])


@pytest.fixture(autouse=True)
def _stand_in_key_accepted(monkeypatch):
    """The key gate takes the stand-in key as complete; every other key is
    judged by its real check."""
    from streamlit_app.lib import claude_client, key_gate
    real = claude_client.looks_like_anthropic_key
    monkeypatch.setattr(key_gate, "looks_like_anthropic_key", lambda key: (
        (key or "").strip().startswith(fakes.STAND_IN_KEY) or real(key)))


@pytest.fixture
def checked(monkeypatch):
    """Every draft the figure check reads while the test runs, as
    (explanation, follow-up, who wrote it)."""
    import src.figures
    calls = []
    real = src.figures.check_draft

    def check_draft(draft, brk, side_a_label, side_b_label):
        calls.append((draft.explanation, draft.follow_up, draft.source))
        return real(draft, brk, side_a_label, side_b_label)

    monkeypatch.setattr(src.figures, "check_draft", check_draft)
    return calls


def _sample():
    """The sample, loaded and classified at the default tolerances, as the
    page's worked example and Reconcile give it."""
    from config import BANK_STATEMENT_FILE, CASH_BOOK_FILE, TOLERANCE_ABS, TOLERANCE_REL
    from src.step1_load import load
    from src.step2_validate import validate
    from src.step3_match import match
    from src.step4_classify import classify
    state = load(str(BANK_STATEMENT_FILE), str(CASH_BOOK_FILE))
    return classify(match(validate(state), tolerance=TOLERANCE_ABS,
                          tolerance_rel=TOLERANCE_REL))


def _inv_2214(state):
    (brk,) = [b for b in state.breaks if "INV-2214" in
              [r.reference for r in b.side_a_records + b.side_b_records]]
    return brk


def _flags(draft, brk, state):
    from src import figures
    return [(f.kind, f.text, f.figure) for f in figures.check_draft(
        draft, brk, state.side_a_label, state.side_b_label)]


def _seeded_state():
    """The sample with every break drafted by BreakClient, seeded."""
    from src.step5_narrate import narrate
    return narrate(_sample(), BreakClient(seeded=True))


def _page(client, monkeypatch):
    """The Reconciliation page with the fake client behind the key gate, the
    stand-in key entered and Reconcile clicked."""
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(anthropic, "Anthropic", lambda api_key=None, **kwargs: client)
    at = AppTest.from_file(str(RECON_PAGE), default_timeout=180).run()
    at.sidebar.text_input(key="byo_api_key").input(fakes.STAND_IN_KEY).run()
    at.button(key="btn_reconcile").click().run()
    assert not at.exception, at.exception
    return at


def _live(client, monkeypatch):
    """The page with Draft explanations clicked."""
    at = _page(client, monkeypatch)
    at.button(key="btn_draft").click().run()
    assert not at.exception, at.exception
    return at


def _boxes(values):
    return [v for v in values if "Figures and words to check" in v]


def _sign(at, name="A. Reviewer"):
    at.text_input(key="p5_reviewer").input(name).run()
    at.text_input(key="p5_sign").input("SIGN").run()
    at.button(key="btn_signoff").click().run()
    assert not at.exception


def _flat(text):
    return "".join(text.split())


# =============================================================================
# 9a: the model
# =============================================================================

class Test9aTheModel:
    def test_line1_the_model_block(self):
        import config
        assert (config.MODEL, config.EFFORT, config.MAX_TOKENS) == (
            "claude-sonnet-5-5", "medium", 16000)

    def test_line2_no_file_names_a_model_but_config(self):
        named = re.compile(r"claude-(?:sonnet|opus|haiku)|\b(?:Sonnet|Opus|Haiku)\s+\d",
                           re.IGNORECASE)
        places = [ROOT / "main.py"] + [
            path for folder in ("src", "streamlit_app", "scripts")
            for path in sorted((ROOT / folder).rglob("*")) if path.is_file()]
        found = []
        for path in places:
            rel = path.relative_to(ROOT).as_posix()
            if "__pycache__" in rel or not path.exists():
                continue
            if named.search(path.read_text(encoding="utf-8", errors="replace")):
                found.append(rel)
        assert found == []
        # P5 keeps no stored model text: its drafts without a key are templates
        assert not (ROOT / "review.py").exists()

    def test_line3_one_place_calls_the_model(self):
        skip = {".git", "tests", "__pycache__", "venv", ".venv", "output", "generated"}
        found = []
        for path in ROOT.rglob("*"):
            if not path.is_file() or skip & set(path.relative_to(ROOT).parts):
                continue
            if path.suffix not in (".py", ".md", ".txt", ".toml", ".yml", ".yaml", ".cfg"):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            found += [path.relative_to(ROOT).as_posix()] * text.count("messages.create")
        assert found == ["src/model_call.py"]

    def test_the_command_line_calls_no_model(self):
        # main.py drafts from the templates: narrate() is given no client
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        assert "state = narrate(state)\n" in source
        assert "client" not in source and "anthropic" not in source

    @staticmethod
    def _request_is_the_kit(request):
        from src.step5_narrate import SYSTEM_PROMPT
        assert set(request) == REQUEST_KEYS
        assert request["model"] == "claude-sonnet-5-5"
        assert request["max_tokens"] == 16000
        assert request["output_config"] == {"effort": "medium"}
        assert request["system"] == SYSTEM_PROMPT
        assert not {"temperature", "top_p", "top_k", "thinking"} & set(request)
        assert [m["role"] for m in request["messages"]] == ["user"]

    def test_line4_the_request_from_narrate(self):
        from src.step5_narrate import _build_ai_prompt, narrate
        client = BreakClient()
        state = narrate(_sample(), client)
        assert len(client.requests) == len(state.breaks) == 8
        for brk, request in zip(state.breaks, client.requests):
            self._request_is_the_kit(request)
            assert request["messages"][0]["content"] == _build_ai_prompt(
                brk, state.side_a_label, state.side_b_label)

    def test_line4_the_request_on_the_page(self, monkeypatch):
        client = BreakClient()
        _live(client, monkeypatch)
        assert len(client.requests) == 8
        for request in client.requests:
            self._request_is_the_kit(request)

    @pytest.mark.parametrize("name, outcome, code, shown", OUTCOMES, ids=IDS)
    def test_line5_every_outcome_through_narrate(self, checked, name, outcome, code,
                                                 shown):
        from src import figures
        from src.step5_narrate import _templated_draft, narrate
        state = narrate(_sample(), fakes.RecordingClient(outcome))
        drafts = [state.drafts[b.stable_break_key] for b in state.breaks]
        flags = figures.check_drafts(state)
        if code is None:
            assert state.narration_failure == ""
            assert {(d.explanation, d.follow_up, d.source, d.model) for d in drafts} == {
                (DRAFT["explanation"], DRAFT["follow_up"], "model", fakes.SERVED)}
            assert set(checked) == {(DRAFT["explanation"], DRAFT["follow_up"], "model")}
            assert figures.all_flags(flags) == []
        else:
            # The code is recorded; every draft is the template's, labelled,
            # and the check reads only the templates' text
            assert state.narration_failure == code
            assert drafts == [_templated_draft(b, state.side_a_label, state.side_b_label)
                              for b in state.breaks]
            assert {source for _, _, source in checked} == {"template"}
            assert not [c for c in checked if DRAFT["explanation"] in c[0]]

    @pytest.mark.parametrize("name, outcome, code, shown", OUTCOMES, ids=IDS)
    def test_line5_every_outcome_on_the_page(self, monkeypatch, checked, name, outcome,
                                             code, shown):
        from streamlit_app.lib.errors import model_failure_message
        at = _live(fakes.RecordingClient(outcome), monkeypatch)
        drafts = at.session_state["p5_ai_drafts"].values()
        live = [m.value for m in at.tabs[1].markdown]
        assert not at.error
        if code is None:
            assert "AI explanations drafted for all 8 breaks." in [
                s.value for s in at.success]
            assert not at.warning
            assert {(d.explanation, d.source) for d in drafts} == {
                (DRAFT["explanation"], "model")}
            assert {c for c in checked if c[2] == "model"} == {
                (DRAFT["explanation"], DRAFT["follow_up"], "model")}
        else:
            # One plain line; nothing of the reply is shown, every draft is
            # the template's, and the check never reads a text that does
            # not exist
            assert [w.value for w in at.warning] == [model_failure_message(code)]
            assert "Traceback" not in at.warning[0].value
            assert {d.source for d in drafts} == {"template"}
            assert not [v for v in live if "two sides record this item" in v]
            assert {source for _, _, source in checked} == {"template"}
        assert at.session_state["p5_ai_failure"] == ("" if code is None else code)

    def test_line5_each_code_has_one_plain_message(self):
        from streamlit_app.lib.errors import MODEL_FAILURE_MESSAGES
        for code in ("model_refused", "reply_cut_off", "unreadable_reply"):
            message = MODEL_FAILURE_MESSAGES[code]
            assert message and "{" not in message and "Traceback" not in message

    def test_a_reply_that_is_not_the_json_asked_for(self, checked):
        from src.step5_narrate import narrate
        state = narrate(_sample(), fakes.RecordingClient(
            fakes.reply([fakes.text_block("The difference of 72.00 is a keying error.")])))
        assert state.narration_failure == "unreadable_reply"
        assert {d.source for d in state.drafts.values()} == {"template"}
        assert not [c for c in checked if "keying error" in c[0]]

    def test_line6_the_app_makes_no_cost_estimate(self):
        # P5 makes no cost estimate for a run. Since Step 9h its rates are in
        # config.py, and only lib/cost.py reads them, to build the cost
        # sentence from the measured run (LIVE_CHECK)
        for path in APP_DIR.rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            assert "estimate_cost" not in source, path
            if path != APP_DIR / "lib" / "cost.py":
                assert "MODEL_RATES" not in source, path


# =============================================================================
# 9b: the figure check
# =============================================================================

class Test9bTheCheck:
    def test_line7_the_check_is_p7s_byte_for_byte(self):
        from src.hashing import file_sha256
        assert file_sha256(ROOT / "src" / "checks.py") == CHECKS_SHA256
        assert file_sha256(ROOT / "tests" / "test_checks.py") == TEST_CHECKS_SHA256

    def test_line8_the_template_drafts_flags(self):
        from src.step5_narrate import _templated_draft
        state = _sample()
        assert len(state.breaks) == 8
        found = [flag for brk in state.breaks for flag in _flags(
            _templated_draft(brk, state.side_a_label, state.side_b_label), brk, state)]
        assert found == EXAMPLE_FLAGS

    def test_line9_the_seeded_error_is_flagged(self):
        from src.state import Draft
        state = _sample()
        brk = _inv_2214(state)
        right = Draft("The cash book shows a difference of 72.00 against the bank.",
                      "Agree the invoice amount with the customer.", "model")
        seeded = Draft(right.explanation.replace("72.00", "27.00"), right.follow_up,
                       "model")
        assert _flags(right, brk, state) == []
        assert _flags(seeded, brk, state) == [("numeric", "27.00", "difference")]

    def test_line9_the_follow_up_is_checked_too(self):
        from src.state import Draft
        state = _sample()
        brk = _inv_2214(state)
        draft = Draft("A keying difference.", "Post a correction of 27.00.", "model")
        assert [text for _, text, _ in _flags(draft, brk, state)] == ["27.00"]

    def test_line10_the_box_on_the_worked_example(self):
        from streamlit.testing.v1 import AppTest
        from streamlit_app.lib.figure_box import figure_box_html
        at = AppTest.from_file(str(RECON_PAGE), default_timeout=180).run()
        assert not at.exception
        values = [m.value for m in at.tabs[0].markdown]
        boxes = _boxes(values)
        assert boxes == [figure_box_html([])] * 8
        assert "The figure check found nothing to flag." in boxes[0]
        # Under each draft's text
        narratives = [i for i, v in enumerate(values) if 'class="sc-narrative"' in v]
        assert [values[i + 1] for i in narratives] == boxes

    def test_line10_live_run_box_audit_and_signoff(self, monkeypatch, downloads):
        from src import figures
        from streamlit_app.lib.figure_box import figure_box_html
        at = _live(BreakClient(seeded=True), monkeypatch)
        live = [m.value for m in at.tabs[1].markdown]
        (flag,) = [f for flags in figures.check_drafts(_seeded_state()).values()
                   for f in flags]
        # Under the INV-2214 draft, and in the sign-off's summary
        assert live.count(figure_box_html([flag])) == 2
        # Under each open break's draft (a many-to-one suggestion shows its
        # pairing, not a draft) and in the sign-off
        assert len(_boxes(live)) == 8
        _sign(at)
        (row,) = at.session_state["recon_audit"]
        assert row["acknowledged_flags"] == [SEEDED_FLAG]
        # The PDF's audit section is the audit record; its figure check
        # section lists the flag
        final = _flat(_pdf_text(downloads(at, "Download the FINAL PDF")))
        assert _flat(figures.BOX_TITLE) in final and _flat(SEEDED_REASON) in final

    def test_line10_the_audit_line(self, tmp_path):
        from src.step7_record import record
        record(_seeded_state(), output_dir=tmp_path)
        (line,) = [json.loads(x) for x in
                   (tmp_path / "audit_log.jsonl").read_text(encoding="utf-8").splitlines()]
        assert line["figure_check"] == [SEEDED_FLAG]
        assert line["checks_sha256"] == CHECKS_SHA256
        assert line["model"] == fakes.SERVED and line["effort"] == "medium"
        (inv,) = [b for b in line["breaks"] if b["figure_check"]]
        assert inv["figure_check"] == [SEEDED_FLAG] and inv["drafted_by"] == fakes.SERVED

    def test_line10_template_drafts_on_the_audit_line(self, tmp_path):
        from src.step5_narrate import narrate
        from src.step7_record import record
        record(narrate(_sample()), output_dir=tmp_path)
        (line,) = [json.loads(x) for x in
                   (tmp_path / "audit_log.jsonl").read_text(encoding="utf-8").splitlines()]
        assert line["figure_check"] == [] and line["checks_sha256"] == CHECKS_SHA256
        assert line["model"] is None and line["effort"] is None
        assert {b["drafted_by"] for b in line["breaks"]} == {"template"}

    def test_line10_the_command_line_box(self, monkeypatch, capsys):
        import main
        from src.state import Draft
        state = _sample()
        brk = _inv_2214(state)

        class _Stop(Exception):
            pass

        def _no_input(prompt=""):
            raise _Stop

        monkeypatch.setattr("builtins.input", _no_input)
        drafts = {brk.stable_break_key: Draft(
            "A difference of 27.00.", "Check it.", "model", model=fakes.SERVED)}
        with pytest.raises(_Stop):
            main._cli_ask(brk, drafts)
        out = capsys.readouterr().out
        assert out.index("Suggested follow-up: Check it.") < out.index(
            "FIGURES AND WORDS TO CHECK") < out.index(SEEDED_REASON)
        # A template draft: the box says so
        drafts = {brk.stable_break_key: Draft("Text.", "Step.", "template")}
        with pytest.raises(_Stop):
            main._cli_ask(brk, drafts)
        assert "    - The figure check found nothing to flag." in capsys.readouterr().out

    def test_line11_no_figure_name_is_a_short_word(self):
        from src import figures
        state = _sample()
        names = {f.name.lower() for brk in state.breaks for f in figures.build(
            brk, state.side_a_label, state.side_b_label).figures}
        assert not names & set(figures.SHORT_WORDS)
        assert figures.SHORT_WORDS == ("a", "an", "as", "at", "by", "in", "is", "it", "of",
                                       "on", "or", "the", "to")
        # Step 9h: the sides' short names too
        assert names == {"bank statement", "cash book", "difference", "bank", "book"}

    def test_a_short_word_name_is_never_a_figure(self):
        from src import figures
        builder = figures._Builder()
        builder.add("it", 5)
        builder.add("The", 5)
        assert builder.figures == []

    def test_the_labels_mask_references_and_dates(self):
        from src import figures
        state = _sample()
        run = figures.build(_inv_2214(state), state.side_a_label, state.side_b_label)
        assert {"INV-2214", "2026-06-20", "Valencia Operations", "June 2026"} <= set(
            run.labels)
        assert run.currency == "EUR"
        assert figures.check("INV-2214 was keyed on 2026-06-20 for June 2026.", run) == []

    def test_the_check_never_changes_the_text(self):
        from src import figures
        state = _seeded_state()
        before = {k: (d.explanation, d.follow_up) for k, d in state.drafts.items()}
        figures.check_drafts(state)
        assert {k: (d.explanation, d.follow_up) for k, d in state.drafts.items()} == before


# =============================================================================
# 9c: hashes
# =============================================================================

class Test9cHashes:
    def test_line12_one_hash_of_an_input_file(self):
        from src.hashing import file_sha256
        assert file_sha256(ROOT / "src" / "hashing.py") == HASHING_SHA256
        offenders = []
        places = [ROOT / "main.py", ROOT / "config.py"] + [
            p for folder in ("src", "streamlit_app", "scripts")
            for p in (ROOT / folder).rglob("*.py")]
        for path in places:
            rel = path.relative_to(ROOT).as_posix()
            if rel == "src/hashing.py" or not path.exists():
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if name in ("file_digest",) or (name == "new" and node.args and getattr(
                        node.args[0], "value", None) == "sha256"):
                    offenders.append(rel)
                if name == "sha256":
                    # A hash of a text is fine: its argument is the text, encoded
                    arg = node.args[0] if node.args else None
                    encoded = (isinstance(arg, ast.Call)
                               and getattr(arg.func, "attr", "") == "encode")
                    if not encoded:
                        offenders.append(rel)
        assert offenders == []

    def test_line13_a_sample_run_holds_the_input_files(self, tmp_path):
        from src.step5_narrate import narrate
        from src.step7_record import record
        state = _sample()
        assert state.input_files == INPUTS
        record(narrate(state), output_dir=tmp_path)
        (line,) = [json.loads(x) for x in
                   (tmp_path / "audit_log.jsonl").read_text(encoding="utf-8").splitlines()]
        assert line["input_files"] == INPUTS
        # reconciliation_id stays a name for the pair of files, not a content hash
        assert line["reconciliation_id"] == state.reconciliation_id
        assert len(state.reconciliation_id) == 12

    def test_line13_the_page_gives_the_same_hashes(self, monkeypatch, tmp_path):
        from src.step5_narrate import narrate
        from src.step7_record import record
        record(narrate(_sample()), output_dir=tmp_path)
        line = json.loads((tmp_path / "audit_log.jsonl").read_text(encoding="utf-8"))
        at = _page(BreakClient(), monkeypatch)
        _sign(at)
        (row,) = at.session_state["recon_audit"]
        assert row["input_files"] == line["input_files"] == INPUTS

    def test_the_app_takes_no_upload(self):
        # 9c.3: P5 reads its sample files and takes no upload, so every hash
        # of an input file is of a file on disk
        for path in APP_DIR.rglob("*.py"):
            assert "file_uploader" not in path.read_text(encoding="utf-8"), path

    def test_line14_one_byte_changes_only_its_own_hash(self, tmp_path):
        from src import lineage
        copies = []
        for rel in INPUTS:
            copy = tmp_path / Path(rel).name
            shutil.copyfile(ROOT / rel, copy)
            copies.append(copy)
        before = lineage.input_files(copies)
        assert list(before.values()) == list(INPUTS.values())
        target = copies[0]
        data = bytearray(target.read_bytes())
        data[-2] = data[-2] ^ 1
        target.write_bytes(bytes(data))
        after = lineage.input_files(copies)
        assert [k for k in before if before[k] != after[k]] == [lineage.path_key(target)]

    def test_line14_one_character_changes_only_the_signed_hash(self):
        from src import lineage
        from src.step7_record import result_text
        text = result_text(_seeded_state())
        signed = lineage.signoff_links(flags=[SEEDED_FLAG], input_files_used=INPUTS,
                                       signed_text=text)
        other = lineage.signoff_links(flags=[SEEDED_FLAG], input_files_used=INPUTS,
                                      signed_text=text.replace("27.00", "27.01", 1))
        assert [k for k in signed if signed[k] != other[k]] == ["signed_text_sha256"]

    def test_the_signoff_record_links_it_up(self, monkeypatch):
        at = _live(BreakClient(), monkeypatch)
        _sign(at)
        (row,) = at.session_state["recon_audit"]
        assert row["input_files"] == INPUTS
        assert row["acknowledged_flags"] == []
        # The hash of the result signed is the sign-off's fingerprint: the
        # SHA-256 of src/step7_record.py's result_text for the state signed
        assert row["signed_text_sha256"] == at.session_state["p5_signed_for"]
        assert re.fullmatch(r"[0-9a-f]{64}", row["signed_text_sha256"])

    def test_the_outputs_carry_the_hashes_and_the_flags(self, tmp_path):
        from src import lineage
        from src.step7_record import build_pdf_bytes
        state = _seeded_state()
        pdf = _flat(_pdf_text(build_pdf_bytes(state)))
        for rel, sha in INPUTS.items():
            assert _flat("{} SHA-256 {}".format(rel, lineage.short(sha))) in pdf
            assert sha not in pdf
        assert _flat("Figures and words to check") in pdf
        assert _flat(SEEDED_REASON) in pdf
        assert _flat("Input files") in pdf


# =============================================================================
# 9d: the lock files and CI
# =============================================================================

class Test9dSuiteAndCI:
    def test_line15_the_lock_files_are_exact_pins(self):
        pin = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*==[0-9][^\s;]*$")
        for name in ("requirements.txt", "requirements-dev.txt"):
            for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
                line = line.strip()
                assert (not line or line.startswith("#") or line.startswith("-r ")
                        or pin.match(line)), (name, line)

    def test_line15_the_dev_file_has_the_pins_p1_to_p4_have(self):
        dev = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8").splitlines()
        assert [line for line in dev if line and not line.startswith("#")] == [
            "-r requirements.txt", "colorama==0.4.6", "iniconfig==2.3.0",
            "pluggy==1.6.0", "Pygments==2.20.0", "pytest==9.1.1"]

    def test_line16_ci_runs_on_both_pythons_without_secrets(self):
        workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        assert "python-version: [\"3.13\", \"3.14\"]" in workflow
        assert "permissions:\n  contents: read" in workflow
        assert "push:" in workflow and "pull_request:" in workflow
        assert "secrets" not in workflow
        assert "pip install -r requirements.txt -r requirements-dev.txt" in workflow


class Test9dTheRealKeyCheck:
    """The key gate's own format check, unpatched. The stand-in key never
    starts with a real key's prefix, and the autouse fixtures let it through
    key_gate only; here claude_client's function runs as the app runs it."""

    def test_the_prefix_is_pinned_by_its_parts(self):
        from streamlit_app.lib import claude_client
        assert claude_client.KEY_PREFIX == "-".join(("sk", "ant", ""))

    def test_the_real_check_accepts_a_whole_key_and_rejects_the_rest(self, monkeypatch):
        # The prefix is a stand-in, so no test key starts with the real one;
        # the function reads it at each call
        from streamlit_app.lib import claude_client
        monkeypatch.setattr(claude_client, "KEY_PREFIX", "stand-in-")
        check = claude_client.looks_like_anthropic_key
        assert check("stand-in-" + "x" * 90) is True
        assert check("  stand-in-" + "x" * 90 + "  ") is True
        # Too short with the right prefix (the length rule), the wrong
        # prefix, and no key at all
        for key in ("stand-in-x", "other-" + "x" * 90, "", None):
            assert not check(key), key


# =============================================================================
# 9e: the docs
# =============================================================================

class Test9eDocs:
    def test_line18_the_readme_says_what_changed(self):
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        for said in ("claude-sonnet-5-5", "effort medium", "6 December 2026",
                     "Figures and words to check",
                     "flags for the reviewer and never blocks", "P7's check, byte for byte",
                     "Numbers spelt out in words are not read",
                     "A number binds to the nearest figure name in its clause",
                     "need a favourable and an adverse movement",
                     "not a content hash", "input_files", "signed_text_sha256",
                     "CI runs the suite on Python 3.13 and 3.14"):
            assert said in readme, said

    def test_line18_how_its_built_says_what_changed(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(APP_DIR / "views" / "4_How_Its_Built.py"),
                               default_timeout=60).run()
        assert not at.exception
        text = " ".join(" ".join(m.value for m in at.markdown).split())
        for said in ("claude-sonnet-5-5", "effort medium", "6 December 2026",
                     "Figures and words to check", "never blocks",
                     "P7's check, byte for byte", "Numbers spelt out in words are not read",
                     "not a content hash", "SHA-256", "Python 3.13 and 3.14"):
            assert said in text, said


# =============================================================================
# Section 7: the owner's live check (scripts/live_check.py), with fakes only
# =============================================================================

def _live_check():
    """scripts/live_check.py as a module; each test replaces its git calls."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "live_check", ROOT / "scripts" / "live_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git_says(branch="step11", head="1" * 40, changed=""):
    answers = {("rev-parse", "--abbrev-ref", "HEAD"): branch,
               ("rev-parse", "HEAD"): head,
               ("status", "--porcelain", "--untracked-files=no"): changed}
    return lambda *args: answers[args]


def _never_built():
    pytest.fail("a client was built")


LIVE_LINE_KEYS = {"app", "call", "model_asked", "model_served", "stop_reason", "effort",
                  "input_tokens", "output_tokens", "code", "flags", "input_files",
                  "text", "seconds"}
# The key prefix, by its parts, so no file in the branch holds it whole
KEY_PREFIX = "-".join(("sk", "ant"))
CALLS = ["amount_mismatch INV-2214",
         "many_to_one_suggestion DEP-0629, RCT-W1, RCT-W2, RCT-W3",
         "reference_mismatch TRF-998812, TRF-5567", "unmatched CHG-Q2",
         "unmatched CHQ-1043", "unmatched RCT-DEL", "unmatched RCT-0629",
         "unmatched INT-JUN"]


def _live_check_run(client, tmp_path, monkeypatch, ticks=None):
    """main() at the expected head with the fake client given: (lines, raw file).
    ticks, when given, are the clock's readings, in turn."""
    import dotenv
    from types import SimpleNamespace
    monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
    check = _live_check()
    monkeypatch.setattr(check, "_git", _git_says())
    monkeypatch.setattr(check, "build_client", lambda: client)
    if ticks is not None:
        clock = iter(ticks)
        monkeypatch.setattr(check, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    out = tmp_path / "results.jsonl"
    assert check.main(["--expect-head", "1" * 40, "--out", str(out)]) == 0
    raw = out.read_text(encoding="utf-8")
    return [json.loads(line) for line in raw.splitlines()], raw


class TestLiveCheckGates:
    @pytest.mark.parametrize("git, said", [
        (dict(branch="main"), "not step11"),
        (dict(head="2" * 40), "the head is"),
        (dict(changed=" M config.py"), "a tracked file has changed"),
    ], ids=["another branch", "another head", "a changed file"])
    def test_it_stops_before_anything_is_sent(self, git, said, tmp_path, monkeypatch,
                                              capsys):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        check = _live_check()
        monkeypatch.setattr(check, "_git", _git_says(**git))
        monkeypatch.setattr(check, "build_client", _never_built)
        out = tmp_path / "results.jsonl"
        assert check.main(["--expect-head", "1" * 40, "--out", str(out)]) == 2
        printed = capsys.readouterr().out
        assert "Nothing was sent" in printed and said in printed
        assert not out.exists()

    def test_the_results_file_sits_outside_the_clone(self, tmp_path, monkeypatch, capsys):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        check = _live_check()
        monkeypatch.setattr(check, "_git", _git_says())
        monkeypatch.setattr(check, "build_client", _never_built)
        assert check.main(["--expect-head", "1" * 40,
                           "--out", str(ROOT / "results.jsonl")]) == 2
        assert "inside the clone" in capsys.readouterr().out
        assert not (ROOT / "results.jsonl").exists()
        assert check.out_problem(tmp_path / "results.jsonl") is None

    def test_the_client_is_anthropics_api_with_no_retries(self, monkeypatch):
        check = _live_check()
        monkeypatch.setenv("ANTHROPIC_API_KEY", "stand-in")
        monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")
        client = check.build_client()
        assert str(client.base_url).rstrip("/") == "https://api.anthropic.com"
        assert client.max_retries == 0
        monkeypatch.setenv("ANTHROPIC_API_KEY", "")
        with pytest.raises(SystemExit, match="Nothing was sent"):
            check.build_client()

    def test_it_names_no_model_and_reads_the_key_from_the_environment_only(self):
        source = (ROOT / "scripts" / "live_check.py").read_text(encoding="utf-8")
        assert "claude-" not in source
        assert source.count("ANTHROPIC_API_KEY") == 3
        assert 'os.environ.get("ANTHROPIC_API_KEY"' in source
        assert "getenv" not in source and "environ[" not in source

    def test_no_env_file_is_read(self, monkeypatch):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        _live_check()._no_env_file()
        assert dotenv.load_dotenv() is False


class TestLiveCheckLines:
    def test_one_line_per_break_with_its_text_and_no_key(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "stand-in")
        client = BreakClient()
        lines, raw = _live_check_run(client, tmp_path, monkeypatch)
        # One line per break, then Step 11's redraft of INV-2214's break
        assert len(lines) == 9 == len(client.requests)
        assert [line["call"] for line in lines] == CALLS + ["redraft INV-2214"]
        for line, request in zip(lines[:8], client.requests):
            assert set(request) == REQUEST_KEYS
            assert set(line) == LIVE_LINE_KEYS
            assert (line["app"], line["model_asked"], line["model_served"],
                    line["stop_reason"], line["effort"], line["input_tokens"],
                    line["output_tokens"], line["code"], line["flags"]) == (
                "P5", "claude-sonnet-5-5", fakes.SERVED, "end_turn", "medium",
                1742, 612, None, [])
            assert line["input_files"] == INPUTS
            # The draft the page shows for the break: its explanation and
            # its follow-up
            assert set(line["text"]) == {"explanation", "follow_up"}
            assert "timing or keying" in line["text"]["explanation"]
            assert line["text"]["follow_up"] == "Agree the entry with its source document."
            assert isinstance(line["seconds"], float) and line["seconds"] >= 0
        assert "stand-in" not in raw
        assert KEY_PREFIX not in raw and "request_id" not in raw

    def test_a_seeded_error_shows_in_its_line(self, tmp_path, monkeypatch):
        lines, raw = _live_check_run(BreakClient(seeded=True), tmp_path, monkeypatch)
        # The breaks' lines; the ninth is Step 11's redraft
        assert [line["flags"] for line in lines[:8]] == [[SEEDED_FLAG]] + [[]] * 7

    def test_a_reply_that_is_not_the_json_asked_for(self, tmp_path, monkeypatch):
        client = fakes.RecordingClient(fakes.reply([fakes.text_block("Not JSON.")]))
        lines, raw = _live_check_run(client, tmp_path, monkeypatch)
        assert {(line["code"], line["flags"] is None) for line in lines} == {
            ("unreadable_reply", True)}
        assert "Not JSON" not in raw
        # The app shows no draft from it: each line's text is null
        assert {line["text"] for line in lines} == {None}

    @pytest.mark.parametrize("name, outcome, code, shown", OUTCOMES[2:], ids=IDS[2:])
    def test_a_failure_is_one_line_per_break_with_its_code(self, name, outcome, code,
                                                           shown, tmp_path, monkeypatch):
        lines, raw = _live_check_run(fakes.RecordingClient(outcome), tmp_path, monkeypatch)
        assert len(lines) == 8
        assert {(line["code"], line["flags"] is None) for line in lines} == {(code, True)}
        assert all(line["input_files"] == INPUTS for line in lines)
        # A failure shows no text: each line's text is null
        assert {line["text"] for line in lines} == {None}
        assert raw.count('"text": null') == 8


class TestLiveCheck9g:
    """9g.2: each line gains the draft the app shows for its break (null for
    a failure) and the call's seconds; no line holds a request id or the key
    prefix."""

    def test_a_fake_replys_text_is_in_its_line(self, tmp_path, monkeypatch):
        lines, raw = _live_check_run(fakes.RecordingClient(fakes.reply(
            [fakes.thinking_block(), fakes.text_block(TEXT)])), tmp_path, monkeypatch)
        # The breaks' lines; the ninth is Step 11's redraft
        assert [line["text"] for line in lines[:8]] == [DRAFT] * 8
        assert "Stand-in reasoning" not in raw

    def test_the_text_is_the_draft_the_page_shows(self, tmp_path, monkeypatch):
        # The page's Draft explanations runs narrate(); the lines hold its
        # drafts, break by break, in the same order
        from src.step5_narrate import narrate
        lines, _ = _live_check_run(BreakClient(), tmp_path, monkeypatch)
        state = narrate(_sample(), BreakClient())
        # The breaks' lines; the ninth is Step 11's redraft
        assert [line["text"] for line in lines[:8]] == [
            {"explanation": state.drafts[b.stable_break_key].explanation,
             "follow_up": state.drafts[b.stable_break_key].follow_up}
            for b in state.breaks]

    def test_seconds_to_one_decimal_place(self, tmp_path, monkeypatch):
        ticks = []
        for number in range(8):
            ticks += [100.0 * number, 100.0 * number + 12.34]
        lines, raw = _live_check_run(BreakClient(), tmp_path, monkeypatch, ticks=ticks)
        # The breaks' lines; the ninth is Step 11's redraft, timed by its own clock
        assert [line["seconds"] for line in lines[:8]] == [12.3] * 8
        assert raw.count('"seconds": 12.3') == 8

    def test_no_line_holds_a_request_id(self, tmp_path, monkeypatch):
        reply = fakes.reply([fakes.text_block(TEXT)])
        reply._request_id = "req_stand_in_0001"     # as the SDK's reply carries one
        lines, raw = _live_check_run(fakes.RecordingClient(reply), tmp_path, monkeypatch)
        assert "req_stand_in_0001" not in raw and "request_id" not in raw
        assert not any("request" in key for line in lines for key in line)

    def test_the_key_prefix_is_never_in_the_file(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "stand-in")
        lines, raw = _live_check_run(BreakClient(), tmp_path, monkeypatch)
        assert raw.count(KEY_PREFIX) == 0 and "stand-in" not in raw


# =============================================================================
# 9g.3: the words that were no longer true
# =============================================================================

def _prose(path):
    """A page's or README's words with adjacent string literals joined and
    whitespace collapsed, so a phrase split across source lines is found."""
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"[\"']\s*\n\s*[\"']", "", text)
    return " ".join(text.split()).lower()


class Test9gWords:
    def test_no_page_or_readme_says_it_does_not_check_the_numbers(self):
        places = [ROOT / "README.md"] + sorted(APP_DIR.rglob("*.py"))
        found = [path.relative_to(ROOT).as_posix() for path in places
                 if "does not check the numbers" in _prose(path)]
        assert found == []


# =============================================================================
# 9h.1: claims from the measured run, never typed by hand
# =============================================================================

# The owner's live check, as the verdict's section 2 table gives it: all
# eight drafts, summed; since Step 10e, the Step 10 check of 13 December 2026
LIVE_CHECK = {"date": "13 December 2026", "model": "claude-sonnet-5-5",
              "input_tokens": 2577, "output_tokens": 2259, "seconds": 19.4}
LIVE_SENTENCE = ("On the sample, a run of all eight drafts on 13 December 2026 used "
                 "2,577 input and 2,259 output tokens (thinking included), about "
                 "2.8 US cents at claude-sonnet-5-5's rates, and the model took "
                 "19.4 seconds.")
WHAT = "a run of all eight drafts"
# A cost or time figure: US cents, a sub-unit amount of money, or seconds
COST_OR_TIME = re.compile(r"US cents|\d\s*cents?\b|(?:EUR|USD|US\$|\$|\u20ac)\s?0\.\d|"
                          r"\d+(?:\.\d+)?\s*seconds?\b", re.IGNORECASE)


def _rebuilt(entry, what="a run"):
    """The cost and time sentence, rebuilt here from a live check's entry and
    config.py's rates: the cents exact in Decimal, rounded half up to one
    decimal place; the seconds as measured, to one decimal place."""
    from decimal import ROUND_HALF_UP, Decimal
    from config import MODEL_RATES_USD_PER_MTOK
    rate_in, rate_out = MODEL_RATES_USD_PER_MTOK[entry["model"]]
    cents = ((Decimal(entry["input_tokens"]) * Decimal(str(rate_in))
              + Decimal(entry["output_tokens"]) * Decimal(str(rate_out)))
             / Decimal(10000)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return ("On the sample, {} on {} used {:,} input and {:,} output tokens "
            "(thinking included), about {} US cents at {}'s rates, and the model "
            "took {:.1f} seconds.".format(what, entry["date"], entry["input_tokens"],
                                          entry["output_tokens"], cents, entry["model"],
                                          entry["seconds"]))


def _source(path):
    """A page's or README's text with adjacent string literals joined and
    whitespace collapsed, case kept."""
    text = re.sub(r"[\"']\s*\n\s*[\"']", "", path.read_text(encoding="utf-8"))
    return " ".join(text.split())


def _no_other_cost_or_time_figure(built, rendered):
    """Every page's source and the README hold no cost or time figure but the
    built sentences (lib/cost.py is the builder itself), and neither does
    the rendered text given."""
    # The scan finds the kinds of line Step 9 typed by hand
    for typed in ("costs about 1.9 US cents", "costs about 2 US cents",
                  "Approximately EUR 0.02.", "Under 15 seconds."):
        assert COST_OR_TIME.search(typed), typed
    places = [ROOT / "README.md"] + [path for path in sorted(APP_DIR.rglob("*.py"))
                                     if path != APP_DIR / "lib" / "cost.py"]
    found = {}
    for path in places:
        said = _source(path)
        if path.name == "README.md":
            # A README is static, so a built sentence there is text (P1's test
            # holds it to the sentence built now). A page builds its sentence,
            # so a copy typed on a page is found.
            for sentence in built:
                said = said.replace(sentence, "")
        hits = COST_OR_TIME.findall(said)
        if hits:
            found[path.relative_to(ROOT).as_posix()] = hits
    assert found == {}
    for value in rendered:
        for sentence in built:
            value = value.replace(sentence, "")
        assert not COST_OR_TIME.search(value), value


def _home_markdown():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(APP_DIR / "Home.py"), default_timeout=180).run()
    assert not at.exception
    return [m.value for m in at.markdown]


def _own_data_markdown():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(APP_DIR / "views" / "3_Your_Own_Data.py"),
                           default_timeout=180).run()
    assert not at.exception
    return [m.value for m in at.markdown]


class Test9hClaimsFromTheMeasuredRun:
    def test_live_check_is_the_measured_run(self):
        import config
        assert config.LIVE_CHECK == LIVE_CHECK
        # The rates the cost is built at, as the README and How it's built give them
        assert config.MODEL_RATES_USD_PER_MTOK == {"claude-sonnet-5-5": (2.00, 10.00)}
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        assert ("gives `claude-sonnet-5-5` at USD 2 per million input tokens and "
                "USD 10 per million output tokens") in readme

    def test_the_sentence_is_rebuilt_from_live_check_and_the_rates(self):
        import config
        from streamlit_app.lib.cost import live_check_cents, live_check_sentence
        assert str(live_check_cents(config.LIVE_CHECK)) == "2.8"
        assert live_check_sentence(config.LIVE_CHECK, WHAT) == _rebuilt(config.LIVE_CHECK, WHAT)
        assert _rebuilt(config.LIVE_CHECK, WHAT) == LIVE_SENTENCE

    def test_the_cents_round_half_up_at_one_place(self):
        """The rule in all five apps: the cents exact in Decimal, then half up
        to one decimal place. 1,250 input tokens at USD 2 per million are
        exactly 0.25 US cents: half up gives 0.3, half to even would give 0.2."""
        from decimal import Decimal
        import config
        from streamlit_app.lib.cost import live_check_cents, live_check_sentence
        half = dict(config.LIVE_CHECK, input_tokens=1250, output_tokens=0)
        assert live_check_cents(half) == Decimal("0.3")
        assert live_check_cents(dict(half, input_tokens=1249)) == Decimal("0.2")
        assert "about 0.3 US cents" in live_check_sentence(half)
        assert live_check_sentence(half) == _rebuilt(half)

    def test_the_home_and_own_data_pages_give_the_built_sentence(self):
        import config
        built = _rebuilt(config.LIVE_CHECK, WHAT)
        home = [v for v in _home_markdown() if built in v]
        assert home == ["What it costs. Each run makes one call to Claude Sonnet per "
                        "break, eight calls on the sample data. " + built + " The app "
                        "itself does not record token counts."]
        own = [v for v in _own_data_markdown() if built in v]
        assert own == ["The matching and reconciliation need no key. Only the AI "
                       "explanations require one. Each run makes one call to Claude "
                       "Sonnet per break, eight calls on the sample data. " + built
                       + " The app itself does not record token counts."]

    def test_no_other_cost_or_time_figure_on_a_page_or_in_the_readme(self):
        import config
        built = _rebuilt(config.LIVE_CHECK, WHAT)
        _no_other_cost_or_time_figure([built], _home_markdown() + _own_data_markdown())
        for page in (APP_DIR / "Home.py", APP_DIR / "views" / "3_Your_Own_Data.py"):
            assert "2 US cents" not in _source(page)


# =============================================================================
# 9h.3: the sides go by their short names too
# =============================================================================

# The live drafts (P5.jsonl, 7 December 2026), exactly
LIVE_INV_2214 = {
    "explanation": (
        "The bank statement and the cash book both show a payment against "
        "INV-2214 on 2026-06-20, but the amounts differ: the bank cleared "
        "-819.00 while the cash book recorded -891.00. The two figures use the "
        "same digits in a different order, which strongly suggests a "
        "transposition error made when the payment was keyed into the cash book"
        " (or, less likely, when the bank instruction was prepared). The "
        "difference of 72.00 is also consistent with this kind of digit swap. "
        "The payee is shown as FPO on the bank side and Thornton Bakery Ltd in "
        "the cash book, which is probably just a difference in how the payment "
        "reference is labelled, but it should be confirmed that both entries "
        "relate to the same payment."),
    "follow_up": (
        "Check the original INV-2214 invoice and the payment instruction to "
        "confirm the correct amount, then correct the cash book entry (or "
        "contact Thornton Bakery Ltd and the bank if the wrong amount was "
        "actually paid) so both sides agree."),
}
LIVE_CHG_Q2_FOLLOW_UP = (
    "Confirm the CHG-Q2 charge against the bank's fee schedule or notice, "
    "then post a bank charges expense entry in the cash book for -30.00 "
    "dated 2026-06-03 so the item matches.")
INV_2214_SENTENCE = "the bank cleared -819.00 while the cash book recorded -891.00"


def _break_with(state, reference):
    (brk,) = [b for b in state.breaks if reference in
              [r.reference for r in b.side_a_records + b.side_b_records]]
    return brk


def _checked(text, brk, state):
    from src import figures
    run = figures.build(brk, state.side_a_label, state.side_b_label)
    return [(f.kind, f.text, f.figure) for f in figures.check(text, run)]


class Test9hTheSidesShortNames:
    def test_the_short_names(self):
        from src.figures import SHORT_WORDS, side_names
        assert side_names("Bank Statement") == ("Bank Statement", "bank")
        assert side_names("Cash Book") == ("Cash Book", "book")
        assert side_names("cash  book") == ("cash book", "book")
        # A side with another label goes by its label only
        assert side_names("Ledger Export") == ("Ledger Export",)
        assert "bank" not in SHORT_WORDS and "book" not in SHORT_WORDS

    def test_each_sides_figures_carry_its_short_name(self):
        from decimal import Decimal
        from src import figures
        state = _sample()
        assert (state.side_a_label, state.side_b_label) == ("Bank Statement", "Cash Book")
        run = figures.build(_inv_2214(state), state.side_a_label, state.side_b_label)
        values = {}
        for f in run.figures:
            values.setdefault(f.name, set()).add(f.value)
        assert values["bank"] == values["Bank Statement"]
        assert values["book"] == values["Cash Book"]
        assert Decimal("-819.00") in values["bank"] and Decimal("-891.00") in values["book"]

    def test_the_inv_2214_sentence_gives_no_flag(self):
        state = _sample()
        brk = _inv_2214(state)
        assert INV_2214_SENTENCE in LIVE_INV_2214["explanation"]
        assert _checked(INV_2214_SENTENCE, brk, state) == []
        # The whole live sentence, and the whole live draft
        sentence = LIVE_INV_2214["explanation"].split(". ")[0] + "."
        assert sentence.endswith(INV_2214_SENTENCE + ".")
        assert _checked(sentence, brk, state) == []
        from src.state import Draft
        assert _flags(Draft(LIVE_INV_2214["explanation"], LIVE_INV_2214["follow_up"],
                            "model"), brk, state) == []

    def test_without_the_short_names_the_live_sentence_is_flagged(self, monkeypatch):
        from src import figures
        state = _sample()
        brk = _inv_2214(state)
        sentence = LIVE_INV_2214["explanation"].split(". ")[0] + "."
        monkeypatch.setattr(figures, "SIDE_SHORT_NAMES", {})
        assert _checked(sentence, brk, state) == [("numeric", "-819.00", "Cash Book")]

    def test_chg_q2s_follow_up_keeps_its_proposed_entry(self):
        from src.state import Draft
        state = _sample()
        brk = _break_with(state, "CHG-Q2")
        # A proposed entry the model wrote: a known limit, still flagged
        assert _checked(LIVE_CHG_Q2_FOLLOW_UP, brk, state) == [
            ("numeric", "-30.00", "Cash Book")]
        assert _flags(Draft("", LIVE_CHG_Q2_FOLLOW_UP, "model"), brk, state) == [
            ("numeric", "-30.00", "Cash Book")]

    def test_the_template_drafts_flags_do_not_change(self):
        from src.step5_narrate import _templated_draft
        state = _sample()
        found = [flag for brk in state.breaks for flag in _flags(
            _templated_draft(brk, state.side_a_label, state.side_b_label), brk, state)]
        assert found == EXAMPLE_FLAGS


# =============================================================================
# 9h.2: figures as the prompt writes them
# =============================================================================

class Test9hFiguresAsThePromptWritesThem:
    def test_the_prompt_writes_two_places_half_to_even(self):
        from decimal import Decimal
        from src.step5_narrate import _build_ai_prompt
        assert "{:,.2f}".format(Decimal("10.125")) == "10.12"
        assert "{:,.2f}".format(Decimal("-819.00")) == "-819.00"
        state = _sample()
        brk = _inv_2214(state)
        brk.side_a_amount = Decimal("-819.125")
        prompt = _build_ai_prompt(brk, state.side_a_label, state.side_b_label)
        assert re.search(r"Side A \(Bank Statement\) amount: -819\.12(?![\d.])", prompt)
        assert "-819.13" not in prompt

    def test_only_an_exact_half_adds_a_figure(self):
        from decimal import Decimal
        from src.checks import COUNT, MONEY
        from src.figures import PROMPT_MONEY_FORMAT, _values
        assert PROMPT_MONEY_FORMAT == ".2f"
        assert _values(Decimal("10.125"), MONEY) == (Decimal("10.125"), Decimal("10.12"))
        assert _values(Decimal("-10.125"), MONEY) == (Decimal("-10.125"), Decimal("-10.12"))
        assert _values(Decimal("10.135"), MONEY) == (Decimal("10.135"),)
        # The sample's amounts are two places, so nothing is added for them
        assert _values(Decimal("-819.00"), MONEY) == (Decimal("-819.00"),)
        assert _values(3, COUNT) == (Decimal("3"),)

    def test_a_figure_written_as_the_prompt_writes_it_gives_no_flag(self):
        from decimal import Decimal
        from src import figures
        state = _sample()
        brk = _inv_2214(state)
        brk.side_a_amount = Decimal("-819.125")
        run = figures.build(brk, state.side_a_label, state.side_b_label)
        assert figures.check("The bank shows -819.12.", run) == []
        assert figures.check("The bank shows -819.13.", run) == []
