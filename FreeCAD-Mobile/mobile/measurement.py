"""Fail-closed measurement gate; model suggestions never count as user approval."""
from decimal import Decimal
import hashlib
import json
import re

from mobile.geometry import compile_geometry, refinement_code, resolve_geometry
from mobile.script_contract import prepare_script

SOURCES = {'user', 'drawing', 'estimate', 'unknown'}
ISSUE_KINDS = {'conflict', 'ambiguity', 'unsupported', 'advisory'}
DEFAULT_QUESTION = '请补充零件的用途、外形尺寸和厚度，并说明孔径、孔位或配合尺寸；图片没有标注时请实测后提供。'
REQUIRED_PARAMETERS_ISSUE = '请明确本零件建模必需的外形与结构参数。'
MODIFICATION_SEPARATOR = '\n本次补充或修改：\n'
CARD_REBUILD_HEADER = '按卡片确认的尺寸重建：'
PREVIOUS_CARD_HEADER = '此前卡片确认的尺寸：'
CARD_VALUE_LINE = re.compile(r'(.+?)：(.+)（(?:沿用用户提供值|沿用图纸标注|沿用估算值|采用估算参考值|用户调整值)）')

def separate_issues(raw_issues, *, model_response):
    if not isinstance(raw_issues, list):
        raise ValueError('尺寸问题必须以数组返回')
    blocking, advisories = [], []
    for issue in raw_issues:
        if isinstance(issue, str) and not model_response:
            # Stored plans from earlier versions use plain strings for blocking issues.
            if issue.strip():
                blocking.append(issue.strip())
            continue
        if not isinstance(issue, dict) or issue.get('kind') not in ISSUE_KINDS:
            raise ValueError('请为每项 measurement.issues 指定 kind 和 message。'
                             '冲突用 conflict，结构或单位无法确定用 ambiguity，能力不支持用 unsupported。'
                             '估算依据、已选方案、草稿复核建议用 advisory 或放入 assumptions。')
        message = issue.get('message')
        if not isinstance(message, str) or not message.strip():
            raise ValueError('尺寸问题缺少简短说明')
        target = advisories if issue['kind'] == 'advisory' else blocking
        target.append(message.strip())
    return blocking, advisories

def review(plan, *, model_response=False):
    raw = plan.get('measurement')
    questions = [item.strip() for item in (plan.get('questions') or []) if item.strip()]
    if not isinstance(raw, dict):
        raw = {}
    issues, advisories = separate_issues(raw.get('issues', []), model_response=model_response)
    raw_parameters = raw.get('parameters')
    if not isinstance(raw_parameters, list) or not raw_parameters:
        return {'parameters': [], 'issues': issues, 'advisories': advisories, 'missing': [],
                'questions': list(dict.fromkeys(questions or issues or [DEFAULT_QUESTION]))[:3], 'ready': False}
    if len(raw_parameters) > 80:
        raise ValueError('尺寸参数过多，请分解零件后重试')
    parameters=[]; missing=[]
    names=set()
    for item in raw_parameters:
        if not isinstance(item,dict) or not isinstance(item.get('name'),str) or not item['name'].strip():
            raise ValueError('尺寸参数名称不完整')
        name=item['name'].strip()[:120]
        if name in names: raise ValueError('尺寸参数名称重复')
        names.add(name)
        value=item.get('value','')
        if not isinstance(value,str) or len(value)>300: raise ValueError('尺寸值需为带单位的简短文本')
        source=item.get('source','unknown')
        if source not in SOURCES: raise ValueError('尺寸来源无效')
        required=item.get('required',True)
        if not isinstance(required,bool): raise ValueError('尺寸必要性字段无效')
        hint=item.get('measurement_hint','');question=item.get('question','')
        if not isinstance(hint,str) or not isinstance(question,str): raise ValueError('测量提示格式错误')
        reference = item.get('reference_value') or value.strip()
        if not isinstance(reference, str) or len(reference) > 300:
            raise ValueError('参考值需为带单位的简短文本')
        if model_response and not reference.strip():
            raise ValueError(f'请为{name}提供可用于草稿的具体参考值。保持未知实际值为空。')
        parameter={'reference_value':reference.strip(),'name':name,'value':value.strip(),'source':source,'required':required,
                   'measurement_hint':hint[:1000], 'question':question[:500]}
        parameters.append(parameter)
        if required and (not value.strip() or source=='unknown'):
            missing.append(parameter)
    if not any(p['required'] for p in parameters):
        issues=[*issues,REQUIRED_PARAMETERS_ISSUE]
    if model_response:
        notes = set(advisories) | {note.strip() for note in plan.get('assumptions', [])}
        questions = [question for question in questions if question not in notes]
        if questions and not (missing or issues):
            raise ValueError('必要尺寸均已填写，但 questions 中仍有未归类内容：'
                             + '；'.join(questions)[:500]
                             + '。逐项判断：真正缺失的必要参数标为 unknown，未解决的冲突或结构问题填入带类型的 issues。'
                               '已给出具体值的估算、可选细节和复核建议移入 assumptions。'
                               '没有阻塞项时 questions 必须为空，并返回完整脚本供整表确认。')
    if missing or issues:
        questions = questions or [p['question'] or '请提供'+p['name'] for p in missing] + issues
    return {'parameters': parameters, 'issues': issues, 'advisories': advisories, 'missing': missing,
            'questions': list(dict.fromkeys(questions))[:3],
            'ready': not (missing or issues or questions)}

def review_generated_plan(plan):
    """Reject incomplete model replies before applying the stored-plan review gate."""
    if not isinstance(plan, dict):
        raise ValueError('模型未返回完整的建模方案')
    geometry = plan.get('geometry')
    if geometry is None and not isinstance(plan.get('script'), str):
        raise ValueError('模型未返回脚本字段')
    for key in ('questions', 'assumptions', 'dimensions'):
        notes = plan.get(key, [])
        if not isinstance(notes, list) or any(not isinstance(note, str) for note in notes):
            raise ValueError('模型返回的说明字段格式错误')

    measurement = plan.get('measurement')
    if not isinstance(measurement, dict) or not isinstance(measurement.get('parameters'), list):
        raise ValueError('模型未返回尺寸参数表')

    questions = [q.strip() for q in plan.get('questions', []) if q.strip() != DEFAULT_QUESTION]
    dimensions = review({**plan, 'questions': questions}, model_response=True)
    if geometry is not None:
        resolved = resolve_geometry(geometry, dimensions['parameters'], use_references=not dimensions['ready'])
        refinement = plan.get('refinement', '')
        if dimensions['ready']:
            plan['script'] = compile_geometry(resolved, dimensions['parameters'], refinement)
        else:
            if refinement:
                refinement_code(refinement, resolved['details'])
            plan['script'] = ''
    script = plan['script']
    if len(script) > 50000:
        raise ValueError('建模脚本超过 50000 字符')
    if dimensions['ready']:
        if not script.strip():
            raise ValueError('尺寸已齐全，但模型返回的脚本为空。请生成完整建模脚本供整表确认')
        plan['script'] = prepare_script(script)
        return dimensions

    generic = {DEFAULT_QUESTION, REQUIRED_PARAMETERS_ISSUE}
    notes = generic | set(dimensions['advisories']) | {note.strip() for note in plan.get('assumptions', [])}
    questions = [q for q in dimensions['questions'] if q not in notes]
    issues = [issue for issue in dimensions['issues'] if issue not in generic]
    if not (dimensions['missing'] or issues or questions):
        raise ValueError('模型未返回可用的尺寸参数表或具体的补充问题')
    dimensions['questions'] = (questions or issues or ['请提供'+p['name'] for p in dimensions['missing']])[:3]
    return dimensions


def dimension_value(value):
    """Compare scalar values independently of spacing and trailing zeroes."""
    match = re.fullmatch(r'([Øø⌀∅ΦφRr±]?)\s*([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*([^\s\d]*)', value)
    if not match:
        return value
    prefix, number, unit = match.groups()
    if prefix in ('Ø', 'ø', '⌀', '∅', 'Φ', 'φ'):
        prefix = 'Ø'
    units = {'毫米': 'mm', '厘米': 'cm', '米': 'm', '英寸': 'in', 'inch': 'in', '微米': 'μm', 'µm': 'μm', '度': '°'}
    return prefix.lower(), Decimal(number), units.get(unit.lower(), unit.lower())


def matches_card_values(confirmed, parameters):
    planned = {p['name']: p['value'] for p in parameters if p['value']}
    return confirmed.keys() == planned.keys() and all(
        dimension_value(value) == dimension_value(planned[name]) for name, value in confirmed.items()
    )


def card_confirmation(plan, values):
    parameters = review(plan)['parameters']
    names = {parameter['name'] for parameter in parameters}
    if not names or not isinstance(values, dict) or values.keys() != names:
        raise ValueError('尺寸清单已变化，请重新打开卡片')
    confirmed, descriptions = {}, []
    for parameter in parameters:
        name = parameter['name']
        value = values[name]
        if not isinstance(value, str) or len(value) > 300 or (parameter['required'] and not value.strip()):
            raise ValueError('请先补充有效的' + name)
        value = value.strip()
        if not value:
            continue
        confirmed[name] = value
        if value == parameter['value'] and parameter['source'] != 'unknown':
            source = {'user': '沿用用户提供值', 'drawing': '沿用图纸标注', 'estimate': '沿用估算值'}[parameter['source']]
        elif value == parameter['reference_value']:
            source = '采用估算参考值'
        else:
            source = '用户调整值'
        descriptions.append(f'{name}：{value}（{source}）')
    return confirmed, descriptions, parameters


def normalize_card_history(prompt):
    original, *changes = prompt.split(MODIFICATION_SEPARATOR)
    kept, newer_cards = [], []
    for change in reversed(changes):
        header, _, body = change.partition('\n')
        rows = [CARD_VALUE_LINE.fullmatch(line) for line in body.splitlines()]
        if header not in (CARD_REBUILD_HEADER, PREVIOUS_CARD_HEADER) or not rows or not all(rows):
            kept.append(change)
            continue
        values = {(row[1], dimension_value(row[2])) for row in rows}
        if any(values <= newer for newer in newer_cards):
            continue
        header = PREVIOUS_CARD_HEADER if newer_cards else CARD_REBUILD_HEADER
        newer_cards.append(values)
        kept.append(header+'\n'+body)
    return MODIFICATION_SEPARATOR.join([original, *reversed(kept)])


def approval_digest(plan, script):
    payload=[script, plan.get('measurement'),plan.get('assumptions',[]),plan.get('dimensions',[])]
    if plan.get('geometry') is not None:
        payload.append(plan['geometry'])
    return hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True).encode()).hexdigest()

def approved(plan, script):
    return bool(plan and plan.get('measurement_approval')==approval_digest(plan,script))

def rebuild_geometry_plan(plan, values):
    """Apply slider values to the structure displayed on the same card."""
    parameters = []
    for old in review(plan)['parameters']:
        value = values.get(old['name'], '')
        source = old['source']
        if not value:
            source = 'unknown'
        elif value != old['value'] or source == 'unknown':
            source = 'estimate' if value == old['reference_value'] else 'user'
        parameters.append({**old, 'value': value, 'source': source})
    revised = {
        **plan,
        'summary': '按确认的结构和尺寸重建',
        'dimensions': [f"{p['name']} {p['value']}" for p in parameters if p['value']],
        'measurement': {'parameters': parameters, 'issues': []},
    }
    revised['measurement_review'] = review_generated_plan(revised)
    if not revised['measurement_review']['ready']:
        raise ValueError('关键尺寸仍需补充，请检查卡片')
    revised['measurement']['parameters'] = revised['measurement_review']['parameters']
    revised['measurement_approval'] = approval_digest(revised, revised['script'])
    return revised


def generation_prompt(store, row):
    prompt = normalize_card_history(row['prompt'])
    compact = len(prompt) > 4000
    if compact:
        original, *changes = prompt.split(MODIFICATION_SEPARATOR)
        if len(changes) > 2:
            prompt = '早期修改已省略。\n' + MODIFICATION_SEPARATOR.join([original, *changes[-2:]])

    history, parent = [], row.get('parent')
    have_measurements = False
    for index in range(8):
        if not parent:
            break
        previous = store.job(parent)
        parent = previous.get('parent')
        plan = previous.get('plan') or {}
        measurement, questions = plan.get('measurement'), plan.get('questions', [])
        context = {'version': previous['version']}
        if not compact or (not have_measurements and (measurement or questions)):
            context.update(measurement=measurement, questions=questions)
            have_measurements = have_measurements or bool(measurement or questions)
        if not compact:
            reply = previous['prompt'].split(MODIFICATION_SEPARATOR)[-1]
            if reply.partition('\n')[0] not in (CARD_REBUILD_HEADER, PREVIOUS_CARD_HEADER):
                context['user_message'] = reply[-4000:]
        reply = plan.get('reply')
        if isinstance(reply, str) and (not compact or index < 2):
            context['assistant_reply'] = reply[:2000]
        if len(context) > 1:
            history.append(context)
        if compact and index >= 1 and have_measurements:
            break
    if history:
        prompt += ('\n此前的对话回复与尺寸记录（以最新用户消息为准）：\n'
                   + json.dumps(history[::-1], ensure_ascii=False))
    return prompt
