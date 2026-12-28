"""离线回归测试。仅构造指令和计划，不接入模型或设备。"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_pilot as pilot


def verify(text, **fields):
    return pilot.verify_scope(text, None, pilot.parse(json.dumps(fields)))


class IntentChecks(unittest.TestCase):
    def test_no_retry(self):
        for hint in ("翻车就停", "不要重开", "只打一把", "只试一次", "不重试", "失败就收手"):
            with self.subTest(hint=hint), self.assertRaises(pilot.ai.AdvisorError):
                verify("17-10险地，" + hint, kind="route", start="17-10", retries=1)

    def test_chinese_caps(self):
        with self.assertRaises(pilot.ai.AdvisorError):
            verify("17-9险地最多花三十理智", kind="route", start="17-9", budget=90)
        for suffix in ("三局", "三把", "三次"):
            with self.subTest(suffix=suffix), self.assertRaises(pilot.ai.AdvisorError):
                verify("收菜，最多" + suffix, kind="daily", limit=40)

    def test_once_is_not_daily_or_immediate(self):
        for text in ("明早九点只做一次公招，别设每天", "明天早上九点只跑一次收菜", "今晚九点收菜"):
            for scheduled in (True, False):
                with self.subTest(text=text, scheduled=scheduled), self.assertRaises(pilot.ai.AdvisorError):
                    verify(text, kind="daily", tasks=["Recruit"], schedule=scheduled)

    def test_wrong_operator_or_level(self):
        for name, level in (("夜莺", 90), ("维什戴尔", 60)):
            with self.subTest(name=name), self.assertRaises(pilot.ai.AdvisorError):
                verify("计算维什戴尔精二九十级", kind="train", name=name, elite=2, level=level)

    def test_once_budget(self):
        for text in ("打一把17-10险地，别超过三十理智，翻车就停", "17-10险地就试一把，最多花30理智，不要重开"):
            plan = pilot.local_plan(text)
            self.assertEqual((plan["start"], plan["budget"], plan["retries"]), ("17-10", 30, 0))

    def test_no_fight(self):
        plan = pilot.local_plan("每天上午九点收菜，别刷图")
        self.assertTrue(plan["schedule"])
        self.assertNotIn("Fight", plan["tasks"])

    def test_training_name(self):
        plan = pilot.local_plan("帮我规划一下ew精二九十级，三技能专三")
        self.assertEqual((plan["name"], plan["level"], plan["skill"], plan["mastery"]), ("维什戴尔", 90, 3, 3))

    def test_number_boundaries(self):
        for text, expected in (("二十五", 25), ("两百", 200), ("一百零三", 103), ("四百七十二", 472)):
            self.assertEqual(pilot.numeric(text + "理智"), str(expected) + "理智")
        for text in ("一千理智", "一百二理智", "两三局"):
            with self.assertRaises(pilot.ai.AdvisorError):
                pilot.numeric(text)

    def test_no_schedule_from_time(self):
        with self.assertRaises(pilot.ai.AdvisorError):
            verify("每天晚上九点收菜", kind="daily", schedule=True)
        with self.assertRaises(pilot.ai.AdvisorError):
            verify("每天早上9:00收菜", kind="daily", schedule=False)

    def test_missing_scope(self):
        for text in ("17-10帮我过一下", "17-10和17-12的险地都帮我过了"):
            with self.assertRaises(pilot.ai.AdvisorError):
                verify(text, kind="route", start="17-10", end="17-12")

    def test_chapter_budget_and_stop(self):
        plan = pilot.local_plan("第十六章险地想走得稳点，理智卡在八十，失败就收手")
        self.assertEqual((plan["chapter"], plan["budget"], plan["retries"]), (16, 80, 0))
        self.assertEqual(verify("第十六章险地理智卡在八十，失败就收手", **plan), plan)

    def test_one_try_and_one_retry(self):
        plan = pilot.local_plan("17-13走险地，只有二十五点理智，最多试一次")
        self.assertEqual((plan["start"], plan["budget"], plan["retries"]), ("17-13", 25, 0))
        for phrase, retries in [("只重试一次", 1), ("只试一次", 0), ("最多试一次", 0)]:
            changed = pilot.local_plan(phrase, plan)
            self.assertEqual((changed["retries"], changed["budget"]), (retries, 25))
        self.assertEqual(plan["retries"], 0)

    def test_single_attempt_cannot_expand(self):
        for text in ("第十六章险地，最多试一次", "16-1到16-5险地，只打一把"):
            self.assertIsNone(pilot.local_plan(text))
        old = pilot.local_plan("16-1到16-5险地")
        self.assertIsNone(pilot.local_plan("只试一次", old))
        with self.assertRaises(pilot.ai.AdvisorError):
            pilot.verify_scope("16-1到16-5险地，只打一把", None, dict(old, retries=0))

    def test_growth_target_without_roster(self):
        for name, level in [("塔露拉", "七十"), ("白面鸮", "70")]:
            goal = pilot.local_plan(f"算下{name}升到精二{level}级需要的材料")
            self.assertEqual((goal["name"], goal["elite"], goal["level"]), (name, 2, 70))
            self.assertIsNone(goal["current"])

    def test_exercise_excludes_normal(self):
        text = "这把要演习，关卡是1-7，千万别打普通"
        goal = pilot.local_plan(text)
        self.assertEqual((goal["mode"], goal["stage"]), ("Exercise", "1-7"))
        self.assertEqual(verify(text, **goal), goal)
        for mode in ("Raid", "Normal"):
            with self.assertRaises(pilot.ai.AdvisorError):
                verify(text, **dict(goal, mode=mode))
        for msg in ("1-7别打普通", "1-7别打演习", "演习1-7，别打普通，先别打了"):
            with self.assertRaises(pilot.ai.AdvisorError):
                verify(msg, **goal)

    def test_double_json_fails_closed(self):
        answer = '{"kind":"ask","question":"打一局吗？"}{"kind":"route","start":"17-9"}'
        with self.assertRaises(pilot.ai.AdvisorError):
            pilot.parse(answer)

    def test_fixed_daily_window(self):
        for text in ("每天九点三十分收菜", "每天09:00和10:00收菜", "每天上午9点半刷图"):
            with self.assertRaises(pilot.ai.AdvisorError):
                verify(text, kind="daily", schedule=True)
        self.assertEqual(pilot.local_plan("明早九点只做一次公招")["kind"], "ask")

    def test_wrong_skill_and_invented_level(self):
        text = "算下银灰精二六十级，三技能专二"
        for extra in (dict(skill=2, mastery=2), dict(skill=3, mastery=3), dict(current=[1, 80, 7])):
            with self.assertRaises(pilot.ai.AdvisorError):
                verify(text, kind="train", name="银灰", elite=2, level=60, **extra)

    def test_daily_and_farm_limits(self):
        goal = pilot.local_plan("刷2-6，打四把就收工")
        self.assertEqual((goal["stage"], goal["limit"], goal["tasks"]), ("2-6", 4, ["Fight"]))
        target = pilot.local_plan("把糖攒到三十五个，最多刷六把")
        self.assertEqual((target["item"], target["count"], target["limit"]), ("糖", 35, 6))


if __name__ == "__main__":
    unittest.main()
