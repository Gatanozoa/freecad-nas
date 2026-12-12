"""Validate the queued script envelope. Sculta parses the DSL with filesystem access disabled."""
import re

RESULT = re.compile(r'(?:^|[;\n])[ \t]*result[ \t]*=(?!=)')


def validate(script):
    if not isinstance(script, str) or not script.strip() or len(script) > 50_000:
        raise ValueError('Sculta-Pipe script must contain 1–50000 characters')
    if not RESULT.search(script):
        raise ValueError('Assign the final Sculta-Pipe solid to result, e.g. result = box(60, 30, 5)')
