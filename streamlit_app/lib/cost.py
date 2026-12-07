# =============================================================================
# lib/cost.py: the live check's cost and time sentence (Step 9h)
# =============================================================================
# What the owner's live check measured on the sample is config.LIVE_CHECK.
# Every cost or time sentence on a page is built from it here, with the rates
# in config.py; none is typed by hand. The app itself records no token counts,
# so this is the measured figure it gives.
#
# Pure functions only: no Streamlit, no IO, so they import and test cleanly.
# =============================================================================

from decimal import ROUND_HALF_UP, Decimal

from config import MODEL_RATES_USD_PER_MTOK


def live_check_cents(entry):
    """The cost of a live check's run in US cents, to one decimal place: its
    input and output tokens at the rates of the model that served it
    (config.py), computed exactly in Decimal and rounded half up."""
    rate_in, rate_out = MODEL_RATES_USD_PER_MTOK[entry["model"]]
    cents = (Decimal(entry["input_tokens"]) * Decimal(str(rate_in))
             + Decimal(entry["output_tokens"]) * Decimal(str(rate_out))) / 10000
    return cents.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def live_check_sentence(entry, what="a run"):
    """The cost and time of one run on the sample, as a page gives it: built
    from the live check's entry (config.LIVE_CHECK) and the rates, with the
    seconds as measured, to one decimal place."""
    return ("On the sample, {what} on {date} used {tokens_in:,} input and "
            "{tokens_out:,} output tokens (thinking included), about {cents} US "
            "cents at {model}'s rates, and the model took {seconds:.1f} "
            "seconds.".format(what=what, date=entry["date"],
                              tokens_in=entry["input_tokens"],
                              tokens_out=entry["output_tokens"],
                              cents=live_check_cents(entry), model=entry["model"],
                              seconds=entry["seconds"]))
