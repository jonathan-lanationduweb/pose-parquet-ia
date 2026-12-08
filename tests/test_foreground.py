import cv2
import numpy as np

from app.services.foreground import build_foreground, interior_openings


def test_semantic_object_overrides_overlapping_floor():
    labels = np.full((160, 240), 3, np.uint8)
    labels[80:130, 60:140] = 23
    floor = np.ones(labels.shape, bool)
    result = build_foreground(labels, floor)
    assert result.refined[100, 90]
    assert result.objects and not result.refined[145, 90]


def test_thin_leg_and_rug_are_protected_at_original_resolution():
    labels = np.full((600, 800), 3, np.uint8)
    labels[200:500, 398:400] = 19
    labels[400:550, 500:750] = 28
    rgb = np.full((600, 800, 3), 180, np.uint8)
    rgb[200:500, 398:400] = 35
    result = build_foreground(labels, labels == 3, rgb)
    assert result.refined[200:500, 398:400].all()
    assert result.refined[450, 600]
    assert any(o.kind == "rug" for o in result.objects)


def test_unknown_hole_protects_grille_without_semantic_guess():
    floor = np.zeros((180, 240), bool)
    floor[60:] = True
    floor[120:126, 40:160] = False
    result = build_foreground(None, floor)
    assert result.refined[122, 100]
    assert any(o.kind == "mask-opening" for o in result.objects)
    assert not result.refined[20].any()


def test_open_floor_between_legs_does_not_become_foreground():
    labels = np.full((200, 300), 3, np.uint8)
    labels[90:140, 80:220] = 15
    labels[110:130, 100:200] = 3
    result = build_foreground(labels, labels == 3)
    assert not result.refined[120, 150]
    assert result.objects[0].holes


def test_one_pixel_opening_is_not_deleted():
    floor = np.ones((120, 160), bool)
    floor[60:90, 80] = False
    assert interior_openings(floor)[60:90, 80].all()
    result = build_foreground(None, floor)
    assert result.objects
    polygon = np.array([(p.x * 159, p.y * 119) for p in result.objects[0].polygon], np.float32)
    assert cv2.pointPolygonTest(polygon, (80.0, 75.0), False) >= 0


def test_precomputed_openings_preserve_geometry_independent_exclusion():
    from app.schemas.scene_data import Point

    floor = np.ones((120, 160), bool)
    opening = [Point(x=0.4, y=0.5), Point(x=0.42, y=0.5), Point(x=0.42, y=0.8), Point(x=0.4, y=0.8)]
    result = build_foreground(None, floor, opening_polygons=[opening])
    assert result.refined[75, 65]
    assert result.objects[0].kind == "mask-opening"
    assert result.objects[0].polygon == opening
    assert floor.all(), "Occlusion construction must not mutate the floor mask"


def test_existing_ade20k_floor_objects_do_not_depend_on_enclosed_holes():
    # These touch the boundary; interior_openings alone cannot protect them.
    classes = [31, 35, 39, 41, 44, 57, 62, 69, 73, 97, 99, 108, 112, 115, 125, 135, 138]
    for label in classes:
        labels = np.full((80, 100), 3, np.uint8)
        labels[45:, :12] = label
        result = build_foreground(labels, np.ones(labels.shape, bool))
        assert result.refined[60, 5], label
        assert not result.refined[60, 50], label


def test_ground_classes_never_become_objects():
    for label in [0, 3, 6, 9, 11, 13, 21, 26, 46, 52, 94]:
        labels = np.full((40, 60), label, np.uint8)
        assert not build_foreground(labels, np.ones(labels.shape, bool)).refined.any()


def test_resized_labels_keep_rug_and_thin_objects():
    labels = np.full((40, 60), 3, np.uint8)
    labels[20:35, 30] = 19
    labels[30:38, 40:55] = 28
    result = build_foreground(labels, np.ones((80, 120), bool))
    assert result.refined[42:68, 60:62].all()
    assert result.refined[65, 95]


def test_thick_object_floor_priority_releases_soft_body_only():
    # Low-res labels bleed a sofa (23) and a cabinet (10) 20 px onto the floor that the
    # refined floor mask sees; a 4 px sofa leg also lies on refined floor.
    labels = np.full((400, 600), 3, np.uint8)
    labels[100:220, 60:260] = 23
    labels[100:220, 340:540] = 10
    labels[220:300, 120:124] = 23
    floor = np.ones(labels.shape, bool)
    floor[100:200, 60:260] = False
    floor[100:200, 340:540] = False
    off = build_foreground(labels, floor, serialize=False)
    on = build_foreground(labels, floor, serialize=False, floor_priority=True)
    assert off.refined[210, 160] and off.refined[210, 440]
    assert not on.refined[210, 160]  # soft body bleed: refined floor wins
    assert on.refined[150, 160]  # the object itself stays protected
    assert on.refined[210, 440]  # hard furniture keeps the label priority
    assert on.refined[260, 121:123].all()  # thin leg keeps the label priority


def test_thick_object_floor_priority_off_is_identical():
    labels = np.full((200, 300), 3, np.uint8)
    labels[60:140, 40:200] = 28
    floor = np.ones(labels.shape, bool)
    floor[60:120, 40:200] = False
    a = build_foreground(labels, floor, serialize=False)
    b = build_foreground(labels, floor, serialize=False, floor_priority=False)
    assert (a.refined == b.refined).all() and (a.coarse == b.coarse).all()


def test_thick_object_floor_priority_never_releases_a_rug():
    labels = np.full((300, 600), 3, np.uint8)
    labels[100:220, 60:300] = 28  # rug, body bleeding onto the refined floor
    floor = np.ones(labels.shape, bool)
    floor[100:200, 60:300] = False
    on = build_foreground(labels, floor, serialize=False, floor_priority=True)
    off = build_foreground(labels, floor, serialize=False)
    assert (on.refined == off.refined).all()


def test_soft_object_band_release_frees_the_thin_band_under_a_sofa():
    labels = np.full((300, 600), 3, np.uint8)
    labels[100:200, 100:400] = 23  # sofa
    for x0 in range(100, 400, 10):  # thin jagged label teeth bleeding onto the floor under its front
        labels[200:214, x0:x0 + 4] = 23
    labels[100:220, 450:456] = 19  # thin chair leg (hard furniture)
    floor = np.ones(labels.shape, bool)
    floor[100:200, 100:400] = False  # refined floor sees the sofa body only
    floor[100:220, 452:454] = False
    floor[100:220, 450:452] = True   # refined floor bleeds onto half of the leg
    thick = build_foreground(labels, floor, serialize=False, floor_priority=True)
    bands = build_foreground(labels, floor, serialize=False, floor_priority=True, soft_bands=True)
    assert thick.refined[208, 251]          # thick-only keeps the thin teeth
    assert not bands.refined[208, 251]      # band release frees them
    assert bands.refined[150, 250]          # the sofa body stays protected
    assert bands.refined[150:200, 450:456].all()  # hard furniture leg never released


def test_soft_object_band_release_off_is_identical():
    labels = np.full((200, 300), 3, np.uint8)
    labels[60:140, 40:200] = 23
    floor = np.ones(labels.shape, bool)
    floor[60:120, 40:200] = False
    a = build_foreground(labels, floor, serialize=False, floor_priority=True)
    b = build_foreground(labels, floor, serialize=False, floor_priority=True, soft_bands=False)
    assert (a.refined == b.refined).all()
