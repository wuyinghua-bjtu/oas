import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import GameStuckError
from tasks.FindJade import WantedQuestsEx as routes


class SecretEntryTests(unittest.TestCase):
    def enter(self, ready_at, visible_until, expected=None):
        task = Mock()
        goto = object()
        clock = [0]
        clicks = []
        task.appear.side_effect = lambda rule: (
            clock[0] >= ready_at if rule is task.I_WQSE_FIRE else clock[0] < visible_until)
        task.click.side_effect = lambda target: clicks.append((clock[0], target))
        with patch.object(routes, 'monotonic', side_effect=lambda: clock[0]), \
                patch.object(routes, 'sleep', side_effect=lambda _: clock.__setitem__(0, clock[0] + 1)):
            if expected:
                with self.assertRaises(expected) as raised:
                    routes.open_sender_secret_route(task, goto)
                self.assertIs(type(raised.exception), expected)
            else:
                routes.open_sender_secret_route(task, goto)
        self.assertTrue(all(target is goto for _, target in clicks))
        return [second for second, _ in clicks]

    def test_slow_transition_stops_clicks_without_losing_the_floor(self):
        self.assertEqual(self.enter(9, 3), [0])
        self.assertEqual(self.enter(13, 12), [0, 4, 8])

    def test_only_a_still_visible_detail_is_an_entry_timeout(self):
        self.assertEqual(self.enter(99, 99, routes.SenderSecretEntryTimeout), [0, 4, 8])
        self.assertEqual(self.enter(99, 1, GameStuckError), [0])
        self.assertEqual(self.enter(99, 0, GameStuckError), [])

    def setUp(self):
        self.floor = '山兔大暴走·壹'
        self.other = '山兔大暴走·贰'
        self.event = dict(sender_tracked=True, excluded_routes=[
            dict(kind='探索', destination='第四章'),
            dict(kind='秘闻', destination=self.floor),
            dict(kind='秘闻', destination=self.other),
            dict(kind='挑战', destination='第七章')])
        self.card = dict(already_shared=True, sender_progress=[1, 2])
        self.report = Mock()
        self.report.matching_sender_cards.return_value = [self.card]

    def resume(self):
        return routes.resume_sender_exclusions(self.report, object(), [self.event], [self.card])

    def test_legacy_partial_progress_prefers_visible_secret_over_exploration(self):
        task = Mock()
        task.sender_excluded_routes = self.resume()
        self.assertEqual(task.sender_excluded_routes, {('挑战', '第七章')})
        task.config.model.wanted_quests.wanted_quests_config = SimpleNamespace(
            battle_priority='挑战 > 秘闻 > 探索', layer_limit=SimpleNamespace(value='柒'))
        buttons = [object() for _ in range(4)]
        with patch.object(routes, 'current_detail_goto_buttons', return_value=buttons), \
                patch.object(routes, 'RuleOcr') as reader:
            reader.return_value.ocr.side_effect = [
                '探索', '第四章(数量:1)', '御魂', '八岐大蛇·叁层(数量:1)',
                '秘闻', self.floor + '(数量:1)', '秘闻', self.other + '(数量:1)']
            found = routes.sender_routes(task, None, 0)
        self.assertEqual([row[1] for row in found], [self.floor, self.other, '第四章'])
        self.assertIs(found[0][3], buttons[2])

    def test_one_retry_per_floor_even_after_another_route_fails(self):
        routes.record_sender_exclusions(self.event, {('秘闻', self.floor)}, self.floor, True)
        routes.record_sender_exclusions(self.event, {('探索', '第四章')}, '第四章', False)
        self.assertEqual(self.resume(), {('秘闻', self.floor)})
        routes.record_sender_exclusions(self.event, {('秘闻', self.other)}, self.other, True)
        self.assertEqual(self.resume(), {('秘闻', self.floor), ('秘闻', self.other)})

    def test_unmatched_full_or_uncertain_card_does_not_restore_secret(self):
        for progress in ([2, 2], [0, 2], None):
            self.card['sender_progress'] = progress
            self.assertIn(('秘闻', self.floor), self.resume())
        self.card['sender_progress'] = [1, 2]
        self.report.matching_sender_cards.return_value = []
        self.assertIn(('秘闻', self.floor), self.resume())

    def test_known_timeout_can_retry_at_zero_but_no_progress_cannot(self):
        self.card['sender_progress'] = [0, 2]
        self.event['excluded_routes'] = []
        routes.record_sender_exclusions(self.event, {('秘闻', self.floor), ('秘闻', self.other)},
                                        self.floor, True)
        self.assertEqual(self.resume(), {('秘闻', self.other)})
