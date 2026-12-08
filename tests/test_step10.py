"""Step 10 on Project 5, line by line (the brief's section 6).

10a  no new arithmetic: the rule in the system prompt, and nothing else.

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
