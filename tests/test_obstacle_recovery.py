"""Synthetic gates only; never presented as real-photo foreground ground truth."""

import numpy as np

from app.services.obstacle_recovery import automatic_signals, gate_proposals, point_grid


def proposal(mask, ident=0, observation=0):
    return {"id": ident, "mask": mask, "iou": 0.99, "stability": 0.99, "observation": observation}


def test_empty_photo_gate_and_no_filename_input():
    rgb = np.full((100, 140, 3), 170, np.uint8)
    floor = np.ones((100, 140), bool)
    fg = np.zeros_like(floor)
    result = automatic_signals(rgb, floor, fg)
    assert result["decision"] == "SKIP_RECOVERY"
    assert not result["points"]
    assert len(point_grid(floor, result, "global")) == 16
    assert len(point_grid(floor, result, "floor")) <= 16
    assert point_grid(floor, result, "targeted") == []


def test_floor_shadow_and_stripe_are_not_objects():
    rgb = np.full((100, 140, 3), 170, np.uint8)
    floor = np.ones((100, 140), bool)
    fg = np.zeros_like(floor)
    stripe = np.zeros_like(floor)
    stripe[70:73, 5:135] = 1
    shadow = np.zeros_like(floor)
    shadow[60:78, 50:62] = 1
    rgb[shadow] = 80
    result = gate_proposals(
        [proposal(floor, 0), proposal(stripe, 1), proposal(shadow, 2, 0), proposal(shadow, 3, 1)],
        rgb,
        floor,
        fg,
    )
    assert not result["accepted"].any()
    assert all(p["decision"] == "REJECT" for p in result["proposals"])
    assert any("LARGE_FLOOR_REGION" in p["reasons"] for p in result["proposals"])
    assert any("LONG_STRIPE_JOINT_OR_SKIRTING" in p["reasons"] for p in result["proposals"])


def test_seeded_thin_leg_recovery_is_additive_and_bounded():
    rgb = np.full((100, 140, 3), 170, np.uint8)
    floor = np.ones((100, 140), bool)
    fg = np.zeros_like(floor)
    mask = np.zeros_like(floor)
    mask[40:70, 50:54] = 1
    fg[40:50, 50:54] = 1
    rgb[mask] = 30
    r = gate_proposals([proposal(mask)], rgb, floor, fg)
    assert r["accepted"].any()
    assert np.all(r["recovered"][fg])
    assert int((r["recovered"] & ~fg).sum()) == 80
    assert r["additionalPreservedRatio"] < 0.03


def test_missing_object_requires_distinct_observation_consensus():
    rgb = np.full((100, 140, 3), 170, np.uint8)
    floor = np.ones((100, 140), bool)
    fg = np.zeros_like(floor)
    mask = np.zeros_like(floor)
    mask[60:76, 50:62] = 1
    rgb[mask] = [160, 30, 20]
    alone = gate_proposals([proposal(mask)], rgb, floor, fg)
    assert not alone["accepted"].any()
    r = gate_proposals([proposal(mask, 0, 0), proposal(mask, 1, 1)], rgb, floor, fg)
    assert r["accepted"].any()
    assert r["additionalPreservedRatio"] < 0.02
    assert sum(p["decision"] == "ACCEPT" for p in r["proposals"]) == 1


def test_wall_is_rejected_and_grid_uses_automatic_rois():
    floor = np.zeros((100, 140), bool)
    floor[50:] = 1
    fg = np.zeros_like(floor)
    rgb = np.full((100, 140, 3), 170, np.uint8)
    wall = ~floor
    r = gate_proposals([proposal(wall)], rgb, floor, fg)
    assert not r["accepted"].any()
    assert "NO_FLOOR_CONTACT_WALL_OR_FRAME" in r["proposals"][0]["reasons"]
    assert point_grid(floor, {"points": [[40.0, 65.0]]}, "targeted") == [
        (40.0, 65.0, 0),
        (43.0, 68.0, 1),
    ]


def test_expired_gate_returns_original_foreground_without_partial_masks():
    rgb = np.full((30, 40, 3), 120, np.uint8)
    floor = np.ones((30, 40), bool)
    fg = np.zeros_like(floor)
    r = gate_proposals([proposal(floor)], rgb, floor, fg, deadline=0.0)
    assert r["timedOut"] is True
    assert not r["accepted"].any()
    assert np.array_equal(r["recovered"], fg)
    assert r["proposals"][0]["reasons"] == ["RECOVERY_TIMEOUT"]


def test_deadline_discards_an_already_accepted_partial_pass(monkeypatch):
    import app.services.obstacle_recovery as module

    rgb = np.full((100, 140, 3), 170, np.uint8)
    floor = np.ones((100, 140), bool)
    fg = np.zeros_like(floor)
    mask = np.zeros_like(floor)
    mask[40:70, 50:54] = 1
    fg[40:50, 50:54] = 1
    rgb[mask] = 30
    calls = 0

    def clock():
        nonlocal calls
        calls += 1
        return 0.0 if calls <= 5 else 2.0

    monkeypatch.setattr(module, "perf_counter", clock)
    r = module.gate_proposals([proposal(mask, 0), proposal(mask, 1)], rgb, floor, fg, deadline=1.0)
    assert r["timedOut"] is True
    assert not r["accepted"].any()
    assert np.array_equal(r["recovered"], fg)
