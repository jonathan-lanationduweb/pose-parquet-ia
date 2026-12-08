"""Photo-guided refinement of an existing visible-floor mask.

Classical graph cut using the existing foreground instances as bounded seeds. No model,
no camera/plane/material input. Runs once in the scene quality pass (and catalogue authoring), never
part of rotation, product change or a rendering frame.
"""

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class PhotoMaskResult:
    visible_floor: np.ndarray
    radius_px: int
    changed_pixels: int
    instances_refined: int


def refine_photo_mask(
    image_rgb: np.ndarray,
    floor_domain: np.ndarray,
    occluders: np.ndarray,
    immutable: np.ndarray | None = None,
    convex_envelope: bool = True,
    reference_shape: tuple[int, int] | None = None,
    junction_step: bool = False,
    model_floor: np.ndarray | None = None,
) -> PhotoMaskResult:
    shape = image_rgb.shape[:2]
    if floor_domain.shape != shape or occluders.shape != shape:
        raise ValueError("Masks must match original photo dimensions")
    domain = np.asarray(floor_domain, bool)
    prior = domain & ~np.asarray(occluders, bool)
    if not prior.any() or prior.all():
        return PhotoMaskResult(prior.copy(), 0, 0, 0)
    # `reference_shape`: a crop of a larger photo keeps the radius of the full photo.
    radius = max(8, min(24, round(max(reference_shape or shape) / 64)))
    fixed = np.zeros(shape, bool) if immutable is None else np.asarray(immutable, bool)
    protected, instances = _graph_cut(image_rgb, domain, occluders, fixed, radius, True)
    if not convex_envelope:
        # Photo Refiner Local Envelope V1 (flag): a second cut without the convex envelope
        # proposes the open floor that a merged instance (island + stools + chair) absorbed.
        # A proposal is released only if it continues the floor of the envelope cut: it must
        # touch it, and their junction must not be a photo contour (a low shelf that the model
        # calls floor ends on its front edge; open floor between legs does not).
        local, _ = _graph_cut(image_rgb, domain, occluders, fixed, radius, False)
        release = _continuous_release(
            image_rgb, domain & ~protected, domain & protected & ~local, occluders, radius,
            junction_step=junction_step,
        )
        if model_floor is not None and np.shape(model_floor) == shape:
            # Enclosed Floor Release V1 (flag): floor ENCLOSED by objects (between a toy, a
            # crib, a dresser and a rug) touches no visible floor, so the continuity test
            # cannot apply. It is released only if the model itself calls it floor AND its
            # colour is the visible floor's.
            release |= _enclosed_floor_release(
                image_rgb, domain & ~protected, domain & protected & ~local & ~release,
                np.asarray(model_floor, bool),
            )
        protected &= ~release
    visible = domain & ~protected
    return PhotoMaskResult(visible, radius, int(np.count_nonzero(visible != prior)), instances)


# Junction of a released proposal: measured > FAR_PX from any occluder (object edges are
# not floor contours); a contour is a median gradient > CONTOUR_RATIO x the nearby floor's.
FAR_PX = 8
CONTOUR_RATIO = 8.0
# Junction Step V1 (flag): a junction is an object contour only if the two sides really differ —
# a luminance step (median ratio outside [1/STEP_LUM, STEP_LUM]) or a chromaticity step
# (> STEP_CHROMA, in 1/100 of normalised rgb). Plank seams running along the junction raise the
# gradient without any step (H04: ratio 8.5, luminance 0.99, chroma 0.34); a shelf front or a
# rug border separates two different surfaces.
STEP_LUM = 1.25
STEP_CHROMA = 1.5


def _junction_step(
    image_rgb: np.ndarray, comp: np.ndarray, floor: np.ndarray, junction: np.ndarray, radius: int
) -> bool:
    band = cv2.dilate(junction.astype(np.uint8), np.ones((2 * radius + 1, 2 * radius + 1), np.uint8)).astype(bool)
    inside, outside = band & comp, band & floor & ~comp
    if inside.sum() < 20 or outside.sum() < 20:
        return True  # not measurable: keep treating it as a contour
    pixels = image_rgb.astype(np.float32) + 1.0
    total = pixels.sum(2)
    chroma = pixels / total[..., None]
    lum_ratio = float(np.median(total[inside]) / np.median(total[outside]))
    chroma_step = float(np.linalg.norm(np.median(chroma[inside], 0) - np.median(chroma[outside], 0))) * 100
    return not (1 / STEP_LUM <= lum_ratio <= STEP_LUM) or chroma_step > STEP_CHROMA


# Enclosed Floor Release V1: an enclosed proposal is floor if >= ENCLOSED_FLOOR_FRAC of it is
# model floor (ADE20K floor label) and its median colour matches the visible floor (chromaticity
# within ENCLOSED_CHROMA, in 1/100 of normalised rgb; luminance ratio within [1/STEP_LUM, STEP_LUM]).
# Tiny islands (< ENCLOSED_MIN_FRAC of the photo) are left alone.
ENCLOSED_FLOOR_FRAC = 0.85
ENCLOSED_CHROMA = 2.5
ENCLOSED_MIN_FRAC = 0.002


def _enclosed_floor_release(
    image_rgb: np.ndarray, floor: np.ndarray, proposal: np.ndarray, model_floor: np.ndarray
) -> np.ndarray:
    released = np.zeros(floor.shape, bool)
    if not floor.any() or not proposal.any():
        return released
    count, components, stats, _ = cv2.connectedComponentsWithStats(
        proposal.astype(np.uint8), connectivity=8
    )
    pixels = image_rgb.astype(np.float32) + 1.0
    total = pixels.sum(2)
    chroma = pixels / total[..., None]
    floor_lum = float(np.median(total[floor]))
    floor_chroma = np.median(chroma[floor], 0)
    reach = cv2.dilate(floor.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    min_area = ENCLOSED_MIN_FRAC * floor.size
    for label in range(1, count):
        if stats[label][4] < min_area:
            continue
        comp = components == label
        if (comp & reach).any():
            continue  # touches the visible floor: the continuity test already decided
        if float(model_floor[comp].mean()) < ENCLOSED_FLOOR_FRAC:
            continue
        lum_ratio = float(np.median(total[comp])) / floor_lum
        step = float(np.linalg.norm(np.median(chroma[comp], 0) - floor_chroma)) * 100
        if 1 / STEP_LUM <= lum_ratio <= STEP_LUM and step <= ENCLOSED_CHROMA:
            released |= comp
    return released


def _continuous_release(
    image_rgb: np.ndarray,
    floor: np.ndarray,
    proposal: np.ndarray,
    occluders: np.ndarray,
    radius: int,
    junction_step: bool = False,
) -> np.ndarray:
    released = np.zeros(floor.shape, bool)
    count, components, stats, _ = cv2.connectedComponentsWithStats(
        proposal.astype(np.uint8), connectivity=8
    )
    if count <= 1:
        return released
    gray = cv2.GaussianBlur(cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY).astype(np.float32), (0, 0), 1.5)
    gradient = np.hypot(cv2.Sobel(gray, cv2.CV_32F, 1, 0), cv2.Sobel(gray, cv2.CV_32F, 0, 1))
    far = cv2.distanceTransform((~np.asarray(occluders, bool)).astype(np.uint8), cv2.DIST_L2, 5) > FAR_PX
    h, w = floor.shape
    for label in range(1, count):
        x, y, cw, ch, _area = stats[label]
        x0, y0 = max(0, x - radius - 2), max(0, y - radius - 2)
        x1, y1 = min(w, x + cw + radius + 2), min(h, y + ch + radius + 2)
        comp = (components[y0:y1, x0:x1] == label).astype(np.uint8)
        contact = cv2.dilate(comp, np.ones((5, 5), np.uint8)).astype(bool) & floor[y0:y1, x0:x1]
        if not contact.any():
            continue  # isolated: not a continuation of the visible floor
        junction = contact & far[y0:y1, x0:x1]
        if junction.any():
            near = floor[y0:y1, x0:x1] & cv2.dilate(
                comp, np.ones((2 * radius + 1, 2 * radius + 1), np.uint8)
            ).astype(bool)
            local_gradient = gradient[y0:y1, x0:x1]
            texture = max(1.0, float(np.median(local_gradient[near])))
            if float(np.median(local_gradient[junction])) > CONTOUR_RATIO * texture and (
                not junction_step
                or _junction_step(
                    image_rgb[y0:y1, x0:x1], comp.astype(bool), floor[y0:y1, x0:x1], junction, radius
                )
            ):
                continue
        released[y0:y1, x0:x1] |= comp.astype(bool)
    return released


def _graph_cut(
    image_rgb: np.ndarray,
    domain: np.ndarray,
    occluders: np.ndarray,
    fixed: np.ndarray,
    radius: int,
    convex_envelope: bool,
) -> tuple[np.ndarray, int]:
    shape = domain.shape
    protected = np.asarray(occluders, bool).copy()
    h, w = shape
    count, components, stats, _ = cv2.connectedComponentsWithStats(
        protected.astype(np.uint8), connectivity=8
    )
    instances = 0
    # Fit colours per connected foreground instance. A global foreground GMM
    # learns brown cabinets/boxes and then incorrectly retains brown old floor
    # around a white bed or pouf as if it belonged to those objects.
    for label in range(1, count):
        x, y, cw, ch, area = stats[label]
        if area < 4:
            continue
        x0 = max(0, x - radius * 2)
        y0 = max(0, y - radius * 2)
        x1 = min(w, x + cw + radius * 2)
        y1 = min(h, y + ch + radius * 2)
        local = components[y0:y1, x0:x1] == label
        visible_domain = domain[y0:y1, x0:x1]
        if not np.any(
            local
            & cv2.dilate(visible_domain.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        ):
            continue
        if np.all(fixed[y0:y1, x0:x1][local]):
            continue
        din = cv2.distanceTransform(local.astype(np.uint8), cv2.DIST_L2, 5)
        dout = cv2.distanceTransform((~local).astype(np.uint8), cv2.DIST_L2, 5)
        trimap = np.where(local, cv2.GC_PR_FGD, cv2.GC_PR_BGD).astype(np.uint8)
        trimap[din > 6] = cv2.GC_FGD
        # Coarse semantic masks can cut a concavity INTO a cushion/seat.
        # Treat its own convex envelope as uncertain, rather than hard floor.
        # Actual image colours still decide: open floor between legs is NOT filled.
        contours, _ = cv2.findContours(
            local.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        envelope = np.zeros(local.shape, np.uint8)
        if contours:
            cv2.fillConvexPoly(envelope, cv2.convexHull(np.concatenate(contours)), 1)
        # Without the convex envelope (local cut), only the bounded ring stays uncertain.
        trimap[(dout > radius) & ((envelope == 0) | (not convex_envelope))] = cv2.GC_BGD
        ridge = (din > 0) & (din <= 3) & (din >= cv2.dilate(din, np.ones((3, 3), np.uint8)) - 0.01)
        trimap[ridge] = cv2.GC_FGD
        trimap[fixed[y0:y1, x0:x1]] = cv2.GC_FGD
        if not np.any(trimap == cv2.GC_FGD) or not np.any(trimap == cv2.GC_BGD):
            continue
        cv2.setRNGSeed(0)
        cv2.grabCut(
            image_rgb[y0:y1, x0:x1],
            trimap,
            (0, 0, 0, 0),
            np.zeros((1, 65)),
            np.zeros((1, 65)),
            1,
            cv2.GC_INIT_WITH_MASK,
        )
        instances += 1
        refined = np.isin(trimap, [cv2.GC_FGD, cv2.GC_PR_FGD])
        # Only this instance's prior or its bounded uncertain exterior may move;
        # another foreground instance in the ROI remains independently protected.
        other = (components[y0:y1, x0:x1] != 0) & ~local
        refined &= ~other
        layer = protected[y0:y1, x0:x1]
        layer[local] = False
        layer |= refined
    protected |= fixed
    return protected, instances
