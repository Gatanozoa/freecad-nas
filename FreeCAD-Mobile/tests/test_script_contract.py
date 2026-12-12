import bootstrap
import unittest

from mobile.script_contract import prepare_script


class ContractTests(unittest.TestCase):
    def test_final_solid_is_explicit(self):
        for source in ('plate = box(1, 2, 3)', '# result = box(1, 2, 3)', 'result == 1'):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, '最终实体'):
                prepare_script(source)

    def test_keeps_sculta_pipeline(self):
        script = 'units("mm")\nresult = box(10, 10, 5)\n  | cut(cyl(2, 7))\n'
        self.assertEqual(prepare_script(script), script)

    def test_limits_script_size(self):
        with self.assertRaises(ValueError):
            prepare_script('result = box(1, 2, 3)\n' + ' ' * 50000)
