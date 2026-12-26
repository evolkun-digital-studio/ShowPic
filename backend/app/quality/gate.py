"""What keep and download ask before an image leaves: the shared contract's gate, plus a testing override.

QA_ALLOW_UNVERIFIED=true (default false, ignored when ENVIRONMENT is production) lets through images that are blocked
ONLY by checks nobody could run (UNKNOWN). A measured FAIL, an unreadable report and an empty report stay blocked.
The stored report is not touched, so turning the setting off blocks the same images again.
"""

from app.contracts.quality import AcceptanceDecision, QAVerdict, gate_for_output
from app.core.config import settings


def override_enabled() -> bool:
    return settings.qa_allow_unverified and settings.environment.strip().lower() not in ("production", "prod")


def decide(qa_details: dict | None) -> tuple[AcceptanceDecision, bool]:
    """(decision, unverified). unverified: accepted only because of the testing override, so never charged."""
    decision = gate_for_output(qa_details)
    if decision.accepted or not override_enabled() or not decision.blocking:
        return decision, False
    if any(c.effective_verdict() != QAVerdict.UNKNOWN for c in decision.blocking):
        return decision, False
    return AcceptanceDecision(True, decision.blocking, "Testing override: not every check could be run"), True
