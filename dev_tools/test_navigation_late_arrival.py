import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_main, page_shikigami_records


class LateArrivalTests(unittest.TestCase):
    def test_observed_destination_is_not_closed_after_slow_transition(self):
        task = SimpleNamespace(ui_current=page_main,
            build_reverse_path_dict=Mock(return_value={page_main: [page_main, page_shikigami_records]}),
            ui_page_appear=Mock(return_value=True), try_close_unknown_page=Mock())
        def execute(path, timer):
            task.ui_current = page_shikigami_records
            return False
        task._execute_path = execute
        timeout, confirm, close = Mock(), Mock(), Mock()
        timeout.start.return_value = timeout
        confirm.start.return_value = confirm
        close.start.return_value = close
        timeout.reached.return_value = False
        with patch('tasks.GameUi.game_ui.Timer', side_effect=[timeout, confirm, close]):
            self.assertTrue(GameUi.ui_goto(task, page_shikigami_records))
        task.ui_page_appear.assert_called_once_with(page_shikigami_records, skip_first_screenshot=False)
        task.try_close_unknown_page.assert_not_called()
