"""Read installed metadata and AST imports without importing models or candidates."""

from __future__ import annotations

import argparse
import ast
import importlib.metadata as metadata
import json
import re
import sys
import tomllib
from collections import defaultdict
from pathlib import Path
from typing import Any

CANDIDATES = [
    "numpy",
    "opencv-python-headless",
    "openvino",
    "fastapi",
    "pydantic",
    "pillow",
    "pytest",
    "scipy",
    "scikit-image",
    "pymatting",
    "numba",
    "llvmlite",
    "shapely",
    "PyOpenGL",
    "bpy",
    "torch",
    "torchvision",
    "transformers",
]


def collect() -> dict[str, Any]:
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf8"))["project"]
    groups = {"runtime": project["dependencies"], **project.get("optional-dependencies", {})}
    declared = {
        key: [re.split(r"[<>=!~;\[]", req, maxsplit=1)[0].lower() for req in value]
        for key, value in groups.items()
    }
    packages = []
    for name in CANDIDATES:
        try:
            dist = metadata.distribution(name)
            license = dist.metadata.get("License-Expression") or dist.metadata.get("License") or ""
            packages.append(
                {
                    "name": name,
                    "installed": True,
                    "version": dist.version,
                    "requiresPython": dist.metadata.get("Requires-Python"),
                    "licenseMetadata": license
                    if len(license) < 200
                    else license[:100] + " [see installed LICENSE]",
                    "declaredIn": [key for key, names in declared.items() if name.lower() in names],
                    "licenseClassifiers": [
                        c
                        for c in dist.metadata.get_all("Classifier", [])
                        if c.startswith("License")
                    ],
                    "requires": [r for r in dist.requires or [] if "extra ==" not in r],
                }
            )
        except metadata.PackageNotFoundError:
            packages.append({"name": name, "installed": False})
    imports: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for folder in ["app", "scripts", "tests"]:
        for file in Path(folder).rglob("*.py"):
            for node in ast.walk(ast.parse(file.read_text(encoding="utf-8-sig"))):
                names = (
                    [alias.name.split(".")[0] for alias in node.names]
                    if isinstance(node, ast.Import)
                    else [node.module.split(".")[0]]
                    if isinstance(node, ast.ImportFrom) and node.module
                    else []
                )
                for name in names:
                    imports[name].append({"file": str(file), "line": getattr(node, "lineno", 0)})
    return {
        "python": sys.version,
        "executable": sys.executable,
        "pyproject": groups,
        "requirementsFiles": [str(p) for p in Path().glob("requirements*.txt")],
        "packages": packages,
        "imports": dict(sorted(imports.items())),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=Path("review/dependency-audit/inventory-final.json")
    )
    args = parser.parse_args()
    data = collect()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2), encoding="utf8")
    for package in data["packages"]:
        print(
            package["name"], package.get("version", "not installed"), package.get("declaredIn", [])
        )


if __name__ == "__main__":
    main()
