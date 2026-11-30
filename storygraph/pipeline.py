"""Build story memory from a bible and a folder of episode scripts; score and write outputs."""
from __future__ import annotations

import json
from pathlib import Path

from .graph import StoryMemory, run_checks
from .script import Bible, Episode, load_script


def build(data: Path, db_path: str | Path = ":memory:") -> tuple[StoryMemory, list[Episode], list[dict]]:
    g = StoryMemory(Bible.load(data / "bible.txt"), db_path)
    episodes = load_script(data / "script")
    g.ingest(episodes)
    return g, episodes, run_checks(g)


def per_scene_baseline(episodes: list[Episode], bible: Bible) -> list[dict]:
    """What a checker sees reading one scene at a time: a scene with a heading
    and cast is 'valid'. It cannot know who died earlier, what was worn in the
    previous scene, or which events already happened."""
    flags = []
    for ep in episodes:
        for s in ep.scenes:
            if not any(i.kind == "cast" for i in s.items):
                flags.append({"type": "missing_cast", "key": s.id})
    return flags


def score(flags: list[dict], truth: list[dict]) -> dict:
    found = {(f["type"], f["key"]) for f in flags}
    expected = {(t["type"], t["key"]) for t in truth}
    tp = found & expected
    return {"planted": len(expected), "flagged": len(found), "caught": len(tp),
            "recall": round(len(tp) / len(expected), 3) if expected else 1.0,
            "precision": round(len(tp) / len(found), 3) if found else 1.0,
            "by_type": {t: f"{len({k for k in expected if k[0] == t} & found)}/{len({k for k in expected if k[0] == t})}"
                        for t in sorted({t for t, _ in expected})},
            "missed": sorted(expected - found), "false_alarms": sorted(found - expected)}


def write_outputs(out: Path, g: StoryMemory, episodes: list[Episode], flags: list[dict], truth_path: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    (out / "continuity_report.json").write_text(json.dumps(flags, indent=2, ensure_ascii=False), encoding="utf-8")
    report = {"stats": g.stats()}
    if truth_path.exists():
        truth = json.loads(truth_path.read_text(encoding="utf-8"))
        report["story_memory"] = score(flags, truth)
        report["per_scene_baseline"] = score(per_scene_baseline(episodes, g.bible), truth)
    (out / "eval.json").write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return report
