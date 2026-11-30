"""Relate-backed story memory and continuity checks.

Schema
  (:Episode {number, title, file})-[:HAS_SCENE]->(:Scene {id, order, place, slot, day, flashback, continuous, file})
  (:Scene)-[:NEXT]->(:Scene)                         story order
  (:Alias {text})-[:ALIAS_OF]->(:Character {key, name, role, unknown, suggest})
  (:Character)-[:APPEARS_IN {line, as_name, via}]->(:Scene)
  (:Character)-[:WEARS {outfit, line}]->(:Scene)
  (:Character)-[:DIES_IN {line}]->(:Scene)
  (:Prop {key})-[:SEEN_IN {line, holder, destroyed}]->(:Scene)
  (:Event {key})-[:HAPPENS_IN {line}]->(:Scene)
  (:Scene)-[:CALLS_BACK {line}]->(:Event)

Every check in CHECKS is one Cypher query. None of these problems is visible
inside a single scene; they only exist across scenes and episodes.
"""
from __future__ import annotations

from pathlib import Path

import relate

from .script import Bible, Episode


class StoryMemory:
    def __init__(self, bible: Bible, path: str | Path = ":memory:"):
        self.bible = bible
        self.path = str(path)
        if self.path != ":memory:":
            p = Path(self.path)
            if p.exists():
                p.unlink()  # rebuilt from the scripts on each run
            p.parent.mkdir(parents=True, exist_ok=True)
        self.conn = relate.connect(self.path)
        self.files: dict[str, list[str]] = {}
        self.episodes: dict[int, Episode] = {}
        self._write_bible()

    @classmethod
    def open_readonly(cls, bible: Bible, path: str | Path, data_dir: Path | None = None) -> "StoryMemory":
        """Open an already-built ``.rl`` store without rebuilding it.

        Uses Relate's native read-only mode (ADR-0136): the store is loaded
        once and every write and checkpoint is refused by the engine. The
        script files are read from disk so that flag evidence can still quote
        the exact line, but the graph itself is never touched.
        """
        self = cls.__new__(cls)
        self.bible = bible
        self.path = str(path)
        if not Path(self.path).exists():
            raise FileNotFoundError(f"no Relate store at {self.path}; run `python run.py` to build it")
        self.conn = relate.connect(self.path, read_only=True)
        self.files = {}
        self.episodes = {}
        if data_dir is not None:
            for f in sorted((data_dir / "script").glob("*.txt")) + sorted((data_dir / "incoming").glob("*.txt")):
                self.files[f.name] = f.read_text(encoding="utf-8").splitlines()
        return self


    def _write_bible(self) -> None:
        chars = [{"key": c.name, "role": c.role} for c in self.bible.characters.values()]
        aliases = [{"text": a, "key": c.name} for c in self.bible.characters.values() for a in [c.name, *c.aliases]]
        self.conn.execute("UNWIND $rows AS r MERGE (c:Character {key: r.key}) "
                          "SET c.name = r.key, c.role = r.role, c.unknown = false", {"rows": chars})
        self.conn.execute("UNWIND $rows AS r MATCH (c:Character {key: r.key}) "
                          "MERGE (a:Alias {text: r.text}) MERGE (a)-[:ALIAS_OF]->(c)", {"rows": aliases})

    # ---------------------------------------------------------------- write
    def ingest(self, episodes: list[Episode]) -> None:
        scenes, appears, wears, dies, props, events, refs, unknown = [], [], [], [], [], [], [], {}
        for ep in episodes:
            self.files[ep.file] = ep.lines
            self.episodes[ep.number] = ep
            for s in ep.scenes:
                scenes.append({"id": s.id, "ep": ep.number, "title": ep.title, "file": ep.file, "order": s.order,
                               "place": s.place, "slot": s.slot, "day": s.day, "fb": s.flashback,
                               "cont": s.continuous, "line": s.line, "interior": s.interior})
                for it in s.items:
                    if it.kind in ("cast", "speaks", "outfit", "dies"):
                        key = self.bible.resolve(it.name)
                        if key is None:
                            key = it.name
                            unknown[key] = self.bible.suggest(it.name) or ""
                        if it.kind in ("cast", "speaks"):
                            appears.append({"key": key, "scene": s.id, "line": it.line, "as": it.name, "via": it.kind})
                        elif it.kind == "outfit":
                            wears.append({"key": key, "scene": s.id, "line": it.line, "outfit": it.value.lower()})
                        else:
                            dies.append({"key": key, "scene": s.id, "line": it.line})
                    elif it.kind == "prop":
                        holder = self.bible.resolve(it.value) or it.value
                        props.append({"key": it.name, "scene": s.id, "line": it.line, "holder": holder,
                                      "destroyed": it.destroyed})
                    elif it.kind == "event":
                        events.append({"key": it.name, "scene": s.id, "line": it.line})
                    elif it.kind == "ref":
                        refs.append({"key": it.name, "scene": s.id, "line": it.line})
        c = self.conn
        c.execute("UNWIND $rows AS r MERGE (e:Episode {number: r.ep}) SET e.title = r.title, e.file = r.file "
                  "MERGE (s:Scene {id: r.id}) SET s.order = r.order, s.place = r.place, s.slot = r.slot, s.day = r.day, "
                  "s.flashback = r.fb, s.continuous = r.cont, s.file = r.file, s.line = r.line, s.episode = r.ep, "
                  "s.interior = r.interior MERGE (e)-[:HAS_SCENE]->(s)", {"rows": scenes})
        c.execute("UNWIND $rows AS r MERGE (c:Character {key: r.key}) "
                  "ON CREATE SET c.name = r.key, c.unknown = true, c.suggest = r.suggest, c.role = 'not in bible'",
                  {"rows": [{"key": k, "suggest": v} for k, v in unknown.items()]})
        for rel, rows, props_ in (("APPEARS_IN", appears, "{line: r.line, as_name: r.as, via: r.via}"),
                                  ("WEARS", wears, "{line: r.line, outfit: r.outfit}"),
                                  ("DIES_IN", dies, "{line: r.line}")):
            c.execute(f"UNWIND $rows AS r MATCH (c:Character {{key: r.key}}), (s:Scene {{id: r.scene}}) "
                      f"CREATE (c)-[:{rel} {props_}]->(s)", {"rows": rows})
        c.execute("UNWIND $rows AS r MATCH (s:Scene {id: r.scene}) MERGE (p:Prop {key: r.key}) "
                  "CREATE (p)-[:SEEN_IN {line: r.line, holder: r.holder, destroyed: r.destroyed}]->(s)", {"rows": props})
        c.execute("UNWIND $rows AS r MATCH (s:Scene {id: r.scene}) MERGE (e:Event {key: r.key}) "
                  "CREATE (e)-[:HAPPENS_IN {line: r.line}]->(s)", {"rows": events})
        c.execute("UNWIND $rows AS r MATCH (s:Scene {id: r.scene}) MERGE (e:Event {key: r.key}) "
                  "CREATE (s)-[:CALLS_BACK {line: r.line}]->(e)", {"rows": refs})
        self._link_story_order()

    def _link_story_order(self) -> None:
        ids = self.query("MATCH (s:Scene) RETURN s.id AS id ORDER BY s.order")
        pairs = [{"a": a["id"], "b": b["id"]} for a, b in zip(ids, ids[1:])]
        self.conn.execute("UNWIND $rows AS r MATCH (a:Scene {id: r.a}), (b:Scene {id: r.b}) MERGE (a)-[:NEXT]->(b)",
                          {"rows": pairs})

    # ---------------------------------------------------------------- read
    def query(self, cypher: str, params: dict | None = None) -> list[dict]:
        return self.conn.execute(cypher, params or {}).data()

    def stats(self) -> dict:
        q = lambda s: self.query(s)[0]["n"]  # noqa: E731
        return {
            "episodes": q("MATCH (e:Episode) RETURN count(e) AS n"),
            "scenes": q("MATCH (s:Scene) RETURN count(s) AS n"),
            "characters": q("MATCH (c:Character) WHERE NOT c.unknown RETURN count(c) AS n"),
            "aliases_used": q("MATCH (c:Character)-[r:APPEARS_IN]->() WHERE r.as_name <> c.name "
                              "RETURN count(DISTINCT r.as_name) AS n"),
            "facts": q("MATCH ()-[r]->() RETURN count(r) AS n"),
        }

    def line_text(self, scene_id: str, line: int) -> tuple[str, str]:
        file = self.query("MATCH (s:Scene {id: $id}) RETURN s.file AS f", {"id": scene_id})[0]["f"]
        return file, self.files[file][line - 1].strip()

    def close(self) -> None:
        self.conn.close()


# --------------------------------------------------------------------- checks
# Each query returns: key, scenes (list of scene ids), detail, ev (list of {scene, line})
CHECKS: dict[str, dict] = {
    "dead_character": {
        "severity": 3, "why": "A character appears after their death scene (flashbacks are allowed).",
        "cypher": """
MATCH (c:Character)-[d:DIES_IN]->(ds:Scene), (c)-[a:APPEARS_IN]->(s:Scene)
WHERE s.order > ds.order AND NOT s.flashback
WITH c, ds, d, collect(DISTINCT s.id) AS later, collect({scene: s.id, line: a.line}) AS ev
RETURN c.name AS key, [ds.id] + later AS scenes, [{scene: ds.id, line: d.line}] + ev AS ev,
       c.name + ' dies in ' + ds.id + ' but appears again in ' + later[0] AS detail""",
    },
    "destroyed_prop": {
        "severity": 3, "why": "A prop is used after the scene where it was destroyed.",
        "cypher": """
MATCH (p:Prop)-[x:SEEN_IN {destroyed: true}]->(ds:Scene), (p)-[y:SEEN_IN]->(s:Scene)
WHERE s.order > ds.order AND NOT s.flashback
RETURN p.key AS key, [ds.id, s.id] AS scenes, [{scene: ds.id, line: x.line}, {scene: s.id, line: y.line}] AS ev,
       'The ' + p.key + ' is destroyed in ' + ds.id + ' but used in ' + s.id +
       CASE WHEN y.holder <> '' THEN ' by ' + y.holder ELSE '' END AS detail""",
    },
    "timeline_clash": {
        "severity": 3, "why": "A character is in two different places at the same time.",
        "cypher": """
MATCH (c:Character)-[a:APPEARS_IN]->(s1:Scene), (c)-[b:APPEARS_IN]->(s2:Scene)
WHERE s1.order < s2.order AND s1.day = s2.day AND s1.slot = s2.slot AND s1.place <> s2.place
  AND NOT s1.flashback AND NOT s2.flashback
WITH c, s1, s2, collect(DISTINCT {scene: s1.id, line: a.line}) + collect(DISTINCT {scene: s2.id, line: b.line}) AS ev
RETURN c.name + '|DAY ' + toString(s1.day) + ' ' + s1.slot AS key, [s1.id, s2.id] AS scenes, ev,
       c.name + ' is at the ' + s1.place + ' (' + s1.id + ') and the ' + s2.place + ' (' + s2.id + ') on Day ' +
       toString(s1.day) + ', ' + toLower(s1.slot) AS detail""",
    },
    "outfit_continuity": {
        "severity": 2, "why": "Outfit changes between two continuous scenes.",
        "cypher": """
MATCH (s1:Scene)-[:NEXT]->(s2:Scene {continuous: true}),
      (c:Character)-[w1:WEARS]->(s1), (c)-[w2:WEARS]->(s2)
WHERE w1.outfit <> w2.outfit
RETURN c.name + '|' + s2.id AS key, [s1.id, s2.id] AS scenes,
       [{scene: s1.id, line: w1.line}, {scene: s2.id, line: w2.line}] AS ev,
       c.name + ' wears ' + w1.outfit + ' in ' + s1.id + ' but ' + w2.outfit + ' in continuous ' + s2.id AS detail""",
    },
    "callback_before_event": {
        "severity": 2, "why": "A scene refers back to an event that has not happened yet.",
        "cypher": """
MATCH (s:Scene)-[r:CALLS_BACK]->(e:Event)-[h:HAPPENS_IN]->(es:Scene)
WHERE es.order > s.order AND NOT s.flashback
RETURN e.key AS key, [s.id, es.id] AS scenes, [{scene: s.id, line: r.line}, {scene: es.id, line: h.line}] AS ev,
       s.id + ' refers back to ' + e.key + ', which only happens in ' + es.id AS detail""",
    },
    "dangling_callback": {
        "severity": 1, "why": "A scene refers to an event that never happens in the story.",
        "cypher": """
MATCH (s:Scene)-[r:CALLS_BACK]->(e:Event)
WHERE NOT (e)-[:HAPPENS_IN]->()
RETURN e.key AS key, [s.id] AS scenes, [{scene: s.id, line: r.line}] AS ev,
       s.id + ' refers to ' + e.key + ', which never happens' AS detail""",
    },
    "unknown_character": {
        "severity": 1, "why": "A name that is not in the character bible: a typo creates a phantom character.",
        "cypher": """
MATCH (c:Character {unknown: true})-[a:APPEARS_IN]->(s:Scene)
RETURN c.name AS key, collect(DISTINCT s.id) AS scenes, collect({scene: s.id, line: a.line}) AS ev,
       '"' + c.name + '" is not in the character bible' +
       CASE WHEN c.suggest <> '' THEN ' (did you mean ' + c.suggest + '?)' ELSE '' END AS detail""",
    },
}


def run_checks(g: StoryMemory) -> list[dict]:
    flags = []
    for name, chk in CHECKS.items():
        for row in g.query(chk["cypher"]):
            seen, evidence = set(), []
            for e in sorted(row["ev"], key=lambda e: (e["scene"], e["line"])):
                if (e["scene"], e["line"]) in seen:
                    continue
                seen.add((e["scene"], e["line"]))
                file, text = g.line_text(e["scene"], e["line"])
                evidence.append({"scene": e["scene"], "file": file, "line": e["line"], "text": text})
            flags.append({"type": name, "severity": chk["severity"], "why": chk["why"], "key": row["key"],
                          "scenes": row["scenes"], "detail": row["detail"], "evidence": evidence,
                          "cypher": chk["cypher"].strip()})
    flags.sort(key=lambda f: (-f["severity"], f["scenes"][0]))
    for i, f in enumerate(flags, 1):
        f["id"] = i
    return flags
