# =============================================================================
# lib/audit.py: session audit for reconciliation runs
# =============================================================================
# Tracks reconciliation runs within the Streamlit session for governance.
# The CLI's recon/record.py handles the full JSONL audit and PDF report;
# this module keeps the lighter session-level record. A row is recorded when
# a reviewer signs off, and it carries the sign-off: who, when, and the
# outstanding items shown at sign-off. No page lists the rows yet. Since
# Step 9 a row also keeps the run's input files, every figure-check flag
# acknowledged, and the SHA-256 of the result signed (links). Since Step 11
# the links also carry the reviewer's notes that stand at sign-off, one per
# break (reviewer_notes, None with no note), the notes they replaced
# (notes_replaced, each with its break key) and the SHA-256 of the notes
# signed (signed_note_sha256). The page holds the notes until sign-off: a
# note on a result never signed leaves no row.
#
# build_audit_record() is a pure function (no Streamlit dependency) so it can
# be tested in the main test suite.
# =============================================================================

from datetime import datetime, timezone

AUDIT_KEY = "recon_audit"


def build_audit_record(state, signed, acknowledged, links=None):
    """Build one audit record from a signed-off reconciliation state.

    signed is the SignOff from src/signoff.py; acknowledged is the list of
    outstanding items shown at sign-off. links (Step 9, src/lineage.py's
    signoff_links) adds the figure-check flags acknowledged, the input
    files and the SHA-256 of the result signed."""
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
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
        "break_count": len(state.breaks),
        "break_counts": state.break_counts,
        "resolutions": len(state.resolutions),
    }
    record.update(signed.record(acknowledged))
    if links:
        record.update(links)
    return record


def record_run(state, signed, acknowledged, links=None):
    """Record one signed-off reconciliation in the Streamlit session audit trail."""
    import streamlit as st
    record = build_audit_record(state, signed, acknowledged, links)
    if AUDIT_KEY not in st.session_state:
        st.session_state[AUDIT_KEY] = []
    st.session_state[AUDIT_KEY].insert(0, record)
    return record


def get_runs():
    """Return the session audit trail (newest first), or an empty list."""
    import streamlit as st
    return st.session_state.get(AUDIT_KEY, [])
