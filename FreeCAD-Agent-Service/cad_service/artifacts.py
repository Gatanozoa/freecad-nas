"""Published artifact names, including historical FreeCAD archives."""
SCULTA_SOURCE = 'source.sculta'
SCULTA_FILES = (SCULTA_SOURCE, 'model.step', 'model.stl', 'model.3mf', 'report.json')
FILES = frozenset((*SCULTA_FILES, 'source.py', 'model.FCStd'))
