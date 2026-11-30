"""The read-only MCP path: open the built store without rebuilding, query it,
and confirm the engine refuses writes."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.pop("ANTHROPIC_API_KEY", None)

import relate  # noqa: E402

from storygraph.graph import StoryMemory, run_checks  # noqa: E402
from storygraph.pipeline import build  # noqa: E402
from storygraph.script import Bible  # noqa: E402

DATA = ROOT / "data"


class McpReadOnlyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "t.rl"
        g, _, self.built_flags = build(DATA, self.db)  # build once
        g.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_open_readonly_matches_a_fresh_build(self):
        g = StoryMemory.open_readonly(Bible.load(DATA / "bible.txt"), self.db, data_dir=DATA)
        flags = run_checks(g)
        self.assertEqual(len(flags), len(self.built_flags))
        self.assertEqual({f["type"] for f in flags}, {f["type"] for f in self.built_flags})
        # evidence lines are quoted from disk, so read-only open still has text
        self.assertTrue(all(e["text"] for f in flags for e in f["evidence"]))
        g.close()

    def test_readonly_refuses_writes(self):
        conn = relate.connect(str(self.db), read_only=True)
        with self.assertRaises(Exception):
            conn.execute("CREATE (:Ghost {name: 'should not persist'})")
        conn.close()

    def test_mcp_server_builds_and_queries(self):
        import asyncio

        from mcp_server import build_server  # import here so a missing mcp dep skips cleanly
        server = build_server(self.db, DATA)

        tools = asyncio.run(server.list_tools())
        names = {t.name for t in tools}
        self.assertLessEqual({"schema", "run_cypher", "continuity_report",
                              "character_profile", "writer_brief", "explain_flag"}, names)

        def call(name, **args):
            res = asyncio.run(server.call_tool(name, args))
            # CallToolResult.content is a list of content blocks with .text
            parts = getattr(res, "content", res)
            text = "".join(getattr(b, "text", "") for b in parts) if isinstance(parts, list) else str(parts)
            return json.loads(text)

        ok = call("run_cypher", query="MATCH (c:Character) RETURN count(c) AS n")
        self.assertIn("rows", ok)
        bad = call("run_cypher", query="CREATE (:X)")
        self.assertIn("error", bad)
        report = call("continuity_report")
        self.assertEqual(len(report), 7)


if __name__ == "__main__":
    unittest.main()
