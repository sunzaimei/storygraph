"""Local demo UI: continuity report, story graph, script viewer, ask-the-agent.

    python server.py            # then open http://localhost:8765

Single-threaded on purpose: a Relate connection belongs to the thread that
opened it, so every request is served on the main thread.
"""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from storygraph.agent import make_agent
from storygraph.pipeline import build, write_outputs

ROOT = Path(__file__).parent
STATE: dict = {}


def load(data: Path, db: Path) -> None:
    if STATE.get("g"):
        STATE["g"].close()
    g, episodes, flags = build(data, db)
    report = write_outputs(ROOT / "out", g, episodes, flags, data / "ground_truth.json")
    STATE.update(g=g, flags=flags, report=report, agent=make_agent(g, flags), data=data, db=db)


def graph_payload() -> dict:
    g = STATE["g"]
    flagged = {s for f in STATE["flags"] for s in f["scenes"]}
    nodes, edges = [], []
    for r in g.query("MATCH (s:Scene) RETURN s.id AS id, s.episode AS ep, s.order AS o, s.place AS place, "
                     "s.slot AS slot, s.day AS day, s.flashback AS fb, s.continuous AS cont, s.file AS file"):
        nodes.append({"id": "S:" + r["id"], "kind": "scene", "label": r["id"], "ep": r["ep"], "idx": r["o"] % 100,
                      "flashback": r["fb"], "flagged": r["id"] in flagged, "file": r["file"],
                      "title": f"{r['id']} · {r['place']} · Day {r['day']} {r['slot'].lower()}"
                               + (" · flashback" if r["fb"] else "") + (" · continuous" if r["cont"] else "")})
    for r in g.query("MATCH (c:Character) OPTIONAL MATCH (a:Alias)-[:ALIAS_OF]->(c) "
                     "RETURN c.key AS key, c.unknown AS unknown, collect(a.text) AS aliases"):
        cjk = next((a for a in r["aliases"] if any("一" <= ch <= "鿿" for ch in a)), "")
        nodes.append({"id": "C:" + r["key"], "kind": "character", "label": r["key"] + (f"\n{cjk}" if cjk else ""),
                      "unknown": r["unknown"], "title": "Aliases: " + ", ".join(r["aliases"]) if r["aliases"]
                      else "Not in the character bible"})
    for r in g.query("MATCH (p:Prop) RETURN p.key AS key"):
        nodes.append({"id": "P:" + r["key"], "kind": "prop", "label": r["key"], "title": "Prop"})
    for r in g.query("MATCH (e:Event) RETURN e.key AS key"):
        nodes.append({"id": "E:" + r["key"], "kind": "event", "label": r["key"], "title": "Event"})
    for r in g.query("MATCH (a:Scene)-[:NEXT]->(b:Scene) RETURN a.id AS a, b.id AS b"):
        edges.append({"from": "S:" + r["a"], "to": "S:" + r["b"], "kind": "NEXT"})
    for r in g.query("MATCH (c:Character)-[r]->(s:Scene) RETURN DISTINCT c.key AS c, s.id AS s, type(r) AS t"):
        edges.append({"from": "C:" + r["c"], "to": "S:" + r["s"], "kind": r["t"]})
    for r in g.query("MATCH (p:Prop)-[r:SEEN_IN]->(s:Scene) RETURN p.key AS p, s.id AS s, r.destroyed AS d"):
        edges.append({"from": "P:" + r["p"], "to": "S:" + r["s"], "kind": "DESTROYED" if r["d"] else "SEEN_IN"})
    for r in g.query("MATCH (e:Event)-[:HAPPENS_IN]->(s:Scene) RETURN e.key AS e, s.id AS s"):
        edges.append({"from": "E:" + r["e"], "to": "S:" + r["s"], "kind": "HAPPENS_IN"})
    for r in g.query("MATCH (s:Scene)-[:CALLS_BACK]->(e:Event) RETURN e.key AS e, s.id AS s"):
        edges.append({"from": "S:" + r["s"], "to": "E:" + r["e"], "kind": "CALLS_BACK"})
    return {"nodes": nodes, "edges": edges}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # quiet
        pass

    def _send(self, body: bytes, ctype: str = "application/json", code: int = 200) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj) -> None:
        self._send(json.dumps(obj, default=str, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            return self._send((ROOT / "web" / "index.html").read_bytes(), "text/html; charset=utf-8")
        if u.path.startswith("/vendor/"):
            f = ROOT / "web" / "vendor" / Path(u.path).name
            return self._send(f.read_bytes(), "application/javascript") if f.exists() else self._send(b"", code=404)
        if u.path == "/api/state":
            return self._json({"stats": STATE["g"].stats(), "flags": STATE["flags"], "eval": STATE["report"],
                               "agent_mode": STATE["agent"].mode,
                               "incoming": sorted(p.name for p in (STATE["data"] / "incoming").glob("*.txt"))})
        if u.path == "/api/graph":
            return self._json(graph_payload())
        if u.path == "/api/episode":
            name = Path(parse_qs(u.query).get("file", [""])[0]).name
            lines = STATE["g"].files.get(name)
            return self._json({"file": name, "lines": lines} if lines else {"error": "unknown file"})
        self._send(b"not found", "text/plain", 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/api/ask":
            return self._json(STATE["agent"].ask(body.get("q", "")))
        if self.path == "/api/ingest":
            path = STATE["data"] / "incoming" / Path(body["file"]).name
            return self._json(STATE["agent"].tools.check_new_episode(str(path)))
        if self.path == "/api/reset":
            load(STATE["data"], STATE["db"])
            return self._json({"ok": True})
        self._send(b"not found", "text/plain", 404)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--data", default=str(ROOT / "data"))
    ap.add_argument("--db", default=str(ROOT / "data" / "story.rl"))
    args = ap.parse_args()
    load(Path(args.data), Path(args.db))
    print(f"StoryGraph demo on http://localhost:{args.port}  (agent: {STATE['agent'].mode})")
    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
