# Placement Safe Gating V3

Scope: placement/gating only. No VP search, model, foreground, material or lighting changes.
`PPAI_PLACEMENT_ENGINE_V1` stays OFF by default. A loopback-only review process temporarily enables
it to exercise the normal import path; it is not a product activation.

## Decisions

CURRENT_AUTO requires valid + credible CURRENT in every branch, including missing NEW and identical
NEW. EXTERIOR is checked before early returns. UNKNOWN is not EXTERIOR and can retain a supported
PROJECTIVE_ONLY estimate. Thresholds remain 0.8 (CURRENT score), 8 degrees and 0.3 contradiction.

Unoriented line angles are modulo 180 degrees. Both permutations of the two axes are compared
using the smaller worst-axis angular distance at floor samples. `same_geometry` uses the same
corrected family metric; candidate generation and VP estimates are unchanged.

## Confidence ownership

Product fields describe `selectedPlacementSource` (CURRENT / PROJECTIVE / MANUAL) and
`selectedPlacementConfidence`. The alternative is retained only in diagnostics.safeGate under
`alternativePlacementConfidence`. Legacy CURRENT architectural confidence is LOW when no verified
architectural-axis confidence exists; it does not inherit NEW's evidence. Actual CURRENT scale,
camera and projective estimates are used where available, otherwise LOW.

`evidenceFamilyCount` names the count accurately. `independentEvidenceCount` remains a deprecated
compatibility alias. Source families and internal consistency are not statistically independent
validation. The solver's circularity is not claimed to have been eliminated. HIGH is not relaxed.

## Manual state and invariant

Manual camera/plane edits become the active canonical H. Session snapshots include H, inverse,
axes, origin, horizon, floorPlacement, manual state, scale and provenance. Restoration clears stale
canonical data, rebuilds the active canonical and recalculates its hash; saved hashes are not trusted.
The renderer still consumes that H directly. The runtime checks hash agreement AND finite geometric
reprojection <= 0.05 source px. Product angle and size remain floor-UV/material transformations.

The diagnostic canonicalplacement=0 requires dev=1 AND a loopback hostname. On remote domains,
query strings cannot disable canonical transport (including the legacy renderer query for a scene
with FloorPlacement). This restriction does not authenticate the unrelated existing debug APIs.

There is no new localStorage or persistent photo storage. Current application persistence is
in-memory per visit. JSON snapshot roundtrip and a fresh scene are tested, not an invented reload
persistence feature.

## Review

`python -m scripts.placement_safe_gating_v3` rebuilds placement only from source RGB and frozen
segmentation. It preserves previous CURRENT foreground/light assets in the review scenes.
Results: review/placement-safe-gating-v3/matrix.json. Before artifacts remain untouched.

Real imports use tools/placement-e2e-import.check.mjs with PPAI_PLACEMENT_REVIEW_DIR pointing to
the V3 review directory. It does not confirm placement programmatically. Normal OneFormer import
inference is reused; V3 adds no inference. The five known photos are not an independent holdout.

`tools/placement-safe-gating-v3.browser.mjs` verifies a real manual edit restored into a fresh scene,
including the shader hash, five products and rotation, at desktop and 390 px mobile.
The E2E capture tool no longer forces user confirmation.

## Decision

FIXED_NEEDS_HOLDOUT. Keep the flag OFF. Recheck entree-cadree (8.42 degrees, contradiction 0.281,
now NEW_AUTO without threshold tuning) and appartement-ancien (precomputed 0.286 vs import 0.536).
These are evidence for review, not permission to activate a whole class.
