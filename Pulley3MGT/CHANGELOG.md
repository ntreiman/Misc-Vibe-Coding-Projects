# Changelog

## 2.1.0 (2026-12-01)

- The part is added to the active design instead of a new document. The script refuses to run with
  no design open or in a design without design history, before changing anything.
- Only the bodies the script made are removed; the split halves, cutter and blank are tracked by
  feature result and looked up by name, never by position in the body list.
- User parameters already in the design are reused and set to the requested values; the final message
  says which. Body names get a numeric suffix when taken.
- Verification rays ignore hits on other bodies.
- Cancel message now says the partial features are at the end of the timeline.
- Stand-in: active design pre-exists, parameters refuse duplicates, bodies carry entity tokens, ray
  queries cover every part in the design and return entities aligned with hit points.

## 2.0.0 (2026-12-01)

- New: rack mode. Enter `rack, teeth, face width, base thickness` in the dialog to get a straight
  3MGT rack with `toothCount`, `rootExtraDepth` and `printClearance` live, built from the same groove
  cutter: no Move and no `SAG` term (the mouth chord is the land), a dimensioned rectangular blank
  fixed at its bottom-left corner, one cut, and a Rectangular Pattern along Y at the 3 mm pitch with
  the Identical compute option and Adjust fallback. The rack groove is the nominal sampled profile
  exactly, with no tooth-tip crease.
- The rack runs from Y = -1.5 mm to `toothCount * 3 mm - 1.5 mm`; the land is at X = -printClearance
  and the base ends at X = -(1.14 mm + base).
- Dialog, log header, body and DXF sketch names say "pulley" or "rack".
- Pulley geometry and timeline are unchanged from 1.7.1.
- `tools/fake_fusion.py` models rectangles with distance dimensions, a fixed corner, rectangular
  patterns and rack ray queries; `tools/run_checks.py` adds rack dialog cases, random racks and a rack
  live-edit table.
- Unrun in Fusion; see `VALIDATION.md`.

## 1.7.1 (2026-11-30)

- Fix: `CHORD` expression no longer applies `sqrt()` to a value in mm². Fusion's `sqrt()` and `^`
  are used on unitless values only (divide by `1 mm` before, multiply back after).
- Circular pattern uses the Identical compute option, with one retry using Adjust if Fusion refuses.
- Cancel in the progress dialog ends cleanly and restores the requested parameter values.
- Input dialog message names the three values and their units.
- Unrun in Fusion; see `VALIDATION.md`.

## 1.7.0

- New architecture: one fixed groove shape referenced to the chord across its mouth, extruded as a
  1 mm cutter, offset for clearance, moved out to the pulley by a live expression, projected, and
  cut once before patterning. Tooth count becomes the live user parameter `toothCount`.
- Bug: `sqrt()` of a value in mm² in the `CHORD` expression. Kept as `reference/Pulley3MGT_v1.7.0.py`
  because `tools/run_checks.py` uses it as a negative test. Unknown whether it was ever run.

## 1.6.1 (not kept)

- Same geometry as 1.6.0, 2 verification rebuilds instead of 8, Identical pattern.
- Outcome: "hung up forever", force quit. Root cause never isolated; there was no log yet.

## 1.6.0 (not kept)

- Kept the exact arc-following groove shape with a live tooth count by interpolating between two land
  curvatures. Three lofts in a chain: two relief lofts, their sections projected, a third loft between
  those projections, then Move, extrude, offsets, project. Self-check did 8 full rebuilds.
- Outcome: "takes just about 1 million years".

## 1.5.0 (`reference/`)

- The original, written with ChatGPT. Tooth count baked in at script time. Clearance by Offset Faces
  on every wall of the finished pulley. Works in the user's Fusion on macOS; "loaded for a while, but
  it was still pretty quick".

## Differences from 1.5.0

1. **Chord-referenced groove.** v1.5.0's groove followed the land circle (each sample's depth was
   measured from `sqrt(R² - x²)`), so its shape changed with tooth count. v1.7.x uses one shape.
   Outside diameter, mouth width and root depth are identical to v1.5.0. The wall in between differs by
   at most 0.069 mm at 12 teeth, 0.032 mm at 24 and 0.004 mm at 200 (simulated), at about ±0.54 mm
   from the groove centre, where the new groove is deeper. This matches how the source profile
   (droftarts' OpenSCAD pulley) is placed.
2. **A crease at each tooth tip.** The groove no longer meets the land tangentially. The angle is
   `asin(1.155171 / LAND)`: 12.5° at 12 teeth, 6.0° at 24, 2.3° at 60, 0.7° at 200. Fusion's
   tangent-chain selection stops at every tip, so chamfering or offsetting the perimeter takes a window
   or face selection instead of one click. A fix is sketched under *Open decision* in `README.md`.
3. **Clearance before patterning.** The clearance offset is applied to the one-groove cutter instead of
   to every wall of the finished pulley, so it survives a change of tooth count.
4. **Names.** Body and DXF sketch names no longer contain the tooth count, since they cannot update
   live.
5. **Logging and progress.** `Pulley3MGT.log` next to the script, a progress dialog with Cancel.
6. **Timeline length.** 21 items against 17: the cutter extrude, the Move, the second projection and
   one Remove.

## Dead ends

Do not go back to these without new evidence:

- **Lofting between projected sections** (the v1.6 chain). Whatever exactly stalled, the chain was the
  only large difference from v1.5.0.
- **Exact arc-following with live tooth count.** The shape then depends on two independent parameters
  (curvature and relief) across the root zone. One loft supplies one parameter, so this needs chained
  lofts or a 3D construction (sweep along 45°, split by a cylinder). Both are far heavier than the
  current build.
- **Offsetting the finished pulley's faces.** Breaks when the face count changes.
- **Patterning a Combine or patterning tool bodies.** A Combine's tool list is fixed at creation, same
  problem.
- **Nudging the cutter in or out by a small margin** to avoid exact corner-on-circle coincidence.
  Outward narrows the mouth by `margin / tan(crease)`, which is large at high tooth counts. Inward
  leaves a sliver face at every corner, which is bad for later offsets.
