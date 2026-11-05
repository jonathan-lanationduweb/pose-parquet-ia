# Thin support extension V1 - experimental, rejected

An isolated photo-supported endpoint extension was tested against the actual automatic import of `room-petite-piece.jpg`. No production call site was added. No model, dependency, camera, material, or reference contour is used by the algorithm.

The algorithm requires a narrow existing branch, a stable downward direction, two compatible source-image edges, and local color contrast. It preserves the prior and only adds pixels within the floor domain. The candidate is bounded in source pixels and is not a per-frame operation.

## Result

`REJECTED_FOR_PRODUCTION`: one support was extended partially, but not to its actual contact, with some lateral drift. It does not repair the other missing legs. Synthetic checks pass; they do not establish real-photo quality. Reference overlap is diagnostic agreement with editorial contours, not human GT precision.

Separately, in the 12-source-pixel band on the floor side of the left skirting, x=100..450, 4007 protected pixels already exist before the renderer margin; only 111 additional protected pixels arise from that margin. Counts describe the mask stages, not error rates. Reducing the renderer margin alone cannot repair the already-irregular contour.

## Reproduction

Run `python -m scripts.experiment_thin_support_extension` after the automatic-import-reference-v1 diagnostic assets exist. Private source/photo outputs remain under `review/thin-support-extension-v1/`. The review includes the automatic render, disabled candidate, editorial reference, separated confirmed/uncertain masks, and report.

Next work must address source mask continuity and physical floor/skirting separation. This experiment must not be enabled merely because its synthetic tests pass.
