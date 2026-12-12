import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cad_service.engine import evaluate


class ScultaInvocationTests(unittest.TestCase):
    def test_cli_evaluates_stdin_without_filesystem_imports(self):
        program = 'result = box(2, 3, 4)'
        observation = {'ok': True, 'parts': {'result': {'size': [2, 3, 4]}}}
        completed = SimpleNamespace(stdout=json.dumps(observation), stderr='', returncode=0)
        with patch('cad_service.engine.subprocess.run', return_value=completed) as run:
            self.assertEqual(evaluate(program, Path('/artifacts/model.stl')), {'size': [2, 3, 4]})
        arguments, = run.call_args.args
        self.assertIn('--strict', arguments)
        self.assertIn('--no-fs', arguments)
        self.assertEqual(arguments[-1], '-')
        self.assertEqual(run.call_args.kwargs['input'], program)
