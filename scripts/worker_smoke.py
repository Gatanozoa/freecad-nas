"""Exercise the installed Sculta CLI through the worker executor."""
import math
from pathlib import Path
from zipfile import ZipFile

from cad_service.artifacts import SCULTA_FILES
from cad_service.worker import Executor

root = Path('/artifacts/local-smoke')
root.mkdir()
script = '''
units("mm")
result = box(60, 30, 5, z0=0) | cut(cyl(3, 7, segs=64, z0=-1))
'''
executor = Executor(timeout=30)
status, report, error = executor.run(root / 'plate', script)
assert status == 'succeeded', error
assert report['engine'] == 'sculta' and report['dimensions'] == [60, 30, 5], report
expected_volume = (60 * 30 - 64 * 0.5 * 3 ** 2 * math.sin(math.tau / 64)) * 5
assert math.isclose(report['volume'], expected_volume, abs_tol=1e-3), report
assert report['solids'] == 1 and report['triangles'] > 12, report
assert set(report['files']) == set(SCULTA_FILES)
for name in SCULTA_FILES:
    assert (root / 'plate' / name).stat().st_size > 0, name
with ZipFile(root / 'plate' / 'model.3mf') as package:
    assert b'unit="millimeter"' in package.read('3D/3dmodel.model')
status, _, error = executor.run(root / 'file-import', 'result = load("plate/model.stl")')
assert status == 'failed' and ('disabled' in error or 'not allowed' in error), error
status, _, error = executor.run(root / 'invalid', 'result = 2')
assert status == 'failed', error
print('Sculta dimensions, solid, outputs, and disabled file import verified.')
