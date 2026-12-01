"""3MGT pulley or rack. Dimensions in mm; Fusion geometry uses cm.
Symmetrized nominal groove samples from droftarts' parametric pulley:
https://github.com/rbuckland/openscad.parametric-pulley

Tooth count, root relief and print clearance are live user parameters.
The groove outline is one fixed shape, referenced to the chord across its
mouth; tooth count only changes how far it sits from the axis, the blank
diameter and the pattern quantity. A rack uses the same cutter on a
straight land, patterned along Y at the 3 mm pitch.

The part is added to the active design, at its origin, as a new body.
"""
import math
import os
import time
import traceback



# Tangential offset, inward depth from the groove mouth chord (mm).
HALF = [(0, 1.168577), (.162625, 1.153462), (.320719, 1.108119),
        (.469751, 1.032548), (.605190, .926747), (.713587, .765004),
        (.800056, .591388), (.863705, .408181), (.903640, .217664),
        (.932970, .130969), (.989057, .062001), (1.065317, .016448),
        (1.155171, 0)]


# MISUMI 3GT catalog, reference standard tooth profile:
# https://uk.misumi-ec.com/pdf/fa/2014/P1_1383-1384_F19_EN.pdf
DEPTH = 1.14

TEETH = 'toothCount'
PARAM = 'rootExtraDepth'
CLEARANCE = 'printClearance'
MOUTH = HALF[-1][0]
# Fusion expressions. Land (outside) radius: pitch radius minus 0.381 mm.
RADIUS = f'({TEETH} * 3 mm / (2 * PI) - 0.381 mm)'
LAND = f'({RADIUS} - {CLEARANCE})'  # Land radius after print clearance.
# Axis to the groove mouth chord. Fusion's sqrt() and ^ only work on unitless
# values, so the length is divided by 1 mm going in and multiplied back out.
CHORD = f'(sqrt(({LAND} / 1 mm)^2 - {MOUTH}^2) * 1 mm)'
# The chord sits below the land crest by this much. Taking it out of the
# root relief keeps the root at DEPTH + rootExtraDepth below the land.
SAG = f'({LAND} - {CHORD})'
RELIEF_STATIONS = (-0.2, 1.0)  # Reliefs (mm) the loft interpolates between.
PITCH = 3.0  # mm. The rack is patterned at this spacing along Y.

# Verification level. Every case beyond the as-built one is a full rebuild.
# 'as-built': measure the pulley as generated, no rebuilds.
# 'quick':    also rebuild once with every parameter changed, then restore.
# 'full':     sweep the parameters one at a time (slowest).
VERIFY = 'as-built'

# Circular pattern compute option. 'identical' replicates the first cut, which
# is exact here because every groove is the same; 'adjust' recomputes each
# instance separately and is the slowest option Fusion has.
PATTERN_COMPUTE = 'identical'

# Every step is appended here before it starts, so after a stall or a force
# quit the last line names the step Fusion was working on.
LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'Pulley3MGT.log')
VERSION = '2.1.0'
_progress = None
_started = [0.0, 0.0]  # Script start, current step start.


class Cancelled(Exception):
    pass


def step(message):
    """Log the step about to run and show it in the progress dialog."""
    now = time.time()
    try:
        with open(LOG, 'a') as log:
            if _started[1]:
                log.write(f'    took {now - _started[1]:.1f} s\n')
            log.write(f'{now - _started[0]:7.1f} s  {message}\n')
    except OSError:
        pass
    _started[1] = now
    if _progress is not None:
        import adsk
        if _progress.wasCancelled:
            raise Cancelled()
        _progress.message = message
        _progress.progressValue = min(_progress.progressValue + 1, _progress.maximumValue)
        adsk.doEvents()


def land_radius(teeth):
    return teeth * 3 / math.tau - .381


def groove_spline():
    """Return cubic B-spline poles as (radial, tangential) pairs in mm.

    Radial values are relative to the mouth chord.
    """
    samples = [(-x, d) for x, d in reversed(HALF[1:])] + HALF
    xs = [x for x, _ in samples]
    ys = [-DEPTH * d / HALF[0][1] for x, d in samples]
    # Leave both mouths along the chord. Inside, use centered
    # derivatives for a continuous tangent through each sample.
    slopes = [0.]
    slopes.extend((ys[i+1] - ys[i-1]) / (xs[i+1] - xs[i-1])
                  for i in range(1, len(xs)-1))
    slopes.append(0.)
    poles = [(ys[0], xs[0])]
    knots = [xs[0]] * 4
    for i in range(len(xs)-1):
        j = i + 1
        h = (xs[j] - xs[i]) / 3
        poles.extend([(ys[i] + h*slopes[i], xs[i] + h),
                      (ys[j] - h*slopes[j], xs[j] - h), (ys[j], xs[j])])
        knots.extend([xs[j]] * (4 if j == len(xs)-1 else 3))
    return poles, knots


ROOT_HALF_WIDTH = HALF[5][0]  # Blend into the existing flanks at ±0.713587 mm.


def relief(x):
    """Unit relief and its slope, zero at both ends of the root blend."""
    t = abs(x) / ROOT_HALF_WIDTH
    if t >= 1:
        return 0., 0.
    return (1 - t)**2 * (1 + 2*t), -6*x*(1-t)/ROOT_HALF_WIDTH**2


def relief_poles(xs):
    weights = [relief(xs[0])[0]]
    for left, right in zip(xs, xs[1:]):
        h = (right - left)/3
        a, da = relief(left)
        b, db = relief(right)
        weights.extend((a+h*da, b-h*db, b))
    return weights


def section_plane(root, expression, name):
    import adsk.core as ac
    settings = root.constructionPlanes.createInput()
    settings.setByOffset(root.xYConstructionPlane, ac.ValueInput.createByString(expression))
    plane = root.constructionPlanes.add(settings)
    plane.name = name
    plane.isLightBulbOn = False
    return plane


def cutter_section(root, extra):
    """Two spline halves give the loft an explicit matching vertex at the root.

    The section is drawn with the mouth chord through the origin; the
    finished cutter is moved out to the pulley later.
    """
    import adsk.core as ac
    step(f'Sketch groove section at {extra:g} mm relief')
    plane = section_plane(root, f'{-4 + extra} mm', 'Groove interpolation station')
    sk = root.sketches.add(plane)
    sk.name = f'Groove section at {extra:g} mm relief'
    poles, knots = groove_spline()
    xs = sorted(set(knots))
    points = [ac.Point3D.create((r - w*extra)/10, x/10, 0)
              for (r, x), w in zip(poles, relief_poles(xs))]
    mid = xs.index(0)
    halves = []
    for lo, hi in ((0, mid), (mid, len(xs)-1)):
        k = [xs[lo]]*4 + [t for t in xs[lo+1:hi] for _ in range(3)] + [xs[hi]]*4
        curve = ac.NurbsCurve3D.createNonRational(points[3*lo:3*hi+1], 3, k, False)
        halves.append(sk.sketchCurves.sketchFixedSplines.addByNurbsCurve(curve))
    lines = sk.sketchCurves.sketchLines
    cap_x = 1/10  # 1 mm outside the mouth chord.
    start = lines.addByTwoPoints(halves[0].startSketchPoint,
                                 ac.Point3D.create(cap_x, points[0].y, 0))
    cap = lines.addByTwoPoints(start.endSketchPoint,
                               ac.Point3D.create(cap_x, points[-1].y, 0))
    lines.addByTwoPoints(cap.endSketchPoint, halves[1].endSketchPoint)
    if sk.profiles.count != 1:
        raise RuntimeError(f'Groove section at {extra:g} mm did not close.')
    sk.isLightBulbOn = False
    return sk.profiles.item(0)


def top_face(body):
    return max(body.faces, key=lambda face: face.pointOnFace.z)


def unique_name(root, name):
    """A body name not already used in the component (the design may hold earlier parts)."""
    candidate, n = name, 1
    while root.bRepBodies.itemByName(candidate) is not None:
        n += 1
        candidate = f'{name} ({n})'
    return candidate


def project_face(root, face, name):
    step(f'Project: {name}')
    sk = root.sketches.add(root.xYConstructionPlane)
    sk.name = name
    sk.project2([face], True)
    if sk.profiles.count != 1:
        raise RuntimeError(f'{name}: projection did not form a closed profile.')
    sk.isLightBulbOn = False
    return sk


def discard_bodies(root, bodies):
    """Remove the script's temporary solids downstream of the associative projections.

    Only the bodies this script made are removed; anything else in the
    design is left alone.
    """
    step('Remove temporary bodies')
    for body in bodies:
        root.features.removeFeatures.add(body)


def build_groove(root, rack=False):
    """Return a sketch holding the live cutter profile for one groove.

    1. Loft between two root reliefs and section it at the requested relief.
    2. Extrude that outline, offset its groove walls by printClearance and
       move it out to the pulley. Clearance is applied here, not to the
       finished pulley, so it follows the pattern when toothCount changes.

    For a rack the land is the plane X = -printClearance, which is exactly
    where the offset cutter's mouth corners already sit, so there is no Move
    and no SAG term: the mouth chord is the land.
    """
    import adsk.core as ac
    import adsk.fusion as af
    value = ac.ValueInput
    sections = [cutter_section(root, d) for d in RELIEF_STATIONS]
    step('Loft between root reliefs')
    lofts = root.features.loftFeatures
    settings = lofts.createInput(af.FeatureOperations.NewBodyFeatureOperation)
    for profile in sections:
        settings.loftSections.add(profile)
    tool = lofts.add(settings)
    tool.name = 'Interpolate groove depth'
    step('Split loft at requested root relief')
    sag = '0 mm' if rack else SAG
    plane = section_plane(root, f'{PARAM} - {sag} - 4 mm', 'Root relief section')
    splits = root.features.splitBodyFeatures
    split = splits.add(splits.createInput(tool.bodies.item(0), plane, True))
    split.name = 'Section at requested root relief'
    halves = [split.bodies.item(i) for i in range(split.bodies.count)]
    if len(halves) != 2:
        raise RuntimeError('Expected two halves of the groove interpolation tool.')
    lower = min(halves, key=lambda body: body.boundingBox.minPoint.z)
    relieved = project_face(root, top_face(lower), '3MGT groove with adjustable root')
    discard_bodies(root, halves)

    step('Extrude groove cutter')
    extrudes = root.features.extrudeFeatures
    cutter = extrudes.addSimple(relieved.profiles.item(0), value.createByString('1 mm'),
                                af.FeatureOperations.NewBodyFeatureOperation)
    cutter.name = 'Groove cutter'
    cutter_body = cutter.bodies.item(0)
    cutter_body.name = unique_name(root, 'Pulley3MGT groove cutter')
    # Two opposite offsets keep both features well-defined at nominal
    # (zero net clearance).
    offsets = root.features.offsetFacesFeatures
    for expression, name in [('-0.01 mm', 'Print offset reference'),
                             (f'0.01 mm + {CLEARANCE}', 'Apply print clearance')]:
        step(f'Offset cutter walls: {name}')
        body = root.bRepBodies.itemByName(cutter_body.name)
        walls = [face for face in body.faces
                 if face.geometry.surfaceType != ac.SurfaceTypes.PlaneSurfaceType]
        if not walls:
            raise RuntimeError('Groove cutter has no curved walls to offset.')
        settings = offsets.createInput(walls, value.createByString(expression))
        offsets.add(settings).name = name
    if not rack:
        step('Move cutter out to the pulley')
        moved = ac.ObjectCollection.create()
        moved.add(root.bRepBodies.itemByName(cutter_body.name))
        moves = root.features.moveFeatures
        settings = moves.createInput2(moved)
        # The clearance offset pulls the mouth corners in by printClearance;
        # adding it back lands them exactly on the reduced land circle.
        settings.defineAsTranslateXYZ(value.createByString(f'{CHORD} + {CLEARANCE}'),
                                      value.createByReal(0), value.createByReal(0), True)
        moves.add(settings).name = 'Move groove to pulley'
    body = root.bRepBodies.itemByName(cutter_body.name)
    groove = project_face(root, top_face(body), '3MGT groove cutter outline')
    discard_bodies(root, [body])
    return groove


def parameter(design, name, expression, units, comment):
    """Add a user parameter, or reuse one of that name already in the design.

    Returns (parameter, reused). A reused parameter is set to the requested
    value, so an earlier part driven by it rebuilds with the new value.
    """
    import adsk.core as ac
    existing = design.userParameters.itemByName(name)
    if existing is not None:
        existing.expression = expression
        return existing, True
    return design.userParameters.add(name, ac.ValueInput.createByString(expression), units, comment), False


def check_dimensions(design, root, body, count, depth, clearance, teeth, width, bore, rack=False, base=0.):
    """Measure actual surface hits on `body`. Always restore the requested parameter values.

    For a pulley the probes are radial; for a rack they run along -X from
    above the land. Either way `far - travelled` is the coordinate of the
    hit (radius, or X), compared with where the surface should be. Hits on
    other bodies in the design are ignored.
    """
    import adsk.core as ac
    import adsk.fusion as af
    trial = min(.05, base/5 if rack else (land_radius(teeth) - DEPTH - bore/2)/5)
    if trial < .002:
        return 'Parameter sweep skipped because the bore is very close to the groove root.'
    knobs = (count, depth, clearance)
    original = [parameter.expression for parameter in knobs]
    rows = []
    failed = False

    def reach(x, y, dx, dy):
        """Distance in mm from (x, y) at mid-width to the nearest face or edge."""
        origin = ac.Point3D.create(x/10, y/10, width/20)
        direction = ac.Vector3D.create(dx, dy, 0)
        lengths = []
        # A ray can hit an edge exactly at the root center.
        # Query both faces and edges, taking the nearest hit on this body.
        for kind in (af.BRepEntityTypes.BRepFaceEntityType, af.BRepEntityTypes.BRepEdgeEntityType):
            hits = ac.ObjectCollection.create()
            entities = root.findBRepUsingRay(origin, direction, kind, 1e-6, False, hits)
            for entity, hit in zip(entities, hits):
                if entity.body.entityToken == token:
                    lengths.append(origin.distanceTo(hit)*10)
        return min(lengths) if lengths else None

    token = body.entityToken

    state = (teeth, 0, 0)  # As built; no rebuild needed to measure it.
    try:
        other = teeth + 7
        cases = [(teeth, 0, 0)]
        if VERIFY == 'quick':
            cases.append((other, trial, trial))
        if VERIFY == 'full':
            cases = [(teeth, 0, 0), (teeth, trial, 0), (teeth, 0, trial),
                     (teeth, trial, trial), (other, 0, 0), (other, trial, trial),
                     (teeth, 0, 0)]
        for n, d, c in cases:
            case = f'{n} teeth, relief {d:g}, clearance {c:g}'
            step(f'Verify: {case}')
            if (n, d, c) != state:
                count.expression = str(n)
                depth.expression = f'{d:.12f} mm'
                clearance.expression = f'{c:.12f} mm'
                state = (n, d, c)
                if design.computeAll() is False:
                    failed = True
                    rows.append(f'Recompute failed at {case}.')
            for item in design.timeline:
                entity = item.entity
                if getattr(entity, 'healthState', None) == af.FeatureHealthStates.ErrorFeatureHealthState:
                    failed = True
                    rows.append(f'{case}, {entity.name}: {entity.errorOrWarningMessage}')
            probes = []
            if rack:
                far = 2.0  # Above the land (X = -clearance), looking down -X.
                for label, y, expected in [('seed root', 0, -DEPTH-d-c),
                                          ('pattern root', (n//2)*PITCH, -DEPTH-d-c),
                                          ('tooth tip', PITCH/2, -c)]:
                    probes.append((label, expected, reach(far, y, -1, 0)))
                if c == 0:
                    y, sample = HALF[5]
                    probes.append(('flank', -DEPTH*sample/HALF[0][1], reach(far, y, -1, 0)))
            else:
                radius = land_radius(n)
                step_angle = math.tau/n
                far = radius + 2
                for label, angle, expected in [('seed root', 0, radius-DEPTH-d-c),
                                              ('pattern root', (n//2)*step_angle, radius-DEPTH-d-c),
                                              ('tooth tip', step_angle/2, radius-c)]:
                    cs, sn = math.cos(angle), math.sin(angle)
                    probes.append((label, expected, reach(far*cs, far*sn, -cs, -sn)))
                if c == 0:
                    # Flank sample outside the root blend: confirms the groove
                    # sits on its mouth chord for this tooth count.
                    y, sample = HALF[5]
                    expected = math.sqrt(radius**2 - MOUTH**2) - DEPTH*sample/HALF[0][1]
                    probes.append(('flank', expected, reach(far, y, -1, 0)))
            for label, expected, travelled in probes:
                measured = None if travelled is None else far - travelled
                if measured is None or abs(measured-expected) > .01:
                    failed = True
                    actual = 'no hit' if measured is None else f'{measured:.4f} mm'
                    rows.append(f'{case}, {label}: '
                                f'expected {expected:.4f} mm, measured {actual}.')
    finally:
        for parameter, expression in zip(knobs, original):
            parameter.expression = expression
        if state != (teeth, 0, 0):
            try:
                step('Verify: restore requested settings')
            except Cancelled:
                pass
            if design.computeAll() is False:
                failed = True
                rows.append('Recompute failed while restoring the original settings.')
    return '\n'.join(rows) if failed else ''


def run(context):
    import adsk.core
    import adsk.fusion
    global _progress
    app = adsk.core.Application.get()
    ui = app.userInterface
    try:
        values, cancel = ui.inputBox(
            'Pulley: teeth, face width (mm), bore diameter (mm; 0 for solid)\n'
            'Rack:   rack, teeth, face width (mm), base thickness under the roots (mm)',
            f'Generate 3MGT pulley or rack v{VERSION}', '24, 10, 8')
        if cancel:
            return
        parts = [v.strip() for v in values.split(',')]
        rack = bool(parts) and parts[0].lower() == 'rack'
        if rack:
            parts = parts[1:]
        if len(parts) != 3:
            raise ValueError('Enter three values separated by commas: teeth, face width, bore diameter '
                             '(or: rack, teeth, face width, base thickness).')
        teeth, width, third = int(parts[0]), float(parts[1]), float(parts[2])
        if not math.isfinite(width) or width <= 0:
            raise ValueError('Enter a positive finite width for the face.')
        bore = base = 0.
        if rack:
            base = third
            if teeth < 2:
                raise ValueError('A rack needs at least 2 teeth.')
            if not math.isfinite(base) or base <= 0:
                raise ValueError('Enter a positive base thickness under the groove roots.')
        else:
            bore = third
            if teeth < 12:
                raise ValueError('This approximation supports 12 teeth and up. Enter at least 12 teeth.')
            radius = land_radius(teeth)
            if not 0 <= bore < 2 * (radius - DEPTH):
                raise ValueError('The bore must fit inside the groove roots.')
            pitch_angle = math.tau / teeth
            land = pitch_angle - 2 * math.asin(MOUTH / radius)
            if land <= 0:
                raise ValueError('Grooves overlap at this tooth count.')
        kind = 'rack' if rack else 'pulley'

        _started[0] = time.time()
        _started[1] = 0.0
        try:
            with open(LOG, 'w') as log:
                log.write(f'3MGT {kind} v{VERSION}, {teeth} teeth, {width:g} mm wide, '
                          f'{bore:g} mm bore, {base:g} mm base, {time.ctime()}\n')
        except OSError:
            pass
        step('Add parameters to the active design')
        af = adsk.fusion
        design = af.Design.cast(app.activeProduct)
        if design is None:
            raise ValueError('Open a design in the Design workspace first. The part is added to the active design.')
        if design.designType != af.DesignTypes.ParametricDesignType:
            raise ValueError('This design does not capture design history. Right-click the top of the browser, '
                             'choose "Capture Design History", then run the script again.')
        root = design.rootComponent
        value = adsk.core.ValueInput
        count, reused_count = parameter(
            design, TEETH, str(teeth), '',
            'Number of teeth. Whole number; a pulley needs 12 or more and the bore must still fit inside the groove roots; a rack needs 2 or more.')
        depth, reused_depth = parameter(
            design, PARAM, '0 mm', 'mm',
            'Additional radial groove depth. Use 0 mm to below 1 mm, allowing room for the bore.')
        clearance, reused_clearance = parameter(
            design, CLEARANCE, '0 mm', 'mm',
            'Inward normal offset per side of the toothed perimeter. Try 0.05 mm; keep it below about 0.1 mm or the tooth tip blend collapses.')
        reused = [name for name, flag in ((TEETH, reused_count), (PARAM, reused_depth), (CLEARANCE, reused_clearance)) if flag]
        for knob in (count, depth, clearance):
            knob.isFavorite = True
        _progress = ui.createProgressDialog()
        _progress.cancelButtonText = 'Cancel'
        _progress.isCancelButtonShown = True
        _progress.show(f'3MGT {kind} v{VERSION}', 'Building groove', 0, 20, 0)
        op = af.FeatureOperations
        extrudes = root.features.extrudeFeatures
        height = value.createByReal(width/10)
        groove = build_groove(root, rack)
        if rack:
            step('Sketch and extrude rack blank')
            blank = root.sketches.add(root.xYConstructionPlane)
            blank.name = 'Rack blank'
            point = adsk.core.Point3D.create
            # Land at X = 0 (minus clearance), base below the roots, first
            # groove centred at Y = 0 so the rack runs from -PITCH/2.
            x0, y0 = -(DEPTH + base), -PITCH/2
            rect = blank.sketchCurves.sketchLines.addTwoPointRectangle(
                point(x0/10, y0/10, 0), point(0, (y0 + PITCH*teeth)/10, 0))
            ends = [p for line in rect for p in (line.startSketchPoint, line.endSketchPoint)]

            def at(x, y):
                return next(p for p in ends if abs(p.geometry.x - x/10) < 1e-9 and abs(p.geometry.y - y/10) < 1e-9)
            corner = at(x0, y0)
            corner.isFixed = True
            orient = af.DimensionOrientations
            dims = blank.sketchDimensions
            thickness = dims.addDistanceDimension(corner, at(0, y0), orient.HorizontalDimensionOrientation,
                                                  point(x0/20, (y0 - 1)/10, 0))
            thickness.parameter.expression = f'{DEPTH + base:g} mm - {CLEARANCE}'
            length = dims.addDistanceDimension(corner, at(x0, y0 + PITCH*teeth), orient.VerticalDimensionOrientation,
                                               point((x0 - 1)/10, 0, 0))
            length.parameter.expression = f'{TEETH} * {PITCH:g} mm'
            if blank.profiles.count != 1:
                raise RuntimeError('Expected one rectangular rack profile.')
            made = extrudes.addSimple(blank.profiles.item(0), height, op.NewBodyFeatureOperation)
        else:
            step('Sketch and extrude pulley blank')
            blank = root.sketches.add(root.xYConstructionPlane)
            blank.name = 'Pulley blank and bore'
            circles = blank.sketchCurves.sketchCircles
            rim = circles.addByCenterRadius(blank.originPoint, radius/10)
            diameter = blank.sketchDimensions.addDiameterDimension(
                rim, adsk.core.Point3D.create(radius/10, radius/10, 0))
            diameter.parameter.expression = f'2 * {LAND}'
            if bore:
                circles.addByCenterRadius(blank.originPoint, bore/20)
            annulus = next(p for p in blank.profiles if p.profileLoops.count == (2 if bore else 1))
            made = extrudes.addSimple(annulus, height, op.NewBodyFeatureOperation)
        body = made.bodies.item(0)
        body.name = unique_name(root, f'3MGT {kind} x {width:g} mm')
        if groove.profiles.count != 1:
            raise RuntimeError('Expected one closed groove cutter.')
        step('Cut first groove')
        cut = extrudes.addSimple(groove.profiles.item(0), height, op.CutFeatureOperation)
        cut.name = 'Cut first groove'
        step('Pattern groove along the rack' if rack else 'Pattern groove around the pulley')

        def pattern_grooves(option):
            seeds = adsk.core.ObjectCollection.create()
            seeds.add(cut)
            if rack:
                linear = root.features.rectangularPatternFeatures
                along = linear.createInput(
                    seeds, root.yConstructionAxis, value.createByString(TEETH),
                    value.createByString(f'{PITCH:g} mm'),
                    af.PatternDistanceType.SpacingPatternDistanceType)
                along.patternComputeOption = option
                linear.add(along)
            else:
                circular = root.features.circularPatternFeatures
                around = circular.createInput(seeds, root.zConstructionAxis)
                around.quantity = value.createByString(TEETH)
                around.totalAngle = value.createByString('360 deg')
                around.isSymmetric = False
                around.patternComputeOption = option
                circular.add(around)

        compute = af.PatternComputeOptions
        if PATTERN_COMPUTE == 'identical':
            try:
                pattern_grooves(compute.IdenticalPatternCompute)
            except RuntimeError:
                step('Pattern groove again, computing each instance')
                pattern_grooves(compute.AdjustPatternCompute)
        else:
            pattern_grooves(compute.AdjustPatternCompute)
        body = root.bRepBodies.itemByName(body.name)
        # Project the planar end face with associativity for a live DXF sketch.
        step('Project DXF outline')
        top = top_face(body)
        outline = root.sketches.add(root.xYConstructionPlane)
        outline.name = f'3MGT {kind} - DXF outline'
        outline.project2([top], True)
        outline.isLightBulbOn = False
        app.activeViewport.fit()
        knobs = [design.userParameters.itemByName(name) for name in (TEETH, PARAM, CLEARANCE)]
        if any(parameter is None for parameter in knobs):
            raise RuntimeError('A required user parameter is missing from the pulley design.')
        try:
            report = check_dimensions(design, root, body, count, depth, clearance, teeth, width, bore, rack, base)
        except Cancelled:
            raise
        except Exception:
            report = traceback.format_exc()
        step('Done')
        _progress.hide()
        _progress = None
        if report:
            ui.messageBox(f'{kind.capitalize()} retained for inspection. Dimension checks are incomplete or failed.\n\n'
                          + report, f'3MGT {kind} v{VERSION} - verification')
            return
        note = ''
        if reused:
            note = ('\n\nThe parameter(s) ' + ', '.join(reused) + ' already existed in this design and were '
                    'reused, so they now drive this part and whatever used them before.')
        ui.messageBox(
            f'{kind.capitalize()} added to the active design as body "{body.name}".\n\n'
            + '\n'.join(f'{knob.name} = {knob.expression}' for knob in knobs)
            + '\n\nOpen Solid > Modify > Change Parameters. '
              'All three settings are under User Parameters and marked as favorites.' + note,
            f'3MGT {kind} v{VERSION}')

    except ValueError as err:
        ui.messageBox(str(err))
    except Cancelled:
        _progress.hide()
        _progress = None
        ui.messageBox('Cancelled. The partly built features are at the end of the timeline; undo or delete them.')
    except Exception:
        detail = traceback.format_exc()
        try:
            with open(LOG, 'a') as log:
                log.write(detail)
        except OSError:
            pass
        if _progress is not None:
            _progress.hide()
            _progress = None
        ui.messageBox(detail)
    finally:
        if _progress is not None:
            _progress.hide()
            _progress = None
