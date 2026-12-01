# Validation: Pulley3MGT v2.1.0

v2.1.0 has not been run in Fusion, and neither had v2.0.0 or v1.7.1 before it. Everything below marked **simulated** comes from
`tools/fake_fusion.py`, a numerical stand-in, not from Fusion. The purpose of this document is to say
exactly which claims rest on which evidence, and where a real run will most likely fail first.

## Verified without Fusion

### API names and call shapes (`tools/typecheck.py`)

Every call resolves against the PyPI `adsk` stubs (Fusion build 2.0.12157, early 2022), except
calls newer than the stubs, which were checked against Autodesk's reference instead:

- `MoveFeatures.createInput2(ObjectCollection)` and
  `MoveFeatureInput.defineAsTranslateXYZ(x, y, z, isDesignSpace)`: January 2023. A real-number
  `ValueInput` is cm; a string uses document units unless it names its own.
  <https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/MoveFeatures_createInput2.htm>
  <https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/MoveFeatureInput_defineAsTranslateXYZ.htm>
- `OffsetFacesFeatures.createInput(faces, distance)` takes a list of `BRepFace`; positive distance is
  along the face normal, i.e. the body grows. v1.5.0 already used it successfully in the user's Fusion.
  <https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/OffsetFacesFeatures_createInput.htm>
- `Sketch.project2([face], True)`: used by v1.5.0, works.
- Circular pattern compute option: the API default is Adjust, documented as the slowest; Autodesk's
  article recommends Identical as the reliable default.
  <https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/CircularPatternFeatureInput_patternComputeOption.htm>
  <https://www.autodesk.com/products/fusion-360/blog/autodesk-fusion-mirror-and-pattern-compute-options/>

Last run (2026-12-01, v2.1.0): 29 pyright errors, all 29 known stub artifacts, 0 to review. The
active-design additions (`SplitBodyFeature.bodies`, `ExtrudeFeature.bodies`, `BRepBodies.itemByName`,
`Base.entityToken`, the entity collection returned by `findBRepUsingRay`) all exist in the stubs. The rack
additions (`SketchLines.addTwoPointRectangle`, `SketchDimensions.addDistanceDimension`,
`SketchPoint.isFixed`, `DimensionOrientations`, `RectangularPatternFeatures.createInput`,
`PatternDistanceType`) all exist in the 2022 stubs with the call shapes used.

### Script logic and expressions (`tools/run_checks.py`, simulated)

Last run (2026-12-01, v2.1.0): `ALL CHECKS PASSED`.

- The v1.7.0 reference script is rejected by the stand-in's unit tracking (negative test for the
  `sqrt()` units bug).
- For 9 tooth counts (12 to 200) × 4 relief/clearance combinations edited live on one design, the
  tip radius, the mouth corners and the root radius hit their targets to 1e-14 mm.
- Maximum wall deviation from the v1.5.0 arc-following groove, relief 0 and clearance 0:

  | Teeth | 12 | 16 | 20 | 24 | 30 | 40 | 60 | 100 | 200 |
  |---|---|---|---|---|---|---|---|---|---|
  | Max deviation (mm) | 0.069 | 0.050 | 0.039 | 0.032 | 0.025 | 0.019 | 0.012 | 0.007 | 0.004 |

  The maximum sits at about ±0.54 mm from the groove centre, where the new groove is deeper.
- Parameter limits (simulated): relief 0.99 builds, 1.2 misses the loft; clearance 0.10 builds,
  0.11 collapses the tooth-tip blend (tightest wall radius at 24 teeth is 0.105 mm toward the
  pulley); 8 teeth builds, 7 misses the loft; a non-integer tooth count is rejected at the pattern.
- At 12 to 15 teeth with zero relief, the negative effective relief leaves the root centre up to
  1.9 µm (12 teeth) higher than the lowest point beside it. Zero from 16 teeth up. Too small to matter.
- If Fusion refuses the Identical pattern, the script retries with Adjust and still finishes.
- Cancel pressed at step 6 (as-built) and at step 19 (full verify) ends cleanly, with the three
  user parameters restored to their requested values and no dialog left showing.
- 60 random parts (47 pulleys of 12 to 150 teeth, 13 racks of 2 to 100 teeth, random width, bore or
  base, and `VERIFY` level) all built and passed the script's own ray checks.
- Active design (simulated): a pre-existing body survives a run; a second run in the same design
  (rack after pulley, then another pulley) reuses the three parameters, says so, and gives the new
  body a unique name; a direct-modeling design and no open design are refused with no features
  created; the current script opens no document.
- Rack (simulated): for 5 tooth counts (2 to 100) × 5 relief/clearance combinations edited live on one
  design, the land plane, rack length, first-groove position, mouth corners and root depth hit their
  targets to 1e-15 mm, and the groove wall matches the nominal sampled profile to 1e-15 mm. The same
  relief and clearance limits apply as for the pulley; 1 tooth and non-integer counts are rejected at
  the pattern. No Move feature is created. The Identical-to-Adjust fallback and Cancel both work.

### The expression rule behind the v1.7.0 bug

Autodesk staff state on the forum that Fusion's `sqrt()` only accepts unitless input, and users there
report that `sqrt(length^2)` is rejected. Autodesk's help page reportedly says otherwise. This was not
tested in Fusion. The unitless form now used, `sqrt((L / 1 mm)^2 - n^2) * 1 mm`, is valid under either
behaviour.
<https://forums.autodesk.com/t5/fusion-design-validate-document/can-t-use-dimension-with-sqrt/m-p/7301507>
<https://forums.autodesk.com/t5/fusion-design-validate-document/pythaogras-on-parameters-sqrt-i-dont-get-it-again/m-p/7616502>

## Not verified: anything Fusion does

The script writes `Pulley3MGT.log` next to itself. Listed by the log line that would be the last one,
most likely first:

| Last log line | What is untested there | If it fails |
|---|---|---|
| `Split loft at requested root relief` | First use of the `SAG` expression. | Read the error text. If the expression is rejected, test pieces of it in Fusion's Change Parameters dialog. |
| `Offset cutter walls: ...` | Offset Faces on two spline walls of a small prism. Same API as v1.5.0, different body. | Check that `walls` holds exactly two non-planar faces. |
| `Move cutter out to the pulley` | The Move calls are new to this script, and the first use of `CHORD` in a feature. | If the method is missing, the Fusion build predates January 2023, which is unlikely given `OffsetFacesFeatures.createInput` works. |
| `Project: 3MGT groove cutter outline` | Projecting the top face of an offset, moved body, then removing the body. v1.5.0 did the same with a loft half. | A profile count other than 1 raises a clear error. |
| `Cut first groove` | The cutter's mouth corners lie on the blank's cylinder to within numerical noise. v1.5.0 had the same coincidence, bit-exact and tangent; here it is a crossing at a few degrees, after an offset round trip. | If the boolean fails or leaves sliver faces, this is the cause. No clean fix is known (see dead ends in `CHANGELOG.md`). |
| `Pattern groove around the pulley` | Identical compute option. | Raises: the script already retries with Adjust. Wrong result or a stall: set `PATTERN_COMPUTE = 'adjust'`. |
| `Verify: ...` | Ray probes, mostly inherited. The `flank` probe is new. | A reported mismatch is a real finding. Compare the measured value with the expectation in `check_dimensions`. |

Building in the active design adds these risks, not tied to one log line:

| Concern | What is untested | If it fails |
|---|---|---|
| Body references after Offset Faces and Move | The script re-fetches the cutter by name with `bRepBodies.itemByName` after each feature, since a `BRepBody` proxy can go stale. A body with the same name already in the design is avoided by `unique_name`. | `itemByName` returning None means the feature renamed or consumed the body; read the traceback. |
| Reused user parameters | Setting the `expression` of an existing `toothCount` rebuilds whatever already used it. | Intended, and reported in the final message. |
| Verification in a crowded design | Rays hit every body; the script keeps only hits whose `entity.body.entityToken` matches the new body, assuming `findBRepUsingRay`'s returned entities are index-aligned with its hit points. | A "no hit" row in the report when the part looks right suggests the alignment assumption is wrong; compare with a run in an empty design. |

Rack mode adds these, in timeline order:

| Last log line | What is untested there | If it fails |
|---|---|---|
| `Sketch and extrude rack blank` | Dimensioning a rectangle from `addTwoPointRectangle` with two `addDistanceDimension` calls and a fixed corner. The stand-in assumes the rectangle's own horizontal/vertical constraints plus the fixed corner leave the dimensions to grow only toward +X and +Y. | If a dimension change moves the wrong side (Fusion solves an underconstrained sketch its own way), the land or the rack start will be off by the change. Check `blank.profiles.count == 1` and the two expressions in the sketch. |
| `Cut first groove` (rack) | The cutter's mouth corners lie exactly on the land plane X = -printClearance, a crossing at the flat end tangent. | Same coincidence class as the pulley, but planar; a boolean failure here would also show on the pulley. |
| `Pattern groove along the rack` | `RectangularPatternFeatures.createInput` with the Y construction axis, spacing distance type and `toothCount` quantity. The sign of the direction is assumed to be +Y. | If the grooves run off the -Y end, negate the spacing expression (`-3 mm`) or flip the blank. Raises: the script retries with Adjust. |
| `Verify: ...` (rack) | New probes along -X at Y = 0, 1.5 mm, 3 mm × (teeth // 2) and 0.7136 mm. | Measured X should be -(1.14 + relief + clearance) at the roots and -clearance at the tip. |

Performance is also unmeasured. The expectation, not a fact: similar to or faster than v1.5.0 per
rebuild, since the offsets now touch 2 faces instead of 3 per tooth and the pattern no longer
recomputes each instance.

## What the stand-in assumes

So that a pass means what you think it means:

- Expressions are evaluated with unit tracking. `sqrt()` of anything with units is an error. Length
  contexts must evaluate to a length.
- A two-section loft interpolates its sections linearly, and a split outside the loft's height range
  is an error.
- Offset Faces moves a wall exactly along its normal; zero distance is an error; an offset that
  exceeds the local radius of curvature is an error.
- Projections snapshot geometry in timeline order; `computeAll()` replays the timeline and flags
  failed entries the way `healthState` does.
- Ray queries are answered from the 2D outline: land circle, bore, and every patterned groove wall.

It models only the calls this script makes and asserts on anything else, so a new kind of feature
needs the stand-in extended first.
