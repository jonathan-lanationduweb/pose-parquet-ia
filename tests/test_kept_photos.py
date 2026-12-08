"""Photos conservées avec consentement : désactivé par défaut, chiffré, effaçable, expirant."""

import io
import os
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.core.config import get_settings
from app.main import create_app
from app.services.kept_photos import (
    CONSENT_VERSION,
    DAY,
    KeptPhotoStore,
    StorageConfigError,
    new_key,
    store_from_settings,
)


def _jpeg_with_gps() -> bytes:
    img = Image.new("RGB", (64, 48), (180, 140, 90))
    exif = Image.Exif()
    exif[0x010F] = "MarqueTelephone"  # Make
    exif[0x8825] = {1: "N", 2: (48.0, 51.0, 24.0)}  # GPSInfo
    out = io.BytesIO()
    img.save(out, format="JPEG", exif=exif)
    return out.getvalue()


@pytest.fixture
def enabled(tmp_path, monkeypatch):
    monkeypatch.setenv("PPAI_PHOTO_STORAGE", "1")
    monkeypatch.setenv("PPAI_PHOTO_STORAGE_KEY", new_key())
    monkeypatch.setenv("PPAI_PHOTO_STORAGE_DIR", str(tmp_path / "store"))
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        yield client, tmp_path / "store"
    get_settings.cache_clear()


def _keep(client, consent="oui", version=CONSENT_VERSION, product="CHENF36015", data=None):
    return client.post(
        "/v1/kept-photos",
        files={"image": ("p.jpg", data or _jpeg_with_gps(), "image/jpeg")},
        data={"consent": consent, "consentVersion": version, "productId": product},
    )


def test_desactive_par_defaut(client):
    assert client.get("/v1/kept-photos/config").json() == {"enabled": False}
    assert _keep(client).status_code == 404


def test_sans_consentement_rien_n_est_garde(enabled):
    client, store = enabled
    for consent, version in (("", CONSENT_VERSION), ("non", CONSENT_VERSION), ("oui", "ancien")):
        assert _keep(client, consent, version).status_code == 422
    assert list(store.glob("*.pqe")) == []


def test_conservee_chiffree_sans_metadonnees_puis_supprimee_par_le_visiteur(enabled):
    client, store = enabled
    cfg = client.get("/v1/kept-photos/config").json()
    assert cfg["enabled"] and cfg["retentionDays"] == 30 and "30 jours" in cfg["consentText"]
    r = _keep(client)
    assert r.status_code == 201 and r.headers["cache-control"] == "no-store"
    body = r.json()
    files = list(store.glob("*.pqe"))
    assert len(files) == 1
    raw = files[0].read_bytes()
    assert b"\xff\xd8" not in raw and b"CHENF36015" not in raw and b"MarqueTelephone" not in raw
    s = client.app.state.kept_photos
    meta, jpeg = s.read(body["reference"])
    assert meta["productId"] == "CHENF36015" and meta["consent"]["version"] == CONSENT_VERSION
    with Image.open(io.BytesIO(jpeg)) as im:
        assert not im.getexif()  # GPS et appareil retirés
    # Aucune route de lecture.
    assert client.get(f"/v1/kept-photos/{body['reference']}").status_code in (404, 405)
    # Mauvaise clé : rien n'est supprimé.
    assert client.delete(f"/v1/kept-photos/{body['reference']}", headers={"X-Delete-Key": "faux"}).status_code == 404
    assert files[0].exists()
    ok = client.delete(f"/v1/kept-photos/{body['reference']}", headers={"X-Delete-Key": body["deleteKey"]})
    assert ok.status_code == 204 and not files[0].exists()


def test_references_hostiles_et_produit_hostile(enabled):
    client, store = enabled
    for ref in ("../../etc/passwd", "PQ-....-....", "x" * 40):
        assert client.delete(f"/v1/kept-photos/{ref}", headers={"X-Delete-Key": "k"}).status_code == 404
    r = _keep(client, product="<script>")
    meta, _ = client.app.state.kept_photos.read(r.json()["reference"])
    assert meta["productId"] is None


def test_fichier_non_image_refuse(enabled):
    client, store = enabled
    assert _keep(client, data=b"pas une image").status_code == 422
    assert list(store.glob("*.pqe")) == []


def test_suppression_automatique_apres_la_duree(tmp_path):
    s = KeptPhotoStore(tmp_path, new_key(), retention_days=30)
    old = s.keep(b"jpeg", None)
    new = s.keep(b"jpeg", None)
    path_old = tmp_path / f"{old['reference']}.pqe"
    os.utime(path_old, (time.time() - 31 * DAY,) * 2)
    assert s.purge() == 1
    assert not path_old.exists() and (tmp_path / f"{new['reference']}.pqe").exists()
    assert [m["reference"] for m in s.list()] == [new["reference"]]
    assert "deleteKeySha256" not in s.list()[0]


def test_autre_cle_ne_lit_rien(tmp_path):
    a = KeptPhotoStore(tmp_path, new_key())
    ref = a.keep(b"jpeg", None)["reference"]
    b = KeptPhotoStore(tmp_path, new_key())
    with pytest.raises(KeyError):
        b.read(ref)


def test_plafond_respecte(tmp_path):
    from app.services.kept_photos import StoreFull

    s = KeptPhotoStore(tmp_path, new_key(), max_items=2)
    s.keep(b"a", None)
    s.keep(b"b", None)
    with pytest.raises(StoreFull):
        s.keep(b"c", None)


def test_mauvais_reglages_arretent_le_service(tmp_path, monkeypatch):
    with pytest.raises(StorageConfigError):
        KeptPhotoStore(tmp_path, "")
    with pytest.raises(StorageConfigError):
        KeptPhotoStore(tmp_path, new_key(), retention_days=0)
    root = tmp_path / "projet"
    (root / "web").mkdir(parents=True)

    class S:
        photo_storage = True
        photo_storage_dir = "web/photos"
        photo_storage_key = new_key()
        photo_retention_days = 30
        photo_storage_max_items = 10

    with pytest.raises(StorageConfigError):
        store_from_settings(S, root)
