"""The QualityReport (app.contracts.quality) written for every reference-locked output.

P2 records what it can establish by construction: which library photo and garment were bound to the request,
that the composite has the master's exact dimensions, and the protected-pixel diff from the CompositeResult.
Garment-identity gates (colour, logo/print/text, texture, internal-label occlusion) are P3's (plan P3-03..06,
`backend/app/quality/**`); until they exist they are recorded as mandatory UNKNOWN, never as PASS. The existing
colour score (app.ai.qa) is reported as an optional, uncalibrated measurement for reviewers.

Face refresh (settings.locked_face_refresh): the model's identity is meant to change, so "identity unchanged" is
no longer a goal. The mandatory check becomes `pose_unchanged` (body, hair and background are still protected
pixels), and `face_refresh` is an informational check carrying the measured face-to-body skin colour gap from
app.locked.refine. Expression is asked for in the prompt but not measured: reviewers see it in the image.

Consequence, on purpose: with no approved mask bundle (P1-03) or no P3 garment gates, a locked output is blocked
from keep and download. Nothing here claims a check passed that was not measured.
"""

from app.contracts.quality import QAVerdict, QualityCheck, QualityReport
from app.locked.composite import CompositeResult

PRODUCER = "locked.verify@1"

# Mandatory garment checks that need P3's gates. One place to change when they land.
FACE_VARIATION_REASON = (
    "The face is repainted on purpose (locked_face_variation), so identity cannot be matched against the library "
    "photograph; the pose, hair and head position are still unverified without an approved mask bundle"
)

SCENE_VARIATION_NOTE = (
    "The surroundings are rebuilt on purpose (locked_scene_variation) and not measured: check contact shadows, "
    "perspective and edges around the person by eye"
)

PHYSIQUE_NOTE = (
    "The build is made slightly more athletic on purpose (locked_physique) and not measured: check anatomy, garment "
    "fit and logo shape by eye"
)

PENDING_P3_CHECKS = {
    "garment_external_details": "External logos, prints and construction are not verified yet (P3 gate pending)",
    "garment_internal_label_occluded": "Inside labels are not verified as hidden yet (P3 gate pending)",
    "garment_colour_texture": "Colour and texture are not verified against calibrated thresholds yet (P3 gate pending)",
    "identity_pose_unchanged": "Model identity and pose are only proven with an approved mask bundle",
}
# The same, with face refresh: identity changes on purpose, only the pose must not
FACE_REFRESH_IDENTITY = ("pose_unchanged", "Pose, hair and background are only proven with an approved mask bundle")


def _check(name, ok: bool | None, reason_fail: str, *, metric=None, mandatory=True, reason_unknown="") -> QualityCheck:
    if ok is None:
        return QualityCheck(name, QAVerdict.UNKNOWN, mandatory, reason_unknown, metric, producer=PRODUCER)
    return QualityCheck(
        name, QAVerdict.PASS if ok else QAVerdict.FAIL, mandatory, "" if ok else reason_fail, metric,
        producer=PRODUCER,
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
    face_refresh: bool = False,
    face_variation: bool = False,
    scene_variation: bool = False,
    physique: bool = False,
) -> QualityReport:
    checks = [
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
        ),
    ]  # fmt: skip
    pending_all = dict(PENDING_P3_CHECKS)
    if face_variation:
        pending_all["identity_pose_unchanged"] = FACE_VARIATION_REASON
    identity = "identity_pose_unchanged"
    if face_refresh:
        identity = FACE_REFRESH_IDENTITY[0]
        if "identity_pose_unchanged" in pending_all:
            del pending_all["identity_pose_unchanged"]
            pending_all[identity] = FACE_REFRESH_IDENTITY[1]
    if comp.protected_checked and comp.protected_changed == 0 and (face_refresh or not face_variation):
        # identity, pose, hair, background and framing are protected pixels: equal by construction and re-checked
        checks.append(_check(identity, True, "", metric=0))
    pending = {k: v for k, v in pending_all.items() if not any(c.name == k for c in checks)}
    checks += [QualityCheck(k, QAVerdict.UNKNOWN, True, v, producer=PRODUCER) for k, v in pending.items()]
    if face_refresh:
        skin = (comp.refine or {}).get("skin") or {}
        gap = skin.get("delta_ab_after")
        note = "Face replaced on purpose (same expression asked for); metric: face-to-body skin colour gap, CIE76 a*b*"
        if not comp.face_refresh:
            note = "Face refresh asked for, but the approved mask bundle has no face mask: the original face was kept"
        elif not skin.get("applied"):
            note += f" (no correction: {skin.get('reason', 'not run')})"
        checks.append(QualityCheck("face_refresh", QAVerdict.NOT_APPLICABLE, False, note, gap, producer=PRODUCER))
    if scene_variation:
        checks.append(QualityCheck("scene_variation", QAVerdict.NOT_APPLICABLE, False, SCENE_VARIATION_NOTE,
                                   producer=PRODUCER))  # fmt: skip
    if physique:
        checks.append(QualityCheck("physique", QAVerdict.NOT_APPLICABLE, False, PHYSIQUE_NOTE, producer=PRODUCER))
    if colour_score is not None:
        checks.append(
            QualityCheck(
                "legacy_colour_score",
                QAVerdict.NOT_APPLICABLE,
                False,
                "Informational: uncalibrated colour similarity from the legacy QA",
                colour_score,
                producer="ai.qa",
            )
        )
    return QualityReport(tuple(checks))
