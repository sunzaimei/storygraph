"""Parse a character bible and episode scripts into scenes and mentions.

Script format (a lightweight breakdown format, one file per episode):

    EPISODE 3: The Engagement Party
    SCENE 3.4 | EXT. HARBOUR - NIGHT | DAY 4 | CONTINUOUS      (or FLASHBACK)
    CAST: Lin Xiaohong, Chen Yu
    OUTFIT: Lin Xiaohong - white blouse
    PROPS: jade bracelet (Lin Xiaohong)        or  jade bracelet [destroyed]
    EVENT: the engagement party                or  Old Zhou dies
    REF: the night at the harbour              (a callback to an earlier event)
    红姐: Dialogue lines are "Speaker: text"; aliases are fine.
    (Action lines are in parentheses.)

Free-form scripts can be converted into this format by Claude with
`llm_to_breakdown()` (optional, needs ANTHROPIC_API_KEY).
"""
from __future__ import annotations

import difflib
import json
import os
import re
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

KEYWORDS = {"CAST", "OUTFIT", "PROPS", "EVENT", "REF", "SCENE", "EPISODE"}
SCENE_RE = re.compile(r"^SCENE\s+(?P<id>\d+\.\d+)\s*\|\s*(?P<ie>INT|EXT)\.\s*(?P<place>.+?)\s*-\s*(?P<slot>[A-Z ]+?)\s*\|\s*DAY\s+(?P<day>\d+)(?P<flags>(?:\s*\|\s*[A-Z]+)*)\s*$")
EPISODE_RE = re.compile(r"^EPISODE\s+(?P<n>\d+):\s*(?P<title>.+)$")
PROP_RE = re.compile(r"^(?P<prop>[^\(\[]+?)\s*(?:\((?P<holder>[^)]+)\))?\s*(?P<destroyed>\[destroyed\])?$", re.I)
SPEECH_RE = re.compile(r"^(?P<who>[^:()]{1,40}):\s*(?P<text>.+)$")


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s一-鿿]", " ", s.lower())).strip()


@dataclass
class Character:
    name: str
    aliases: list[str]
    role: str


class Bible:
    def __init__(self, characters: list[Character]):
        self.characters = {c.name: c for c in characters}
        self.lookup: dict[str, str] = {}
        for c in characters:
            for n in [c.name, *c.aliases]:
                self.lookup[norm(n)] = c.name

    @classmethod
    def load(cls, path: Path) -> "Bible":
        chars = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            parts = [p.strip() for p in line.split("|")]
            aliases = parts[1].split(":", 1)[1] if len(parts) > 1 and ":" in parts[1] else ""
            chars.append(Character(parts[0], [a.strip() for a in aliases.split(",") if a.strip()],
                                   parts[2] if len(parts) > 2 else ""))
        return cls(chars)

    def resolve(self, name: str) -> str | None:
        return self.lookup.get(norm(name))

    def suggest(self, name: str) -> str | None:
        hit = difflib.get_close_matches(norm(name), list(self.lookup), n=1, cutoff=0.7)
        return self.lookup[hit[0]] if hit else None


@dataclass
class Item:
    kind: str         # cast | speaks | outfit | prop | event | dies | ref
    line: int
    name: str = ""    # character as written (cast/speaks/outfit/dies) or prop/event name
    value: str = ""   # dialogue text, outfit, prop holder
    destroyed: bool = False


@dataclass
class Scene:
    id: str
    episode: int
    order: int
    place: str
    interior: bool
    slot: str
    day: int
    flashback: bool
    continuous: bool
    file: str
    line: int
    items: list[Item] = field(default_factory=list)


@dataclass
class Episode:
    number: int
    title: str
    file: str
    lines: list[str]
    scenes: list[Scene]


def parse_episode(path: Path) -> Episode:
    lines = path.read_text(encoding="utf-8").splitlines()
    ep = Episode(0, path.stem, path.name, lines, [])
    cur: Scene | None = None
    for i, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line:
            continue
        if m := EPISODE_RE.match(line):
            ep.number, ep.title = int(m["n"]), m["title"]
            continue
        if m := SCENE_RE.match(line):
            flags = {f.strip() for f in m["flags"].split("|") if f.strip()}
            e, s = (int(x) for x in m["id"].split("."))
            cur = Scene(m["id"], e, e * 100 + s, m["place"].title(), m["ie"] == "INT", m["slot"].strip(),
                        int(m["day"]), "FLASHBACK" in flags, "CONTINUOUS" in flags, path.name, i)
            ep.scenes.append(cur)
            continue
        if cur is None or line.startswith("("):
            continue
        key, _, rest = line.partition(":")
        key, rest = key.strip(), rest.strip()
        if key == "CAST":
            cur.items += [Item("cast", i, n.strip()) for n in rest.split(",") if n.strip()]
        elif key == "OUTFIT":
            who, _, outfit = rest.partition(" - ")
            cur.items.append(Item("outfit", i, who.strip(), outfit.strip()))
        elif key == "PROPS":
            for p in rest.split(";"):
                if m := PROP_RE.match(p.strip()):
                    cur.items.append(Item("prop", i, m["prop"].strip().lower(), (m["holder"] or "").strip(),
                                          bool(m["destroyed"])))
        elif key == "EVENT":
            if m := re.match(r"^(?P<who>.+?)\s+dies$", rest, re.I):
                cur.items.append(Item("dies", i, m["who"].strip()))
            else:
                cur.items.append(Item("event", i, rest.lower()))
        elif key == "REF":
            cur.items.append(Item("ref", i, rest.lower()))
        elif key not in KEYWORDS and (m := SPEECH_RE.match(line)):
            cur.items.append(Item("speaks", i, m["who"].strip(), m["text"].strip()))
    return ep


def load_script(folder: Path) -> list[Episode]:
    return [parse_episode(p) for p in sorted(folder.glob("*.txt"))]


def llm_to_breakdown(free_text: str, model: str | None = None) -> str:
    """Ask Claude to convert a free-form script into the breakdown format above.
    Optional and untested in CI; the tests use the hand-written breakdown files."""
    prompt = ("Convert this script into the breakdown format below. Keep every line of dialogue. "
              "Use SCENE <ep>.<n> | INT./EXT. PLACE - TIME | DAY n [| CONTINUOUS|FLASHBACK], CAST:, OUTFIT:, "
              "PROPS: (holder) or [destroyed], EVENT:, REF:, 'Speaker: text', and (action) lines. "
              "Return only the converted script.\n\n" + (__doc__ or "") + "\n\nSCRIPT:\n" + free_text)
    body = json.dumps({"model": model or os.environ.get("STORYGRAPH_MODEL", "claude-sonnet-5-5"),
                       "max_tokens": 4000, "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
        "x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01",
        "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())["content"][0]["text"]
