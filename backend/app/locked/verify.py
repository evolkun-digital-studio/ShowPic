"""The QualityReport (app.contracts.quality) written for every reference-locked output.

This module records what holds by construction: which library photo and garment were bound to the request, that the
composite has the master's exact dimensions, and the protected-pixel diff. The garment itself is checked by
app.quality.checks (measured) and app.quality.inspector (optional vision model); a garment check nobody ran is a
mandatory UNKNOWN, never a PASS.

Identity and pose are the head, hands and scene of the library photograph, so they are proven by the pixel diff, but
only as far as the protected outlines are right: until a person has signed off the photo's outlines (regions.json
"reviewed_by", or an approved P1 bundle) identity_pose_unchanged stays UNKNOWN. With settings.locked_face_variation
the face is redrawn deliberately, so that check can never PASS: it stays mandatory and UNKNOWN, naming the setting,
because nothing measures whether the head kept its position and hair once the head is inside the edit. What still
holds by construction stays in protected_pixels_unchanged (hands, limbs, scene, framing).
"""

from app.contracts.quality import QAVerdict, QualityCheck, QualityReport
from app.locked.composite import CompositeResult
from app.quality import checks, inspector

PRODUCER = "locked.verify@2"

# Every one of these must appear in a report; the ones no gate produced are added as UNKNOWN
MANDATORY_GARMENT_CHECKS = (*checks.GARMENT_CHECKS, *inspector.ASPECTS)
NOT_MEASURED = "This was not checked"
FACE_VARIATION_REASON = (
    "Face variation is on: the face was changed on purpose, and because the head is inside the edit nothing here "
    "proves that it kept its position, angle and hair, which the prompt asks for but no check measures. Mandatory "
    "and UNKNOWN on purpose - the head of such an image has to be looked at. Everything outside the garment and "
    "the head is still unchanged by construction: see protected_pixels_unchanged."
)


def _check(name, ok: bool | None, reason_fail: str, *, metric=None, reason_unknown="", code="") -> QualityCheck:
    if ok is None:
        return QualityCheck(name, QAVerdict.UNKNOWN, True, reason_unknown, metric, producer=PRODUCER)
    return QualityCheck(
        name, QAVerdict.PASS if ok else QAVerdict.FAIL, True, "" if ok else reason_fail, metric,
        producer=PRODUCER, code="" if ok else code,
    )  # fmt: skip


def report(
    *,
    comp: CompositeResult,
    expected_master_sha256: str,
    sent_master_sha256: str,
    expected_garment_sha256: str,
    sent_garment_sha256: str,
    master_size: tuple[int, int],
    colour_score: float | None,
    garment_checks: list[QualityCheck] | None = None,
    regions_reviewed: bool = True,
    face_variation: bool = False,
) -> QualityReport:
    checks_ = [
        _check("library_photo_bound", sent_master_sha256 == expected_master_sha256,
               "The image sent was not the selected library photograph"),
        _check("garment_bound", sent_garment_sha256 == expected_garment_sha256,
               "The garment sent was not the customer's uploaded garment"),
        _check("framing_preserved", comp.size == tuple(master_size),
               f"Composite is {comp.size}, the library photograph is {tuple(master_size)}"),
        _check(
            "protected_pixels_unchanged",
            None if not comp.protected_checked else comp.protected_changed == 0,
            f"{comp.protected_changed} protected pixels differ from the library photograph",
            metric=comp.protected_changed,
            reason_unknown="No approved mask bundle for this library photograph: preservation cannot be proven",
            code=checks.PROTECTED_REGION_CHANGED,
        ),
    ]  # fmt: skip
    # identity, pose, hair, background and framing are protected pixels: equal by construction and re-checked
    kept = comp.protected_checked and comp.protected_changed == 0
    if face_variation:
        # The face was changed on purpose, so this check cannot PASS. It must not be NOT_APPLICABLE either: that
        # would retire the whole check, and with it the pose, hair and head position the prompt still demands,
        # letting an unchecked head through the gate. UNKNOWN is the honest verdict, and it blocks acceptance.
        checks_.append(
            QualityCheck(
                "identity_pose_unchanged", QAVerdict.UNKNOWN, True, FACE_VARIATION_REASON,
                metric=comp.protected_changed, producer=PRODUCER,
            )  # fmt: skip
        )
    else:
        checks_.append(
            _check(
                "identity_pose_unchanged",
                True if kept and regions_reviewed else None,
                "",
                metric=comp.protected_changed,
                reason_unknown="The face, hair and hand outlines of this library photograph have not been signed off"
                " yet"
                if kept
                else "Model identity and pose are only proven with protected-pixel masks",
            )
        )
    checks_ += garment_checks or []
    have = {c.name for c in checks_}
    checks_ += [
        QualityCheck(n, QAVerdict.UNKNOWN, True, NOT_MEASURED, producer=PRODUCER)
        for n in MANDATORY_GARMENT_CHECKS
        if n not in have
    ]
    if colour_score is not None:
        checks_.append(
            QualityCheck(
                "legacy_colour_score",
                QAVerdict.NOT_APPLICABLE,
                False,
                "Informational: uncalibrated colour similarity from the legacy QA",
                colour_score,
                producer="ai.qa",
            )
        )
    return QualityReport(tuple(checks_))
