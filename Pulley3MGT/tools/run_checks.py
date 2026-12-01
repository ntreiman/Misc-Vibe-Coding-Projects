"""Regression checks for Pulley3MGT.py that run WITHOUT Fusion.

The script is executed against tools/fake_fusion.py, a numerical stand-in for
the handful of Fusion features it uses. This proves the script's Python,
expressions, feature order and dimension checks are self-consistent. It does
NOT prove that Fusion accepts the calls or how long they take.

    python3 tools/run_checks.py                 # all checks, 60 random pulleys
    python3 tools/run_checks.py --sweep 300     # more random pulleys
    python3 tools/run_checks.py path/to/Pulley3MGT.py

Needs numpy. Exit status is 0 when every check passes.
"""
import argparse
import importlib.util
import math
import os
import random
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import fake_fusion as ff  # noqa: E402

SCRIPT = os.path.join(ROOT, 'Pulley3MGT', 'Pulley3MGT.py')
V170 = os.path.join(ROOT, 'reference', 'Pulley3MGT_v1.7.0.py')
failures = []


def expect(condition, message):
    if not condition:
        failures.append(message)
        print('   FAIL:', message)


def load(path, reply='24, 10, 8', verify=None):
    app = ff.install()
    app.userInterface.reply = reply
    spec = importlib.util.spec_from_file_location('pulley_under_test', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.LOG = os.path.join(tempfile.mkdtemp(), 'Pulley3MGT.log')
    if verify is not None:
        module.VERIFY = verify
    return app, module


def run(path=None, **kw):
    app, module = load(path or SCRIPT, **kw)
    module.run(None)
    return app, module


def boxes(app):
    return '\n'.join(f'[{title}] {text}' for title, text in app.userInterface.boxes)


def created(app):
    first = boxes(app).splitlines()[0]
    return ('Pulley added to the active design' in first or 'Rack added to the active design' in first) \
        and app.new_documents == 0


def measure_rack(app, module, teeth, extra, clearance):
    """Edit the three user parameters on a generated rack, rebuild, and measure (mm)."""
    design = app.activeProduct
    params = design.userParameters
    params.itemByName('toothCount').expression = str(teeth)
    params.itemByName('rootExtraDepth').expression = f'{extra} mm'
    params.itemByName('printClearance').expression = f'{clearance} mm'
    design.computeAll()
    bad = [f'{e.name or type(e).__name__}: {e.errorOrWarningMessage}'
           for e in design.entries if e.healthState]
    if bad:
        return {'errors': bad}
    blank, cut, count = design.rootComponent.outline()
    wall = cut.wall
    centre = wall[np.argmin(np.abs(wall[:, 1]))]
    # Nominal groove: the sampled profile itself, mouth on the land, offset by the clearance.
    ref = ff.Curve(_nominal_halves(module, extra)).dense(offset=clearance)
    keep = np.linalg.norm(np.diff(ref, axis=0), axis=1) > 1e-12
    a, b = ref[:-1][keep], ref[1:][keep]
    ab = b - a
    worst = 0.
    for p in wall:
        t = np.clip(((p - a)*ab).sum(1)/(ab*ab).sum(1), 0, 1)
        worst = max(worst, float(np.min(np.linalg.norm(a + t[:, None]*ab - p, axis=1))))
    return {
        'count': count,
        'land': blank.x1 + clearance,                      # Land face should sit at X = -clearance.
        'length': blank.y1 - blank.y0 - 3*teeth,          # Rack length should be 3 mm * teeth.
        'start': blank.y0 + 1.5,                          # First groove centred at Y = 0.
        'corner': float(np.max(np.abs(wall[[0, -1], 0] - blank.x1))),  # Mouth corners on the land.
        'mouth': float(wall[-1, 1] - wall[0, 1]),
        'root': centre[0] + module.DEPTH + extra + clearance,
        'vs_nominal': worst,
    }


def _nominal_halves(module, extra):
    """Pole pairs of the nominal groove at this relief, in the stand-in's (X, Y) order."""
    poles, knots = module.groove_spline()
    xs = sorted(set(knots))
    pts = np.array([(r - w*extra, x) for (r, x), w in zip(poles, module.relief_poles(xs))])
    mid = 3*xs.index(0)
    return [pts[:mid+1], pts[mid:]]


def v15_curve(module, radius, extra):
    """Groove wall exactly as v1.5.0 built it (arc-following), for comparison."""
    HALF, DEPTH = module.HALF, module.DEPTH
    samples = [(-x, d) for x, d in reversed(HALF[1:])] + HALF
    xs = [x for x, _ in samples]
    ys = [math.sqrt(radius**2 - x**2) - DEPTH*d/HALF[0][1] for x, d in samples]
    slopes = [-xs[0]/ys[0]]
    slopes.extend((ys[i+1] - ys[i-1])/(xs[i+1] - xs[i-1]) for i in range(1, len(xs)-1))
    slopes.append(-xs[-1]/ys[-1])
    poles = [(ys[0], xs[0])]
    for i in range(len(xs)-1):
        j = i + 1
        h = (xs[j] - xs[i])/3
        poles.extend([(ys[i] + h*slopes[i], xs[i] + h), (ys[j] - h*slopes[j], xs[j] - h), (ys[j], xs[j])])
    weights = module.relief_poles(xs)
    pts = np.array([(r - w*extra, x) for (r, x), w in zip(poles, weights)])
    mid = 3*xs.index(0)
    return ff.Curve([pts[:mid+1], pts[mid:]])


def tightest_radii(curve):
    """(toward the pulley, toward the cutter): limits on clearance and on the 0.01 mm reference offset."""
    _, d1, d2 = curve.sample()
    kappa = (d1[:, 0]*d2[:, 1] - d1[:, 1]*d2[:, 0])/np.linalg.norm(d1, axis=1)**3
    return 1/kappa.max(), -1/kappa.min()


def measure(app, module, teeth, extra, clearance):
    """Edit the three user parameters as a user would, rebuild, and measure."""
    design = app.activeProduct
    params = design.userParameters
    params.itemByName('toothCount').expression = str(teeth)
    params.itemByName('rootExtraDepth').expression = f'{extra} mm'
    params.itemByName('printClearance').expression = f'{clearance} mm'
    design.computeAll()
    bad = [f'{e.name or type(e).__name__}: {e.errorOrWarningMessage}'
           for e in design.entries if e.healthState]
    if bad:
        return {'errors': bad}
    blank, cut, count = design.rootComponent.outline()
    R = teeth*3/math.tau - .381
    wall = cut.wall
    centre = wall[np.argmin(np.abs(wall[:, 1]))]
    ref = v15_curve(module, R, extra).dense(offset=clearance)
    keep = np.linalg.norm(np.diff(ref, axis=0), axis=1) > 1e-12
    a, b = ref[:-1][keep], ref[1:][keep]
    ab = b - a
    worst, where = 0., 0.
    for p in wall:
        t = np.clip(((p - a)*ab).sum(1)/(ab*ab).sum(1), 0, 1)
        dist = np.min(np.linalg.norm(a + t[:, None]*ab - p, axis=1))
        if dist > worst:
            worst, where = dist, abs(p[1])
    split = next(e for e in design.entries if isinstance(e, ff.Split))
    return {
        'count': count,
        'tip': blank.radius - (R - clearance),
        'corner': float(np.max(np.abs(np.linalg.norm(wall[[0, -1]], axis=1) - blank.radius))),
        'mouth': float(wall[-1, 1] - wall[0, 1]),
        'root': centre[0] - (R - module.DEPTH - extra - clearance),
        'bump': float(centre[0] - np.min(wall[:, 0])),
        'vs15': worst, 'at': where,
        'crease': math.degrees(math.asin(module.MOUTH/blank.radius)),
        'radii': tightest_radii(split.lower.curve),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument('script', nargs='?', default=SCRIPT)
    parser.add_argument('--sweep', type=int, default=60, help='random pulleys and racks to generate (default 60)')
    args = parser.parse_args()
    script = os.path.abspath(args.script)
    print('script under test:', script)

    print('\n1. v1.7.0 must be rejected (it took sqrt() of a value in mm^2)')
    app, _ = run(V170)
    last = boxes(app).strip().splitlines()[-1]
    print('  ', last[:60], '...', last[-45:])
    expect('sqrt() argument has units' in last, 'the stand-in no longer rejects sqrt() of a length')

    print('\n2. default dialog values at each VERIFY level')
    for verify in ('as-built', 'quick', 'full'):
        app, module = run(script, verify=verify)
        lines = sum(1 for _ in open(module.LOG))
        print(f'   {verify:9} -> {boxes(app).splitlines()[0][:70]} ({lines} log lines)')
        expect(created(app), f'VERIFY={verify}: {boxes(app)[:300]}')

    print('\n3. dialog input handling')
    for reply, want in (('12, 6, 5', 'Pulley added'), ('20, 9, 0', 'Pulley added'),
                        ('120, 10, 25', 'Pulley added'), ('11, 10, 8', '12 teeth and up'),
                        ('24, 0, 8', 'positive finite width'), ('24, 10, 21', 'bore must fit'),
                        ('24 10 8', 'three values'), ('rack, 10, 10, 4', 'Rack added'),
                        ('RACK, 2, 6, 1.5', 'Rack added'), ('rack, 1, 10, 4', 'at least 2 teeth'),
                        ('rack, 10, 10, 0', 'positive base thickness'), ('rack, 10, 10', 'three values')):
        app, _ = run(script, reply=reply, verify='full')
        text = boxes(app)
        print(f'   {reply!r:15} -> {text.strip().splitlines()[0][:80]}')
        expect(want in text, f'input {reply!r}: expected "{want}" in: {text[:200]}')

    print('\n4. live parameter edits on one generated design (all lengths in mm)')
    app, module = run(script)
    print('   teeth relief clear |  tip err  corner err  root err   mouth | max dev vs v1.5.0  at |Y| | tip crease')
    for teeth in (12, 16, 20, 24, 30, 40, 60, 100, 200):
        for extra, clearance in ((0, 0), (0.3, 0), (0, 0.05), (0.3, 0.05)):
            m = measure(app, module, teeth, extra, clearance)
            if 'errors' in m:
                expect(False, f'{teeth}T relief {extra} clearance {clearance}: {m["errors"]}')
                continue
            ok = (m['count'] == teeth and max(abs(m['tip']), m['corner'], abs(m['root'])) < 1e-9
                  and abs(m['mouth'] - 2*module.MOUTH) < 1e-9)
            expect(ok, f'{teeth}T relief {extra} clearance {clearance}: {m}')
            if (extra, clearance) in ((0, 0), (0.3, 0.05)):
                print(f'   {teeth:5d} {extra:6.2f} {clearance:5.2f} | {m["tip"]:8.1e}  {m["corner"]:9.1e}  '
                      f'{m["root"]:8.1e}  {m["mouth"]:6.4f} | {m["vs15"]:17.4f}  {m["at"]:6.2f} | {m["crease"]:9.1f} deg')

    print('\n5. limits (informational: these are the edges of the usable parameter range)')
    for teeth, extra, clearance in ((24, 0.99, 0), (24, 1.2, 0), (24, 0, 0.10), (24, 0, 0.11),
                                    (8, 0, 0), (7, 0, 0), (24.5, 0, 0)):
        m = measure(app, module, teeth, extra, clearance)
        print(f'   teeth {teeth}, relief {extra}, clearance {clearance} ->',
              (m['errors'][0][:95] if 'errors' in m else 'builds'))
    m = measure(app, module, 24, 0, 0)
    print(f'   tightest wall radius at 24T: {m["radii"][0]:.3f} mm toward the pulley (caps printClearance), '
          f'{m["radii"][1]:.3f} mm toward the cutter')
    m12 = measure(app, module, 12, 0, 0)
    print(f'   root-centre bump at 12T, relief 0: {m12["bump"]*1000:.1f} um (0 at 16T and up)')

    print('\n6. Fusion refuses the "identical" pattern -> script retries with "adjust"')
    ff.FAIL_IDENTICAL = True
    app, module = run(script)
    ff.FAIL_IDENTICAL = False
    pattern = next(e for e in app.activeProduct.entries if isinstance(e, ff.Pattern))
    used = pattern.settings.patternComputeOption
    print('   pattern option used:', used, '(2 = adjust)')
    expect(created(app) and used == ff.PatternComputeOptions.AdjustPatternCompute, 'pattern fallback failed')

    print('\n7. Cancel pressed in the progress dialog')
    for at, verify in ((6, 'as-built'), (19, 'full')):
        ff.CANCEL_AT_STEP = at
        app, module = run(script, verify=verify)
        ff.CANCEL_AT_STEP = None
        text = boxes(app)
        params = app.activeProduct.userParameters
        restored = [params.itemByName(n).expression for n in ('toothCount', 'rootExtraDepth', 'printClearance')]
        print(f'   at step {at:2d} ({verify}) -> {text[:40]!r}, parameters {restored}')
        expect(text.startswith('[] Cancelled.') and restored == ['24', '0 mm', '0 mm']
               and not any(d.isShowing for d in app.userInterface.dialogs), f'cancel at step {at}: {text[:200]}')

    print(f'\n8. {args.sweep} random pulleys and racks, random VERIFY level')
    rng = random.Random(7)
    good = racks = 0
    for _ in range(args.sweep):
        if rng.random() < 0.3:
            racks += 1
            teeth = rng.choice([2, 3, 5, 8, 10, 16, 25, 40, 100])
            reply = f'rack, {teeth}, {round(rng.uniform(3, 25), 1)}, {round(rng.uniform(0.5, 8), 2)}'
        else:
            teeth = rng.choice([12, 13, 14, 15, 16, 17, 18, 19, 20, 22, 24, 25, 28, 30, 32, 36, 40, 48, 60, 72, 90, 120, 150])
            R = teeth*3/math.tau - .381
            bore = rng.choice([0, round(rng.uniform(1, 2*(R - 1.14) - 0.6), 2)])
            reply = f'{teeth}, {round(rng.uniform(3, 25), 1)}, {bore}'
        app, _ = run(script, reply=reply, verify=rng.choice(['as-built', 'quick', 'full']))
        good += created(app)
        expect(created(app), f'random {reply}: {boxes(app)[:260]}')
    print(f'   {good} of {args.sweep} created and passed their own dimension check ({racks} racks)')

    print('\n9. rack: live parameter edits on one generated rack (all lengths in mm)')
    app, module = run(script, reply='rack, 24, 10, 5')
    expect(created(app), f'rack default: {boxes(app)[:300]}')
    lines = sum(1 for _ in open(module.LOG))
    print(f'   as-built -> {boxes(app).splitlines()[0][:70]} ({lines} log lines)')
    expect(not any(isinstance(e, ff.Move) for e in app.activeProduct.entries), 'rack should not use a Move')
    print('   teeth relief clear | land err  length err  start err  corner err  root err   mouth | max dev vs nominal')
    for teeth in (2, 3, 10, 24, 100):
        for extra, clearance in ((0, 0), (0.3, 0), (0, 0.05), (0.3, 0.05), (0.99, 0.10)):
            m = measure_rack(app, module, teeth, extra, clearance)
            if 'errors' in m:
                expect(False, f'rack {teeth}T relief {extra} clearance {clearance}: {m["errors"]}')
                continue
            errs = [abs(m[k]) for k in ('land', 'length', 'start', 'corner', 'root')]
            ok = m['count'] == teeth and max(errs) < 1e-9 and abs(m['mouth'] - 2*module.MOUTH) < 1e-9
            expect(ok, f'rack {teeth}T relief {extra} clearance {clearance}: {m}')
            expect(m['vs_nominal'] < 1e-6, f'rack {teeth}T groove differs from nominal by {m["vs_nominal"]:.2e} mm')
            if (extra, clearance) in ((0, 0), (0.3, 0.05)):
                print(f'   {teeth:5d} {extra:6.2f} {clearance:5.2f} | {m["land"]:8.1e}  {m["length"]:10.1e}  '
                      f'{m["start"]:9.1e}  {m["corner"]:10.1e}  {m["root"]:8.1e}  {m["mouth"]:6.4f} | {m["vs_nominal"]:.1e}')
    for teeth, extra, clearance in ((24, 1.2, 0), (24, 0, 0.11), (1, 0, 0), (24.5, 0, 0)):
        m = measure_rack(app, module, teeth, extra, clearance)
        print(f'   limits: teeth {teeth}, relief {extra}, clearance {clearance} ->',
              (m['errors'][0][:95] if 'errors' in m else 'builds'))
        expect('errors' in m, f'rack limit case {teeth}, {extra}, {clearance} should fail')
    ff.FAIL_IDENTICAL = True
    app, module = run(script, reply='rack, 12, 10, 4')
    ff.FAIL_IDENTICAL = False
    pattern = next(e for e in app.activeProduct.entries if isinstance(e, ff.RectPattern))
    expect(created(app) and pattern.settings.patternComputeOption == ff.PatternComputeOptions.AdjustPatternCompute,
           'rack pattern fallback failed')
    print('   rack pattern fallback to "adjust": ok')
    ff.CANCEL_AT_STEP = 8
    app, module = run(script, reply='rack, 12, 10, 4', verify='full')
    ff.CANCEL_AT_STEP = None
    text = boxes(app)
    expect(text.startswith('[] Cancelled.'), f'rack cancel: {text[:200]}')
    print('   rack cancel at step 8: ok')

    print('\n10. building in the active design')
    app, module = load(script)
    design = app.activeProduct
    keep = ff.Body()
    keep.name = 'Keep me'
    design.rootComponent._bodies.append(keep)
    module.run(None)
    names = [b.name for b in design.rootComponent.bRepBodies]
    print('   bodies after a pulley:', names)
    expect(created(app) and names == ['Keep me', '3MGT pulley x 10 mm'], f'existing body not preserved: {names}')
    app.userInterface.reply = 'rack, 8, 6, 3'
    app.userInterface.boxes.clear()
    module.run(None)
    text = boxes(app)
    names = [b.name for b in design.rootComponent.bRepBodies]
    print('   bodies after a rack in the same design:', names)
    print('   ' + text.strip().splitlines()[0][:70])
    expect(created(app) and 'reused' in text and names == ['Keep me', '3MGT pulley x 10 mm', '3MGT rack x 6 mm'],
           f'second part in the same design: {text[:300]} {names}')
    expect([p.name for p in design.userParameters._items] == ['toothCount', 'rootExtraDepth', 'printClearance'],
           'parameters duplicated on the second run')
    app.userInterface.reply = '24, 10, 8'
    app.userInterface.boxes.clear()
    module.run(None)
    names = [b.name for b in design.rootComponent.bRepBodies]
    print('   bodies after a second pulley:', names)
    expect(created(app) and names[-1] == '3MGT pulley x 10 mm (2)', f'duplicate body name not made unique: {names}')
    app, module = load(script)
    app.activeProduct.designType = ff.DesignTypes.DirectDesignType
    module.run(None)
    text = boxes(app)
    print('   direct-modeling design ->', text.strip().splitlines()[0][:70])
    expect('Capture Design History' in text and not app.activeProduct.entries, f'direct design: {text[:200]}')
    app, module = load(script)
    app.activeProduct = None
    module.run(None)
    text = boxes(app)
    print('   no active design ->', text.strip().splitlines()[0][:70])
    expect('Open a design' in text, f'no design: {text[:200]}')

    print('\n' + ('ALL CHECKS PASSED' if not failures else f'{len(failures)} CHECK(S) FAILED'))
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
