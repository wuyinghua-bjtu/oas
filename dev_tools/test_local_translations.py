import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from module.server.i18n import I18n


class LocalTranslationTests(unittest.TestCase):
    def test_missing_or_stale_client_cache_uses_local_labels_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'cache.json'
            with patch.object(I18n, 'file_zh_cn', path):
                self.assertEqual(I18n.trans_zh_cn('Tower300'), '爬塔300')
                self.assertFalse(path.exists())
                path.write_text('{}', encoding='utf8')
                self.assertEqual(I18n.trans_zh_cn('Tower300'), '爬塔300')
                self.assertEqual(path.read_text(encoding='utf8'), '{}')

    def test_refresh_preserves_local_tasks_and_explicit_client_choices(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'cache.json'
            with patch.object(I18n, 'file_zh_cn', path):
                I18n.save_zh_cn({'Hunt': '自定义'})
                data = json.loads(path.read_text(encoding='utf8'))
                self.assertEqual(data['Tower300'], '爬塔300')
                self.assertEqual(data['Hunt'], '自定义')
                self.assertEqual(I18n.trans_zh_cn('Hunt'), '自定义')
