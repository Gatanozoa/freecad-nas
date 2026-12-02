"""Explicit Chat Completions adapter; never guesses vision support from model name."""
import json
from pathlib import Path
from mobile.measurement import review_generated_plan
import httpx
from urllib.parse import urlsplit

def normalize_base_url(value):
    if not isinstance(value,str): raise ValueError('请填写 API 地址')
    value=value.strip().rstrip('/')
    parsed=urlsplit(value)
    if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError('API 地址需以 http:// 或 https:// 开头，且不能包含口令或查询参数')
    if parsed.path.endswith('/chat/completions'):
        value=value[:-len('/chat/completions')]
    elif parsed.path.endswith(('/responses','/messages')):
        raise ValueError('当前支持 Chat Completions 协议，请填写其基础地址或完整 /chat/completions 地址')
    return value

def endpoint_url(config):
    return normalize_base_url(config['url'])+'/chat/completions'

def provider_error(status):
    return {401:'Key 无效或已过期',403:'服务商拒绝访问，请检查 Key 权限',404:'接口路径或模型名不存在，请检查 API 地址和模型名',429:'触发额度或速率限制，请查看服务商账户'}.get(status,'请检查服务商状态及模型输入能力')

SYSTEM = '''你是协助用户把想法变成机械零件的设计助手。根据用户最新一条消息及此前对话，选择一种回复类型，只返回一个 JSON 对象。

讨论时返回 {"response_type":"discussion","reply":"给用户的中文回复"}。当用户打招呼、问原因、比较方案、讨论可行性，或还没有确定用途与结构时，直接回应。结合场景给出方案、取舍或一个关键问题，帮助用户决定下一步。若需要测量才能选方案，说明量哪里、怎么量。讨论阶段不输出尺寸确认表或脚本。即使此前已有尺寸表，单独问原因或比较方案时也继续讨论。

当用途和结构已明确，且用户希望制作、修改或对话已收敛到可建模的方案时，返回 response_type 为 "dimensions" 的对象。使用已有信息给出具体建议尺寸供用户整表确认。已经给齐尺寸或允许估算的简单需求可以直接给卡片。不可估算的关键配合尺寸才需要追问。用户已在卡片上确认尺寸并要求建模时，继续输出建模方案并采用确认值。

建模方案字段为 summary（中文方案概述）、assumptions（假设字符串数组）、dimensions（关键尺寸说明字符串数组）、questions（必须补充的问题字符串数组）、measurement（按下方尺寸规则填写）、script（完整 FreeCAD Python 代码）。
可额外提供 draft 描述草模，把几何字段映射到 measurement.parameters 中已有参数的精确名称。例如 {"shape":"box","dimensions":{"length":"板长","width":"板宽","height":"板厚","hole_diameter":"中心孔径"}}。支持 box（length、width、height，可选中心贯通的 hole_diameter）、wedge（length、width、front_height、back_height）、cylinder（diameter、height，可选 top_diameter、同轴贯通的 hole_diameter）、sphere（diameter）。直径字段可绑定明确以半径命名的参数。只有确定这些参数确实构成该形状时才给 draft。

以下尺寸和脚本规则适用于建模方案。长度单位毫米。优先保持原脚本，只修改用户要求的部分。不输出思维链。手办和有机角色精雕应说明服务的限制。
有足够信息时 questions 为空。允许 import FreeCAD as App, Part, Mesh, MeshPart, Draft, math。
禁止GUI、文件IO、网络、子进程、导入其他模块、自行导出、openDocument。
必须创建文档，result为最终含有效正体积实体Shape的文档对象，doc.recompute()。
采用明确的参数变量，注释关键结构和假设。修改后仍输出可以从头执行的完整脚本。
必须遵循这个输出模板（其中shape替换为实际完成所有切孔等操作的最终几何体）：
doc = App.newDocument("Model")
shape = Part.makeBox(10, 10, 5)
result = doc.addObject("Part::Feature", "Result")
result.Shape = shape
doc.recompute()
result 必须在模块顶层赋值，不是JSON字段，不是仅存在于函数内部的局部变量。
如果用函数组织建模，函数应返回最终文档对象，并在模块顶层调用 result = build_model()。
不能将 result 设为 None、字典、文件名、函数或Document本身；不要只给其他变量赋值后遗漏result。'''

MEASUREMENT_RULES = (Path(__file__).parent/'rules/measurement.md').read_text(encoding='utf-8')
DEFAULT_MAX_TOKENS = 32768


class ModelOutputError(ValueError):
    def __init__(self, message, usage):
        super().__init__(message)
        self.usage = usage


def review_response(plan):
    if not isinstance(plan, dict):
        raise ValueError('模型未返回完整回复')
    response_type = plan.get('response_type', 'dimensions')
    if response_type == 'discussion':
        reply = plan.get('reply')
        if not isinstance(reply, str) or not reply.strip() or len(reply) > 4000:
            raise ValueError('模型未返回可用的讨论回复，请在 reply 中简短回答用户')
        return None
    if response_type != 'dimensions':
        raise ValueError('请选择 discussion 或 dimensions 回复类型')
    return review_generated_plan(plan)


async def generate(config, prompt, images=(), base=None, feedback=None):
    content = [{'type':'text','text':prompt}]
    content += [{'type':'image_url','image_url':{'url':image}} for image in images]
    messages = [{'role':'system','content':SYSTEM+'\n'+MEASUREMENT_RULES}]
    if base:
        messages.append({'role':'user','content':'上一版完整脚本：\n' + base})
    messages.append({'role':'user','content':content if images else prompt})
    if feedback:
        messages.append({'role':'user','content':'按以下反馈修订上次结果，保留用户要求：\n'+feedback})
    payload = {'model': config['model'], 'messages': messages,
               'max_tokens': config.get('max_tokens') or DEFAULT_MAX_TOKENS}
    if config.get('reasoning_effort'):
        payload['reasoning_effort'] = config['reasoning_effort']
    async with httpx.AsyncClient(timeout=httpx.Timeout(180, connect=15), follow_redirects=False) as client:
        response = await client.post(endpoint_url(config),
            headers={'Authorization':'Bearer '+config['key']},
            json=payload)
        if not response.is_success:
            raise ValueError(f'模型服务返回 HTTP {response.status_code}：'+provider_error(response.status_code))

    usage = {'finish_reason': None}
    try:
        body = response.json()
    except ValueError as exc:
        raise ModelOutputError('模型服务未返回有效的 JSON 响应', usage) from exc
    raw_usage = body.get('usage') if isinstance(body, dict) else None
    if isinstance(raw_usage, dict):
        usage.update(raw_usage)
    choice = None
    try:
        choice = body['choices'][0]
    except (IndexError, KeyError, TypeError):
        pass
    if not isinstance(choice, dict):
        raise ModelOutputError('模型服务未返回生成结果', {**usage, 'finish_reason': None})
    usage['finish_reason'] = choice.get('finish_reason')
    if usage['finish_reason'] == 'length':
        raise ModelOutputError('模型输出被截断（finish_reason=length），请缩短方案或提高输出上限', usage)
    message = choice.get('message')
    content = message.get('content') if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise ModelOutputError('模型未返回文本结果', usage)
    start, end = content.find('{'), content.rfind('}')
    try:
        plan = json.loads(content[start:end+1])
    except ValueError as exc:
        raise ModelOutputError('模型未返回完整的回复 JSON', usage) from exc
    try:
        dimensions = review_response(plan)
    except (TypeError, ValueError) as exc:
        raise ModelOutputError(str(exc), usage) from exc
    if dimensions is None:
        return {'response_type':'discussion', 'reply':plan['reply'].strip()}, usage
    for key in ('measurement_approval','measurement_confirmed_at','measurement_review','card_values'):
        plan.pop(key,None)
    plan['questions'] = dimensions['questions']
    return plan, usage

async def probe(config, vision=False):
    from PIL import Image
    from io import BytesIO
    import base64
    text = '只回复 OK'
    if vision:
        image = Image.new('RGB',(96,96),'white')
        from PIL import ImageDraw
        ImageDraw.Draw(image).rectangle((24,24,72,72),fill='red')
        buf = BytesIO(); image.save(buf,format='PNG')
        text = [{'type':'text','text':'请用中文描述图中的形状和颜色。'}, {'type':'image_url','image_url':{'url':'data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode()}}]
    async with httpx.AsyncClient(timeout=60, follow_redirects=False) as client:
        r = await client.post(endpoint_url(config),headers={'Authorization':'Bearer '+config['key']},json={'model':config['model'],'messages':[{'role':'user','content':text}]})
        if not r.is_success:
            raise ValueError(f'测试失败：HTTP {r.status_code}：'+provider_error(r.status_code))
        answer = r.json()['choices'][0]['message']['content']
    return {'answer':str(answer)[:800], 'note':'请人工核对是否识别出红色方形。接受图片不代表能准确识别图纸。' if vision else '文字请求已返回。'}
