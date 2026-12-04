"""Verify the slim image through the existing Gateway, then reopen its artifacts."""

import asyncio
import io
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import uuid
import zipfile


THREADED_FLANGE = """import FreeCAD as App
import Draft
import Part

doc = App.newDocument('ThreadedFlange')
guide = Draft.make_line(App.Vector(0, 0, 0), App.Vector(0, 0, 15))
flange = Part.makeCylinder(18, 4).fuse(Part.makeCylinder(15, 15))
rim = Part.makeCylinder(18, 7.5, App.Vector(0, 0, 3.5))
for angle in (0, 90, 180, 270):
    lug = Part.makeBox(4, 8, 7.5, App.Vector(14, -4, 3.5))
    lug.rotate(App.Vector(), App.Vector(0, 0, 1), angle)
    flange = flange.fuse(lug.common(rim))
flange = flange.removeSplitter()
assert flange.isValid(), 'The flange and lugs must form a valid base'
bore = Part.makeCylinder(10.5, 17, App.Vector(0, 0, -1))
path = Part.makeHelix(2, 10, 10.8)
path.rotate(App.Vector(), App.Vector(0, 0, 1), 35)
path.translate(App.Vector(0, 0, 2))
edge = path.Edges[0]
profile = Part.Wire([Part.makeCircle(0.7, edge.Vertexes[0].Point, edge.tangentAt(edge.FirstParameter))])
groove = Part.Wire(path.Edges).makePipeShell([profile], True, True)
assert groove.isValid(), 'The helical sweep must be a valid solid'
cutting_tool = bore.fuse(groove)
assert cutting_tool.isValid(), 'The bore and groove must form a valid cutter'
result = doc.addObject('Part::Feature', 'Result')
result.Shape = flange.cut(cutting_tool)
doc.recompute()
assert abs(guide.Shape.Length - 15) < 0.001
assert result.Shape.isValid(), 'Cutting the threaded bore must leave a valid flange'
assert result.Shape.Volume < flange.cut(bore).Volume - 1
"""


async def verify_gateway():
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    origin = os.environ['SLIM_SMOKE_ORIGIN']
    headers = {'Authorization': 'Bearer ' + os.environ['SLIM_SMOKE_TOKEN']}
    async with httpx.AsyncClient(headers=headers, timeout=10, trust_env=False) as http:
        async with asyncio.timeout(150):
            while True:
                try:
                    health = await http.get(origin + '/healthz')
                    if health.is_success and health.json()['ready']:
                        break
                except httpx.TransportError:
                    pass
                await asyncio.sleep(2)

        async with asyncio.timeout(200):
            async with streamable_http_client(origin + '/mcp', http_client=http) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()

                    async def call(tool, **arguments):
                        reply = await session.call_tool(tool, arguments)
                        if reply.isError:
                            raise RuntimeError(f'{tool} failed: {reply.content}')
                        return reply.structuredContent or json.loads(reply.content[0].text)

                    submission = {'script': THREADED_FLANGE, 'description': 'Draft and threaded flange',
                                  'request_id': 'worker-slim-' + uuid.uuid4().hex}
                    job_id = (await call('submit_model', **submission))['job_id']
                    assert (await call('submit_model', **submission))['job_id'] == job_id
                    while True:
                        job = await call('get_job', job_id=job_id)
                        if job['status'] not in {'queued', 'running'}:
                            break
                        await asyncio.sleep(2)
                    if job['status'] != 'succeeded':
                        raise RuntimeError(f"FreeCAD job {job['status']}: {job.get('error')}")
                    report = job['result']
                    assert report['solids'] == 1 and report['unit'] == 'mm' and report['volume'] > 0, report
                    assert all(math.isclose(x, target, abs_tol=.001)
                               for x, target in zip(report['dimensions'], (36, 36, 15), strict=True)), report
                    files = (await call('get_artifacts', job_id=job_id))['files']

            downloaded = {}
            for name in ('model.FCStd', 'model.step', 'model.stl'):
                assert files[name] == f'{origin}/files/{job_id}/{name}', files
                response = await http.get(files[name])
                response.raise_for_status()
                downloaded[name] = response.content
            with zipfile.ZipFile(io.BytesIO(downloaded['model.FCStd'])) as document:
                assert 'Document.xml' in document.namelist() and document.testzip() is None
            assert downloaded['model.step'].startswith(b'ISO-10303-21;')
            assert len(downloaded['model.stl']) > 84
    print(f'MCP submitted and exported a threaded flange with Draft on FreeCAD {report["freecad_version"]}.',
          file=sys.stderr)
    await verify_mobile(origin, os.environ['SLIM_SMOKE_TOKEN'])
    print(job_id)


async def verify_mobile(origin, token):
    from cryptography.fernet import Fernet

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'FreeCAD-Mobile'))
    from mobile.store import Store
    from mobile.worker import process

    os.environ.update(CAD_URL=origin + '/mcp', CAD_TOKEN=token, MASTER_KEY=Fernet.generate_key().decode())
    with tempfile.TemporaryDirectory() as folder:
        store = Store(folder)
        job = store.submit('Worker Slim client smoke test', None, [], demo=True)
        async with asyncio.timeout(120):
            await process(store, job)
        row = store.job(job)
        assert row['status'] == 'review' and row['archived'], row.get('error')
        for name in ('model.FCStd', 'model.step', 'model.stl'):
            assert (store.root / 'files' / job / name).stat().st_size > 0
    print('Mobile submitted and archived its fixed part through the same Gateway.', file=sys.stderr)


def verify_reopen(job_id):
    path = Path('/artifacts') / str(uuid.UUID(job_id))
    bundle = Path('/opt/freecad/usr')
    sys.path.extend(str(p) for p in (bundle / 'lib', bundle / 'Mod', *(bundle / 'Mod').iterdir()))
    with tempfile.TemporaryDirectory(dir='/tmp') as runtime:
        os.environ.update(
            FREECAD_USER_HOME=runtime, FREECAD_USER_DATA=runtime, FREECAD_USER_TEMP=runtime,
            XDG_CACHE_HOME=runtime, XDG_CONFIG_HOME=runtime, XDG_DATA_HOME=runtime,
        )
        reopen_files(path)


def reopen_files(path):
    import FreeCAD as App
    import Mesh
    import Part

    report = json.loads((path / 'report.json').read_text(encoding='utf-8'))
    doc = App.openDocument(str(path / 'model.FCStd'))
    try:
        shapes = (doc.getObject('Result').Shape, Part.read(str(path / 'model.step')))
        for shape in shapes:
            assert shape.isValid() and len(shape.Solids) == 1
            assert math.isclose(shape.Volume, report['volume'], rel_tol=1e-4)
        mesh = Mesh.Mesh(str(path / 'model.stl'))
        assert mesh.CountFacets == report['triangles'] and mesh.CountFacets > 0
        bounds = mesh.BoundBox
        assert all(math.isclose(x, target, abs_tol=.2) for x, target in
                   zip((bounds.XLength, bounds.YLength, bounds.ZLength), report['dimensions'], strict=True))
    finally:
        App.closeDocument(doc.Name)
    print('Reopened FCStd, STEP and STL and verified geometry.')


if __name__ == '__main__':
    if len(sys.argv) == 2:
        verify_reopen(sys.argv[1])
    else:
        asyncio.run(verify_gateway())
