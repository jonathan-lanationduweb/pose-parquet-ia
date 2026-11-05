"""Explicit optional SAM2 weight setup, annotation only; no package installation."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

REVISIONS = {
    "tiny": "de431c4043854a71d8101e17995dfe596bf101a5",
    "small": "ee5bba1d82bb8749febdf90f45e84b687142ba03",
}


def main() -> None:
    from huggingface_hub import snapshot_download

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=REVISIONS, default="small")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1] / "review/sam2-annotation-eval"
    model = "facebook/sam2.1-hiera-" + args.variant
    folder = root / args.variant
    snapshot_download(
        model,
        revision=REVISIONS[args.variant],
        local_dir=folder,
        allow_patterns=["*.json", "model.safetensors", "README.md", "LICENSE*"],
        max_workers=2,
    )
    weight = folder / "model.safetensors"
    result = {
        "model": model,
        "revision": REVISIONS[args.variant],
        "license": "Apache-2.0",
        "annotationOnly": True,
        "bytes": weight.stat().st_size,
        "sha256": hashlib.file_digest(weight.open("rb"), "sha256").hexdigest(),
    }
    (folder / "annotation-model-manifest.json").write_text(
        json.dumps(result, indent=2), encoding="utf8"
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
