import json
from pathlib import Path

import numpy as np
from PIL import Image

from app.services.foreground import polygons
from app.services.thin_support_extension import extend_thin_supports

r = Path("review/automatic-import-reference-v1")
out = Path("review/thin-support-extension-v1")
out.mkdir(parents=True, exist_ok=True)
photo = np.array(Image.open("web/assets/images/room-petite-piece.jpg").convert("RGB"))
prior = np.array(Image.open(r / "automatic-controlled-alpha.png"))[:, :, 0] > 127
domain = np.array(Image.open(r / "automatic-controlled-floor.png"))[:, :, 0] > 127
result, report = extend_thin_supports(photo, prior, domain)
Image.fromarray(result.astype("uint8") * 255).save(out / "candidate-alpha.png")
overlay = photo.copy()
overlay[result & ~prior] = [255, 0, 100]
Image.fromarray(overlay).save(out / "added-overlay.png")
(out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
print(json.dumps(report))

scene = json.loads((r / "automatic-scene.json").read_text(encoding="utf-8"))
scene["occluders"] += [
    o.model_dump(by_alias=True)
    for o in polygons(result & ~prior, kind="furniture", prefix="thin-extension-candidate")
]
(out / "automatic-scene.json").write_text(json.dumps(scene), encoding="utf-8")
reference = np.array(Image.open(r / "reference-controlled-alpha.png"))[:, :, 0] > 127
report["editorialReferenceAgreement"] = {
    "addedInsideReference": int(((result & ~prior) & reference).sum()),
    "addedOutsideReference": int(((result & ~prior) & ~reference).sum()),
    "meaning": "Diagnostic overlap with editorial contours, not human GT or measured precision",
}
(out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

report["verdict"] = "REJECTED_FOR_PRODUCTION"
report["reason"] = (
    "Partial extension with drift outside the editorial support contour; "
    "other missing legs and jagged skirting boundary remain."
)
(out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
