"""SAM2 contracts on synthetic fixtures; never approves a real private object."""

import hashlib
from threading import Lock, Thread

import httpx
import numpy as np
import pytest
from PIL import Image

from scripts.foreground_annotation_v6 import SCHEMA, AnnotationServer, masks, store_record, validate
from scripts.foreground_evaluation_v6 import load_human, readiness
from scripts.foreground_proposals_v6 import ProposalBank
from scripts.sam2_annotation_v6 import SamAnnotation, proposal_root, publish, read_proposal


def fixture(tmp_path):
    sources = tmp_path / "sources"
    p = sources / "sofa/01-original.png"
    p.parent.mkdir(parents=True)
    Image.new("RGB", (97, 83), "gray").save(p)
    scene = {
        "id": "sofa",
        "width": 97,
        "height": 83,
        "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
    }
    mask = np.zeros((83, 97), bool)
    mask[12:71, 41:43] = True
    proposal = publish(sources, scene, mask, "SYNTHETIC-FAKE-NOT-MODEL-QUALITY")
    record = {
        "schema": SCHEMA,
        "scene": "sofa",
        "sourceSha256": scene["sha256"],
        "width": 97,
        "height": 83,
        "status": "draft",
        "annotator": "SYNTHETIC TEST ONLY",
        "humanConfirmed": False,
        "emptySceneConfirmed": False,
        "objects": [
            {
                "id": "synthetic-thin",
                "category": "thin-leg",
                "annotationMode": "sam-assisted-review",
                "drawings": [],
                "region": [30, 4, 60, 79],
                "reviewed": False,
                "humanReviewed": False,
                "humanConfirmed": False,
                "useProposal": True,
                "proposal": {k: proposal[k] for k in ["id", "hash", "source", "model"]},
            }
        ],
    }
    return sources, scene, mask, record


def test_proposal_is_not_gt_and_source_size(tmp_path):
    sources, scene, mask, data = fixture(tmp_path)
    assert not (tmp_path / "human").exists()
    bank = ProposalBank(sources)
    np.testing.assert_array_equal(bank.resolve(scene, data["objects"][0]), mask)
    stored = store_record(validate(data, scene), scene, tmp_path / "human", bank, Lock())
    assert stored["status"] == "draft" and not stored["validatedObjectIds"]
    assert not list((tmp_path / "human").rglob("*.png"))
    loaded, errors = load_human(tmp_path / "human", sources)
    assert not loaded and not errors and not readiness(loaded)["ready"]


@pytest.mark.parametrize("width", [1, 2, 3, 4, 5])
def test_thin_pixels_survive_save_reload_and_uncertain(tmp_path, width):
    sources, scene, _, data = fixture(tmp_path)
    mask = np.zeros((83, 97), bool)
    mask[12:71, 41 : 41 + width] = True
    p = publish(sources, scene, mask, "SYNTHETIC")
    o = data["objects"][0]
    o["proposal"] = {k: p[k] for k in ["id", "hash", "source"]}
    o.update(reviewed=True, humanReviewed=True, humanConfirmed=True)
    o["drawings"] = [
        {"kind": "brush", "mode": "uncertain", "radius": 0.5, "points": [[41.5, 12.5]]}
    ]
    bank = ProposalBank(sources)
    stored = store_record(validate(data, scene), scene, tmp_path / "human", bank, Lock())
    loaded, errors = load_human(tmp_path / "human", sources)
    assert not errors and len(loaded) == 1
    result, valid, uncertain = masks(stored, o, bank.resolve(scene, o))
    assert int(result[20:70, 41 : 41 + width].sum()) == 50 * width
    assert uncertain.any() and not (uncertain & valid).any()
    assert stored["objects"][0]["proposalSource"] == "sam2"
    assert stored["annotationMode"] == "sam-assisted-review"
    assert stored["objects"][0]["humanDrawnFromScratch"] is False


def test_missing_human_review_cannot_approve(tmp_path):
    sources, scene, _, data = fixture(tmp_path)
    data["objects"][0].update(reviewed=True, humanConfirmed=True, humanReviewed=False)
    stored = store_record(
        validate(data, scene), scene, tmp_path / "human", ProposalBank(sources), Lock()
    )
    assert stored["status"] == "draft" and not stored["validatedObjectIds"]


def test_stale_tampered_and_path_references_rejected(tmp_path):
    sources, scene, mask, data = fixture(tmp_path)
    ref = data["objects"][0]["proposal"]
    with pytest.raises(ValueError):
        read_proposal(sources, {**scene, "sha256": "x" * 64}, ref)
    with pytest.raises(ValueError):
        read_proposal(sources, scene, {**ref, "id": "../outside"})
    np.savez_compressed(
        proposal_root(sources) / (ref["id"] + ".npz"),
        mask=~mask,
        sourceSha256=np.array(scene["sha256"]),
    )
    with pytest.raises(ValueError):
        read_proposal(sources, scene, ref)


def test_disabled_model_manual_fallback(tmp_path):
    sources, scene, _, _ = fixture(tmp_path)
    engine = SamAnnotation(sources, tmp_path / "missing")
    assert not engine.status()["available"]
    with pytest.raises(ValueError, match="manuel"):
        engine.predict(scene, {"points": [[1, 1, 1]]})


def test_http_sam_is_local_only_and_never_saves_gt(tmp_path):
    sources, scene, mask, _ = fixture(tmp_path)
    app = AnnotationServer(("127.0.0.1", 0), sources, tmp_path / "human", tmp_path / "missing")
    calls = []

    def predict(current, request, _previous=None):
        calls.append(request)
        return {
            "proposal": publish(sources, current, mask, "SYNTHETIC"),
            "sourceSha256": scene["sha256"],
            "width": 97,
            "height": 83,
            "timing": {"embeddingMs": 0, "clickMs": 0},
        }

    app.sam.predict = predict
    thread = Thread(target=app.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{app.server_port}"
    try:
        with httpx.Client(base_url=origin, headers={"Origin": origin}) as client:
            payload = {"sourceSha256": scene["sha256"], "points": [[41, 30, 1]]}
            assert client.get("/api/sam/status").json()["available"] is False
            assert (
                client.post(
                    "/api/sam/sofa", json=payload, headers={"Origin": "https://other.test"}
                ).status_code
                == 403
            )
            assert not calls
            assert (
                client.post("/api/sam/sofa", json={**payload, "sourceSha256": "old"}).status_code
                == 400
            )
            assert not calls
            assert client.post("/api/sam/sofa", json=payload).status_code == 200
            assert len(calls) == 1 and not (tmp_path / "human").exists()
    finally:
        app.shutdown()
        app.server_close()
        thread.join(2)
