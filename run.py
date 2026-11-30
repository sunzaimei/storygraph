"""StoryGraph command line.

    python run.py                                  # rebuild data/story.rl, print continuity report + eval
    python run.py --ask "红姐"                      # character profile (any alias works)
    python run.py --ask "brief me for the next episode"
    python run.py --ask "explain flag 2"
    python run.py --ingest data/incoming/ep06.txt  # check a new episode against memory
    python run.py --data path/to/your/project      # needs bible.txt and script/*.txt
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from storygraph.agent import make_agent
from storygraph.pipeline import build, write_outputs

ROOT = Path(__file__).parent


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "data"))
    ap.add_argument("--db", default=str(ROOT / "data" / "story.rl"), help="Relate store (.rl file)")
    ap.add_argument("--out", default=str(ROOT / "out"))
    ap.add_argument("--ask", action="append", default=[])
    ap.add_argument("--ingest", help="add one new episode and show the problems it introduces")
    args = ap.parse_args()

    data = Path(args.data)
    g, episodes, flags = build(data, args.db)
    report = write_outputs(Path(args.out), g, episodes, flags, data / "ground_truth.json")
    s = report["stats"]
    print(f"Story memory (Relate, {args.db}): {s['episodes']} episodes, {s['scenes']} scenes, "
          f"{s['characters']} characters, {s['aliases_used']} aliases resolved, {s['facts']} facts\n")
    print(f"CONTINUITY REPORT - {len(flags)} flags")
    for f in flags:
        print(f"  #{f['id']} [{f['type']}] {f['detail']}")
    if "story_memory" in report:
        m, b = report["story_memory"], report["per_scene_baseline"]
        print(f"\nCaught {m['caught']}/{m['planted']} planted errors (precision {m['precision']}); "
              f"scene-by-scene checking caught {b['caught']}/{b['planted']}.")

    agent = make_agent(g, flags)
    if args.ingest:
        print(f"\nNEW EPISODE {args.ingest}")
        print(json.dumps(agent.tools.check_new_episode(args.ingest), indent=2, ensure_ascii=False))
    for q in args.ask:
        r = agent.ask(q)
        print(f"\nQ: {q}  [{r['mode']} agent, {len(r['cypher'])} Cypher queries]\n{r['answer']}")
    g.close()


if __name__ == "__main__":
    main()
