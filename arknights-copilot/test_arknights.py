"""Run offline with python -I test_arknights.py."""

from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_firstclear as ark



def step(name):
    return 20002, {'taskchain': 'Copilot', 'details': {'task': name}}


DONE = (10002, {'taskchain': 'Copilot'})
STARS = step('Copilot@StageDrops-Stars-3')
LOST = step('FightMissionFailed')


class FirstClearTests(unittest.TestCase):
    def test_actual_stars_required(self):
        for seq, state in [
            ([DONE], 'unknown'), ([STARS], 'unknown'), ([STARS, DONE], 'won'),
            ([step('StageDrops-Stars-Adverse'), DONE], 'won'),
            ([step('EndOfAction'), DONE], 'unknown'),
            ([LOST, DONE], 'lost'), ([LOST, STARS, DONE], 'unknown'),
            ([(20000, {'what': 'CopilotFileReadError', 'taskid': 0})], 'error'),
            ([(2, {'what': 'Disconnect'}), DONE], 'error'),
            ([(20000, {'why': 'OperatorMissing'}), DONE], 'error'),
            ([(10004, {}), STARS, DONE], 'error'),
            ([(10000, {}), STARS, DONE], 'error'),
        ]:
            with self.subTest(seq=seq):
                self.assertEqual(ark.result(seq)[0], state)

    def test_navigate_limit(self):
        seq = [step('StageNavigationSlowlySwipeLeft')]
        self.assertTrue(ark.stuck(seq * 40))
        self.assertTrue(ark.stuck(seq, 95))
        self.assertFalse(ark.stuck(seq + [(20001, {'subtask': 'BattleFormationTask'})], 160))
        self.assertFalse(ark.stuck(seq + [(20003, {'what': 'CopilotAction'})], 160))

    def test_roster(self):
        a, b = {'name': 'A'}, {'name': 'B'}
        groups = [{'name': '1', 'opers': [a, b]}, {'name': '2', 'opers': [a]}]
        self.assertFalse(ark.evaluate({'groups': groups}, {'A': {}, 'B': {}})[0])
        self.assertEqual(len(ark.evaluate({'groups': groups}, {'A': {}})[0]), 1)
        for op in ({'skill': 3}, {'requirements': {'skill_level': 10}},
                   {'requirements': {'module': 2}}, {'requirements': {'elite': 1, 'level': 60}}):
            self.assertFalse(ark.usable({'elite': 1, 'level': 50}, op))

    def test_validation(self):
        for c in ({}, {'stage_name': 'x'}, {'stage_name': 'x', 'actions': []},
                  {'stage_name': 'z', 'actions': [{'type': 'SpeedUp'}]},
                  {'stage_name': 'x', 'actions': [{'type': 'Click'}]},
                  {'stage_name': 'x', 'actions': [{}]}):
            with self.assertRaises(ValueError):
                ark.validate(c, 'x')

    def test_inconsistent_group_requirements(self):
        op = {'name': '芬', 'skill': 1, 'requirements': {'elite': 0, 'skill_level': 7}}
        c = {'stage_name': 'main_01-07', 'actions': [{'type': 'SpeedUp'}],
             'groups': [{'name': '先锋', 'opers': [op]}]}
        with self.assertRaisesRegex(ValueError, '芬'):
            ark.validate(c, 'main_01-07')
        op['requirements']['elite'] = 1
        ark.validate(c, 'main_01-07')

    def test_incomplete_then_duplicate_then_valid(self):
        base = {'stage_name': 's', 'opers': [{'name': 'A'}]}
        good = dict(base, actions=[{'type': 'SpeedUp'}])
        cand = [({'id': i, 'rating': 1, 'hot': 1}, [], []) for i in range(4)]
        with tempfile.TemporaryDirectory() as tmp, patch.object(ark, 'WORK', Path(tmp)), \
             patch.object(ark, 'fetch_full', side_effect=[base, good, good, dict(good, stage_name='b')]), \
             patch.object(ark, 'log'):
            found = list(ark.plans('S', 's', cand, {'A': {}}))
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0][0]['id'], 1)
            self.assertFalse(found[0][3]['use_sanity_potion'])
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ['s_1.json'])

    def test_append_and_start(self):
        m = ark.Maa.__new__(ark.Maa)
        m.a, m.events, m.changed, m.offline = Mock(), [], threading.Event(), False
        m.a.append_task.return_value = 0
        with patch.object(m.changed, 'wait'):
            self.assertEqual(ark.result(m.run('Copilot', {}))[0], 'error')
        m.a.start.assert_not_called()
        m.a.append_task.return_value = 1
        m.offline = True
        self.assertEqual(m.run('Copilot', {})[0][1]['what'], 'Validated')
        m.a.start.assert_not_called()
        m.offline = False
        m.a.start.return_value = False
        self.assertEqual(ark.result(m.run('Copilot', {}))[0], 'error')
        m.a.stop.assert_called_once()

    def test_clear_retries_only_after_loss(self):
        plan = ({'id': 100, 'content': {'actions': []}}, [], [], {})
        with tempfile.TemporaryDirectory() as tmp, patch.object(ark, 'WORK', Path(tmp)), \
             patch.object(ark, 'load_box', return_value={}), patch.object(ark, 'log'), \
             patch.object(ark, 'pick', return_value=('s', [])), patch.object(ark, 'Maa') as core, \
             patch.object(ark, 'plans', return_value=[plan, plan]):
            for first, count in [([DONE], 1), ([(10000, {})], 1), ([LOST, DONE], 2)]:
                core.return_value.run.reset_mock()
                core.return_value.run.side_effect = [first, [STARS, DONE]]
                self.assertEqual(ark.clear('TEST', max_tries=2), count == 2)
                self.assertEqual(core.return_value.run.call_count, count)

    def test_keep_box_on_interrupted_scan(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ark, 'WORK', Path(tmp)), \
             patch.object(ark, 'BOX', Path(tmp)/'box.json'), patch.object(ark, 'log'), \
             patch.object(ark, 'Maa') as core:
            ark.BOX.write_text('old')
            core.return_value.run.return_value = [(20003, {'what': 'OperBoxInfo', 'details': {
                'done': False, 'own_opers': [{'name': 'A'}]}}), DONE]
            with self.assertRaises(RuntimeError):
                ark.scan_box()
            self.assertEqual(ark.BOX.read_text(), 'old')

if __name__ == '__main__':
    unittest.main()
