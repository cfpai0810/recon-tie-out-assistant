# =============================================================================
# src/model_call.py: the one place that calls the model (Step 9a)
# =============================================================================
# Every model call in the app goes through call_model: each break's draft,
# from src/step5_narrate.py's narrate, which the Reconciliation page calls
# with the session's client (the command line drafts from the templates and
# calls no model). It follows P7's src/model_call.py.
#
# The request is built from config.py only: MODEL, MAX_TOKENS and
# output_config={"effort": EFFORT}, with the system prompt and one user
# message. No temperature, top_p, top_k or thinking field is ever sent: the
# model rejects the first three, and with no thinking field it runs with
# adaptive thinking, so MAX_TOKENS covers the thinking and the text together.
#
# A reply is read in this order. Its stop reason first: refusal is
# model_refused, max_tokens is reply_cut_off, and anything other than
# end_turn is unreadable_reply. Then the text blocks, joined in order; a
# thinking block, or any other block, is passed over. A reply with no text is
# unreadable_reply. None of these three codes ever shows its text: the caller
# shows the code's one plain line (streamlit_app/lib/errors.py) instead.
#
# An API failure is mapped to its code and returned, never raised. An
# exception that is not the API's is a fault in this code and is raised as it
# is. The client is passed in (the command line's own, or the web session's),
# so the tests use a fake one and no test reaches the network.
#
# The caller needs a text or nothing: text_of(result) gives the text, or
# raises ModelCallFailed with the code. narrate() records the code and falls
# back to the template, and the page shows the code's one plain line
# (streamlit_app/lib/errors.py). failure_code, the one mapping from an
# exception to a code, lives here, so this module needs nothing from the
# page's code; src/step5_narrate.py passes it on to lib/errors.py.
# =============================================================================

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import anthropic

from config import EFFORT, MAX_TOKENS, MODEL

MODEL_REFUSED = "model_refused"
REPLY_CUT_OFF = "reply_cut_off"
UNREADABLE_REPLY = "unreadable_reply"

# The stop reasons with a code of their own; any other but end_turn is unreadable_reply
STOPPED = {"refusal": MODEL_REFUSED, "max_tokens": REPLY_CUT_OFF}


class ModelCallFailed(RuntimeError):
    """A model call that came to a failure code. Its text is the code; the
    page shows the code's one plain line instead (lib/errors.py)."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def failure_code(exc):
    """The kind of failed model call, or None when exc is not one. Follows the
    exception's causes, so an engine that wraps the SDK's error still maps.

    The one mapping from exceptions to codes: the web app's error messages
    (streamlit_app/lib/errors.py) take it, through src/step5_narrate.py."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, ModelCallFailed):
            return exc.code
        if isinstance(exc, anthropic.AuthenticationError):
            return "key_rejected"
        if isinstance(exc, anthropic.PermissionDeniedError):
            return "key_forbidden"
        if isinstance(exc, anthropic.NotFoundError):
            return "model_not_found"
        if isinstance(exc, anthropic.RateLimitError):
            return "rate_limited"
        if isinstance(exc, anthropic.APIStatusError):
            return "bad_request" if exc.status_code < 500 else "service_unavailable"
        if isinstance(exc, anthropic.APIConnectionError):
            return "service_unavailable"
        exc = exc.__cause__ or exc.__context__
    return None


@dataclass(frozen=True)
class CallResult:
    """What a call came to: its text, or a failure code (never both)."""
    model: str                             # the model asked for
    effort: str
    text: Optional[str] = None
    code: Optional[str] = None
    served_by: Optional[str] = None        # the model the reply names
    stop_reason: Optional[str] = None
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def ok(self) -> bool:
        return self.code is None

    @property
    def costed_model(self) -> str:
        """The model whose rates cost this call: the one that served it."""
        return self.served_by or self.model


def build_request(system: str, user: str) -> dict:
    """The keyword arguments for the client's create call, from config.py and the prompts."""
    return {"model": MODEL, "max_tokens": MAX_TOKENS,
            "output_config": {"effort": EFFORT}, "system": system,
            "messages": [{"role": "user", "content": user}]}


def read_reply(response) -> tuple[Optional[str], Optional[str]]:
    """(text, None) for a reply that can be shown, or (None, code): the stop
    reason first, then the text blocks in order, any other block passed over."""
    stop_reason = getattr(response, "stop_reason", None)
    if stop_reason in STOPPED:
        return None, STOPPED[stop_reason]
    if stop_reason != "end_turn":
        return None, UNREADABLE_REPLY
    texts = [getattr(block, "text", None) or "" for block in
             (getattr(response, "content", None) or ())
             if getattr(block, "type", None) == "text"]
    text = "".join(texts)
    if not text.strip():
        return None, UNREADABLE_REPLY
    return text, None


def call_model(client, *, system: str, user: str) -> CallResult:
    """Call the model once and say what came of it. See the module's notes."""
    request = build_request(system, user)
    try:
        response = client.messages.create(**request)
    except Exception as exc:
        code = failure_code(exc)
        if code is None:
            raise
        return CallResult(model=MODEL, effort=EFFORT, code=code)
    usage = getattr(response, "usage", None)
    text, code = read_reply(response)
    return CallResult(
        model=MODEL, effort=EFFORT, text=text, code=code,
        served_by=getattr(response, "model", None),
        stop_reason=getattr(response, "stop_reason", None),
        input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "output_tokens", 0) or 0))


def text_of(result: CallResult) -> str:
    """The text of a call that came to one, or ModelCallFailed with its code."""
    if not result.ok:
        raise ModelCallFailed(result.code)
    return result.text
