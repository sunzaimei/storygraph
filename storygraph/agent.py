"""Continuity agent with story memory.

Tools (all Cypher on Relate):
  character_profile(name)   aliases used, episodes, status, last seen, outfits, co-stars, open flags
  writer_brief()            the story state an AI or human writer needs before the next episode
  explain_flag(id)          why a flag fired, with script lines and the Cypher used
  review_summary()          what to fix first
  run_cypher(query)         read-only Cypher for anything else
  check_new_episode(path)   ingest a new episode, return the problems it introduces

ClaudeAgent runs a tool-use loop via the Anthropic Messages API when
ANTHROPIC_API_KEY is set. OfflineAgent routes questions to the same tools
with simple rules, so the demo and tests need no key.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path

from .graph import StoryMemory, run_checks
from .script import parse_episode

WRITE_WORDS = re.compile(r"\b(CREATE|MERGE|SET|DELETE|DETACH|REMOVE|DROP|LOAD|CALL)\b", re.I)


class Tools:
    def __init__(self, g: StoryMemory, flags: list[dict]):
        self.g, self.flags = g, flags
        self.trace: list[dict] = []

    def _q(self, cypher: str, params: dict | None = None) -> list[dict]:
        self.trace.append({"cypher": " ".join(cypher.split()), "params": params or {}})
        return self.g.query(cypher, params)

    def resolve(self, name: str) -> str | None:
        key = self.g.bible.resolve(name)
        if key:
            return key
        rows = self.g.query("MATCH (c:Character) RETURN c.key AS key")
        hit = [r["key"] for r in rows if r["key"].lower() == name.strip().lower()]
        return hit[0] if hit else None

    # ------------------------------------------------------------------ tools
    def character_profile(self, name: str) -> dict:
        key = self.resolve(name)
        if not key:
            return {"error": f"'{name}' is not a character in story memory"}
        p = {"k": key}
        base = self._q(
            "MATCH (c:Character {key: $k}) OPTIONAL MATCH (c)-[a:APPEARS_IN]->(s:Scene) "
            "RETURN c.role AS role, c.unknown AS unknown, collect(DISTINCT a.as_name) AS names_used, "
            "collect(DISTINCT s.episode) AS episodes, count(DISTINCT s) AS scenes", p)[0]
        status = self._q(
            "MATCH (c:Character {key: $k}) OPTIONAL MATCH (c)-[:DIES_IN]->(d:Scene) "
            "OPTIONAL MATCH (c)-[:APPEARS_IN]->(s:Scene) WHERE NOT s.flashback "
            "WITH d, s ORDER BY s.order DESC WITH d, collect(s)[0] AS last "
            "RETURN d.id AS died_in, last.id AS last_scene, last.place AS last_place, last.day AS last_day", p)[0]
        outfits = self._q("MATCH (:Character {key: $k})-[w:WEARS]->(s:Scene) "
                          "RETURN s.id AS scene, w.outfit AS outfit ORDER BY s.order", p)
        costars = self._q("MATCH (:Character {key: $k})-[:APPEARS_IN]->(s:Scene)<-[:APPEARS_IN]-(o:Character) "
                          "WHERE o.key <> $k RETURN o.name AS name, count(DISTINCT s) AS shared_scenes "
                          "ORDER BY shared_scenes DESC LIMIT 4", p)
        bible = self.g.bible.characters.get(key)
        open_flags = [{"id": f["id"], "type": f["type"], "detail": f["detail"]} for f in self.flags
                      if f["key"].split("|")[0] == key]
        return {"name": key, "bible_aliases": bible.aliases if bible else [], **base, **status,
                "outfits": outfits, "costars": costars, "open_flags": open_flags}

    def writer_brief(self) -> dict:
        chars = self._q(
            "MATCH (c:Character {unknown: false}) "
            "OPTIONAL MATCH (c)-[:APPEARS_IN]->(s:Scene) WHERE NOT s.flashback "
            "WITH c, s ORDER BY s.order DESC WITH c, collect(s)[0] AS last "
            "OPTIONAL MATCH (c)-[:DIES_IN]->(d:Scene) "
            "OPTIONAL MATCH (c)-[w:WEARS]->(ws:Scene) "
            "WITH c, last, d, w, ws ORDER BY ws.order DESC "
            "WITH c, last, d, collect(w.outfit)[0] AS outfit "
            "RETURN c.name AS name, d IS NOT NULL AS dead, d.id AS died_in, last.id AS last_scene, "
            "last.place AS place, last.day AS day, outfit ORDER BY name")
        props = self._q(
            "MATCH (p:Prop)-[r:SEEN_IN]->(s:Scene) WITH p, r, s ORDER BY s.order DESC "
            "WITH p, collect({scene: s.id, holder: r.holder, destroyed: r.destroyed}) AS seen "
            "RETURN p.key AS prop, [x IN seen WHERE x.destroyed | x.scene] AS destroyed_in, seen[0] AS latest")
        events = self._q("MATCH (e:Event)-[:HAPPENS_IN]->(s:Scene) RETURN e.key AS event, s.id AS scene ORDER BY s.order")
        last = self._q("MATCH (s:Scene) RETURN s.id AS id, s.day AS day ORDER BY s.order DESC LIMIT 1")
        return {"after_scene": last[0]["id"] if last else None, "story_day": last[0]["day"] if last else None,
                "characters": chars, "props": props, "events_you_can_call_back": events,
                "unresolved_flags": len(self.flags)}

    def explain_flag(self, flag_id: int) -> dict:
        for f in self.flags:
            if f["id"] == int(flag_id):
                self.trace.append({"cypher": " ".join(f["cypher"].split()), "params": {}})
                return {k: f[k] for k in ("id", "type", "why", "detail", "scenes", "evidence")}
        return {"error": f"no flag {flag_id}"}

    def review_summary(self) -> dict:
        return {"open_flags": len(self.flags), "stats": self.g.stats(),
                "top": [{"id": f["id"], "type": f["type"], "detail": f["detail"]} for f in self.flags[:5]]}

    def run_cypher(self, query: str) -> dict:
        if WRITE_WORDS.search(query):
            return {"error": "read-only: write clauses are not allowed from the agent"}
        try:
            return {"rows": self._q(query)[:50]}
        except Exception as e:  # report engine errors back to the model
            return {"error": str(e)}

    def check_new_episode(self, path: str) -> dict:
        before = {(f["type"], f["key"]) for f in self.flags}
        ep = parse_episode(Path(path))
        self.g.ingest([ep])
        self.flags[:] = run_checks(self.g)
        new = [f for f in self.flags if (f["type"], f["key"]) not in before]
        return {"episode": ep.number, "title": ep.title, "scenes": len(ep.scenes),
                "new_flags": [{"id": f["id"], "type": f["type"], "detail": f["detail"]} for f in new]}


def _spec(name, desc, props=None, req=None):
    return {"name": name, "description": desc,
            "input_schema": {"type": "object", "properties": props or {}, "required": req or []}}


TOOL_SPECS = [
    _spec("character_profile", "Everything story memory knows about a character (any alias works): names used, episodes, "
          "alive/dead, last seen, outfits, co-stars, open continuity flags.", {"name": {"type": "string"}}, ["name"]),
    _spec("writer_brief", "Story state before writing the next episode: who is alive and where, last outfits, prop states, "
          "events that can be called back to."),
    _spec("explain_flag", "Explain a continuity flag by id with the script lines and Cypher behind it.",
          {"flag_id": {"type": "integer"}}, ["flag_id"]),
    _spec("review_summary", "Graph stats and the highest-priority continuity flags."),
    _spec("run_cypher", "Read-only openCypher. Schema: (:Episode)-[:HAS_SCENE]->(:Scene {id,order,place,slot,day,flashback,"
          "continuous}); (:Scene)-[:NEXT]->(:Scene); (:Alias)-[:ALIAS_OF]->(:Character {key,name,role,unknown}); "
          "(:Character)-[:APPEARS_IN|WEARS|DIES_IN]->(:Scene); (:Prop)-[:SEEN_IN {holder,destroyed}]->(:Scene); "
          "(:Event)-[:HAPPENS_IN]->(:Scene); (:Scene)-[:CALLS_BACK]->(:Event).",
          {"query": {"type": "string"}}, ["query"]),
]
SYSTEM = ("You are the continuity editor for a serialised short drama (漫剧). Use the tools; never guess about the story. "
          "Cite scenes like [3.4]. Be brief and tell the writer exactly what to change.")


class ClaudeAgent:
    """Tool-use loop over the Anthropic Messages API (needs ANTHROPIC_API_KEY). Untested in CI."""
    mode = "claude"

    def __init__(self, tools: Tools, model: str | None = None):
        self.tools, self.key = tools, os.environ["ANTHROPIC_API_KEY"]
        self.model = model or os.environ.get("STORYGRAPH_MODEL", "claude-sonnet-5-5")

    def _call(self, messages: list) -> dict:
        body = json.dumps({"model": self.model, "max_tokens": 1200, "system": SYSTEM,
                           "tools": TOOL_SPECS, "messages": messages}).encode()
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
            "x-api-key": self.key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read())

    def ask(self, question: str) -> dict:
        self.tools.trace = []
        messages, calls = [{"role": "user", "content": question}], []
        for _ in range(6):
            resp = self._call(messages)
            messages.append({"role": "assistant", "content": resp["content"]})
            uses = [b for b in resp["content"] if b["type"] == "tool_use"]
            if not uses:
                return {"mode": self.mode, "answer": "".join(b.get("text", "") for b in resp["content"]),
                        "tool_calls": calls, "cypher": self.tools.trace}
            results = []
            for u in uses:
                out = getattr(self.tools, u["name"])(**u["input"])
                calls.append({"tool": u["name"], "input": u["input"]})
                results.append({"type": "tool_result", "tool_use_id": u["id"], "content": json.dumps(out, default=str)})
            messages.append({"role": "user", "content": results})
        return {"mode": self.mode, "answer": "Stopped after 6 tool rounds.", "tool_calls": calls, "cypher": self.tools.trace}


class OfflineAgent:
    """Rule-routed stand-in for the LLM: same tools, deterministic answers."""
    mode = "offline"

    def __init__(self, tools: Tools):
        self.tools = tools

    def ask(self, question: str) -> dict:
        t = self.tools
        t.trace = []
        q = question.strip()
        if q.upper().startswith("MATCH"):
            tool, out = "run_cypher", t.run_cypher(q)
            answer = json.dumps(out.get("rows", out), ensure_ascii=False, default=str)[:1500]
        elif m := re.search(r"flag\s*#?\s*(\d+)", q, re.I):
            tool, out = "explain_flag", t.explain_flag(int(m.group(1)))
            answer = self._explain(out)
        elif re.search(r"brief|next episode|before (i|we) write|story so far", q, re.I):
            tool, out = "writer_brief", t.writer_brief()
            answer = self._brief(out)
        elif re.search(r"review|fix first|priorit|summary", q, re.I):
            tool, out = "review_summary", t.review_summary()
            answer = "Fix these first:\n" + "\n".join(f"- #{f['id']} {f['type']}: {f['detail']}" for f in out["top"])
        else:
            name = re.sub(r"^(who is|who's|tell me about|what about|profile( of)?)\s+", "", q, flags=re.I).strip(" ?")
            tool, out = "character_profile", t.character_profile(name)
            answer = self._profile(out)
        return {"mode": self.mode, "answer": answer, "tool_calls": [{"tool": tool, "input": q}],
                "result": out, "cypher": t.trace}

    @staticmethod
    def _explain(f: dict) -> str:
        if "error" in f:
            return f["error"]
        lines = [f"Flag #{f['id']} ({f['type']}): {f['detail']}.", f"Why it matters: {f['why']}", "Script lines:"]
        lines += [f"- [{e['scene']}] {e['file']} line {e['line']}: {e['text']}" for e in f["evidence"][:6]]
        return "\n".join(lines)

    @staticmethod
    def _profile(p: dict) -> str:
        if "error" in p:
            return p["error"]
        if p["unknown"]:
            return f"'{p['name']}' is not in the character bible. Seen in {p['scenes']} scene(s); likely a typo."
        lines = [f"{p['name']} ({p['role']}): {p['scenes']} scenes across episodes {', '.join(map(str, sorted(p['episodes'])))}.",
                 f"Written as: {', '.join(p['names_used'])}"]
        lines.append(f"Status: dead since [{p['died_in']}]" if p["died_in"] else
                     f"Status: alive, last seen at the {p['last_place']} [{p['last_scene']}], Day {p['last_day']}")
        if p["outfits"]:
            lines.append("Outfits: " + " → ".join(f"{o['outfit']} [{o['scene']}]" for o in p["outfits"]))
        if p["costars"]:
            lines.append("Most scenes with: " + ", ".join(f"{c['name']} ({c['shared_scenes']})" for c in p["costars"][:3]))
        if p["open_flags"]:
            lines.append("Open flags: " + "; ".join(f"#{f['id']} {f['type']}" for f in p["open_flags"]))
        return "\n".join(lines)

    @staticmethod
    def _brief(b: dict) -> str:
        lines = [f"Story so far ends at [{b['after_scene']}], Day {b['story_day']}."]
        alive = [c for c in b["characters"] if not c["dead"]]
        dead = [c for c in b["characters"] if c["dead"]]
        lines.append("Alive, last seen: " + "; ".join(
            f"{c['name']} at the {c['place']} [{c['last_scene']}]" + (f" (last outfit: {c['outfit']})" if c["outfit"] else "")
            for c in alive))
        if dead:
            lines.append("Dead (flashbacks only): " + ", ".join(f"{c['name']} [{c['died_in']}]" for c in dead))
        for p in b["props"]:
            state = f"destroyed in [{p['destroyed_in'][0]}]" if p["destroyed_in"] else f"last with {p['latest']['holder']}"
            lines.append(f"Prop: {p['prop']}, {state}")
        lines.append("Can call back to: " + ", ".join(f"{e['event']} [{e['scene']}]" for e in b["events_you_can_call_back"]))
        if b["unresolved_flags"]:
            lines.append(f"Warning: {b['unresolved_flags']} continuity flags are still open in earlier episodes.")
        return "\n".join(lines)


def make_agent(g: StoryMemory, flags: list[dict]):
    tools = Tools(g, flags)
    return ClaudeAgent(tools) if os.environ.get("ANTHROPIC_API_KEY") else OfflineAgent(tools)
