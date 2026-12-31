"""A model sheet (one picture with many views of ONE person) -> proposed crops, one per view.

The content is found first (figures, faces, tiles); a known sheet layout then only supplies names, by order and rough
position. So views may be unevenly spaced, wider than expected or missing. Captions are never read: text on an upload is
not trusted. Every proposal carries a confidence and the reasons it needs a look; a sheet nothing is recognised on
returns no regions and the administrator draws them.

Boxes are normalised (x, y, w, h in 0..1) on the upright full-resolution original.
"""

import io
from dataclasses import dataclass, field

import cv2
import numpy as np
from PIL import Image

from app.ai import imaging
from app.identity import faces
from app.locked import refine

WORK_SIDE = 1600  # content is found on a copy this size; crops always come from the original
MAX_PIXELS = 40_000_000
MIN_SIDE = 512

# role -> does the crop have to contain the face / may it be used as an identity image
UPPER = ("front", "three_quarter", "left_profile", "back", "right_profile", "face_closeup", "high_angle")
LOWER = ("hair_hairline", "eyes_eyebrows", "nose_freckles", "lips_jawline", "skin_texture", "hands_fingers",
         "feet_ankles", "colour_palette")  # fmt: skip
PHOTO_ROLES = ("full_body",)
ROLES = (*UPPER, *LOWER, *PHOTO_ROLES, "other")
FACE_ROLES = frozenset({"front", "three_quarter", "left_profile", "right_profile", "face_closeup", "high_angle",
                        "full_body"})  # fmt: skip
PORTRAIT_ROLES = ("face_closeup", "front")  # may be the main identity portrait, best first
# where each view's centre sits across the known layout; only used to name what was found
UPPER_X = (0.085, 0.20, 0.306, 0.406, 0.506, 0.70, 0.896)
LOWER_X = (0.071, 0.206, 0.335, 0.454, 0.573, 0.693, 0.813, 0.933)


class SheetError(ValueError):
    """code is stable (shown by the UI); the text is for people."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class Region:
    role: str
    box: tuple[float, float, float, float]
    confidence: float
    flags: list[str] = field(default_factory=list)


def open_original(data: bytes) -> Image.Image:
    """Decoded, upright, sRGB, full resolution."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format not in ("PNG", "JPEG", "WEBP"):
                raise SheetError("unsupported_type", "Use a JPEG, PNG or WebP image")
            w, h = im.size
            if w * h > MAX_PIXELS:
                raise SheetError("too_large", "This image has too many pixels (40 megapixels at most)")
            if min(w, h) < MIN_SIDE:
                raise SheetError("too_small", f"This image is too small ({w}x{h}); the short side needs {MIN_SIDE} px")
        return imaging.load(data)
    except SheetError:
        raise
    except Exception as exc:
        raise SheetError("unreadable", "This file could not be read as an image") from exc


def open_original_crop(data: bytes) -> Image.Image:
    """One of our own stored crops (any size)."""
    return imaging.load(data)


def _foreground(rgb: np.ndarray) -> np.ndarray:
    """Pixels that are not the plain backdrop: coloured (skin, hair) or clearly darker. White clothing on a
    white backdrop is missed, so a figure may come out in parts (_join, _join_near)."""
    lab = cv2.cvtColor(rgb.astype(np.float32) / 255.0, cv2.COLOR_RGB2LAB)
    edge = np.concatenate([lab[:8].reshape(-1, 3), lab[-8:].reshape(-1, 3), lab[:, :8].reshape(-1, 3),
                           lab[:, -8:].reshape(-1, 3)])  # fmt: skip
    bg = np.median(edge, axis=0)
    chroma = np.linalg.norm(lab[..., 1:] - bg[1:], axis=2)
    dl = lab[..., 0] - bg[0]
    return ((chroma > 8) | (dl < -28)).astype(np.uint8)


@dataclass
class _Blob:
    box: list[int]  # x0, y0, x1, y1
    labels: set[int]
    area: int

    @property
    def w(self):
        return self.box[2] - self.box[0]

    @property
    def h(self):
        return self.box[3] - self.box[1]

    @property
    def cx(self):
        return (self.box[0] + self.box[2]) / 2


def _merge(a: _Blob, b: _Blob) -> _Blob:
    box = [min(a.box[0], b.box[0]), min(a.box[1], b.box[1]), max(a.box[2], b.box[2]), max(a.box[3], b.box[3])]
    return _Blob(box, a.labels | b.labels, a.area + b.area)


def _overlap(a0, a1, b0, b1) -> float:
    return max(0, min(a1, b1) - max(a0, b0)) / max(1, min(a1 - a0, b1 - b0))


def _blobs(mask: np.ndarray) -> tuple[list[_Blob], np.ndarray]:
    h = mask.shape[0]
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out = []
    for i in range(1, n):
        x, y, w, bh, area = (int(v) for v in stats[i])
        if bh < 0.03 * h or area < 0.0004 * mask.size:  # captions, dust
            continue
        out.append(_Blob([x, y, x + w, y + bh], {i}, area))
    return out, labels


def _bands(blobs: list[_Blob], height: int) -> list[tuple[int, int]]:
    """Rows of content separated by empty rows."""
    used = np.zeros(height + 1, bool)
    for b in blobs:
        used[b.box[1] : b.box[3]] = True
    bands, start = [], None
    for y, on in enumerate(used):
        if on and start is None:
            start = y
        elif not on and start is not None:
            bands.append((start, y))
            start = None
    return [b for b in bands if b[1] - b[0] > 0.06 * height]


def _join(blobs: list[_Blob], share: float, part: float, cut: int | None = None) -> list[_Blob]:
    """Parts of one figure (white clothing splits the skin) are stacked over each other: join them.
    cut: the row where the picture of a close-up ends. Shoulders reach it, a standing figure next to them does not,
    so a part that reaches it only belongs to another part that does."""
    blobs = sorted(blobs, key=lambda b: -b.area)
    out: list[_Blob] = []
    for b in blobs:
        for i, o in enumerate(out):
            if cut is not None and (b.box[3] >= cut) != (o.box[3] >= cut):
                continue
            # a second large part is another figure whose box merely overlaps
            if _overlap(b.box[0], b.box[2], o.box[0], o.box[2]) >= share and b.area <= part * o.area:
                out[i] = _merge(o, b)
                break
        else:
            out.append(b)
    return sorted(out, key=lambda b: b.cx)


def _join_near(
    items: list[_Blob], labels: np.ndarray, rgb: np.ndarray, reach: float, cut: int | None = None
) -> list[_Blob]:
    """The arms, legs and head of one figure when its white clothes separate them: parts that nearly touch and lie
    above each other. Two parts that both show a face are two views, never one."""
    items = list(items)
    centres = [(x + w / 2, y + h / 2) for x, y, w, h in _face_boxes(rgb)]

    def has_face(b):
        own = np.isin(labels, list(b.labels))
        return any(own[int(y), int(x)] for x, y in centres)

    def near(a, b):
        limit = reach
        if cut is not None and max(a.box[3], b.box[3]) >= cut:
            if min(a.box[3], b.box[3]) < cut:
                return False
            limit = 2.5 * reach  # a white strap lies between the two parts of a shoulder
        elif _overlap(a.box[0], a.box[2], b.box[0], b.box[2]) < 0.3:
            return False
        x0, y0 = min(a.box[0], b.box[0]), min(a.box[1], b.box[1])
        x1, y1 = max(a.box[2], b.box[2]), max(a.box[3], b.box[3])
        sub = labels[y0:y1, x0:x1]
        dist = cv2.distanceTransform((~np.isin(sub, list(a.labels))).astype(np.uint8), cv2.DIST_L2, 3)
        return float(dist[np.isin(sub, list(b.labels))].min()) <= limit

    face = [has_face(b) for b in items]
    joined = True
    while joined:
        joined = False
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if (face[i] and face[j]) or not near(a, b):
                    continue
                items[i], face[i] = _merge(a, b), face[i] or face[j]
                del items[j], face[j]
                joined = True
                break
            if joined:
                break
    return sorted(items, key=lambda b: b.cx)


def _face_boxes(rgb: np.ndarray) -> list[tuple]:
    """Faces of the row, also the small ones: looked for in overlapping square windows."""
    h, w = rgb.shape[:2]
    side = min(h, w)
    out = []
    for x in range(0, max(1, w - side // 2), max(1, side // 2)):
        for bx, by, bw, bh in refine.detect_faces(rgb[:, x : x + side]):
            out.append((bx + x, by, bw, bh))
    return out


def _name(items: list[_Blob], roles: tuple[str, ...], centres: tuple[float, ...], width: int) -> dict[int, tuple]:
    """Order-preserving match of what was found to the layout's views: index -> (role, distance)."""
    n, m = len(items), len(roles)
    skip = 0.10  # cost of leaving a found item or a layout view unmatched
    cost = np.full((n + 1, m + 1), np.inf)
    move = np.zeros((n + 1, m + 1), int)
    cost[0] = np.arange(m + 1) * skip
    cost[:, 0] = np.arange(n + 1) * skip
    move[0, 1:], move[1:, 0] = 2, 1
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d = abs(items[i - 1].cx / width - centres[j - 1])
            cost[i, j], move[i, j] = min((cost[i - 1, j - 1] + d, 0), (cost[i - 1, j] + skip, 1), (cost[i, j - 1] + skip, 2))
    out, i, j = {}, n, m
    while i or j:
        if move[i, j] == 0:
            out[i - 1] = (roles[j - 1], abs(items[i - 1].cx / width - centres[j - 1]))
            i, j = i - 1, j - 1
        elif move[i, j] == 1:
            i -= 1
        else:
            j -= 1
    return out


def _clear_of_neighbours(b: _Blob, labels: np.ndarray, others: set[int], keep: tuple | None) -> tuple[list[int], bool]:
    """Trim the box on the side that loses least until no other figure shows inside. keep: the head, never cut.
    Returns (box, whether a neighbour is still visible)."""
    x0, y0, x1, y1 = b.box
    sub = labels[y0:y1, x0:x1]
    foreign = np.isin(sub, list(others)) if others else np.zeros(sub.shape, bool)
    ys, xs = np.nonzero(foreign)
    if len(xs) < 20:
        return list(b.box), False
    options = [
        [x0 + int(xs.max()) + 3, y0, x1, y1],
        [x0, y0 + int(ys.max()) + 3, x1, y1],
        [x0, y0, x0 + int(xs.min()) - 3, y1],
        [x0, y0, x1, y0 + int(ys.min()) - 3],
    ]
    if keep:
        kx, ky, kw, kh = keep
        options = [o for o in options if o[0] <= kx and o[1] <= ky and o[2] >= kx + kw and o[3] >= ky + kh]
    options = [o for o in options if o[2] - o[0] > 10 and o[3] - o[1] > 10]
    if not options:
        return list(b.box), True
    return max(options, key=lambda o: (o[2] - o[0]) * (o[3] - o[1])), False


def _evidence(role: str, q: dict) -> tuple[float, list[str]]:
    """How far the face found in the crop supports the proposed name."""
    yaw = q.get("yaw")
    if role == "back":
        return (1.0, []) if q["faces"] == 0 else (0.4, ["face_in_back_view"])
    if role not in FACE_ROLES:
        return 0.9, []
    if q["faces"] == 0:
        # a strict profile is often not detected; anything else should show a face
        return (0.7, []) if role.endswith("profile") else (0.4, ["no_face"])
    if q["faces"] > 1:
        return 0.4, ["several_faces"]
    flags = []
    if role in ("front", "face_closeup") and abs(yaw) > 0.16:
        flags.append("angle_unexpected")
    if role.endswith("profile") and abs(yaw) < 0.10:
        flags.append("angle_unexpected")
    return (0.6 if flags else 1.0), flags


def propose(image: Image.Image) -> list[Region]:
    """Regions of a sheet in the known arrangement: a row of figures above a row of detail tiles."""
    W, H = image.size
    k = min(1.0, WORK_SIDE / max(W, H))
    small = np.asarray(image.resize((round(W * k), round(H * k)), Image.Resampling.LANCZOS))
    h, w = small.shape[:2]
    mask = _foreground(small)
    blobs, labels = _blobs(mask)
    if not blobs:
        return []
    bands = _bands(blobs, h)
    if not bands:
        return []
    full = np.asarray(image)
    out: list[Region] = []
    tall = max(bands, key=lambda b: b[1] - b[0])
    for band in bands:
        inside = [b for b in blobs if band[0] <= b.box[1] < band[1]]
        upper = band == tall and band[1] - band[0] > 0.35 * h
        # detail tiles: everything stacked in one column is one tile (the palette's swatches)
        cut = band[1] - 2 if mask[band[1] - 2, :].mean() > 0.12 else None
        items = _join(inside, 0.55 if upper else 0.5, 0.35 if upper else 1.0, cut if upper else None)
        if upper:
            items = _join_near(items, labels, small, 0.03 * h, cut)
            items = [b for b in items if b.h > 0.45 * (band[1] - band[0])]
            names = _name(items, UPPER, UPPER_X, w)
        elif band[0] > tall[1]:
            items = [b for b in items if b.w > 0.02 * w]
            names = _name(items, LOWER, LOWER_X, w)
        else:
            continue
        for i, b in enumerate(items):
            role, off = names.get(i, ("other", 0.2))
            flags = [] if role != "other" else ["unknown_view"]
            x0, y0, x1, y1 = b.box
            q = {"faces": 0}
            if upper:
                pad = round(0.01 * h)
                b.box = [max(0, x0 - pad), max(band[0] - pad, y0 - pad, 0), min(w, x1 + pad), min(band[1], y1 + pad)]
                # a caption right above the head stays out: start below its lowest line
                caption = np.nonzero(mask[b.box[1] : y0, b.box[0] : b.box[2]].any(axis=1))[0]
                if len(caption):
                    b.box[1] = min(y0, b.box[1] + int(caption[-1]) + 3)
                part = full[round(b.box[1] / k) : round(b.box[3] / k), round(b.box[0] / k) : round(b.box[2] / k)]
                head = None
                if role in FACE_ROLES or role in ("other", "back"):
                    found = faces.locate_all(part)
                    if found:
                        fx, fy, fw, fh = (v * k for v in found[0].box)
                        head = (b.box[0] + fx - 0.1 * fw, b.box[1] + fy - 0.1 * fh, 1.2 * fw, 1.2 * fh)
                others = set().union(*(o.labels for o in items if o is not b)) if len(items) > 1 else set()
                box, still = _clear_of_neighbours(b, labels, others, head)
                if box != b.box:
                    flags.append("trimmed_overlap")
                if still:
                    flags.append("neighbour_visible")
                b.box = box
                part = full[round(box[1] / k) : round(box[3] / k), round(box[0] / k) : round(box[2] / k)]
                q = faces.measure(part)
            else:
                b.box = [x0, band[0], x1, band[1]]
            support, more = _evidence(role, q)
            confidence = round(max(0.05, min(1.0, support * (1 - 2.5 * off) * (0.85 if flags else 1.0))), 2)
            if confidence < 0.6 and not flags and not more:
                more = ["position_unexpected"]
            x0, y0, x1, y1 = b.box
            out.append(Region(role, tuple(round(v, 5) for v in (x0 / w, y0 / h, (x1 - x0) / w, (y1 - y0) / h)),
                              confidence, flags + more))  # fmt: skip
    # nothing that looks like a person: not a sheet we understand
    if not any(r.role in UPPER for r in out):
        return []
    return out


def crop(image: Image.Image, box, rotation: int = 0) -> Image.Image:
    """Cut from the full-resolution original. rotation: clockwise, 0/90/180/270."""
    W, H = image.size
    x, y, w, h = box
    px = (max(0, round(x * W)), max(0, round(y * H)), min(W, round((x + w) * W)), min(H, round((y + h) * H)))
    if px[2] - px[0] < 8 or px[3] - px[1] < 8:
        raise SheetError("empty_region", "This region is too small")
    out = image.crop(px)
    return out.rotate(-rotation, expand=True) if rotation % 360 else out
