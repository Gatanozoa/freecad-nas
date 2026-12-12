"""Check the explicit output convention before submitting Sculta-Pipe."""
import re

RESULT = re.compile(r'(?:^|[;\n])[ \t]*result[ \t]*=(?!=)')


def prepare_script(script):
    if not isinstance(script, str) or not script.strip() or len(script) > 50_000:
        raise ValueError('Sculta-Pipe 脚本需包含 1～50000 个字符')
    if not RESULT.search(script):
        raise ValueError('请用 result = … 指定 Sculta-Pipe 的最终实体')
    return script
