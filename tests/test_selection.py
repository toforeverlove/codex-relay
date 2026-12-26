"""User preference fragments only. Business content must remain opaque."""
from pathlib import Path
import importlib.util
import unittest
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / 'codex-relay/scripts/selection.py'
spec = importlib.util.spec_from_file_location('selection', path)
selection = importlib.util.module_from_spec(spec)
spec.loader.exec_module(selection)

ASTRA = 'gpt-6.3-astra'
ROWS = {
    ASTRA: dict(name='GPT-6.3 Astra', efforts=['medium', 'high', 'xhigh', 'max', 'ultra'], fast=True),
    'gpt-6.2-astra': dict(name='GPT-6.2-Astra', efforts=['high'], fast=True),
    'gpt-6.2-sol': dict(name='GPT-6.2-Sol', efforts=['medium'], fast=False),
}


class SelectionTests(unittest.TestCase):
    def resolve(self, pref, previous=None):
        with patch.object(selection, 'catalog', return_value=ROWS):
            return selection.resolve([], previous or {}, {}, pref, lambda: ASTRA)

    def test_phrases(self):
        for phrase in ['用 GPT-6.3 Astra，推理强度极致，开启 Fast 模式',
                       'GPT-6.3-Astra Ultra Fast', 'GPT 6.3 Astra，推理 Ultra，快速模式打开',
                       '使用 6.3 Astra，思考强度 ULTRA，Fast=on']:
            with self.subTest(phrase=phrase):
                self.assertEqual(self.resolve(phrase), dict(model=ASTRA, effort='ultra', fast='on'))
        self.assertEqual(self.resolve('只开 Fast'), {'fast':'on'})
        for phrase in ['关闭 Fast', 'Fast off', 'Fast 模式关掉', '不要打开快速模式', '不用Fast', 'fast=false']:
            self.assertEqual(self.resolve(phrase), {'fast':'off'})
        for phrase, expected in [('中等推理','medium'), ('推理强度高','high'), ('超高','xhigh'),
                                 ('最大','max'), ('极致','ultra')]:
            self.assertEqual(self.resolve(phrase), {'effort':expected})

    def test_fix_merges_without_overwriting_omitted_keys(self):
        previous = dict(model=ASTRA, effort='ultra', fast='on')
        self.assertEqual(self.resolve('推理改为中等，关闭 Fast', previous),
                         dict(model=ASTRA, effort='medium', fast='off'))
        self.assertEqual(previous['fast'], 'on')
        self.assertEqual(selection.resolve([], {}, {}), {})
        with self.assertRaises(ValueError):
            self.resolve('换成 GPT-6.2 Sol', previous)

    def test_no_guess_or_shell_expressions(self):
        for phrase in ['最高', '尽快完成', '使用 FastAPI', 'Astra', 'GPT-6.2', '开启Fast，关闭Fast',
                       'not fast', 'ultra high', 'gpt-6.3-astra && echo hi', '高或低', '不确定是否用Fast']:
            with self.subTest(phrase=phrase), self.assertRaises(ValueError):
                self.resolve(phrase)

    def test_unsupported_tier_or_effort(self):
        with self.assertRaises(ValueError):
            self.resolve('GPT-6.2 Sol 快速模式开启')
        with self.assertRaises(ValueError):
            self.resolve('GPT-6.2 Sol 强度极致')
        with self.assertRaises(ValueError):
            selection.resolve([], {}, {'fast':'on'}, preference='关闭Fast')


if __name__ == '__main__':
    unittest.main()
