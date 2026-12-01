"""Check the Fusion API names and call shapes in Pulley3MGT.py against API stubs.

    python3 tools/typecheck.py

What it does:
  1. downloads the `adsk` stub package from PyPI into tools/.stubs (first run);
  2. writes an annotated copy of the script to a temp folder (the real script
     takes untyped arguments, so pyright would otherwise check nothing);
  3. runs pyright (through npx, so Node.js is needed) and sorts the output.

The PyPI stubs are from Fusion build 2.0.12157 (early 2022), so three things
are always reported and are NOT bugs:
  * calls added to the API later: OffsetFacesFeatures.createInput/add and
    MoveFeatures.createInput2 (see HANDOFF.md for the Autodesk reference pages);
  * "is not iterable" and attributes of "object*": the stubs omit __iter__ on
    collections, which the real API has;
  * "Argument missing" / "int is not assignable to <Enum>": the stubs omit
    optional-argument defaults and type enums as plain ints.
Anything else, especially "Cannot access attribute", is worth a look.
If the annotation step raises AssertionError, a function signature in the
script changed: update SIGNATURES below to match.
"""
import glob
import os
import re
import subprocess
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), 'Pulley3MGT', 'Pulley3MGT.py')
STUBS = os.path.join(HERE, '.stubs')
C = 'adsk.fusion.Component'
P = 'adsk.fusion.UserParameter'
SIGNATURES = [
    ('def section_plane(root, expression, name):', f'def section_plane(root: {C}, expression: str, name: str):'),
    ('def cutter_section(root, extra):', f'def cutter_section(root: {C}, extra: float):'),
    ('def project_face(root, face, name):', f'def project_face(root: {C}, face: adsk.fusion.BRepFace, name: str):'),
    ('def discard_bodies(root, bodies):', f'def discard_bodies(root: {C}, bodies: list[adsk.fusion.BRepBody]):'),
    ('def top_face(body):', 'def top_face(body: adsk.fusion.BRepBody):'),
    ('def unique_name(root, name):', f'def unique_name(root: {C}, name: str):'),
    ('def parameter(design, name, expression, units, comment):', 'def parameter(design: adsk.fusion.Design, name: str, expression: str, units: str, comment: str):'),
    ('def build_groove(root, rack=False):', f'def build_groove(root: {C}, rack: bool = False):'),
    ('def check_dimensions(design, root, body, count, depth, clearance, teeth, width, bore, rack=False, base=0.):',
     f'def check_dimensions(design: adsk.fusion.Design, root: {C}, body: adsk.fusion.BRepBody, count: {P}, depth: {P}, '
     f'clearance: {P}, teeth: int, width: float, bore: float, rack: bool = False, base: float = 0.):'),
    ('import traceback\n', 'import traceback\nimport adsk\nimport adsk.core\nimport adsk.fusion\n'),
]
EXPECTED = (
    '"createInput" for class "OffsetFacesFeatures"', '"add" for class "OffsetFacesFeatures"',
    '"createInput2" for class "MoveFeatures"', 'for class "object*"',
    'is not iterable', 'is incompatible with protocol "Iterable', 'No overloads for "min"',
    'No overloads for "max"', 'Argument missing for parameter', 'Arguments missing for parameters',
    '"int" is not assignable to', 'cannot be assigned to parameter "object" of type "tuple[int, int, int]"',
    'cannot be assigned to parameter "iterable"', 'Argument of type "int" cannot be assigned to parameter',
    'Cannot assign to attribute "designType"', 'cannot be assigned to parameter "iter',
)


def fetch_stubs():
    if os.path.isdir(os.path.join(STUBS, 'adsk')):
        return
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, '-m', 'pip', 'download', 'adsk', '--no-deps', '--no-binary', ':all:',
                        '-d', tmp, '-q'], check=True)
        archive = glob.glob(os.path.join(tmp, 'adsk-*.tar.gz'))[0]
        with tarfile.open(archive) as tar:
            members = [m for m in tar.getmembers() if re.match(r'adsk-[^/]+/adsk/[^/]+\.py$', m.name)]
            os.makedirs(os.path.join(STUBS, 'adsk'))
            for member in members:
                with open(os.path.join(STUBS, 'adsk', os.path.basename(member.name)), 'wb') as out:
                    out.write(tar.extractfile(member).read())
    print('stubs downloaded to', STUBS)


def main():
    fetch_stubs()
    source = open(SCRIPT).read()
    for old, new in SIGNATURES:
        assert source.count(old) == 1, f'signature not found exactly once: {old!r}'
        source = source.replace(old, new)
    source, n = re.subn(r'^_progress = None$', "_progress: 'adsk.core.ProgressDialog | None' = None",
                        source, count=1, flags=re.M)
    assert n == 1
    with tempfile.TemporaryDirectory() as work:
        with open(os.path.join(work, 'typed_copy.py'), 'w') as out:
            out.write(source)
        with open(os.path.join(work, 'pyrightconfig.json'), 'w') as out:
            out.write('{"include":["typed_copy.py"],"extraPaths":["%s"],"typeCheckingMode":"basic",'
                      '"reportOptionalMemberAccess":"none"}' % STUBS.replace('\\', '/'))
        result = subprocess.run(['npx', '--yes', 'pyright'], cwd=work, capture_output=True, text=True)
    errors = [line.strip() for line in result.stdout.splitlines() if ' - error: ' in line]
    known = [e for e in errors if any(tag in e for tag in EXPECTED)]
    new = [e for e in errors if e not in known]
    print(f'pyright reported {len(errors)} errors: {len(known)} known stub artifacts, {len(new)} to review')
    for line in new:
        print('  REVIEW:', re.sub(r'^.*typed_copy\.py:', 'line (annotated copy) ', line))
    if not errors and result.returncode:
        print(result.stdout[-2000:], result.stderr[-2000:])
        return 2
    return 1 if new else 0


if __name__ == '__main__':
    sys.exit(main())
