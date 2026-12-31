"""Turn a customer's feedback into fixed instructions for the next image.

Three sources, strongest first:
1. this image: the newest feedback on it (buttons, and the written comment as interpreted by app.learning.interpret),
   plus the redo reason;
2. this customer: problems found on several of the workspace's recent images of the same garment type;
3. all customers: a weakness many separate workspaces reported, once an administrator enabled it (global_weaknesses).

Every word sent is written in this file or in app.learning.catalogue: no customer text enters a prompt, and nothing
here describes the person or their build. Off, no consent or any error = the prompt is unchanged.
"""

import logging
import uuid
from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import select

from app.core.config import settings
from app.db.models import Apparel, CorrectionOutcome, GenerationFeedback, GlobalWeakness
from app.db.session import sync_session
from app.learning import catalogue as cat
from app.learning import interpret, runtime

log = logging.getLogger(__name__)

VERSION = "corrections-2"
MAX_LINES = 3  # recurring and general problems only fill up to this; what the customer reported here is always sent

LINES = {
    "incorrect_garment": "GARMENT CHECK: the PRODUCT is the very item in image 2. Its cut, seams, print, pockets and "
        "fastenings match image 2; nothing is added, removed or simplified.",
    "wrong_colour": "COLOUR CHECK: the PRODUCT's fabric keeps the hue and depth of image 2. The scene may add shadow "
        "and highlight to it, never a different colour.",
    "incorrect_logo": "LOGO CHECK: copy every logo, letter and print of image 2 with the same letters, proportions, "
        "position and size. Folds may hide part of it; what shows is never redrawn, respelled or replaced.",
    "wrong_sleeves": "SLEEVE CHECK: compare each sleeve with image 2. A sleeve that reaches the wrist there reaches the "
        "wrist here, and a short sleeve ends at the same point of the upper arm. A bent arm does not shorten it.",
    "incorrect_fit": "FIT CHECK: the PRODUCT has the same looseness, shoulder drop and length as in image 2. Do not "
        "tailor, shorten or tighten it.",
    "unnatural_body": "HANDS CHECK: each hand has five separate fingers of natural length, every joint bends the way it "
        "can, and no limb is doubled, missing or merged with clothing.",
    "unrealistic_fabric": "FABRIC CHECK: the PRODUCT shows the weave, weight and texture of image 2, with folds that "
        "follow gravity and the pose. It never looks painted, plastic or perfectly smooth.",
    "poor_lighting": "LIGHT CHECK: light falls on the PRODUCT from the same direction, with the same softness and "
        "warmth, as on everything else in image 1, and it casts matching shadows.",
    "blurry": "SHARPNESS CHECK: the PRODUCT is in crisp focus, with its stitching and edges clearly resolved.",
}  # fmt: skip
# "poor_outfit" has no line: other clothes always stay as in the reference photo
REDO_PROBLEM = {"colour": "wrong_colour", "logo": "incorrect_logo", "print": "incorrect_garment", "fit": "incorrect_fit"}

INTRO = (
    "CORRECTIONS: the previous version was compared with image 2 and rejected for the problems below. Correct each of "
    "them. Every rule above still applies in full, and whatever is not named below stays exactly as those rules say. "
    "'Original' means the PRODUCT in image 2."
)
PREVIOUS = (
    "Image {n} is the PREVIOUS VERSION, attached only to show what went wrong. It is not the image to edit and not a "
    "source: copy nothing from it, and take everything from the images named above."
)


@dataclass
class Applied:
    prompt: str
    problems: list[str] = field(default_factory=list)  # signal codes, this image's own first
    issues: list[dict] = field(default_factory=list)  # this image's own corrections, to measure afterwards
    feedback_id: uuid.UUID | None = None
    shows_previous: bool = False


def issues_of(row) -> list[dict]:
    """The corrections of a saved rating, checked again: what the database holds is not trusted either."""
    stored = row.corrections if row.corrections_status == "ready" else None
    return interpret.validated(stored, row.signals)["issues"]


def newest(db, output_id, *, workspace_id):
    """The latest feedback on any version of this image. A newer rating, comment or deletion replaces older ones."""
    return db.scalar(
        select(GenerationFeedback)
        .where(GenerationFeedback.output_id == output_id, GenerationFeedback.workspace_id == workspace_id,
               GenerationFeedback.source == "explicit")
        .order_by(GenerationFeedback.created_at.desc(), GenerationFeedback.id).limit(1)
        .execution_options(populate_existing=True)
    )  # fmt: skip


def current(db, output_id, *, workspace_id):
    """(feedback row, its corrections) that the next version of this image will get."""
    allowed = runtime.context(db, workspace_id)
    row = newest(db, output_id, workspace_id=workspace_id) if allowed else None
    if row is None or row.updated_at < allowed[1].ml_consent_at:
        return None, []
    return row, issues_of(row)


def not_helping(db, workspace_id) -> set[str]:
    """Categories whose corrections made this customer's images no better: not repeated in new shoots."""
    balance: Counter = Counter()
    rows = db.scalars(
        select(CorrectionOutcome).where(CorrectionOutcome.workspace_id == workspace_id)
        .order_by(CorrectionOutcome.created_at.desc()).limit(settings.learning_correction_window)
    )  # fmt: skip
    for row in rows:
        for category in {i["category"] for i in row.issues}:
            verdict = (row.checks.get(category) or {}).get("verdict")
            good = row.answer in ("yes", "partially") or (row.answer is None and verdict == "improved")
            bad = row.answer == "no" or (row.answer is None and verdict == "worse")
            balance[category] += good - bad
    return {category for category, n in balance.items() if n <= -2}


def recurring(db, ws, category: str) -> list[tuple[str, str]]:
    """(category, problem) found on enough different images of this garment type, most frequent first."""
    rows = db.scalars(
        select(GenerationFeedback)
        .join(Apparel, Apparel.id == GenerationFeedback.garment_id)
        .where(GenerationFeedback.workspace_id == ws.id, GenerationFeedback.source == "explicit",
               GenerationFeedback.updated_at >= ws.ml_consent_at, Apparel.category == category,
               GenerationFeedback.label.is_not(None) | GenerationFeedback.comment.is_not(None))
        .order_by(GenerationFeedback.updated_at.desc(), GenerationFeedback.id)
        .limit(settings.learning_correction_window)
    ).all()  # fmt: skip
    images: dict[str, set] = {}
    details: dict[tuple[str, str], set] = {}
    for row in rows:
        for issue in issues_of(row):
            images.setdefault(issue["category"], set()).add(row.output_id)
            details.setdefault((issue["category"], issue["problem"]), set()).add(row.output_id)
    enough = settings.learning_correction_min_images
    skip = not_helping(db, ws.id)
    found = []
    for name in sorted((c for c in images if len(images[c]) >= enough and c not in skip), key=lambda c: -len(images[c])):
        exact = [(len(ids), problem) for (c, problem), ids in details.items()
                 if c == name and problem != cat.GENERAL and len(ids) >= enough]  # fmt: skip
        found.append((name, max(exact)[1] if exact else cat.GENERAL))
    return found


def general(db, category: str) -> list[tuple[str, str]]:
    rows = db.scalars(
        select(GlobalWeakness).where(GlobalWeakness.enabled, GlobalWeakness.garment_category == category)
        .order_by(GlobalWeakness.images.desc(), GlobalWeakness.id)
    )  # fmt: skip
    return [(r.category, r.problem) for r in rows if r.category in cat.CORRECTION]


def _line(category: str, issues: list[dict]) -> str:
    details = [i["correction"] for i in issues if i["problem"] != cat.GENERAL or i["location"]]
    return LINES[cat.SIGNAL[category]] + ("".join(f" {d}." for d in details))


def build(db, prompt: str, *, workspace_id, output_id, category: str, redo_reason: str | None = None,
          previous_image: int | None = None, legacy: bool = False) -> Applied:  # fmt: skip
    """previous_image: 1-based position the previous version will have in the request, None = it is not sent.
    legacy: the request has no library photograph to edit, so the garment is image 1."""
    allowed = runtime.context(db, workspace_id)
    if not allowed:
        return Applied(prompt)
    row, issues = current(db, output_id, workspace_id=workspace_id)
    asked = cat.CATEGORY.get(REDO_PROBLEM.get(redo_reason or "", ""))
    if asked and asked not in {i["category"] for i in issues}:
        issues = [{"category": asked, "problem": cat.GENERAL, "location": None,
                   "correction": cat.correction(asked, cat.GENERAL)}, *issues]  # fmt: skip
    names = list(dict.fromkeys(i["category"] for i in issues))
    names.sort(key=lambda c: c != asked)
    lines = [_line(c, [i for i in issues if i["category"] == c]) for c in names]
    shows_previous = bool(names) and previous_image is not None
    if names:
        lines = [INTRO, *([PREVIOUS.format(n=previous_image)] if shows_previous else []), *lines]
    for c, problem in recurring(db, allowed[1], category) + general(db, category):
        if len(names) >= MAX_LINES:
            break
        if c not in names:
            names.append(c)
            lines.append(_line(c, [{"problem": problem, "location": None, "correction": cat.correction(c, problem)}]))
    if legacy:
        lines = [x if x.startswith("Image ") else x.replace("image 1", "the photograph").replace("image 2", "image 1")
                 for x in lines]  # fmt: skip
    return Applied("\n".join([prompt, *lines]), [cat.SIGNAL[c] for c in names], issues,
                   row.id if row is not None and issues_of(row) else None, shows_previous)  # fmt: skip


def apply(prompt: str, **about) -> Applied:
    """Called right before each provider request, so the newest feedback counts, and turning the switch off also
    reaches an image that is already being prepared."""
    try:
        with sync_session() as db:
            row, _ = current(db, about["output_id"], workspace_id=about["workspace_id"])
            waiting = row.id if row is not None and row.corrections_status == "pending" else None
        if waiting:  # regenerated before the queued job ran: read the comment now instead of ignoring it
            interpret.process(waiting)
        with sync_session() as db:
            return build(db, prompt, **about)
    except Exception:
        log.warning("Feedback corrections skipped; using the standard prompt", exc_info=True)
        return Applied(prompt)
