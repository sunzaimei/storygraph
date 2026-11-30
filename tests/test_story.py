import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.pop("ANTHROPIC_API_KEY", None)  # tests use the deterministic path

from storygraph.agent import make_agent  # noqa: E402
from storygraph.pipeline import build, per_scene_baseline, score  # noqa: E402
from storygraph.script import parse_episode  # noqa: E402

DATA = ROOT / "data"
TRUTH = json.loads((DATA / "ground_truth.json").read_text(encoding="utf-8"))


class StoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.g, self.episodes, self.flags = build(DATA, Path(self.tmp.name) / "t.rl")

    def tearDown(self):
        self.g.close()
        self.tmp.cleanup()

    def test_catches_every_planted_error_without_false_alarms(self):
        s = score(self.flags, TRUTH)
        self.assertEqual(s["missed"], [])
        self.assertEqual(s["false_alarms"], [])

    def test_scene_by_scene_checking_misses_everything(self):
        self.assertEqual(score(per_scene_baseline(self.episodes, self.g.bible), TRUTH)["caught"], 0)

    def test_flashback_is_not_a_resurrection(self):
        dead = [f for f in self.flags if f["type"] == "dead_character"]
        self.assertEqual(len(dead), 1)
        self.assertNotIn("4.1", dead[0]["scenes"])

    def test_aliases_resolve_to_one_character(self):
        p = make_agent(self.g, self.flags).tools.character_profile("红姐")
        self.assertEqual(p["name"], "Lin Xiaohong")
        self.assertTrue({"红姐", "Red Lady", "Hong-jie"} <= set(p["names_used"]))
        self.assertFalse([f for f in self.flags if f["type"] == "unknown_character" and f["key"] != "Chen Yo"])

    def test_every_flag_points_to_script_lines(self):
        for f in self.flags:
            self.assertTrue(f["evidence"])
            for e in f["evidence"]:
                lines = (DATA / "script" / e["file"]).read_text(encoding="utf-8").splitlines()
                self.assertEqual(lines[e["line"] - 1].strip(), e["text"])

    def test_writer_brief_knows_story_state(self):
        b = make_agent(self.g, self.flags).tools.writer_brief()
        dead = {c["name"] for c in b["characters"] if c["dead"]}
        self.assertEqual(dead, {"Old Zhou"})
        self.assertEqual(b["props"][0]["destroyed_in"], ["4.2"])

    def test_agent_refuses_writes(self):
        self.assertIn("error", make_agent(self.g, self.flags).tools.run_cypher("MATCH (n) DETACH DELETE n"))

    def test_new_episode_is_checked_on_arrival(self):
        out = make_agent(self.g, self.flags).tools.check_new_episode(str(DATA / "incoming" / "ep06.txt"))
        self.assertEqual([f["type"] for f in out["new_flags"]], ["timeline_clash"])
        self.assertIn("Madam Su", out["new_flags"][0]["detail"])

    def test_parser_reads_scene_flags(self):
        ep = parse_episode(DATA / "script" / "ep04.txt")
        self.assertTrue(ep.scenes[0].flashback)
        self.assertEqual(ep.number, 4)


if __name__ == "__main__":
    unittest.main()
