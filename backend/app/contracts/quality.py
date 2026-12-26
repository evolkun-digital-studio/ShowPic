"""Shared contract: QAVerdict / QualityCheck / QualityReport and the customer acceptance gate.

STATUS: PROPOSED (Phase 0C). Drafted by P2 (Navneet), to be approved by P3 (RK, owns the checks that produce
reports) and P1 (RU, owns the library/visibility facts some checks use). Frozen once approved: additive changes
only, bump CONTRACT_VERSION.

Rules this encodes (product constraints):
- Every check has a verdict: PASS, FAIL, UNKNOWN or NOT_APPLICABLE.
- A mandatory check that is FAIL or UNKNOWN blocks customer acceptance: the image cannot be kept, charged or
  downloaded as accepted. UNKNOWN is never treated as a pass (e.g. unreadable logo text, unverifiable region).
- NOT_APPLICABLE needs a reason (e.g. "garment has no visible text"); without one it counts as UNKNOWN.
- Optional (non-mandatory) checks never block; they are shown to reviewers.
- An empty report, or one with no mandatory check, is not evidence of quality: blocked (UNKNOWN).

Where reports live today: outputs.qa_details["quality_report"] (JSON, `QualityReport.to_dict()`), written by the
generation pipeline. Outputs of the legacy (pre reference-locked) path carry no report; see `gate_for_output`.
"""

from dataclasses import dataclass, field
from enum import StrEnum

CONTRACT_VERSION = "0.2.0"  # 0.2.0 (PROPOSED, additive): QualityCheck.code, a machine-readable failure reason
REPORT_KEY = "quality_report"


class QAVerdict(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"
    NOT_APPLICABLE = "NOT_APPLICABLE"


@dataclass(frozen=True)
class QualityCheck:
    """One measured property, e.g. protected_pixels_unchanged, garment_colour_delta_e, logo_text_match."""

    name: str
    verdict: QAVerdict
    mandatory: bool
    reason: str = ""  # required for FAIL, UNKNOWN and NOT_APPLICABLE: shown to reviewers, drives repair choice
    metric: float | None = None  # the measured value, when there is one (e.g. 0 changed protected pixels)
    threshold: float | None = None
    calibrated: bool = False  # True only when the threshold was validated on held-out human-labelled data
    producer: str = ""  # module + version that produced it, e.g. "qa.protected_pixels@1"
    code: str = ""  # failure reason for FAIL, e.g. SLEEVE_LENGTH_MISMATCH (app.quality.checks); picks the repair

    def effective_verdict(self) -> QAVerdict:
        if self.verdict == QAVerdict.NOT_APPLICABLE and not self.reason.strip():
            return QAVerdict.UNKNOWN
        return self.verdict


@dataclass(frozen=True)
class AcceptanceDecision:
    accepted: bool
    blocking: tuple[QualityCheck, ...] = ()
    summary: str = ""


@dataclass(frozen=True)
class QualityReport:
    checks: tuple[QualityCheck, ...] = field(default_factory=tuple)
    contract_version: str = CONTRACT_VERSION

    def acceptance(self) -> AcceptanceDecision:
        mandatory = [c for c in self.checks if c.mandatory]
        if not mandatory:
            return AcceptanceDecision(False, (), "No mandatory quality check was recorded (UNKNOWN)")
        blocking = tuple(c for c in mandatory if c.effective_verdict() in (QAVerdict.FAIL, QAVerdict.UNKNOWN))
        if blocking:
            names = ", ".join(f"{c.name}={c.effective_verdict().value}" for c in blocking)
            return AcceptanceDecision(False, blocking, f"Blocked by mandatory checks: {names}")
        return AcceptanceDecision(True, (), "All mandatory checks passed")

    def failures(self) -> tuple[QualityCheck, ...]:
        """Mandatory checks that were measured and failed (UNKNOWN is not a failure, though it blocks as well)."""
        return tuple(c for c in self.checks if c.mandatory and c.effective_verdict() == QAVerdict.FAIL)

    def to_dict(self) -> dict:
        return {
            "contract_version": self.contract_version,
            "checks": [
                {
                    "name": c.name,
                    "verdict": c.verdict.value,
                    "mandatory": c.mandatory,
                    "reason": c.reason,
                    "metric": c.metric,
                    "threshold": c.threshold,
                    "calibrated": c.calibrated,
                    "producer": c.producer,
                    "code": c.code,
                }
                for c in self.checks
            ],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "QualityReport":
        """Strict: an unreadable report is not silently accepted. Unknown verdict strings become UNKNOWN."""
        checks = []
        for raw in data.get("checks") or []:
            try:
                verdict = QAVerdict(raw.get("verdict"))
            except ValueError:
                verdict = QAVerdict.UNKNOWN
            checks.append(
                QualityCheck(
                    name=str(raw.get("name") or "unnamed"),
                    verdict=verdict,
                    mandatory=bool(raw.get("mandatory", True)),  # missing flag: assume it matters
                    reason=str(raw.get("reason") or ""),
                    metric=raw.get("metric"),
                    threshold=raw.get("threshold"),
                    calibrated=bool(raw.get("calibrated", False)),
                    producer=str(raw.get("producer") or ""),
                    code=str(raw.get("code") or ""),
                )
            )
        return cls(tuple(checks), str(data.get("contract_version") or "unknown"))


def gate_for_output(qa_details: dict | None) -> AcceptanceDecision:
    """The acceptance gate used by keep and download.

    - Output with a recorded quality report: the report decides (mandatory FAIL / UNKNOWN blocks).
    - A report that is present but not a JSON object: blocked (UNKNOWN), never accepted.
    - Legacy output with no report (current generation path, colour QA only, which has no mandatory checks):
      accepted as today. DECISION PENDING at the Phase 0C gate: the reference-locked path must always write a
      report; whether legacy outputs stay keepable is a product decision, not a default this module invents.
    """
    raw = (qa_details or {}).get(REPORT_KEY)
    if raw is None:
        return AcceptanceDecision(True, (), "Legacy output without a quality report (pre reference-locked path)")
    if not isinstance(raw, dict):
        return AcceptanceDecision(False, (), "Quality report unreadable (UNKNOWN)")
    return QualityReport.from_dict(raw).acceptance()
