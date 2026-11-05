import numpy as np
import pytest

from app.services.instance_obstacle_recovery import gate_instances


def instance(mask, name="chair", score=0.9, ident=0):
    return {
        "id": ident,
        "classId": 56,
        "className": name,
        "score": score,
        "bbox": [20.0, 30.0, 30.0, 70.0],
        "mask": mask,
    }


def scene():
    rgb = np.full((100, 120, 3), 170, np.uint8)
    floor = np.ones((100, 120), bool)
    fg = np.zeros_like(floor)
    m = np.zeros_like(floor)
    m[35:65, 30:34] = 1
    rgb[m] = 30
    return rgb, floor, fg, m


def test_partial_chair_is_added_without_erasing_foreground():
    rgb, f, fg, m = scene()
    fg[35:45, 30:34] = 1
    before = rgb.copy()
    r = gate_instances([instance(m)], rgb, f, fg)
    assert r["instances"][0]["decision"] == "ACCEPT"
    assert r["addedFloorPixels"] == 80
    assert np.all(r["recovered"][fg])
    assert np.array_equal(rgb, before)


def test_absent_potted_plant_requires_strong_semantic_score():
    rgb, f, fg, m = scene()
    assert gate_instances([instance(m, "potted plant", 0.9)], rgb, f, fg)["accepted"].any()
    assert not gate_instances([instance(m, "potted plant", 0.65)], rgb, f, fg)["accepted"].any()


def test_rug_and_radiator_classes_are_not_invented():
    rgb, f, fg, m = scene()
    for name in ["rug", "radiator", "cabinet", "unknown"]:
        r = gate_instances([instance(m, name)], rgb, f, fg)
        assert not r["accepted"].any()
        assert "CLASS_NOT_ALLOWED" in r["instances"][0]["reasons"]


def test_low_confidence_and_huge_floor_region_are_rejected():
    rgb, f, fg, m = scene()
    assert not gate_instances([instance(m, score=0.3)], rgb, f, fg)["accepted"].any()
    r = gate_instances([instance(f)], rgb, f, fg)
    assert not r["accepted"].any()
    assert "EXCESSIVE_REGION" in r["instances"][0]["reasons"]


def test_no_floor_contact_or_edges_is_rejected():
    rgb, f, fg, m = scene()
    f[30:70] = 0
    assert not gate_instances([instance(m)], rgb, f, fg)["accepted"].any()
    f[:] = 1
    rgb[:] = 170
    r = gate_instances([instance(m)], rgb, f, fg)
    assert not r["accepted"].any()
    assert "NO_EDGE_SUPPORT" in r["instances"][0]["reasons"]


def test_source_dimensions_are_mandatory():
    rgb, f, fg, m = scene()
    with pytest.raises(ValueError):
        gate_instances([instance(m[::2])], rgb, f, fg)


def test_invalid_bbox_is_rejected():
    rgb, f, fg, m = scene()
    row = instance(m)
    row["bbox"] = [10, 20, 5, 40]
    result = gate_instances([row], rgb, f, fg)
    assert "INVALID_SOURCE_BBOX" in result["instances"][0]["reasons"]
    assert not result["accepted"].any()
