"""Apprentice challenge verification, including transitions and missed taps."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from module.exception import GameStuckError
from tasks.Mentorship import apprentice_souls as souls


class SoulsStartTests(unittest.TestCase):
    def run_start(self, frames, *, timeout=False):
        task, device = Mock(), Mock()
        task.I_OROCHI_FIRE.coord.return_value = (1200, 600)
        task.I_OROCHI_FIRE.match.side_effect = lambda f: f in ('floor', 'other', 'wrong_drop')
        task.I_PREPARE_HIGHLIGHT.match.side_effect = lambda f: f == 'prepared'
        task.is_in_real_battle.side_effect = lambda _: device.image == 'battle'
        task.battle_result_visible.side_effect = lambda: device.image == 'reward'
        clock = [0]
        def screenshot():
            device.image = frames[min(clock[0], len(frames)-1)]
            clock[0] += 1
        device.screenshot.side_effect = screenshot
        with patch.object(souls.time, 'monotonic', side_effect=lambda: clock[0]), \
                patch.object(souls.time, 'sleep'), \
                patch.object(souls, 'detect', side_effect=lambda f, kind: f in ('floor', 'wrong_drop')), \
                patch.object(souls, '_first_floor_preview', side_effect=lambda f: f == 'floor'):
            if timeout:
                with self.assertRaises(GameStuckError):
                    souls._start_souls_preparation(task, device)
                device.save_screenshot.assert_called_once()
            else:
                souls._start_souls_preparation(task, device)
        return device

    def test_missed_tap_retries_only_on_verified_floor(self):
        device = self.run_start(['floor'] * 6 + ['prepared'])
        self.assertEqual(device.click.call_count, 2)

    def test_persistent_floor_stops_after_three_taps(self):
        device = self.run_start(['floor'], timeout=True)
        self.assertEqual(device.click.call_count, 3)

    def test_unknown_page_does_not_retry_tap(self):
        for frame in ('unknown', 'other', 'wrong_drop'):
            with self.subTest(frame=frame):
                self.run_start([frame], timeout=True).click.assert_not_called()

    def test_preview_must_be_stable(self):
        self.run_start(['other', 'floor', 'wrong_drop', 'floor', 'unknown'], timeout=True).click.assert_not_called()

    def test_preparation_page_does_not_retry_challenge(self):
        self.run_start(['prepared']).click.assert_not_called()
        for frame in ('prepared', 'battle', 'reward'):
            with self.subTest(frame=frame):
                self.run_start(['floor', 'floor', 'loading', 'floor', 'floor', 'floor', frame]).click.assert_called_once()

    def test_disappearance_is_not_acknowledgement(self):
        self.run_start(['floor', 'floor', 'loading', 'floor'], timeout=True).click.assert_called_once()

    def test_drop_preview_rejects_conflicting_or_partial_results(self):
        with patch.object(souls, 'RuleOcr') as reader:
            for labels, expected in ((['掉落1-3星御魂'], True), (['掉落 1－3 星御魂'], True),
                                     (['掉落3-6星御魂'], False), (['掉落5-6星御魂'], False),
                                     (['掉落1-3星御魂', '掉落3-6星御魂'], False), ([], False)):
                reader.return_value.detect_and_ocr.return_value = [SimpleNamespace(ocr_text=s) for s in labels]
                self.assertEqual(souls._first_floor_preview(None), expected)


if __name__ == '__main__':
    unittest.main()
