import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from module.config.config_model import ConfigModel


class GuiArgumentTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.path = root / 'config' / 'offline.json'
        self.path.parent.mkdir()
        cwd = patch.object(Path, 'cwd', return_value=root)
        cwd.start()
        self.addCleanup(cwd.stop)

    def write(self, data):
        self.path.write_text(json.dumps(data), encoding='utf8')

    def read(self):
        return json.loads(self.path.read_text(encoding='utf8'))

    def test_stale_gui_does_not_undo_worker_or_another_edit(self):
        self.write({'eye_awakening': {'eye_account_1': {'character': 'old'}}})
        first, second = ConfigModel('offline'), ConfigModel('offline')
        latest = {'running_task': 'EyeAwakening', 'unknown_task': {'progress': 42},
                  'eye_awakening': {'eye_account_1': {'character': 'old', 'extension': 1},
                                    'scheduler': {'next_run': '2030-01-01 00:00:00'}}}
        self.write(latest)
        self.assertTrue(first.script_set_arg('EyeAwakening', 'eye_account_1', 'character', 'new'))
        self.assertTrue(second.script_set_arg('EyeAwakening', 'eye_account_1', 'svr', 'false'))
        latest['eye_awakening']['eye_account_1'].update(character='new', svr='false')
        self.assertEqual(self.read(), latest)

    def test_sparse_flattened_recipient_order_does_not_edit_another_character(self):
        data = {'find_jade': {'invite_info_list_1': {'name': ''},
                              'invite_info_list_2': {'name': 'second', 'server': 'one'}}}
        self.write(data)
        model = ConfigModel('offline')
        self.assertEqual(model.find_jade.invite_info_list[0].name, 'second')
        self.assertTrue(model.script_set_arg('FindJade', 'invite_info_list_1', 'name', 'two'))
        data['find_jade']['invite_info_list_2']['name'] = 'two'
        self.assertEqual(self.read(), data)

    def test_legacy_list_and_invalid_indices(self):
        data = {'find_jade': {'sup_account_list': [{'character': 'first', 'svr': 'one'}]}}
        self.write(data)
        model = ConfigModel('offline')
        for group in ('sup_account_list_0', 'sup_account_list_2', 'wrong_sup_account_list_1'):
            self.assertFalse(model.script_set_arg('FindJade', group, 'svr', 'new'))
        self.assertEqual(self.read(), data)
        self.assertTrue(model.script_set_arg('FindJade', 'sup_account_list_1', 'svr', 'new'))
        data['find_jade']['sup_account_list'][0]['svr'] = 'new'
        self.assertEqual(self.read(), data)

    def test_failed_write_keeps_old_value(self):
        self.write({'eye_awakening': {'eye_account_1': {'character': 'old'}}})
        model = ConfigModel('offline')
        with patch.object(ConfigModel, 'write_json', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                model.script_set_arg('EyeAwakening', 'eye_account_1', 'character', 'new')
        self.assertEqual(model.eye_awakening.eye_account_1.character, 'old')
        self.assertEqual(self.read()['eye_awakening']['eye_account_1']['character'], 'old')
