"""Evaluate Sculta-Pipe in a per-job process and publish validated artifacts."""
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import traceback
from xml.etree.ElementTree import iterparse
from zipfile import ZipFile

from cad_service.artifacts import SCULTA_FILES, SCULTA_SOURCE
from cad_service.policy import validate


def evaluate(source, output):
    process = subprocess.run(
        ['sculta', 'eval', '--strict', '--no-fs', '--unit', 'mm', '--json', '--out', str(output), '-'],
        input=source, encoding='utf-8', errors='replace', capture_output=True,
    )
    try:
        observation = json.loads(process.stdout)
    except json.JSONDecodeError:
        observation = {}
    if process.returncode or not observation.get('ok'):
        detail = observation.get('error') or process.stderr or observation.get('text') or 'missing geometry'
        raise ValueError(f'Sculta modeling failed: {detail.strip()[:1400]}')
    return observation['parts']['result']


def stl_triangles(path):
    with path.open('rb') as stream:
        header = stream.read(84)
    if len(header) != 84:
        raise ValueError('Sculta exported an incomplete STL')
    count = struct.unpack_from('<I', header, 80)[0]
    if not 0 < count <= 500_000 or path.stat().st_size != 84 + 50 * count:
        raise ValueError('Invalid STL or more than 500000 triangles')
    return count


def check_units(path):
    with ZipFile(path) as package, package.open('3D/3dmodel.model') as model:
        _, root = next(iterparse(model, events=('start',)))
        if root.get('unit', 'millimeter') != 'millimeter':
            raise ValueError('Model coordinates must use units("mm")')


def build(folder):
    folder = Path(folder).resolve()
    path = folder / SCULTA_SOURCE
    script = path.read_text(encoding='utf-8')
    validate(script)
    # The final pipeline targets result even if the script later describes other parts.
    source = 'units("mm")\n' + script.rstrip() + '\nresult = result | move(0, 0, 0)\n'
    stl = folder / 'model.stl'
    mesh = evaluate(source, stl)
    dimensions = mesh['size']
    volume = mesh['volume']
    if not mesh['watertight'] or not mesh['consistent_winding'] or mesh['components'] < 1:
        raise ValueError('Result must be a watertight solid with consistent face winding')
    if not math.isfinite(volume) or volume <= 0 or mesh['signed_volume'] <= 0:
        raise ValueError('Result must contain solids with positive volume')
    if not all(math.isfinite(value) and 0 < value <= 2000 for value in dimensions):
        raise ValueError('Bounding dimensions must be within (0, 2000] mm')
    count = stl_triangles(stl)
    evaluate(source, folder / 'model.3mf')
    check_units(folder / 'model.3mf')
    evaluate(source, folder / 'model.step')
    with (folder / 'model.step').open('rb') as step:
        if not step.read(32).startswith(b'ISO-10303-21;'):
            raise ValueError('Sculta exported an invalid STEP file')
    version = subprocess.check_output(['sculta', '--version'], encoding='utf-8').strip().removeprefix('sculta ')
    path.write_text(source, encoding='utf-8')
    report = {
        'engine': 'sculta', 'engine_version': version, 'unit': 'mm', 'dimensions': dimensions,
        'volume': volume, 'solids': mesh['components'], 'triangles': count, 'files': list(SCULTA_FILES),
    }
    (folder / 'report.json').write_text(json.dumps(report), encoding='utf-8')


if __name__ == '__main__':
    import resource

    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_FSIZE, (32 * 1024 * 1024,) * 2)
        cpu = int(os.getenv('CAD_TIMEOUT', '180')) + 10
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        build(sys.argv[1])
    except Exception:
        traceback.print_exc()
        sys.exit(1)
