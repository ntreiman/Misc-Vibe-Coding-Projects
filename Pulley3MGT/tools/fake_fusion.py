"""A small stand-in for the parts of the Fusion API the pulley script uses.

It is NOT Fusion. It models the script's feature recipe numerically so the
script's own logic, expressions and dimension checks can be executed:

  * expressions are evaluated with unit tracking (lengths in mm), and
    sqrt() rejects arguments that carry units, as Fusion's does;
  * a two-section loft interpolates its sections linearly;
  * Offset Faces moves a wall along its outward normal; zero is an error;
  * Move translates a body; projections snapshot geometry in timeline order;
  * ray queries are answered from the resulting 2D pulley outline.
"""
import itertools
import math
import re
import sys
import types

import numpy as np

STRICT_SQRT = True          # Fusion's sqrt() needs unitless input.
FAIL_IDENTICAL = False      # Make the 'identical' pattern raise (tests fallback).
CANCEL_AT_STEP = None       # Progress-dialog step count at which to cancel.


class UnitError(RuntimeError):
    pass


class Q:
    """A number carrying a length exponent (mm**u)."""
    __slots__ = ('v', 'u')

    def __init__(self, v, u=0):
        self.v, self.u = float(v), u

    @staticmethod
    def of(o):
        return o if isinstance(o, Q) else Q(o, 0)

    def _same(self, o, op):
        o = Q.of(o)
        if abs(self.u - o.u) > 1e-12:
            raise UnitError(f'unit mismatch in {op}: mm^{self.u:g} vs mm^{o.u:g}')
        return o

    def __add__(self, o): o = self._same(o, '+'); return Q(self.v + o.v, self.u)
    __radd__ = __add__
    def __sub__(self, o): o = self._same(o, '-'); return Q(self.v - o.v, self.u)
    def __rsub__(self, o): return Q.of(o) - self
    def __mul__(self, o): o = Q.of(o); return Q(self.v * o.v, self.u + o.u)
    __rmul__ = __mul__
    def __truediv__(self, o): o = Q.of(o); return Q(self.v / o.v, self.u - o.u)
    def __rtruediv__(self, o): return Q.of(o) / self
    def __neg__(self): return Q(-self.v, self.u)
    def __pos__(self): return self

    def __pow__(self, o):
        o = Q.of(o)
        if o.u:
            raise UnitError('exponent has units')
        return Q(self.v ** o.v, self.u * o.v)

    def __rpow__(self, o): return Q.of(o) ** self


def _sqrt(x):
    x = Q.of(x)
    if STRICT_SQRT and x.u:
        raise UnitError(f'sqrt() argument has units mm^{x.u:g}')
    if x.v < 0:
        raise RuntimeError('sqrt() of a negative value')
    return Q(math.sqrt(x.v), x.u / 2)


_NUM = r'(?<![\w.])(\d+\.?\d*(?:[eE][-+]?\d+)?)'


def evaluate(expression, env):
    py = re.sub(_NUM + r'\s*mm\b', r'(\1*MM)', expression)
    py = re.sub(_NUM + r'\s*deg\b', r'(\1*DEG)', py)
    py = py.replace('^', '**')
    scope = {'MM': Q(1, 1), 'DEG': Q(math.pi/180), 'PI': Q(math.pi), 'sqrt': _sqrt}
    scope.update(env)
    try:
        return Q.of(eval(py, {'__builtins__': {}}, scope))
    except UnitError as err:
        raise RuntimeError(f'Invalid expression "{expression}": {err}') from None


# ---------------------------------------------------------------- geometry
def bezier(poles, n=60):
    """Points, first and second derivatives of a chain of cubic Beziers."""
    p = np.asarray(poles, float)
    pts, d1, d2 = [], [], []
    segments = (len(p) - 1)//3
    for i in range(segments):
        a, b, c, d = p[3*i:3*i+4]
        t = np.linspace(0, 1, n, endpoint=(i == segments-1))[:, None]
        pts.append((1-t)**3*a + 3*(1-t)**2*t*b + 3*(1-t)*t**2*c + t**3*d)
        d1.append(3*(1-t)**2*(b-a) + 6*(1-t)*t*(c-b) + 3*t**2*(d-c))
        d2.append(6*(1-t)*(c-2*b+a) + 6*t*(d-2*c+b))
    return np.vstack(pts), np.vstack(d1), np.vstack(d2)


class Curve:
    """Groove wall as two Bezier-chain halves; (X radial, Y tangential) in mm."""

    def __init__(self, halves):
        self.halves = [np.asarray(h, float) for h in halves]

    def lerp(self, other, t):
        return Curve([(1-t)*a + t*b for a, b in zip(self.halves, other.halves)])

    def sample(self):
        parts = [bezier(h) for h in self.halves]
        return tuple(np.vstack([part[k] for part in parts]) for k in range(3))

    def dense(self, offset=0., shift=0.):
        pts, d1, _ = self.sample()
        tangent = d1/np.linalg.norm(d1, axis=1)[:, None]
        outward = np.column_stack([-tangent[:, 1], tangent[:, 0]])  # Into the pulley.
        out = pts + offset*outward
        out[:, 0] += shift
        return out

    def stretch(self, offset):
        """Smallest local length factor after a normal offset; <= 0 means collapse."""
        _, d1, d2 = self.sample()
        speed = np.linalg.norm(d1, axis=1)
        kappa = (d1[:, 0]*d2[:, 1] - d1[:, 1]*d2[:, 0])/speed**3
        return float(np.min(1 - kappa*offset))


# ------------------------------------------------------------- core module
class Point3D:
    def __init__(self, x=0., y=0., z=0.):
        self.x, self.y, self.z = x, y, z

    @staticmethod
    def create(x=0., y=0., z=0.):
        return Point3D(x, y, z)

    def distanceTo(self, o):
        return math.dist((self.x, self.y, self.z), (o.x, o.y, o.z))


class Vector3D(Point3D):
    @staticmethod
    def create(x=0., y=0., z=0.):
        return Vector3D(x, y, z)


class _Bodies:
    """BRepBodies: a collection with itemByName."""

    def __init__(self):
        self._items = []

    def add(self, item):
        self._items.append(item)

    @property
    def count(self):
        return len(self._items)

    def item(self, i):
        return self._items[i]

    def itemByName(self, name):
        return next((b for b in self._items if b.name == name), None)

    def __iter__(self):
        return iter(self._items)


class ObjectCollection:
    def __init__(self):
        self._items = []

    @staticmethod
    def create():
        return ObjectCollection()

    def add(self, item):
        self._items.append(item)
        return True

    @property
    def count(self):
        return len(self._items)

    def item(self, i):
        return self._items[i]

    def __iter__(self):
        return iter(self._items)

    def __len__(self):
        return len(self._items)


class ValueInput:
    def __init__(self, kind, value):
        self.kind, self.value = kind, value

    @staticmethod
    def createByString(text):
        assert isinstance(text, str)
        return ValueInput('str', text)

    @staticmethod
    def createByReal(number):
        return ValueInput('real', float(number))


class NurbsCurve3D:
    @staticmethod
    def createNonRational(points, degree, knots, periodic):
        if degree != 3 or len(knots) != len(points) + degree + 1:
            raise RuntimeError('bad NURBS definition')
        if any(b < a for a, b in zip(knots, knots[1:])):
            raise RuntimeError('knots must not decrease')
        curve = NurbsCurve3D()
        curve.points = list(points)
        return curve


class DocumentTypes:
    FusionDesignDocumentType = 0


class SurfaceTypes:
    PlaneSurfaceType, CylinderSurfaceType, NurbsSurfaceType = 0, 1, 7


class ProgressDialog:
    def __init__(self):
        self.cancelButtonText = ''
        self.isCancelButtonShown = False
        self.message = ''
        self.progressValue = 0
        self.maximumValue = 0
        self.isShowing = False

    def show(self, title, message, minimum, maximum, delay):
        self.title, self.message = title, message
        self.progressValue, self.maximumValue = minimum, maximum
        self.isShowing = True
        return True

    def hide(self):
        self.isShowing = False
        return True

    @property
    def wasCancelled(self):
        return CANCEL_AT_STEP is not None and self.progressValue >= CANCEL_AT_STEP


class UserInterface:
    def __init__(self):
        self.reply = '24, 10, 8'
        self.boxes = []
        self.dialogs = []

    def inputBox(self, prompt, title, default):
        return self.reply, False

    def messageBox(self, text, title=''):
        if any(d.isShowing for d in self.dialogs):
            raise AssertionError('message box raised while the progress dialog is showing')
        self.boxes.append((title, text))

    def createProgressDialog(self):
        self.dialogs.append(ProgressDialog())
        return self.dialogs[-1]


class Application:
    _app = None

    def __init__(self):
        self.userInterface = UserInterface()
        self.activeProduct = Design()  # The design the user already has open.
        self.new_documents = 0
        self.documents = types.SimpleNamespace(add=self._new_document)
        self.activeViewport = types.SimpleNamespace(fit=lambda: True)

    @staticmethod
    def get():
        if Application._app is None:
            Application._app = Application()
        return Application._app

    def _new_document(self, kind):
        """Older scripts open a new design; the current one must not (run_checks counts these)."""
        self.new_documents += 1
        self.activeProduct = Design()
        return types.SimpleNamespace(name='Untitled')


# ----------------------------------------------------------- fusion module
class FeatureOperations:
    JoinFeatureOperation, CutFeatureOperation, IntersectFeatureOperation, NewBodyFeatureOperation = range(4)


class DesignTypes:
    DirectDesignType, ParametricDesignType = 0, 1


class PatternComputeOptions:
    OptimizedPatternCompute, IdenticalPatternCompute, AdjustPatternCompute = range(3)


class PatternDistanceType:
    ExtentPatternDistanceType, SpacingPatternDistanceType = 0, 1


class DimensionOrientations:
    AlignedDimensionOrientation, HorizontalDimensionOrientation, VerticalDimensionOrientation = 0, 1, 2


class FeatureHealthStates:
    HealthyFeatureHealthState, WarningFeatureHealthState, ErrorFeatureHealthState = range(3)


class BRepEntityTypes:
    BRepFaceEntityType, BRepEdgeEntityType = 0, 1


class Parameter:
    def __init__(self, name, expression, units, comment):
        self.name, self.expression, self.units, self.comment = name, expression, units, comment
        self.isFavorite = False


class UserParameters:
    def __init__(self, design):
        self._design, self._items = design, []

    def add(self, name, value, units, comment):
        assert value.kind == 'str'
        if self.itemByName(name) is not None:
            raise RuntimeError(f'2 : InternalValidationError : a parameter named {name} already exists')
        parameter = Parameter(name, value.value, units, comment)
        self._items.append(parameter)
        self._design.env()  # Validates the expression and its units.
        return parameter

    def itemByName(self, name):
        return next((p for p in self._items if p.name == name), None)


class Entry:
    """Anything that occupies a timeline slot."""
    name = ''
    healthState = FeatureHealthStates.HealthyFeatureHealthState
    errorOrWarningMessage = ''
    isLightBulbOn = True

    def compute(self):
        pass


class Design:
    def __init__(self):
        self.designType = DesignTypes.ParametricDesignType
        self.entries = []
        self.userParameters = UserParameters(self)
        self.rootComponent = Component(self)

    @staticmethod
    def cast(obj):
        return obj

    def env(self):
        env = {}
        for p in self.userParameters._items:
            q = evaluate(p.expression, env)
            want = 1 if p.units else 0
            if abs(q.u - want) > 1e-12:
                raise RuntimeError(f'{p.name}: expression "{p.expression}" has units mm^{q.u:g}')
            env[p.name] = q
        return env

    def length(self, value):
        """Evaluate a ValueInput as a length in mm."""
        if value.kind == 'real':
            return value.value*10
        q = evaluate(value.value, self.env())
        if abs(q.u - 1) > 1e-12:
            raise RuntimeError(f'"{value.value}" is not a length (mm^{q.u:g})')
        return q.v

    def number(self, value):
        if value.kind == 'real':
            return value.value
        q = evaluate(value.value, self.env())
        if q.u:
            raise RuntimeError(f'"{value.value}" is not unitless')
        return q.v

    def register(self, entry):
        entry.compute()            # Raises like the API would on a failed add().
        self.entries.append(entry)
        return entry

    def computeAll(self):
        for entry in self.entries:
            try:
                entry.compute()
                entry.healthState = FeatureHealthStates.HealthyFeatureHealthState
                entry.errorOrWarningMessage = ''
            except Exception as err:  # noqa: BLE001 - mirror a failed feature
                entry.healthState = FeatureHealthStates.ErrorFeatureHealthState
                entry.errorOrWarningMessage = str(err)
        return True

    @property
    def timeline(self):
        return [types.SimpleNamespace(entity=e) for e in self.entries]


class Plane(Entry):
    def __init__(self, design, value=None):
        self.design, self.value, self.z = design, value, 0.

    def compute(self):
        if self.value is not None:
            self.z = self.design.length(self.value)


class Face:
    def __init__(self, body, role, planar):
        self.body, self.role = body, role
        self.geometry = types.SimpleNamespace(
            surfaceType=SurfaceTypes.PlaneSurfaceType if planar else SurfaceTypes.NurbsSurfaceType)

    @property
    def pointOnFace(self):
        low, high = self.body.zmin, self.body.ztop
        z = {'top': high, 'bottom': low}.get(self.role, (low + high)/2)
        return Point3D(0, 0, z/10)


_tokens = itertools.count(1)


class Body:
    name = ''
    zmin = ztop = 0.

    def __init__(self):
        self.entityToken = f'body-{next(_tokens)}'
        self.faces = [Face(self, 'top', True), Face(self, 'bottom', True)]
        self.faces += [Face(self, f'wall{i}', False) for i in range(2)]
        self.faces += [Face(self, f'side{i}', True) for i in range(3)]

    @property
    def boundingBox(self):
        return types.SimpleNamespace(minPoint=Point3D(0, 0, self.zmin/10))


class SectionBody(Body):
    """Half of a split loft; `curve` is its cross-section at the split."""
    curve = None
    offset = shift = 0.

    def section(self):
        return self.curve, self.offset, self.shift


class SketchPoint:
    isFixed = False

    def __init__(self, x, y):
        self.geometry = Point3D(x, y, 0)


def _xy(p):
    g = p.geometry if isinstance(p, SketchPoint) else p
    return (g.x, g.y)


class Profile:
    def __init__(self, sketch, kind, loops=1):
        self.sketch, self.kind = sketch, kind
        self.profileLoops = types.SimpleNamespace(count=loops)


class Sketch(Entry):
    def __init__(self, design, plane):
        self.design, self.plane = design, plane
        self.splines, self.lines, self.circles = [], [], []
        self.rect, self.corners, self.dims = None, [], []
        self.face = self.snapshot = None
        self.originPoint = SketchPoint(0, 0)
        self.sketchCurves = types.SimpleNamespace(
            sketchFixedSplines=types.SimpleNamespace(addByNurbsCurve=self._spline),
            sketchLines=types.SimpleNamespace(addByTwoPoints=self._line,
                                              addTwoPointRectangle=self._rectangle),
            sketchCircles=types.SimpleNamespace(addByCenterRadius=self._circle))
        self.sketchDimensions = types.SimpleNamespace(addDiameterDimension=self._diameter,
                                                      addDistanceDimension=self._distance)

    def _rectangle(self, p1, p2):
        """Four lines sharing corner SketchPoints, as Fusion's addTwoPointRectangle."""
        assert self.rect is None and not self.lines and not self.splines and not self.circles
        (x0, y0), (x1, y1) = _xy(p1), _xy(p2)
        assert x1 > x0 and y1 > y0, 'stand-in expects the rectangle drawn min corner to max corner'
        self.rect = [x0*10, y0*10, x1*10, y1*10]  # mm
        self.corners = [SketchPoint(x0, y0), SketchPoint(x1, y0), SketchPoint(x1, y1), SketchPoint(x0, y1)]
        lines = [types.SimpleNamespace(startSketchPoint=a, endSketchPoint=b)
                 for a, b in zip(self.corners, self.corners[1:] + self.corners[:1])]
        self.lines.extend(lines)
        return lines

    def _distance(self, a, b, orientation, text_point, driving=True):
        assert self.rect is not None, 'stand-in only dimensions rectangles'
        assert a in self.corners and b in self.corners and a is not b
        assert orientation in (DimensionOrientations.HorizontalDimensionOrientation,
                               DimensionOrientations.VerticalDimensionOrientation)
        dim = types.SimpleNamespace(a=a, b=b, orientation=orientation, expression=None)
        self.dims.append(dim)
        sketch = self

        class Model:
            @property
            def expression(inner):
                return dim.expression

            @expression.setter
            def expression(inner, text):
                dim.expression = text
                sketch.compute()

        return types.SimpleNamespace(parameter=Model())

    def _spline(self, curve):
        poles = [(p.x*10, p.y*10) for p in curve.points]
        spline = types.SimpleNamespace(
            poles=poles, startSketchPoint=SketchPoint(curve.points[0].x, curve.points[0].y),
            endSketchPoint=SketchPoint(curve.points[-1].x, curve.points[-1].y))
        self.splines.append(spline)
        return spline

    def _line(self, a, b):
        a, b = _xy(a), _xy(b)
        line = types.SimpleNamespace(startSketchPoint=SketchPoint(*a), endSketchPoint=SketchPoint(*b))
        self.lines.append(line)
        return line

    def _circle(self, center, radius):
        assert _xy(center) == (0, 0)
        circle = types.SimpleNamespace(radius=radius*10, expression=None)
        self.circles.append(circle)
        return circle

    def _diameter(self, circle, text_point, driving=True):
        sketch = self

        class Model:
            @property
            def expression(inner):
                return circle.expression

            @expression.setter
            def expression(inner, text):
                circle.expression = text
                sketch.compute()

        return types.SimpleNamespace(parameter=Model())

    def project2(self, entities, linked):
        assert isinstance(entities, list) and len(entities) == 1 and linked is True
        face = entities[0]
        assert face.role == 'top', 'only top faces are projected'
        self.face = face
        self.compute()
        return ObjectCollection()

    def compute(self):
        if self.face is not None and hasattr(self.face.body, 'section'):
            self.snapshot = self.face.body.section()
        for circle in self.circles:
            if circle.expression:
                circle.radius = self.design.length(ValueInput('str', circle.expression))/2
        if self.rect is not None and any(d.expression for d in self.dims):
            fixed = [c for c in self.corners if c.isFixed]
            assert fixed == [self.corners[0]], 'exactly the min corner must be fixed, or a dimension change is ambiguous'
            x0, y0 = self.rect[:2]
            for dim in self.dims:
                if not dim.expression:
                    continue
                assert dim.a is self.corners[0], 'dimensions must start at the fixed corner'
                size = self.design.length(ValueInput('str', dim.expression))
                if size <= 0:
                    raise RuntimeError(f'rectangle dimension {dim.expression!r} is not positive')
                if dim.orientation == DimensionOrientations.HorizontalDimensionOrientation:
                    assert dim.b is self.corners[1]
                    self.rect[2] = x0 + size
                else:
                    assert dim.b is self.corners[3]
                    self.rect[3] = y0 + size
            x0, y0, x1, y1 = self.rect
            for corner, (x, y) in zip(self.corners, ((x0, y0), (x1, y0), (x1, y1), (x0, y1))):
                corner.geometry = Point3D(x/10, y/10, 0)

    def _closed(self):
        ends = []
        for s in self.splines:
            ends += [_xy(s.startSketchPoint), _xy(s.endSketchPoint)]
        for line in self.lines:
            ends += [_xy(line.startSketchPoint), _xy(line.endSketchPoint)]
        return all(sum(math.dist(a, b) < 1e-9 for b in ends) == 2 for a in ends)

    @property
    def profiles(self):
        if self.face is not None:
            found = [Profile(self, 'projected')]
        elif self.splines:
            ok = len(self.splines) == 2 and len(self.lines) == 3 and self._closed()
            found = [Profile(self, 'section')] if ok else []
        elif self.rect is not None:
            found = [Profile(self, 'rect')] if len(self.lines) == 4 else []
        elif len(self.circles) == 2:
            found = [Profile(self, 'disk'), Profile(self, 'blank', 2)]
        elif self.circles:
            found = [Profile(self, 'blank')]
        else:
            found = []
        collection = ObjectCollection()
        for profile in found:
            collection.add(profile)
        return collection

    def section_curve(self):
        return Curve([s.poles for s in self.splines])


class Feature(Entry):
    def __init__(self, design):
        self.design = design


class Loft(Feature):
    def __init__(self, design, profiles):
        super().__init__(design)
        assert len(profiles) == 2 and all(p.kind == 'section' for p in profiles)
        self.profiles = profiles
        self.body = Body()
        self.bodies = ObjectCollection()
        self.bodies.add(self.body)

    def compute(self):
        self.z = [p.sketch.plane.z for p in self.profiles]
        self.curves = [p.sketch.section_curve() for p in self.profiles]
        if not self.z[0] < self.z[1]:
            raise RuntimeError('loft sections are not in ascending order')
        self.body.zmin, self.body.ztop = self.z


class Split(Feature):
    def __init__(self, design, loft, plane):
        super().__init__(design)
        self.loft, self.plane = loft, plane
        self.lower, self.upper = SectionBody(), SectionBody()
        self.bodies = ObjectCollection()
        self.bodies.add(self.upper)
        self.bodies.add(self.lower)

    def compute(self):
        z0, z1 = self.loft.z
        t = (self.plane.z - z0)/(z1 - z0)
        if not 1e-6 < t < 1 - 1e-6:
            raise RuntimeError(f'split plane at {self.plane.z:.4f} mm misses the loft ({z0:g}..{z1:g} mm)')
        self.t = t
        self.lower.curve = self.upper.curve = self.loft.curves[0].lerp(self.loft.curves[1], t)
        self.lower.zmin, self.lower.ztop = z0, self.plane.z
        self.upper.zmin, self.upper.ztop = self.plane.z, z1


class Prism(Feature):
    def __init__(self, design, profile, distance):
        super().__init__(design)
        self.profile, self.distance = profile, distance
        self.body = SectionBody()
        self.bodies = ObjectCollection()
        self.bodies.add(self.body)

    def compute(self):
        self.body.curve, self.body.offset, self.body.shift = self.profile.sketch.snapshot
        self.body.zmin, self.body.ztop = 0., self.design.length(self.distance)


class Blank(Feature):
    def __init__(self, design, profile, distance):
        super().__init__(design)
        self.sketch, self.distance = profile.sketch, distance
        self.body = Body()
        self.body.faces = [Face(self.body, 'top', True), Face(self.body, 'bottom', True),
                           Face(self.body, 'rim', False)]
        self.bodies = ObjectCollection()
        self.bodies.add(self.body)

    def compute(self):
        radii = sorted(c.radius for c in self.sketch.circles)
        self.radius = radii[-1]
        self.bore = radii[0] if len(radii) == 2 else 0.
        self.body.zmin, self.body.ztop = 0., self.design.length(self.distance)


class RackBlank(Feature):
    """Rectangular rack blank: x0..x1 across the teeth (land at x1), y0..y1 along the rack."""

    def __init__(self, design, profile, distance):
        super().__init__(design)
        self.sketch, self.distance = profile.sketch, distance
        self.body = Body()
        self.body.faces = [Face(self.body, 'top', True), Face(self.body, 'bottom', True)]
        self.body.faces += [Face(self.body, f'side{i}', True) for i in range(4)]
        self.bodies = ObjectCollection()
        self.bodies.add(self.body)

    def compute(self):
        self.x0, self.y0, self.x1, self.y1 = self.sketch.rect
        self.body.zmin, self.body.ztop = 0., self.design.length(self.distance)

    def spacing_of(self, component):
        return next(e for e in component.design.entries if isinstance(e, RectPattern)).spacing


class Cut(Feature):
    def __init__(self, design, profile, distance):
        super().__init__(design)
        self.profile = profile

    def compute(self):
        curve, offset, shift = self.profile.sketch.snapshot
        wall = curve.dense(offset, shift)
        cap = shift + 1.0  # Section sketches close 1 mm outside the mouth chord.
        self.wall = wall
        self.polygon = np.vstack([wall, [cap, wall[-1, 1]], [cap, wall[0, 1]]])


class OffsetFaces(Feature):
    def __init__(self, design, faces, distance):
        super().__init__(design)
        assert isinstance(faces, list) and faces, 'faces must be a non-empty list'
        bodies = {id(f.body) for f in faces}
        assert len(bodies) == 1 and isinstance(faces[0].body, SectionBody)
        assert sorted(f.role for f in faces) == ['wall0', 'wall1'], [f.role for f in faces]
        self.body, self.distance = faces[0].body, distance

    def compute(self):
        d = self.design.length(self.distance)
        if abs(d) < 1e-9:
            raise RuntimeError('Offset Faces: the distance is zero')
        self.body.offset += d
        if self.body.curve.stretch(self.body.offset) <= 0:
            raise RuntimeError(f'Offset Faces: wall collapses at {self.body.offset:g} mm')


class Move(Feature):
    def __init__(self, design, settings):
        super().__init__(design)
        assert settings.bodies.count == 1 and settings.xyz is not None
        self.body, self.xyz = settings.bodies.item(0), settings.xyz
        assert isinstance(self.body, SectionBody)

    def compute(self):
        dx, dy, dz = (self.design.length(v) for v in self.xyz)
        assert dy == 0 and dz == 0
        self.body.shift += dx


class Pattern(Feature):
    def __init__(self, design, settings):
        super().__init__(design)
        self.settings = settings
        seeds = list(settings.seeds)
        assert len(seeds) == 1 and isinstance(seeds[0], Cut)
        assert settings.patternComputeOption in (0, 1, 2)
        if FAIL_IDENTICAL and settings.patternComputeOption == PatternComputeOptions.IdenticalPatternCompute:
            raise RuntimeError('3 : identical pattern failed (simulated)')
        self.cut = seeds[0]

    def compute(self):
        q = self.design.number(self.settings.quantity)
        if abs(q - round(q)) > 1e-9 or q < 2:
            raise RuntimeError(f'pattern quantity {q:g} is not a whole number')
        self.count = int(round(q))
        assert math.isclose(evaluate(self.settings.totalAngle.value, {}).v, math.tau)


class RectPattern(Feature):
    def __init__(self, design, settings):
        super().__init__(design)
        self.settings = settings
        seeds = list(settings.seeds)
        assert len(seeds) == 1 and isinstance(seeds[0], Cut)
        assert settings.patternComputeOption in (0, 1, 2)
        if FAIL_IDENTICAL and settings.patternComputeOption == PatternComputeOptions.IdenticalPatternCompute:
            raise RuntimeError('3 : identical pattern failed (simulated)')
        self.cut = seeds[0]

    def compute(self):
        q = self.design.number(self.settings.quantity)
        if abs(q - round(q)) > 1e-9 or q < 2:
            raise RuntimeError(f'pattern quantity {q:g} is not a whole number of at least 2')
        self.count = int(round(q))
        self.spacing = self.design.length(self.settings.distance)
        if self.spacing <= 0:
            raise RuntimeError('pattern spacing must be positive')


class Component:
    def __init__(self, design):
        self.design = design
        self._bodies = []
        self.xYConstructionPlane = Plane(design)
        self.zConstructionAxis = object()
        self.yConstructionAxis = object()
        add = design.register
        self.constructionPlanes = _Planes(self)
        self.sketches = types.SimpleNamespace(add=lambda plane: add(Sketch(design, plane)))
        self.features = types.SimpleNamespace(
            loftFeatures=_Lofts(self), splitBodyFeatures=_Splits(self),
            removeFeatures=types.SimpleNamespace(add=self._remove),
            extrudeFeatures=types.SimpleNamespace(addSimple=self._extrude),
            offsetFacesFeatures=_Offsets(self), moveFeatures=_Moves(self),
            circularPatternFeatures=_Patterns(self),
            rectangularPatternFeatures=_RectPatterns(self))

    @property
    def bRepBodies(self):
        collection = _Bodies()
        for body in self._bodies:
            collection.add(body)
        return collection

    def _remove(self, body):
        self._bodies.remove(body)
        return self.design.register(Feature(self.design))

    def _extrude(self, profile, distance, operation):
        if operation == FeatureOperations.CutFeatureOperation:
            assert profile.kind == 'projected'
            return self.design.register(Cut(self.design, profile, distance))
        assert operation == FeatureOperations.NewBodyFeatureOperation
        kind = {'projected': Prism, 'blank': Blank, 'rect': RackBlank}.get(profile.kind)
        assert kind is not None, profile.kind
        feature = self.design.register(kind(self.design, profile, distance))
        self._bodies.append(feature.body)
        return feature

    # -- ray queries against the finished pulley outline (mm) ---------------
    def parts(self):
        """(blank, cut, count) for each finished part, in timeline order."""
        found, blank = [], None
        for e in self.design.entries:
            if isinstance(e, (Blank, RackBlank)):
                blank = e
            elif isinstance(e, (Pattern, RectPattern)) and blank is not None:
                found.append((blank, e.cut, e.count))
                blank = None
        return found

    def outline(self):
        return self.parts()[0]

    @staticmethod
    def _ray_segments(o, d, p0, p1):
        """Ray parameters s > 0 where o + s*d crosses the segments p0 -> p1."""
        e = p1 - p0
        den = d[0]*e[:, 1] - d[1]*e[:, 0]
        with np.errstate(divide='ignore', invalid='ignore'):
            w = p0 - o
            s = (w[:, 0]*e[:, 1] - w[:, 1]*e[:, 0])/den
            u = (w[:, 0]*d[1] - w[:, 1]*d[0])/den
        ok = (np.abs(den) > 1e-15) & (s > 0) & (u >= -1e-9) & (u <= 1 + 1e-9)  # Include shared vertices.
        return [float(v) for v in s[ok]]

    def _rack_ray(self, blank, cut, count, o, d):
        x0, y0, x1, y1 = blank.x0, blank.y0, blank.x1, blank.y1
        corners = np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
        found = []
        spacing = blank.spacing_of(self)
        for s in self._ray_segments(o, d, corners, np.roll(corners, -1, axis=0)):
            p = o + s*d
            if abs(p[0] - x1) < 1e-9 and self._in_rack_groove(p, cut, count, spacing):
                continue  # The land is cut away here.
            found.append(s)
        for k in range(count):
            wall = cut.wall + np.array([0., k*spacing])
            for s in self._ray_segments(o, d, wall[:-1], wall[1:]):
                p = o + s*d
                if x0 - 1e-9 <= p[0] <= x1 + 1e-9 and y0 - 1e-9 <= p[1] <= y1 + 1e-9:
                    found.append(s)
        return found

    @staticmethod
    def _in_rack_groove(p, cut, count, spacing):
        poly = cut.polygon
        x0, y0 = poly[:, 0], poly[:, 1]
        x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
        for k in range(count):
            qx, qy = p[0], p[1] - k*spacing
            straddle = (y0 > qy) != (y1 > qy)
            with np.errstate(divide='ignore', invalid='ignore'):
                cross = x0 + (qy - y0)*(x1 - x0)/(y1 - y0)
            if np.count_nonzero(straddle & (cross > qx)) % 2:
                return True
        return False

    def findBRepUsingRay(self, origin, direction, kind, tolerance, visible, hits):
        """Hits on every part in the design; returns entities aligned with `hits`."""
        o = np.array([origin.x, origin.y])*10
        d = np.array([direction.x, direction.y])
        d = d/np.linalg.norm(d)
        found = []  # (s, body)
        for blank, cut, count in self.parts():
            if isinstance(blank, RackBlank):
                found += [(s, blank.body) for s in self._rack_ray(blank, cut, count, o, d)]
            else:
                found += [(s, blank.body) for s in self._pulley_ray(blank, cut, count, o, d)]
        entities = ObjectCollection()
        for s, body in sorted(found, key=lambda pair: pair[0]):
            p = o + s*d
            hits.add(Point3D(p[0]/10, p[1]/10, origin.z))
            entities.add(types.SimpleNamespace(body=body))
        return entities

    def _pulley_ray(self, blank, cut, count, o, d):
        found = []
        for radius, is_rim in ((blank.radius, True), (blank.bore, False)):
            if radius <= 0:
                continue
            b, c = o @ d, o @ o - radius**2
            if b*b - c < 0:
                continue
            for s in (-b - math.sqrt(b*b - c), -b + math.sqrt(b*b - c)):
                p = o + s*d
                if s > 0 and not (is_rim and self._in_groove(p, cut, count)):
                    found.append(s)
        for k in range(count):
            a = math.tau*k/count
            rot = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
            wall = cut.wall @ rot.T
            p0, p1 = wall[:-1], wall[1:]
            e = p1 - p0
            den = d[0]*e[:, 1] - d[1]*e[:, 0]
            with np.errstate(divide='ignore', invalid='ignore'):
                w = p0 - o
                s = (w[:, 0]*e[:, 1] - w[:, 1]*e[:, 0])/den
                u = (w[:, 0]*d[1] - w[:, 1]*d[0])/den
            ok = (np.abs(den) > 1e-15) & (s > 0) & (u >= -1e-9) & (u <= 1 + 1e-9)  # Include shared vertices.
            for s_hit in s[ok]:
                if np.linalg.norm(o + s_hit*d) <= blank.radius + 1e-9:
                    found.append(float(s_hit))
        return found

    @staticmethod
    def _in_groove(p, cut, count):
        poly = cut.polygon
        x0, y0 = poly[:, 0], poly[:, 1]
        x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
        for k in range(count):
            a = -math.tau*k/count
            qx = p[0]*math.cos(a) - p[1]*math.sin(a)
            qy = p[0]*math.sin(a) + p[1]*math.cos(a)
            straddle = (y0 > qy) != (y1 > qy)
            with np.errstate(divide='ignore', invalid='ignore'):
                cross = x0 + (qy - y0)*(x1 - x0)/(y1 - y0)
            if np.count_nonzero(straddle & (cross > qx)) % 2:
                return True
        return False


class _Planes:
    def __init__(self, component):
        self.c = component

    def createInput(self):
        settings = types.SimpleNamespace(value=None)
        settings.setByOffset = lambda base, value: setattr(settings, 'value', value) or True
        return settings

    def add(self, settings):
        return self.c.design.register(Plane(self.c.design, settings.value))


class _Lofts:
    def __init__(self, component):
        self.c = component

    def createInput(self, operation):
        assert operation == FeatureOperations.NewBodyFeatureOperation
        sections = []
        return types.SimpleNamespace(sections=sections,
                                     loftSections=types.SimpleNamespace(add=sections.append))

    def add(self, settings):
        loft = self.c.design.register(Loft(self.c.design, settings.sections))
        self.c._bodies.append(loft.body)
        loft.body.loft = loft
        return loft


class _Splits:
    def __init__(self, component):
        self.c = component

    def createInput(self, body, tool, extend):
        return types.SimpleNamespace(body=body, tool=tool)

    def add(self, settings):
        split = self.c.design.register(Split(self.c.design, settings.body.loft, settings.tool))
        i = self.c._bodies.index(settings.body)
        self.c._bodies[i:i+1] = [split.upper, split.lower]  # Order must not matter.
        return split


class _Offsets:
    def __init__(self, component):
        self.c = component

    def createInput(self, faces, distance):
        return types.SimpleNamespace(faces=faces, distance=distance)

    def add(self, settings):
        return self.c.design.register(OffsetFaces(self.c.design, settings.faces, settings.distance))


class _Moves:
    def __init__(self, component):
        self.c = component

    def createInput2(self, entities):
        assert isinstance(entities, ObjectCollection)
        settings = types.SimpleNamespace(bodies=entities, xyz=None)

        def translate(x, y, z, design_space):
            assert design_space is True
            settings.xyz = (x, y, z)
            return True

        settings.defineAsTranslateXYZ = translate
        return settings

    def add(self, settings):
        return self.c.design.register(Move(self.c.design, settings))


class _Patterns:
    def __init__(self, component):
        self.c = component

    def createInput(self, seeds, axis):
        assert axis is self.c.zConstructionAxis
        return types.SimpleNamespace(seeds=seeds, quantity=None, totalAngle=None,
                                     isSymmetric=None, patternComputeOption=PatternComputeOptions.AdjustPatternCompute)

    def add(self, settings):
        return self.c.design.register(Pattern(self.c.design, settings))


class _RectPatterns:
    def __init__(self, component):
        self.c = component

    def createInput(self, seeds, axis, quantity, distance, distance_type):
        assert axis is self.c.yConstructionAxis, 'rack must be patterned along the Y axis'
        assert distance_type == PatternDistanceType.SpacingPatternDistanceType
        assert isinstance(quantity, ValueInput) and isinstance(distance, ValueInput)
        return types.SimpleNamespace(seeds=seeds, quantity=quantity, distance=distance,
                                     patternComputeOption=PatternComputeOptions.AdjustPatternCompute)

    def add(self, settings):
        return self.c.design.register(RectPattern(self.c.design, settings))


def install():
    """Expose the stand-in as the `adsk` package."""
    adsk = types.ModuleType('adsk')
    core = types.ModuleType('adsk.core')
    fusion = types.ModuleType('adsk.fusion')
    for name in ('Point3D', 'Vector3D', 'ObjectCollection', 'ValueInput', 'NurbsCurve3D',
                 'DocumentTypes', 'SurfaceTypes', 'Application'):
        setattr(core, name, globals()[name])
    for name in ('FeatureOperations', 'DesignTypes', 'PatternComputeOptions', 'PatternDistanceType',
                 'DimensionOrientations', 'FeatureHealthStates', 'BRepEntityTypes', 'Design'):
        setattr(fusion, name, globals()[name])
    adsk.core, adsk.fusion = core, fusion
    adsk.doEvents = lambda: None
    sys.modules.update({'adsk': adsk, 'adsk.core': core, 'adsk.fusion': fusion})
    Application._app = None
    return Application.get()
