"""3MGT pulley. Dimensions in mm; Fusion geometry uses cm.
Symmetrized nominal groove samples from droftarts' parametric pulley:
https://github.com/rbuckland/openscad.parametric-pulley
"""
import math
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


def groove_spline(radius):
    """Return cubic B-spline poles as (radial, tangential) pairs in mm."""
    samples = [(-x, d) for x, d in reversed(HALF[1:])] + HALF
    xs = [x for x, _ in samples]
    ys = [math.sqrt(radius**2 - x**2) - DEPTH * d / HALF[0][1]
          for x, d in samples]
    # Match the land circle at both mouths. Inside, use centered
    # derivatives for a continuous tangent through each sample.
    slopes = [-xs[0] / ys[0]]
    slopes.extend((ys[i+1] - ys[i-1]) / (xs[i+1] - xs[i-1])
                  for i in range(1, len(xs)-1))
    slopes.append(-xs[-1] / ys[-1])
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
PARAM = 'rootExtraDepth'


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


def cutter_section(root, radius, extra):
    """Two spline halves give the loft an explicit matching vertex at the root."""
    import adsk.core as ac
    plane = section_plane(root, f'{-4 + extra} mm', 'Groove interpolation station')
    sk = root.sketches.add(plane)
    sk.name = f'Groove section at {extra:g} mm relief'
    poles, knots = groove_spline(radius)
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
    cap_x = (radius + 1)/10
    start = lines.addByTwoPoints(halves[0].startSketchPoint,
                                 ac.Point3D.create(cap_x, points[0].y, 0))
    cap = lines.addByTwoPoints(start.endSketchPoint,
                               ac.Point3D.create(cap_x, points[-1].y, 0))
    lines.addByTwoPoints(cap.endSketchPoint, halves[1].endSketchPoint)
    if sk.profiles.count != 1:
        raise RuntimeError(f'Groove section at {extra:g} mm did not close.')
    sk.isLightBulbOn = False
    return sk.profiles.item(0)


def build_groove(root, radius):
    """Project a live cross-section of a two-station loft into the cut sketch."""
    import adsk.fusion as af
    sections = [cutter_section(root, radius, d) for d in (-0.05, 1.0)]
    lofts = root.features.loftFeatures
    settings = lofts.createInput(af.FeatureOperations.NewBodyFeatureOperation)
    for profile in sections:
        settings.loftSections.add(profile)
    tool = lofts.add(settings)
    tool.name = 'Interpolate groove depth'
    plane = section_plane(root, f'{PARAM} - 4 mm', 'Root relief section')
    splits = root.features.splitBodyFeatures
    split = splits.add(splits.createInput(tool.bodies.item(0), plane, True))
    split.name = 'Section at requested root relief'
    if root.bRepBodies.count != 2:
        raise RuntimeError('Expected two halves of the groove interpolation tool.')
    lower = min(root.bRepBodies, key=lambda body: body.boundingBox.minPoint.z)
    section = max(lower.faces, key=lambda face: face.pointOnFace.z)
    sk = root.sketches.add(root.xYConstructionPlane)
    sk.name = '3MGT groove with adjustable root'
    sk.project2([section], True)
    if sk.profiles.count != 1:
        raise RuntimeError('Projected groove section did not form a closed profile.')
    # Remove the two temporary solids downstream of the associative projection.
    # This runs before the pulley blank is created, in a new design.
    for _ in range(2):
        root.features.removeFeatures.add(root.bRepBodies.item(0))
    return sk


def outer_wall_faces(body):
    """Only walls bordering the outer loop of the planar top face."""
    top = max(body.faces, key=lambda face: face.pointOnFace.z)
    outer_loop = next(loop for loop in top.loops if loop.isOuter)
    walls = {}
    for edge in outer_loop.edges:
        for face in edge.faces:
            if face.tempId != top.tempId:
                walls[face.tempId] = face
    return list(walls.values())


def add_print_clearance(root, value):
    offsets = root.features.offsetFacesFeatures
    # Two opposite offsets keep both native features well-defined at nominal
    # (zero net clearance). The final offset follows the relieved profile.
    for expression, name in [('0.01 mm', 'Print offset reference'),
                             ('-0.01 mm - printClearance', 'Apply print clearance')]:
        sides = outer_wall_faces(root.bRepBodies.item(0))
        settings = offsets.createInput(sides, value.createByString(expression))
        offsets.add(settings).name = name


def check_dimensions(design, root, depth, clearance, teeth, radius, width, bore):
    """Measure actual surface hits. Always restore the requested parameter values."""
    import adsk.core as ac
    import adsk.fusion as af
    trial = min(.05, (radius - DEPTH - bore/2)/5)
    if trial < .002:
        return 'Parameter sweep skipped because the bore is very close to the groove root.'
    original = depth.expression, clearance.expression
    rows = []
    failed = False
    try:
        step = math.tau/teeth
        for d, c in [(0, 0), (trial, 0), (0, trial), (trial, trial), (0, 0)]:
            depth.expression = f'{d:.12f} mm'
            clearance.expression = f'{c:.12f} mm'
            computed = design.computeAll()
            if computed is False:
                failed = True
                rows.append(f'Recompute failed at relief {d:g}, clearance {c:g}.')
            for item in design.timeline:
                entity = item.entity
                if getattr(entity, 'healthState', None) == af.FeatureHealthStates.ErrorFeatureHealthState:
                    failed = True
                    rows.append(f'Relief {d:g}, clearance {c:g}, {entity.name}: '
                                f'{entity.errorOrWarningMessage}')
            for label, angle, expected in [('seed root', 0, radius-DEPTH-d-c),
                                          ('pattern root', (teeth//2)*step, radius-DEPTH-d-c),
                                          ('tooth tip', step/2, radius-c)]:
                cs, sn = math.cos(angle), math.sin(angle)
                # A radial ray can hit an edge exactly at the root center.
                # Query both faces and edges, taking the nearest outer hit.
                origin = ac.Point3D.create((radius+2)*cs/10, (radius+2)*sn/10, width/20)
                direction = ac.Vector3D.create(-cs, -sn, 0)
                lengths = []
                for kind in (af.BRepEntityTypes.BRepFaceEntityType, af.BRepEntityTypes.BRepEdgeEntityType):
                    hits = ac.ObjectCollection.create()
                    root.findBRepUsingRay(origin, direction, kind, 1e-6, False, hits)
                    lengths.extend(origin.distanceTo(hit)*10 for hit in hits)
                measured = radius+2-min(lengths) if lengths else None
                if measured is None or abs(measured-expected) > .01:
                    failed = True
                    actual = 'no hit' if measured is None else f'{measured:.4f} mm'
                    rows.append(f'Relief {d:g}, clearance {c:g}, {label}: '
                                f'expected radius {expected:.4f} mm, measured {actual}.')
    finally:
        depth.expression, clearance.expression = original
        if design.computeAll() is False:
            failed = True
            rows.append('Recompute failed while restoring the original settings.')
    return '\n'.join(rows) if failed else ''


def run(context):
    import adsk.core
    import adsk.fusion
    app = adsk.core.Application.get()
    ui = app.userInterface
    doc = None
    try:
        values, cancel = ui.inputBox(
            'Pulley teeth, face width (mm), bore diameter (mm; 0 for solid)',
            'Generate 3MGT pulley v1.5.0', '24, 10, 8')
        if cancel:
            return
        teeth, width, bore = [v.strip() for v in values.split(',')]
        teeth, width, bore = int(teeth), float(width), float(bore)
        if teeth < 12 or not math.isfinite(width) or width <= 0:
            raise ValueError('This approximation supports 12 teeth and up. Enter at least 12 teeth and a positive finite width.')
        radius = teeth * 3 / math.tau - .381
        mouth = HALF[-1][0]
        if not 0 <= bore < 2 * (radius - DEPTH):
            raise ValueError('The bore must fit inside the groove roots.')
        step = math.tau / teeth
        land = step - 2 * math.asin(mouth / radius)
        if land <= 0:
            raise ValueError('Grooves overlap at this tooth count.')

        doc = app.documents.add(adsk.core.DocumentTypes.FusionDesignDocumentType)
        design = adsk.fusion.Design.cast(app.activeProduct)
        af = adsk.fusion
        design.designType = af.DesignTypes.ParametricDesignType
        root = design.rootComponent
        value = adsk.core.ValueInput
        depth = design.userParameters.add(PARAM, value.createByString('0 mm'), 'mm',
                                          'Additional radial groove depth. Use 0 mm to below 1 mm, allowing room for the bore.')
        op = af.FeatureOperations
        extrudes = root.features.extrudeFeatures
        height = value.createByReal(width/10)
        groove = build_groove(root, radius)
        blank = root.sketches.add(root.xYConstructionPlane)
        blank.name = 'Pulley blank and bore'
        origin = adsk.core.Point3D.create(0, 0, 0)
        for diameter in ([2*radius, bore] if bore else [2*radius]):
            blank.sketchCurves.sketchCircles.addByCenterRadius(origin, diameter/20)
        annulus = next(p for p in blank.profiles if p.profileLoops.count == (2 if bore else 1))
        extrudes.addSimple(annulus, height, op.NewBodyFeatureOperation)
        if groove.profiles.count != 1:
            raise RuntimeError('Expected one closed groove cutter.')
        cut = extrudes.addSimple(groove.profiles.item(0), height, op.CutFeatureOperation)
        cut.name = 'Cut first groove'
        seeds = adsk.core.ObjectCollection.create()
        seeds.add(cut)
        patterns = root.features.circularPatternFeatures
        settings = patterns.createInput(seeds, root.zConstructionAxis)
        settings.quantity = value.createByReal(teeth)
        settings.totalAngle = value.createByString('360 deg')
        settings.isSymmetric = False
        patterns.add(settings)
        body = root.bRepBodies.item(0)
        body.name = f'3MGT {teeth}T x {width:g} mm'
        clearance = design.userParameters.add(
            'printClearance', value.createByString('0 mm'), 'mm',
            'Inward normal offset per side of the toothed perimeter. Try 0.05 mm; large values can collapse the tip blend.')
        depth.isFavorite = True
        clearance.isFavorite = True
        add_print_clearance(root, value)
        body = root.bRepBodies.item(0)
        # Project the planar end face with associativity for a live DXF sketch.
        top = max(body.faces, key=lambda face: face.pointOnFace.z)
        outline = root.sketches.add(root.xYConstructionPlane)
        outline.name = f'3MGT {teeth}T - DXF outline'
        outline.project2([top], True)
        outline.isLightBulbOn = False
        app.activeViewport.fit()
        knobs = [design.userParameters.itemByName(name) for name in (PARAM, 'printClearance')]
        if any(parameter is None for parameter in knobs):
            raise RuntimeError('A required user parameter is missing from the pulley design.')
        try:
            report = check_dimensions(design, root, depth, clearance, teeth, radius, width, bore)
        except Exception:
            report = traceback.format_exc()
        if report:
            ui.messageBox('Pulley retained for inspection. Dimension checks are incomplete or failed.\n\n'
                          + report, '3MGT pulley v1.5.0 - verification')
            return
        ui.messageBox(
            f'Pulley created in the design tab "{doc.name}".\n\n'
            + '\n'.join(f'{parameter.name} = {parameter.expression}' for parameter in knobs)
            + '\n\nIn this tab, open Solid > Modify > Change Parameters. '
              'Both settings are under User Parameters and marked as favorites.',
            '3MGT pulley v1.5.0')

    except ValueError as err:
        ui.messageBox(str(err))
    except Exception:
        detail = traceback.format_exc()
        ui.messageBox(detail)
