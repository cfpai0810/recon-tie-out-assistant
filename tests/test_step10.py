"""Step 10 on Project 5, line by line (the brief's section 6).

10a  no new arithmetic: the rule in the system prompt, and nothing else;
10c  Step 9's carried items: each side's and each record's amount registered
     with its sign only, the difference with both; the exact-half sentence;
10d  the live check on the new prompt, on the step10 branch.

No test reaches the network or needs a key: a fake client plays the model.
"""

import pytest

from tests.test_step9 import (  # noqa: F401  (fixtures and helpers)
    CALLS, EXAMPLE_FLAGS, INV_2214_SENTENCE, LIVE_CHG_Q2_FOLLOW_UP, LIVE_INV_2214, ROOT,
    BreakClient, _break_with, _checked, _flags, _inv_2214, _live, _live_check,
    _live_check_run, _sample, _stand_in_key_accepted, checked,
)

# The rule, word for word (the brief's section 3)
RULE = ("Use only the figures given. Do not work out any new figure: no totals, "
        "shares, averages, differences, growth rates or what-ifs of your own. If a "
        "figure you want is not given, make the point without a number.")
SYSTEM = "You are a bank reconciliation assistant.\n\n" + RULE

# INV-2214's prompt, as at 9h: the rule changes the system prompt only
INV_2214_PROMPT = "\n".join([
    "You are a bank reconciliation assistant. Given the break below, write:",
    "1. A plain-language explanation of the likely cause (one paragraph).",
    "2. A drafted follow-up action (one sentence).",
    "",
    "Break type: amount_mismatch",
    "Side A (Bank Statement) amount: -819.00",
    "Side B (Cash Book) amount: -891.00",
    "Difference (A - B): 72.00",
])

HALF = ("A figure that falls exactly on a half is also accepted as the prompt rounds it, "
        "so at that half a written value with more places than the prompt shows can pass.")


# =============================================================================
# 10a: the rule only
# =============================================================================

class Test10aTheRule:
    def test_line1_the_rule_once(self):
        from src.step5_narrate import NO_NEW_ARITHMETIC, SYSTEM_PROMPT
        assert NO_NEW_ARITHMETIC == RULE
        assert SYSTEM_PROMPT == SYSTEM
        assert SYSTEM_PROMPT.count(RULE) == 1

    def test_line1_through_narrate_and_on_the_page(self, monkeypatch):
        from src.step5_narrate import narrate
        client = BreakClient()
        narrate(_sample(), client)
        page_client = BreakClient()
        _live(page_client, monkeypatch)
        assert len(client.requests) == len(page_client.requests) == 8
        for request in client.requests + page_client.requests:
            assert request["system"] == SYSTEM

    def test_line1_nothing_else_changes_in_the_prompt(self):
        from src.step5_narrate import _build_ai_prompt
        state = _sample()
        prompt = _build_ai_prompt(_inv_2214(state), state.side_a_label, state.side_b_label)
        assert prompt.startswith(INV_2214_PROMPT + "\n")
        assert RULE not in prompt
        assert prompt.endswith('Respond in JSON: {"explanation": "...", "follow_up": "..."}\n'
                               "Do not include any numbers that are not already in the "
                               "data above.")


class Test10aTheFigureList:
    def test_line6_every_number_the_prompt_gives_passes(self):
        # 10a adds no number to P5's prompt; the prompt's own numbers, as it
        # writes them, give no flag
        state = _sample()
        brk = _inv_2214(state)
        assert _checked("The Bank Statement shows -819.00 and the Cash Book -891.00, "
                        "a difference of 72.00.", brk, state) == []

    def test_line7_the_eight_template_drafts_give_no_flag(self):
        from src.step5_narrate import _templated_draft
        state = _sample()
        assert len(state.breaks) == 8
        found = [flag for brk in state.breaks for flag in _flags(
            _templated_draft(brk, state.side_a_label, state.side_b_label), brk, state)]
        assert found == EXAMPLE_FLAGS == []


# =============================================================================
# 10c: carried items
# =============================================================================

class Test10cTheSigns:
    def test_line11_a_written_plus_on_a_payment_is_flagged(self):
        state = _sample()
        brk = _inv_2214(state)
        assert _checked("the bank cleared +819.00", brk, state) == [
            ("numeric", "+819.00", "bank")]

    @pytest.mark.parametrize("written", ["819.00", "-819.00"])
    def test_line11_an_unsigned_or_minus_amount_passes(self, written):
        state = _sample()
        brk = _inv_2214(state)
        assert _checked("the bank cleared {}".format(written), brk, state) == []

    def test_line11_a_record_is_signed_only_too(self):
        state = _sample()
        brk = _break_with(state, "CHG-Q2")
        assert _checked("The bank charged 30.00.", brk, state) == []
        assert _checked("The bank charged -30.00.", brk, state) == []
        assert _checked("The bank charged +30.00.", brk, state) == [
            ("numeric", "+30.00", "bank")]

    @pytest.mark.parametrize("reference, written", [
        ("CHG-Q2", "-30.00"), ("CHG-Q2", "+30.00"), ("CHG-Q2", "30.00"),
        ("INV-2214", "72.00"), ("INV-2214", "+72.00")])
    def test_line11_the_difference_keeps_both_registrations(self, reference, written):
        """The difference is registered signed and as a size, as at 9h: a
        negative difference passes with either sign."""
        state = _sample()
        brk = _break_with(state, reference)
        assert _checked("The difference is {}.".format(written), brk, state) == []

    def test_line11_a_positive_difference_written_negative_is_flagged(self):
        state = _sample()
        assert _checked("The difference is -72.00.", _inv_2214(state), state) == [
            ("numeric", "-72.00", "difference")]

    def test_line11_each_amount_is_registered_with_its_sign_only(self):
        from decimal import Decimal
        from src import figures
        state = _sample()
        brk = _inv_2214(state)
        run = figures.build(brk, state.side_a_label, state.side_b_label)
        values = {}
        for f in run.figures:
            values.setdefault(f.name, set()).add(f.value)
        assert values["Bank Statement"] == values["bank"] == {Decimal("-819.00"), Decimal("1")}
        assert values["Cash Book"] == values["book"] == {Decimal("-891.00"), Decimal("1")}
        assert values["difference"] == {Decimal("72.00")}
        chg = _break_with(state, "CHG-Q2")
        run = figures.build(chg, state.side_a_label, state.side_b_label)
        assert {f.value for f in run.figures if f.name == "difference"} == {
            Decimal("-30.00"), Decimal("30.00")}
        assert {f.value for f in run.figures if f.name == "bank"} == {
            Decimal("-30.00"), Decimal("1")}

    def test_line11_the_7_december_drafts_replayed(self):
        from src.state import Draft
        state = _sample()
        inv = _inv_2214(state)
        assert _checked(INV_2214_SENTENCE, inv, state) == []
        assert _flags(Draft(LIVE_INV_2214["explanation"], LIVE_INV_2214["follow_up"],
                            "model"), inv, state) == []
        chg = _break_with(state, "CHG-Q2")
        assert _flags(Draft("", LIVE_CHG_Q2_FOLLOW_UP, "model"), chg, state) == [
            ("numeric", "-30.00", "Cash Book")]


class Test10cCarriedItems:
    def test_line12_the_exact_half_sentence(self):
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        assert readme.count(HALF) == 1
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(ROOT / "streamlit_app" / "views" / "4_How_Its_Built.py"),
                               default_timeout=180).run()
        assert not at.exception
        assert [m.value for m in at.markdown].count("- " + HALF) == 1


# =============================================================================
# 10d: the live check, prepared
# =============================================================================

class Test10dTheLiveCheck:
    def test_line16_the_new_prompt(self, tmp_path, monkeypatch):
        client = BreakClient()
        lines, _ = _live_check_run(client, tmp_path, monkeypatch)
        # The breaks' lines and requests first; Step 11's redraft follows them
        del lines[8:], client.requests[8:]
        assert [line["call"] for line in lines] == CALLS
        assert all(line["flags"] == [] for line in lines)
        assert [request["system"] for request in client.requests] == [SYSTEM] * 8
        assert client.requests[0]["messages"][0]["content"].startswith(INV_2214_PROMPT)

    def test_line16_the_branch_is_step10(self):
        # Step 11 moved the live check on to its own branch
        assert _live_check().BRANCH == "step11"
        source = (ROOT / "scripts" / "live_check.py").read_text(encoding="utf-8")
        assert "step9 head" not in source and "branch step9" not in source


# =============================================================================
# Everything
# =============================================================================

class TestEverything:
    def test_line19_the_check_is_unchanged(self):
        from src.hashing import file_sha256
        assert file_sha256(ROOT / "src" / "checks.py") == (
            "cf4b2daa5505a420fd572e3c0780b1545396509b94f126d0f49a1d37d5428aba")

    def test_line20_no_key_prefix_in_this_file(self):
        prefix = "-".join(("sk", "ant"))
        assert prefix not in (ROOT / "tests" / "test_step10.py").read_text(encoding="utf-8")
