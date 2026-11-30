# Validation: Pulley3MGT v1.7.1

v1.7.1 has not been run in Fusion. Everything below marked **simulated** comes from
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

Last run (2026-11-30): 30 pyright errors, all 30 known stub artifacts, 0 to review.

### Script logic and expressions (`tools/run_checks.py`, simulated)

Last run (2026-11-30): `ALL CHECKS PASSED`.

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
- 60 random pulleys (12 to 150 teeth, random width, bore and `VERIFY` level) all built and passed the
  script's own ray checks; `--sweep 300` has also passed.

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
