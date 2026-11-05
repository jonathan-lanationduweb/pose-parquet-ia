"""Build an explicitly approximate photographic material from a local source manifest."""
import argparse
import json
import re
from pathlib import Path

import cv2

from scripts import import_premibel_material as extraction


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("product")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,80}", args.product):
        raise ValueError("Invalid product reference")
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    product = next(p for p in manifest["products"] if p["id"] == args.product)
    report = extraction.extraire(product)
    extraction.harmoniser(report)
    selected = product.get("acceptedExtractionPieces", list(range(len(report.morceaux))))
    report.morceaux = [report.morceaux[i] for i in selected]
    if not report.morceaux:
        raise ValueError("No photographic wood fragments")
    limits = extraction.valider(report)
    atlas, rows = extraction.atlas(report, float(product["widthMm"]))
    families = json.loads((root / "web/data/parquets.json").read_text(encoding="utf-8"))["parquets"]
    family = next(f for f in families if f["id"] == product["representativeFamily"])
    definition = extraction.definition(product, family, atlas, rows, report)
    definition["name"] = product["id"] + " — photo-derived preview"
    definition["provenance"].update(kind="photo-derived", selection={
        "acceptedExtractionPieces": selected,
        "reviewer": product.get("selectionProvenance", "unreviewed candidate"),
    }, limits="Approximate photographic appearance; not measured albedo. " + "; ".join(limits))
    asset = root / "web/assets/products/premibel/materials" / (args.product + ".atlas.webp")
    asset.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(asset), atlas, [cv2.IMWRITE_WEBP_QUALITY, 95]):
        raise OSError("Atlas write failed")
    destination = root / "web/data/materials/premibel"
    (destination / (args.product + ".json")).write_text(json.dumps(definition, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    index_path = destination / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    index["materials"][args.product] = dict(materialFidelity="photo-derived", material=definition["id"],
        definition=f"data/materials/premibel/{args.product}.json", pattern=product["pattern"],
        widthMm=product["widthMm"], lengthMm=product["lengthMm"], limits=limits)
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(args.product, "photo-derived, approximate; fragments", len(rows), "limits", limits)


if __name__ == "__main__":
    main()
