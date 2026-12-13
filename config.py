# =============================================================================
# config.py: Layer 1: Configuration
# =============================================================================
#
# Responsibilities:
#   - ROOT, DATA_DIR, OUTPUT_DIR:   file system paths
#   - TOLERANCE_ABS:                matching tolerance (0.02 absolute)
#   - TOLERANCE_REL:                relative tolerance (0, off by default)
#   - MAX_MANY_TO_ONE_ITEMS:        many-to-one combination cap
#   - MANY_TO_ONE_DATE_WINDOW_DAYS: many-to-one date window
#   - ENTITY_NAME:                  reporting entity label
#   - PERIOD_NAME:                  the period the sample reconciles
#   - CURRENCY_CODE:                the currency the figure check reads
#   - MODEL, EFFORT, MAX_TOKENS:    the model that drafts the explanations
#
# Core rule: every tunable threshold lives here, not in the step that
# uses it. Changing a bound never requires editing a step file.
#
# Knows about: file system layout and numeric bounds
# Does NOT know about: any step's logic or the data it processes
# =============================================================================

from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent

DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "output"

BANK_STATEMENT_FILE = DATA_DIR / "bank_statement.csv"
CASH_BOOK_FILE = DATA_DIR / "cash_book.csv"

TOLERANCE_ABS = Decimal("0.02")
TOLERANCE_REL = Decimal("0")

MAX_MANY_TO_ONE_ITEMS = 4
MANY_TO_ONE_DATE_WINDOW_DAYS = 14

ENTITY_NAME = "Valencia Operations"
PERIOD_NAME = "June 2026"

# The currency the figure check (src/checks.py) reads a draft's amounts in:
# the entity's, as in Projects 1 to 4. The reconciliation itself treats
# every amount as one currency; an amount a draft writes in another
# currency is flagged for the reviewer.
CURRENCY_CODE = "EUR"

# The model that drafts break explanations, the same as Projects 1 to 4
# (Step 9a). EFFORT is sent as output_config={"effort": EFFORT}; no sampling
# parameter is ever sent. With no thinking field the model runs with
# adaptive thinking, and MAX_TOKENS covers the thinking and the text
# together. This file is the only one that names the model.
MODEL = "claude-sonnet-5-5"
EFFORT = "medium"
MAX_TOKENS = 16000

# USD per million tokens, (input, output), read on 6 December 2026 from
# Anthropic's pricing page, as the README and the How it's built page give
# them. The cost sentence below is built at these rates (Step 9h); they
# are an estimate input, not a bill.
MODEL_RATES_USD_PER_MTOK = {
    "claude-sonnet-5-5": (2.00, 10.00),
}

# The owner's live check (Steps 9h and 10e): what one run of all eight drafts
# on the sample measured on 13 December 2026 (eight calls, one per break,
# summed), served by claude-sonnet-5-5 at effort medium, from the live
# check's results file. The output tokens include the thinking. Every cost
# or time sentence on a page is built from it and the rates above
# (streamlit_app/lib/cost.py); none is typed by hand.
LIVE_CHECK = {
    "date": "13 December 2026",
    "model": "claude-sonnet-5-5",
    "input_tokens": 2577,
    "output_tokens": 2259,
    "seconds": 19.4,
}
