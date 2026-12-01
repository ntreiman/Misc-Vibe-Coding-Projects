# Pulley3MGT

Autodesk Fusion Python script that adds a spline-walled **3 mm GT (3MGT / GT2-3M) timing pulley
or rack** to the active design, at its origin, with three live user parameters:

| Parameter | Units | Default | Meaning | Usable range |
|---|---|---|---|---|
| `toothCount` | none | from the dialog | Number of teeth | Pulley: whole number, 12 or more (the dialog enforces 12; 8 to at least 200 rebuild in simulation). Rack: 2 or more. |
| `rootExtraDepth` | mm | 0 | Extra depth at the groove root, blended to zero over ±0.7136 mm | 0 to just under 1.0 |
| `printClearance` | mm | 0 | Normal offset of the toothed perimeter into the part, per side | 0 to about 0.10. Above that the tooth-tip blend collapses and Offset Faces fails. v1.5.0 had the same limit. |

Change any of them later in Solid > Modify > Change Parameters (they are marked as favorites) and the
pulley rebuilds. The groove profile is the symmetrized 3MGT sample set from
[droftarts' parametric pulley](https://github.com/rbuckland/openscad.parametric-pulley) with the root at
1.14 mm below the land, per the MISUMI 3GT reference profile.

> **Status (v2.1.0): the current version has not yet been run in Fusion.** Neither have v2.0.0 or
> v1.7.1, which it extends. Both were written and checked against a numerical stand-in (`tools/fake_fusion.py`), not
> against Fusion. Everything in `VALIDATION.md` marked "simulated" comes from that stand-in. The
> known-good baseline is `reference/Pulley3MGT_v1.5.0.py`, which has a fixed tooth count and no rack.
> See *First run* below.

## Files

| Path | What it is |
|---|---|
| `Pulley3MGT/Pulley3MGT.py` | The script, v2.1.0. Deploy this. |
| `Pulley3MGT/Pulley3MGT.manifest` | Fusion manifest. Its `version` must match `VERSION` in the script. |
| `README.md` | This document |
| `VALIDATION.md` | What is verified, what is not, and where a Fusion run will most likely fail first |
| `CHANGELOG.md` | Version history, differences from v1.5.0 and dead ends |
| `reference/Pulley3MGT_v1.5.0.py`, `.manifest` | The original (written with ChatGPT). Known to work in Fusion on macOS. Baseline for behaviour and speed. |
| `reference/Pulley3MGT_v1.7.0.py` | Previous version with the `sqrt()` units bug. `run_checks.py` uses it as a negative test. |
| `tools/fake_fusion.py` | Numerical stand-in for the Fusion features the script uses |
| `tools/run_checks.py` | Runs the script through the stand-in and checks the results (needs numpy) |
| `tools/typecheck.py` | Checks Fusion API names against the published `adsk` stubs with pyright (needs Node.js) |

## Installation

1. Copy the `Pulley3MGT/` folder (the one holding `Pulley3MGT.py` and `Pulley3MGT.manifest`) into
   Fusion's scripts folder. On macOS this is
   `~/Library/Application Support/Autodesk/Autodesk Fusion 360/API/Scripts/`, or any folder you have
   added under Utilities > Scripts and Add-Ins > the green plus.
2. Open the design the part should go into (it must capture design history, which is Fusion's
   default). In Fusion, press Shift+S (Utilities > Scripts and Add-Ins), select **Pulley3MGT** and
   click Run.
3. Enter `teeth, face width (mm), bore diameter (mm; 0 for solid)` for a pulley. The default is
   `24, 10, 8`. For a rack, enter `rack, teeth, face width (mm), base thickness (mm)`, for example
   `rack, 20, 10, 4`: the base thickness is the solid material under the groove roots.

The dialog title shows the script version. A progress dialog with a Cancel button follows the build.
When it finishes, a message box names the new body and lists the three user parameters. The part is a
new body at the design origin; its features are appended to the timeline. Running the script again in
the same design adds another body and reuses the three user parameters, so both parts then follow the
same `toothCount`, `rootExtraDepth` and `printClearance`. Body names get a suffix if taken. If Fusion's
Scripts and Add-Ins panel still shows an older version number, it has cached the manifest: remove and
re-add the script, or restart Fusion. The dialog title is always the version actually running.

### First run of v2.1.0

1. Check the deployed `Pulley3MGT.py` has `VERSION = '2.1.0'` near the top. An unrelated, older
   `Pulley3MGT.py` has previously been found in the deployed folder (its traceback mentioned
   `addDistanceDimension`, which no version here uses). If in doubt, copy both files over again.
2. In an empty new design, run with the default `24, 10, 8`. If the pulley builds, run again in
   the same design with `rack, 20, 10, 4`; the rack should appear beside it and the pulley must
   survive untouched.
3. Read `Pulley3MGT.log` next to the deployed script. Each step's name is written before it starts
   and its duration after it finishes, and a traceback is appended on failure. After a stall or a force
   quit, the last line names the step Fusion was in.
4. Map that step to its likely cause with the table in `VALIDATION.md`.

Fusion cannot be run headlessly, so this step needs a person at the machine.

## How it works

Lengths in the Python data are mm; Fusion API geometry (`Point3D`, `ValueInput.createByReal`) is cm,
hence the `/10` everywhere. Expression strings carry explicit `mm`. The seed groove sits on the +X axis,
the pulley axis is Z, and the blank is extruded upward from the XY plane by the face width.

Land (outside) radius: `R = toothCount * 3 / (2*pi) - 0.381` mm. The module constants build the Fusion
expressions from it:

```
RADIUS = (toothCount * 3 mm / (2 * PI) - 0.381 mm)
LAND   = (RADIUS - printClearance)                          land radius after clearance
CHORD  = (sqrt((LAND / 1 mm)^2 - 1.155171^2) * 1 mm)        axis to the groove mouth chord
SAG    = (LAND - CHORD)                                     chord's drop below the land crest
```

Timeline the script creates (21 items; v1.5.0 made 17):

1. Plane at -4.2 mm, sketch: groove section with relief -0.2 mm
2. Plane at -3.0 mm, sketch: groove section with relief +1.0 mm
3. Loft between the two sections ("Interpolate groove depth")
4. Plane at `rootExtraDepth - SAG - 4 mm`, Split Body on the loft
5. Sketch on XY: associative projection of the lower half's top face ("3MGT groove with adjustable root")
6. Remove x2 (the loft halves)
7. Extrude that outline 1 mm as a new body ("Groove cutter")
8. Offset Faces on the cutter's two spline walls: `-0.01 mm`, then `0.01 mm + printClearance`
9. Move the cutter along X by `CHORD + printClearance`
10. Sketch on XY: projection of the moved cutter's top face ("3MGT groove cutter outline")
11. Remove (the cutter)
12. Blank sketch (circle with a diameter dimension `2 * LAND`, optional bore circle), extrude
13. Extrude cut with the cutter outline ("Cut first groove")
14. Circular pattern of that cut, quantity `toothCount`, compute option Identical (retries with Adjust if Fusion refuses)
15. Sketch: projection of the top face ("3MGT pulley - DXF outline")

Why it is built this way:

- **Each section sketch is two fixed splines plus three lines.** Piecewise cubic Béziers through the
  samples with centred-difference tangents; two halves so the loft has a matching vertex at the root
  centre (inherited from v1.5.0).
- **The loft gives `rootExtraDepth` its live behaviour** (inherited). The two sections differ only by
  the relief amount, so a horizontal cut at height `relief - 4 mm` yields the section for that relief.
  This assumes a two-section loft interpolates linearly; v1.5.0's own check confirmed the root depth in
  real Fusion.
- **The groove shape does not depend on tooth count.** It is drawn relative to the chord across its
  mouth with flat end tangents. Tooth count only moves it, resizes the blank and sets the pattern count.
  This is what keeps the model light.
- **`SAG` is subtracted from the relief** so the root stays exactly `1.14 mm + rootExtraDepth` below the
  land crest, as in v1.5.0. That is why the lower loft station is -0.2 mm rather than v1.5.0's -0.05:
  the effective relief goes negative by up to 0.126 mm at 12 teeth.
- **Clearance is applied to the cutter, before patterning.** v1.5.0 offset every wall face of the
  finished pulley. An Offset Faces feature stores a fixed face list, so it would miss grooves added when
  `toothCount` rises and lose references when it falls.
- **Two opposite offsets** because an Offset Faces feature with zero distance is not valid (inherited).
  Net offset is `printClearance`, which is zero by default.
- **The Move distance includes `+ printClearance`** because the offset pulls the mouth corners in by that
  amount; adding it back puts the corners exactly on the reduced land circle.
- **Flat end tangents matter for the offset.** The wall is then perpendicular to the cutter's side faces
  at the mouth, so the offset wall still ends on those faces. With tangent-to-circle ends (v1.5.0,
  v1.6.x) the offset wall stops short and Fusion has to extend it nearly coincident with the land
  cylinder. That is a suspected, unconfirmed cause of the v1.6.x stalls.

Other moving parts:

- **It builds in the active design.** The script never creates a document. It keeps references to
  the bodies it makes (the split halves, the cutter, the blank) and removes only those; it looks
  bodies up again by name after features that may invalidate the reference. User parameters are
  reused if they already exist. A design without design history, or no open design, is refused with
  a message before anything is changed.
- `step(message)` writes the log line, advances the progress dialog, and raises `Cancelled` if the
  user pressed Cancel.
- The verification rays hit every body in the design; hits are filtered to the new body by its
  `entityToken`, so other parts in the file do not disturb the checks.
- `VERIFY` selects the self-check run after the build. `'as-built'` (shipped default) only fires rays
  at the model as generated: seed root, a patterned root, a tooth tip, one flank point. `'quick'` adds
  one rebuild with all three parameters changed; `'full'` sweeps them one at a time (7 rebuilds). Every
  rebuild is a full recompute, which is what made v1.6.0 feel endless.
- `PATTERN_COMPUTE = 'identical'`. If `patterns.add` raises, the script retries once with Adjust.

### Rack mode (v2.0.0)

A rack is the same groove cutter on a straight land. The rack runs along Y with the toothed face
looking toward +X; the pulley axis conventions above otherwise hold.

- The land is the plane X = 0, or X = -printClearance with clearance. The base extends to
  X = -(1.14 mm + base thickness) and does not move with the parameters.
- The first groove is centred at Y = 0, so the rack runs from Y = -1.5 mm to
  Y = `toothCount * 3 mm - 1.5 mm`. There are `toothCount` grooves at the 3 mm pitch and the rack
  ends on a half land at each end.
- Steps 1 to 8 of the timeline above are unchanged. The Move (step 9) is skipped: with the mouth chord
  on the land there is no chord geometry at all, and the offset cutter's mouth corners already sit at
  X = -printClearance, exactly on the reduced land. The split plane is at `rootExtraDepth - 4 mm`, with
  no `SAG` term.
- The blank is a rectangle whose bottom-left corner is fixed, with a horizontal dimension
  `1.14 mm + base - printClearance` and a vertical dimension `toothCount * 3 mm`.
- The groove is patterned with a Rectangular Pattern along the Y construction axis, spacing `3 mm`,
  quantity `toothCount`, compute option Identical with the same Adjust fallback.
- Because the sampled profile was drawn relative to its mouth chord in the first place, the rack
  groove is the nominal 3MGT profile exactly: no deviation and no tooth-tip crease. The groove walls
  meet the land at the sampled end tangent (flat), so the perimeter is one tangent chain.

## Known differences from v1.5.0

See `CHANGELOG.md` for the full list. The two that affect the geometry:

1. **Chord-referenced groove.** v1.5.0's groove followed the land circle, so its shape changed with
   tooth count. v1.7.x uses one shape. Outside diameter, mouth width and root depth are identical; the
   wall in between differs by at most 0.069 mm (12 teeth) down to 0.004 mm (200 teeth), simulated.
2. **A crease at each tooth tip.** The groove no longer meets the land tangentially (12.5° at 12
   teeth, 6.0° at 24, 2.3° at 60, 0.7° at 200). Fusion's tangent-chain selection therefore stops at
   every tip, so chamfering or offsetting the perimeter takes a window or face selection instead of
   one click.

## Open decision: tangent tooth tips

A fix for the crease has been sketched but not built. It costs one more loft and split, and the
groove becomes four wall faces instead of two. Build it only if the one-click tangent chain is worth
that weight. The design, if wanted:

- Tile the cutter outline into two regions sharing straight boundaries at Y = ±0.713587 mm
  (`ROOT_HALF_WIDTH`, where the relief already fades to zero). The root region depends only on relief
  and uses the existing loft. The outer region (both flanks and mouth blends, joined by a strip above
  the root region so it is one closed profile) depends only on the tip slope `m = MOUTH / CHORD`.
- Give the outer region its own two-section loft whose stations differ only in end slope, with the
  split plane height linear in `m`. The Hermite end pole is affine in the slope, so the interpolation
  is exact.
- Draw each outer section's side line from the mouth corner along the wall's normal there, direction
  (1, ±m), ending at (1 mm, ±(MOUTH + m)). That endpoint is linear in `m`, so the loft keeps the side
  face normal to the wall and the clearance offset slides along it.
- Project both live faces into one sketch, extrude all its profiles as one body, and offset its four
  non-planar walls.
- The Move distance becomes the nominal chord, `sqrt(R² - MOUTH²)` with no clearance terms, because
  the offset corner then lands on the reduced land circle by itself. The blank diameter stays `2 * LAND`.
- The `SAG` compensation of the root stays as it is.

Extend `tools/fake_fusion.py` first; it currently assumes one prism with two walls and flat ends.

## Developing

```bash
python3 tools/run_checks.py              # about 20 s; prints ALL CHECKS PASSED, exit 0
python3 tools/run_checks.py --sweep 300  # more random pulleys
python3 tools/typecheck.py               # first run downloads stubs into tools/.stubs
```

`run_checks.py` is a simulation: it proves the Python, the expressions, the feature order and the
dimension checks are self-consistent. It does not prove Fusion accepts the calls or how long they
take. `typecheck.py` prints how many pyright errors are known stub artifacts and lists anything else
under `REVIEW`; an unknown attribute on a real class is the thing to look for.

Rules for editing the script:

- Bump `VERSION` in the script and `"version"` in the manifest together.
- Expression strings: explicit `mm` on every length; never `sqrt` or `^` on a value with units
  (divide by `1 mm` before, multiply back after). Autodesk staff state on the forum that Fusion's
  `sqrt()` accepts only unitless input; the unitless form is valid either way.
- Every Offset Faces distance must be non-zero for all valid parameter values.
- Call `step('...')` before each Fusion operation that could be slow. If you add steps, raise the
  progress dialog maximum (currently 20; a default pulley run uses 19, a rack 18).
- Hide the progress dialog before any `ui.messageBox`.
- Leave `VERIFY = 'as-built'` as the shipped default.
- Run `tools/run_checks.py` after every change.
- Any change to the groove geometry is a change to printed parts; call it out.

To build a release zip that unpacks to `Pulley3MGT/Pulley3MGT.py` and `Pulley3MGT/Pulley3MGT.manifest`:

```bash
zip -r Pulley3MGT-2.1.0.zip Pulley3MGT -x 'Pulley3MGT/__pycache__/*' 'Pulley3MGT/*.log'
```
