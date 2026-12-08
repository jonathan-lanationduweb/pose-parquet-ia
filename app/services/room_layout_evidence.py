"""Room layout evidence — a model-independent description of the room structure.

Placement Engine V1 (flag ``PPAI_PLACEMENT_ENGINE_V1``, OFF by default). Every source of room
structure (the existing ADE20K semantic labels, an experimental room-layout model such as uLayout,
a future model) is converted HERE into the same small internal format. The placement engine and the
renderer never see a model-specific format: replacing uLayout tomorrow means writing one parser.

Coordinates: image pixels of the analysed photo (x right, y down). Lines are homogeneous (a, b, c).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from app.services.camera_geometry import Segment

ADE20K_WALL = 0
ADE20K_FLOOR = 3
ADE20K_CEILING = 5
#: Structural classes that may bound the floor (wall, building, window, door, column).
STRUCTURAL = (0, 1, 8, 14, 42)
GROUPS = ("ROOM_LAYOUT", "LINE_GEOMETRY", "SEMANTICS", "IMAGE_BOUNDARIES", "CAMERA_PRIOR")


@dataclass
class RoomLayoutEvidence:
    """What one source says about the room, in a model-independent format."""

    source: str  # e.g. 'semantic-ade20k', 'ulayout-mp3d'
    group: str  # one of GROUPS: two outputs of the same group are NOT independent confirmations
    width: int
    height: int
    #: Straight pieces of the floor/wall junction (lines lying ON the floor plane).
    floor_wall_boundary: list[Segment] = field(default_factory=list)
    #: Straight pieces of the ceiling/wall junction (horizontal 3D lines, parallel to floor ones).
    ceiling_wall_boundary: list[Segment] = field(default_factory=list)
    #: Wall/wall corners (vertical 3D lines), as image segments.
    wall_wall_corners: list[Segment] = field(default_factory=list)
    #: Horizon as a homogeneous image line (accepts roll), when the source provides one.
    horizon: tuple[float, float, float] | None = None
    #: Vertical vanishing direction (homogeneous), when known.
    vertical_direction: tuple[float, float, float] | None = None
    #: Horizontal vanishing points proposed by the source: {"vp": (x, y, w), "support": float}.
    horizontal_direction_candidates: list[dict[str, Any]] = field(default_factory=list)
    #: Floor region according to this source (HxW bool), optional.
    floor_mask: np.ndarray | None = None
    confidence: float = 0.0
    notes: list[str] = field(default_factory=list)

    def structural_segments(self) -> list[Segment]:
        return [*self.floor_wall_boundary, *self.ceiling_wall_boundary]

    def to_report(self) -> dict[str, Any]:
        def seg(s: Segment) -> list[float]:
            return [
                round(s.x0 / self.width, 4),
                round(s.y0 / self.height, 4),
                round(s.x1 / self.width, 4),
                round(s.y1 / self.height, 4),
            ]

        return {
            "source": self.source,
            "group": self.group,
            "floorWallBoundary": [seg(s) for s in self.floor_wall_boundary],
            "ceilingWallBoundary": [seg(s) for s in self.ceiling_wall_boundary],
            "wallWallCorners": [seg(s) for s in self.wall_wall_corners],
            "horizon": normalised_line(self.horizon, self.width, self.height),
            "verticalDirection": normalised_point(self.vertical_direction, self.width, self.height),
            "horizontalDirectionCandidates": [
                {
                    "vp": normalised_point(c["vp"], self.width, self.height),
                    "support": round(c["support"], 3),
                }
                for c in self.horizontal_direction_candidates
            ],
            "confidence": round(self.confidence, 3),
            "notes": self.notes,
        }


def normalised_point(p: Any, w: int, h: int) -> list[float] | None:
    if p is None:
        return None
    x, y, z = (float(v) for v in p)
    return [x / w, y / h, z] if abs(z) > 1e-12 else [x / w, y / h, 0.0]


def normalised_line(line: Any, w: int, h: int) -> list[float] | None:
    """Line a x + b y + c = 0 in pixels -> same line in normalised (x/w, y/h) coordinates."""
    if line is None:
        return None
    a, b, c = (float(v) for v in line)
    n = math.hypot(a * w, b * h) or 1.0
    return [a * w / n, b * h / n, c / n]


def boundary_pieces(
    boundary: np.ndarray, *, min_frac: float = 0.05, max_pieces: int = 24
) -> list[Segment]:
    """Straight pieces of a 1-px boundary image (probabilistic Hough). Longest first."""
    h, w = boundary.shape
    diag = math.hypot(w, h)
    lines = cv2.HoughLinesP(
        boundary.astype(np.uint8) * 255,
        1,
        np.pi / 360,
        threshold=max(12, int(diag * 0.02)),
        minLineLength=diag * min_frac,
        maxLineGap=diag * 0.012,
    )
    if lines is None:
        return []
    segs = [Segment(float(a), float(b), float(c), float(d)) for a, b, c, d in lines.reshape(-1, 4)]
    segs.sort(key=lambda s: -s.length)
    kept: list[Segment] = []
    for s in segs:  # drop near-duplicates (same line, overlapping)
        if any(_same_line(s, k) for k in kept):
            continue
        kept.append(s)
        if len(kept) >= max_pieces:
            break
    return kept


def _same_line(a: Segment, b: Segment, tol_deg: float = 2.0, tol_px: float = 4.0) -> bool:
    da = math.degrees(math.atan2(a.y1 - a.y0, a.x1 - a.x0)) % 180
    db = math.degrees(math.atan2(b.y1 - b.y0, b.x1 - b.x0)) % 180
    if min(abs(da - db), 180 - abs(da - db)) > tol_deg:
        return False
    mx, my = a.midpoint
    la = b.line
    return bool(abs(la[0] * mx + la[1] * my + la[2]) < tol_px)


def semantic_evidence(labels: np.ndarray, floor_mask: np.ndarray) -> RoomLayoutEvidence:
    """Floor/wall and ceiling/wall junctions read in the EXISTING ADE20K labels (no new model)."""
    h, w = labels.shape
    k = np.ones((5, 5), np.uint8)
    floor = floor_mask.astype(bool)
    wall = np.isin(labels, STRUCTURAL)
    ceiling = labels == ADE20K_CEILING
    near_wall = cv2.dilate(wall.astype(np.uint8), k) > 0
    floor_edge = floor & ~(cv2.erode(floor.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
    fw = floor_edge & near_wall
    ceil_edge = ceiling & ~(cv2.erode(ceiling.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
    cw = ceil_edge & near_wall
    ev = RoomLayoutEvidence(
        source="semantic-ade20k",
        group="SEMANTICS",
        width=w,
        height=h,
        floor_wall_boundary=boundary_pieces(fw),
        ceiling_wall_boundary=boundary_pieces(cw),
        floor_mask=floor,
    )
    total = sum(s.length for s in ev.floor_wall_boundary)
    ev.confidence = float(min(1.0, total / max(1.0, 0.8 * w)))
    ev.notes.append("floor/wall = floor-mask edge adjacent to wall/door/window labels")
    return ev


def parse_ulayout(payload: dict[str, Any], width: int, height: int) -> RoomLayoutEvidence:
    """uLayout experiment output (see experiments/room-layout-ulayout) -> internal evidence.

    Expected payload (written by the isolated experiment, image pixel coordinates):
      {"model": str, "floorBoundary": [[x, y], ...], "ceilingBoundary": [[x, y], ...] | null,
       "corners": [x, ...], "horizon": [a, b, c] | null, "confidence": float}
    """
    if not isinstance(payload, dict) or "floorBoundary" not in payload:
        raise ValueError("not a uLayout evidence payload")
    ev = RoomLayoutEvidence(
        source=str(payload.get("model", "ulayout")),
        group="ROOM_LAYOUT",
        width=width,
        height=height,
        confidence=float(payload.get("confidence") or 0.0),
    )

    def raster(points: Any) -> np.ndarray:
        img = np.zeros((height, width), np.uint8)
        pts = [
            (int(round(x)), int(round(y)))
            for x, y in (points or [])
            if math.isfinite(x) and math.isfinite(y) and 0 <= x < width and 0 <= y < height
        ]
        gap_x, gap_y = max(8, int(0.03 * width)), max(8, int(0.05 * height))
        for a, b in zip(pts[:-1], pts[1:], strict=False):
            # Consecutive model columns map a few photo pixels apart: link them unless the
            # boundary jumps (occlusion or a column outside the photo).
            if abs(a[0] - b[0]) <= gap_x and abs(a[1] - b[1]) <= gap_y:
                cv2.line(img, a, b, 1, 1)
        return img > 0

    ev.floor_wall_boundary = boundary_pieces(raster(payload.get("floorBoundary")))
    if payload.get("ceilingBoundary"):
        ev.ceiling_wall_boundary = boundary_pieces(raster(payload["ceilingBoundary"]))
    for x in payload.get("corners") or []:
        if 0 <= x < width:
            ev.wall_wall_corners.append(Segment(float(x), 0.0, float(x), float(height)))
    if payload.get("horizon"):
        a, b, c = payload["horizon"]
        ev.horizon = (float(a), float(b), float(c))
    if payload.get("floorMask") is not None:
        ev.floor_mask = np.asarray(payload["floorMask"], bool)
    ev.notes.append("converted from uLayout boundary columns; model format not propagated")
    return ev
