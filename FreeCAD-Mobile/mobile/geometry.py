"""Resolve one dimension-bound solid description into a FreeCAD script."""

import ast
import math
import operator
import re


SIZE_COUNT = {'box': 3, 'cylinder': 2, 'cone': 3, 'sphere': 1, 'hex': 2, 'wedge': 4}
LENGTH_SCALE = {
    '': 1, 'mm': 1, '毫米': 1, 'cm': 10, '厘米': 10, 'm': 1000, '米': 1000,
    'in': 25.4, 'inch': 25.4, '英寸': 25.4, 'µm': .001, 'μm': .001, '微米': .001,
}
SCALAR = re.compile(r'[Øø⌀∅ΦφRr]?\s*([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*([^\d\s]*)')
OPERATIONS = {'+': operator.add, '-': operator.sub, '*': operator.mul, '/': operator.truediv}


def scalar(text):
    match = SCALAR.fullmatch(text.strip())
    if not match or match[2].lower() not in LENGTH_SCALE:
        return None
    value = float(match[1]) * LENGTH_SCALE[match[2].lower()]
    return value if math.isfinite(value) else None


def resolve_geometry(geometry, parameters, *, use_references=False):
    if not isinstance(geometry, dict) or set(geometry) - {'add', 'cut', 'details'}:
        raise ValueError('结构方案须包含添加体、切除体和可选细节')
    additions, cuts = geometry.get('add'), geometry.get('cut', [])
    details = geometry.get('details', [])
    if not isinstance(additions, list) or not additions or not isinstance(cuts, list) or len(additions) + len(cuts) > 32:
        raise ValueError('结构方案需有 1 至 32 个添加体和切除体')
    if not isinstance(details, list) or len(details) > 12 or any(
        not isinstance(detail, str) or not detail.strip() or len(detail) > 240 for detail in details
    ):
        raise ValueError('完整建模细节需为简短说明列表')

    values = {
        parameter['name']: scalar(parameter['value'] or (parameter['reference_value'] if use_references else ''))
        for parameter in parameters
    }

    def evaluate(value, depth=0):
        if depth > 6:
            raise ValueError('结构方案中的尺寸计算嵌套过深')
        if type(value) in (int, float):
            number = value
        elif isinstance(value, str):
            number = values.get(value)
            if number is None:
                raise ValueError(f'结构方案缺少可用尺寸「{value[:120]}」')
        elif isinstance(value, list) and len(value) == 3 and isinstance(value[0], str) and value[0] in OPERATIONS:
            left, right = (evaluate(item, depth + 1) for item in value[1:])
            if value[0] == '/' and right == 0:
                raise ValueError('结构方案中的尺寸计算除以零')
            number = OPERATIONS[value[0]](left, right)
        else:
            raise ValueError('结构尺寸需为数字、参数名或四则运算')
        if not -1_000_000 <= number <= 1_000_000:
            raise ValueError('结构尺寸超出计算范围')
        return float(number)

    def vector(items, count):
        if not isinstance(items, list) or len(items) != count:
            raise ValueError('几何体的位置或尺寸字段不完整')
        return [evaluate(item) for item in items]

    def body(item, *, allow_clip=True):
        if not isinstance(item, dict) or set(item) - {'shape', 'size', 'at', 'axis', 'clip'}:
            raise ValueError('结构方案有无效的几何体')
        shape, axis = item.get('shape'), item.get('axis', 'z')
        if not isinstance(shape, str) or shape not in SIZE_COUNT or axis not in ('x', 'y', 'z'):
            raise ValueError('结构方案使用了未知形状或轴向')
        dimensions = vector(item.get('size'), SIZE_COUNT[shape])
        if shape == 'cone':
            valid = dimensions[2] > 0 and min(dimensions[:2]) >= 0 and max(dimensions[:2]) > 0
        else:
            valid = min(dimensions) > 0
        if not valid:
            raise ValueError('几何体的尺寸组合无法形成实体')
        result = {'shape': shape, 'axis': axis, 'size': dimensions, 'at': vector(item.get('at', [0, 0, 0]), 3)}
        if 'clip' in item:
            if not allow_clip:
                raise ValueError('几何体裁切仅支持一层')
            result['clip'] = body(item['clip'], allow_clip=False)
        return result

    return {'add': [body(item) for item in additions], 'cut': [body(item) for item in cuts], 'details': details}


def refinement_code(source, details):
    if not isinstance(source, str) or len(source) > 50000:
        raise ValueError('建模细节脚本格式无效')
    if not details:
        if source.strip():
            raise ValueError('请先在结构方案中说明草模省略的建模细节')
        return ''
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as exc:
        raise ValueError('建模细节脚本存在语法错误') from exc
    function = tree.body[0] if len(tree.body) == 1 else None
    if not isinstance(function, ast.FunctionDef) or function.name != 'refine':
        raise ValueError('请用 refine(shape, parameters) 函数补做建模细节')
    arguments = function.args
    if (function.decorator_list or arguments.posonlyargs or arguments.vararg or arguments.kwarg
            or arguments.kwonlyargs or arguments.defaults
            or [argument.arg for argument in arguments.args] != ['shape', 'parameters']):
        raise ValueError('建模细节函数的签名应为 refine(shape, parameters)')
    if function.returns or getattr(function, 'type_params', []) or any(argument.annotation for argument in arguments.args):
        raise ValueError('建模细节函数无需类型标注')
    return source.strip()


def compile_geometry(geometry, parameters, refinement=''):
    """The geometry argument has already been resolved against the card values."""
    code = refinement_code(refinement, geometry['details'])
    lines = ['import FreeCAD as App', 'import Part', 'import math', '']
    if code:
        lines.extend([code, ''])
    serial = 0

    def vector(values):
        return 'App.Vector(' + ', '.join(repr(value) for value in values) + ')'

    def extrusion(points, direction):
        wire = ', '.join(vector(point) for point in [*points, points[0]])
        return f'Part.Face(Part.makePolygon([{wire}])).extrude({vector(direction)})'

    def emit(item):
        nonlocal serial
        name = f'body_{serial}'
        serial += 1
        shape, size = item['shape'], item['size']
        if shape == 'box':
            x, y, z = size
            expression = f'Part.makeBox({x!r}, {y!r}, {z!r}, {vector((-x/2, -y/2, 0))})'
        elif shape == 'cylinder':
            expression = f'Part.makeCylinder({size[0]/2!r}, {size[1]!r})'
        elif shape == 'cone':
            if size[0] == size[1]:
                expression = f'Part.makeCylinder({size[0]/2!r}, {size[2]!r})'
            else:
                expression = f'Part.makeCone({size[0]/2!r}, {size[1]/2!r}, {size[2]!r})'
        elif shape == 'sphere':
            expression = f'Part.makeSphere({size[0]/2!r})'
        elif shape == 'hex':
            radius = size[0] / math.sqrt(3)
            points = [(radius*math.cos(i*math.tau/6), radius*math.sin(i*math.tau/6), 0) for i in range(6)]
            expression = extrusion(points, (0, 0, size[1]))
        else:
            x, y, front, back = size
            points = [(-x/2, -y/2, 0), (-x/2, y/2, 0), (-x/2, y/2, front), (-x/2, -y/2, back)]
            expression = extrusion(points, (x, 0, 0))
        lines.append(f'{name} = {expression}')
        if item['axis'] != 'z':
            angle = 120 if item['axis'] == 'x' else -120
            lines.append(f'{name}.rotate(App.Vector(0, 0, 0), App.Vector(1, 1, 1), {angle})')
        if any(item['at']):
            lines.append(f'{name}.translate({vector(item["at"])})')
        if 'clip' in item:
            clip = emit(item['clip'])
            lines.append(f'{name} = {name}.common({clip})')
        return name

    additions = list(map(emit, geometry['add']))
    lines.append(f'shape = {additions[0]}')
    lines.extend(f'shape = shape.fuse({name})' for name in additions[1:])
    for item in geometry['cut']:
        cut = emit(item)
        lines.append(f'shape = shape.cut({cut})')
    if code:
        values = {}
        for parameter in parameters:
            value = scalar(parameter['value'])
            values[parameter['name']] = value if value is not None else parameter['value']
        lines.extend([f'parameters = {values!r}', 'shape = refine(shape, parameters)'])
    lines.extend([
        'doc = App.newDocument("MobileModel")',
        'result = doc.addObject("Part::Feature", "Result")',
        'result.Shape = shape',
        'doc.recompute()',
    ])
    return '\n'.join(lines) + '\n'
