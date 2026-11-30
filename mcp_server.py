"""StoryGraph MCP server — read-only continuity memory over Relate.

Exposes the committed story graph (`data/story.rl`) to any MCP client (Claude
Code, Claude Desktop, Cursor, …) so a coding or writing agent can query the
continuity memory on its own, before it drafts or renders the next episode.

The store is opened with Relate's native read-only mode (ADR-0136): the engine
refuses every write and checkpoint, so an agent can explore freely and cannot
corrupt the memory. The tools wrap the same Cypher the CLI and web UI use.

Run it:
    python mcp_server.py                       # stdio, over data/story.rl
    python mcp_server.py --db path/to/store.rl

Register it with Claude Code:
    claude mcp add storygraph -- python /abs/path/to/mcp_server.py
"""
from __future__ import annotations

import argparse
import json
import threading
from pathlib import Path

try:  # mcp >= 2.0 renamed FastMCP to MCPServer
    from mcp.server.mcpserver import MCPServer
except ModuleNotFoundError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer

from storygraph.agent import Tools
from storygraph.graph import StoryMemory, run_checks
from storygraph.script import Bible

ROOT = Path(__file__).resolve().parent

SCHEMA = (
    "(:Episode {number, title, file})-[:HAS_SCENE]->(:Scene {id, order, place, slot, day, flashback, continuous})\n"
    "(:Scene)-[:NEXT]->(:Scene)                                  story order\n"
    "(:Alias {text})-[:ALIAS_OF]->(:Character {key, name, role, unknown})\n"
    "(:Character)-[:APPEARS_IN {line, as_name} | :WEARS {outfit} | :DIES_IN]->(:Scene)\n"
    "(:Prop {key})-[:SEEN_IN {holder, destroyed}]->(:Scene)\n"
    "(:Event {key})-[:HAPPENS_IN]->(:Scene)      (:Scene)-[:CALLS_BACK]->(:Event)"
)


def build_server(db: Path, data: Path) -> "MCPServer":
    bible = Bible.load(data / "bible.txt")
    db, data = Path(db), Path(data)

    # Relate connections are thread-affine (DB-API threadsafety = 1), and the
    # MCP server dispatches each sync tool on a worker thread. So we open the
    # read-only store lazily, once per serving thread, and reuse it there.
    _local = threading.local()

    def get_tools() -> Tools:
        t = getattr(_local, "tools", None)
        if t is None:
            g = StoryMemory.open_readonly(bible, db, data_dir=data)
            t = _local.tools = Tools(g, run_checks(g))
        return t

    mcp = MCPServer("storygraph")

    @mcp.tool()
    def schema() -> str:
        """The Relate graph schema for the story's continuity memory.

        Read this first to learn the node labels, relationship types and
        properties available to run_cypher.
        """
        return SCHEMA

    @mcp.tool()
    def run_cypher(query: str) -> str:
        """Run read-only openCypher against the story graph.

        Write clauses are refused (the store is opened read-only in Relate and
        guarded here too). Returns up to 50 rows as JSON. Call schema() first.
        """
        return json.dumps(get_tools().run_cypher(query), ensure_ascii=False, default=str)

    @mcp.tool()
    def continuity_report() -> str:
        """Every continuity flag in the story, worst first.

        Each flag is one Cypher query over the graph that no single scene could
        answer: a dead character returning, a timeline clash, a destroyed prop
        reused, an outfit break, a callback before its event, a dangling
        callback, or an unknown name. Each flag cites the exact script lines.
        """
        return json.dumps(
            [{k: f[k] for k in ("id", "type", "severity", "detail", "scenes", "evidence")}
             for f in get_tools().flags],
            ensure_ascii=False, default=str)

    @mcp.tool()
    def character_profile(name: str) -> str:
        """Everything the memory knows about a character — any alias works.

        Names used, episodes, alive/dead, last seen, outfits, co-stars and the
        character's own open continuity flags.
        """
        return json.dumps(get_tools().character_profile(name), ensure_ascii=False, default=str)

    @mcp.tool()
    def writer_brief() -> str:
        """The story state to hand a writer (human or AI) before the next episode:
        who is alive and where, last outfits, prop states, and which events can
        be called back to. This is the memory an LLM needs as context to draft
        the next episode without creating a plot hole.
        """
        return json.dumps(get_tools().writer_brief(), ensure_ascii=False, default=str)

    @mcp.tool()
    def explain_flag(flag_id: int) -> str:
        """Explain one continuity flag by id: why it fired, the offending script
        lines, and the Cypher query behind it.
        """
        return json.dumps(get_tools().explain_flag(flag_id), ensure_ascii=False, default=str)

    return mcp


def main() -> None:
    ap = argparse.ArgumentParser(description="StoryGraph read-only MCP server over Relate")
    ap.add_argument("--db", default=str(ROOT / "data" / "story.rl"), help="Relate store (.rl file)")
    ap.add_argument("--data", default=str(ROOT / "data"), help="data folder (bible + scripts, for evidence lines)")
    args = ap.parse_args()
    server = build_server(Path(args.db), Path(args.data))
    server.run()  # stdio transport


if __name__ == "__main__":
    main()
