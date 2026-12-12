"""Resolve one dimension-bound solid description into Sculta-Pipe."""

import math
import operator
import re

from mobile.script_contract import prepare_script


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
    if not isinstance(source, str) or len(source) > 50_000:
        raise ValueError('建模细节脚本格式无效')
    if not details:
        if source.strip():
            raise ValueError('请先在结构方案中说明草模省略的建模细节')
        return ''
    return prepare_script(source).strip()


def compile_geometry(geometry, parameters, refinement=''):
    """Compile the same resolved solids shown in the dimension preview."""
    code = refinement_code(refinement, geometry['details'])
    lines = ['units("mm")']
    serial = 0

    def emit(item):
        nonlocal serial
        name = f'_body_{serial}'
        serial += 1
        shape, size = item['shape'], item['size']
        if shape == 'box':
            x, y, z = size
            expression = f'box({x!r}, {y!r}, {z!r}, z0=0)'
        elif shape in ('cylinder', 'hex'):
            diameter, height = size
            radius = diameter / (math.sqrt(3) if shape == 'hex' else 2)
            segments = 6 if shape == 'hex' else 64
            expression = f'cyl({radius!r}, {height!r}, segs={segments}, z0=0)'
        elif shape == 'cone':
            bottom, top, height = size
            if bottom == top:
                expression = f'cyl({bottom/2!r}, {height!r}, segs=64, z0=0)'
            else:
                expression = f'cone({bottom/2!r}, {top/2!r}, {height!r}, segs=64, z0=0)'
        elif shape == 'sphere':
            expression = f'sphere({size[0]/2!r}, segs=64, rings=32)'
        else:
            x, y, front, back = size
            points = [(-y / 2, 0), (y / 2, 0), (y / 2, front), (-y / 2, back)]
            expression = f'extrude2d({points!r}, {-x/2!r}, {x/2!r}) | rot(90, 0, 0) | rot(0, 0, 90)'
        # Cyclic axis changes preserve the orientation of asymmetric local profiles.
        if item['axis'] == 'x':
            expression += ' | rot(90, 0, 0) | rot(0, 0, 90)'
        elif item['axis'] == 'y':
            expression += ' | rot(0, 0, -90) | rot(-90, 0, 0)'
        if any(item['at']):
            expression += ' | move(' + ', '.join(repr(value) for value in item['at']) + ')'
        if 'clip' in item:
            expression += f' | intersect({emit(item["clip"])})'
        lines.append(f'{name} = {expression}')
        return name

    additions = [emit(item) for item in geometry['add']]
    cuts = [emit(item) for item in geometry['cut']]
    operations = [additions[0], *(f'add({name})' for name in additions[1:]), *(f'cut({name})' for name in cuts)]
    lines.append(('base' if code else 'result') + ' = ' + ' | '.join(operations))
    if code:
        values = {p['name']: scalar(p['value']) for p in parameters}

        def dimension(match):
            name = match[1].strip()
            value = values.get(name)
            if value is None:
                raise ValueError(f'建模细节缺少可用的数值尺寸「{name[:120]}」')
            return repr(value)

        lines.append(re.sub(r'\{\{([^{}\r\n]+)\}\}', dimension, code))
    return '\n'.join(lines) + '\n'
