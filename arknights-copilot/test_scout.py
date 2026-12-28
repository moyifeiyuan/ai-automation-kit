"""Synthetic levels. No account, downloads or emulator required."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_scout as scout


def point(x, y=0):
    return {"row": y, "col": x}


def spawn(key="mob", **kw):
    return dict(key=key, actionType="SPAWN", count=3, routeIndex=0, **kw)


class ScoutTests(unittest.TestCase):
    def setUp(self):
        tiles = [dict(tileKey="tile_" + k, buildableType=b, passableMask=p) for k, b, p in [
            ("wall", "RANGED", "FLY_ONLY"), ("start", "NONE", "ALL"),
            ("road", "MELEE", "ALL"), ("end", "NONE", "ALL")]]
        grid = [[0, 0, 0, 0], [1, 2, 2, 3]]
        self.m = dict(code="TEST", stageId="test", levelId="test/level_a", width=4, height=2,
                      tiles=[[dict(tileKey=tiles[i]["tileKey"], buildableType=[2, 0, 1, 0][i])
                              for i in row] for row in grid])
        self.r = dict(startPosition=point(0), endPosition=point(3), motionMode="WALK", checkpoints=[])
        self.actions = [spawn()]
        self.l = dict(mapData=dict(tiles=tiles, map=grid), routes=[self.r],
                      waves=[dict(fragments=[dict(actions=self.actions)])])

    def run_map(self):
        return scout.analyze(self.m, self.l)

    def test_flip_and_unreferenced(self):
        self.l["routes"].append(dict(self.r, motionMode="FLY"))
        o = self.run_map()
        self.assertEqual(o["holds"], [((2, 1), 3)])
        self.assertIsNone(o["ranged"])

    def test_occupied_and_repeated_tile(self):
        self.r["checkpoints"] = [dict(type="MOVE", position=point(x)) for x in [2, 1]]
        self.l["predefines"] = dict(tokenInsts=[dict(position=point(2))])
        self.assertEqual(self.run_map()["holds"], [((1, 1), 3)])
        self.l["tilesDisallowToLocate"] = [point(1)]
        self.assertFalse(self.run_map()["holds"])

    def test_flight(self):
        self.r["motionMode"] = "FLY"
        # Leave a single central high tile. From a corner, two facings tie.
        self.l["predefines"] = dict(tokenInsts=[dict(position=point(x, 1)) for x in (0, 2, 3)])
        o = self.run_map()
        self.assertFalse(o["holds"])
        self.assertEqual(o["ranged"], ((1, 0), "↓"))

    def test_no_false_routes(self):
        self.r["checkpoints"] = [dict(type="DISAPPEAR")]
        self.assertFalse(self.run_map()["routes"])
        self.r["checkpoints"] = []
        self.l["mapData"]["tiles"][2]["passableMask"] = "FLY_ONLY"
        self.assertFalse(self.run_map()["routes"])

    def test_map_mismatch(self):
        self.l["mapData"]["tiles"][2]["buildableType"] = "RANGED"
        self.assertFalse(self.run_map()["waves"])

    def test_conditional_boss_and_special(self):
        self.actions.extend([spawn("boss"), spawn("friend", isUnharmfulAndAlwaysCountAsKilled=True),
                             spawn("maybe", hiddenGroup="x"), dict(actionType="DISPLAY_ENEMY_INFO")])
        o = scout.analyze(self.m, self.l, {"boss":dict(name="B", enemyLevel="BOSS",
                         abilityList=[dict(text="<$ba.cold>寒冷</>")])})
        self.assertEqual(o["holds"], [((2, 1), 3)])
        self.assertEqual(o["units"]["boss"]["skills"], ["寒冷"])
        self.assertTrue(o["units"]["friend"]["special"])
        self.assertEqual(sum(o["waves"][0].values()), 12)

    def test_cache_and_no_implicit_network(self):
        with TemporaryDirectory() as td, patch.object(scout, "fetch") as get:
            root = Path(td)
            d = root / "resource/Arknights-Tile-Pos"
            scout.save(d / "overview.json", {"a":dict(self.m, filename="test.json")})
            scout.save(d / "test.json", self.m)
            def load(online=False):
                return scout.load(root, root/"cache", " test ", online)
            self.assertFalse(load()["holds"])
            get.assert_not_called()
            get.side_effect = [self.l, {"enemyData":{"mob":{"name":"A"}}}]
            self.assertEqual(load(True)["units"]["mob"]["name"], "A")
            self.assertEqual(load()["holds"], [((2, 1), 3)])
            get.side_effect = [dict(self.l, mapData={"map":[]}), OSError()]
            self.assertTrue(load(True)["holds"])
            self.assertTrue(load()["holds"])
            scout.save(d / "overview.json", {"a":dict(self.m, name="A", stageId="other"),
                                            "b":dict(self.m, name="B", filename="test.json")})
            with self.assertRaisesRegex(ValueError, "other"):
                load(True)
            scout.save(d / "overview.json", {"a":dict(self.m, filename="../test.json")})
            with self.assertRaises(ValueError):
                load(True)
            self.assertEqual(get.call_count, 4)
