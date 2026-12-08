import pytest
from pydantic import ValidationError

from app.schemas.scene_data import Occluder


def payload():
    return {
        "id": "leg",
        "polygon": [{"x": 0.1, "y": 0.1}, {"x": 0.2, "y": 0.1}, {"x": 0.15, "y": 0.8}],
    }


def test_default_does_not_opt_automatic_masks_into_exact_policy():
    assert Occluder.model_validate(payload()).contour_policy == "automatic"


def test_explicit_source_policy_survives_roundtrip():
    raw = {**payload(), "contourPolicy": "source-traced"}
    assert (
        Occluder.model_validate(raw).model_dump(by_alias=True)["contourPolicy"] == "source-traced"
    )


def test_unknown_source_policy_is_not_accepted_as_verified():
    with pytest.raises(ValidationError):
        Occluder.model_validate({**payload(), "contourPolicy": "probably-exact"})
