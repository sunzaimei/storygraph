# StoryGraph – Plot-Hole Radar

**Continuity memory for 漫剧 (short drama) scripts, built on [Relate](https://relatedb.ai).**

Serialised short dramas are written fast, often by several writers and increasingly with AI help, one scene at a time. Plot holes live *between* scenes: a character who died in episode 3 speaks in episode 4, someone is in two places on the same evening, a prop that shattered turns up again, and a name typo quietly creates a phantom character.

StoryGraph reads the character bible and every episode into a Relate graph of characters (with all their aliases: 红姐 = Red Lady = Lin Xiaohong), scenes in story order, outfits, props and events. Each continuity rule is one Cypher query over that memory. A continuity agent answers questions from the same graph, and before each new episode it hands the writer, human or AI, a **brief**: who is alive, where everyone is, what can be called back to.

On the bundled synthetic drama (5 episodes, 20 scenes, 7 planted errors plus decoys), StoryGraph catches **7/7 with 0 false alarms**. Checking scene by scene catches **0/7**.

![StoryGraph demo](docs/screenshot.png)

## Demo

**Video (~1.5 min):** [`docs/demo/storygraph-demo-draft.mp4`](docs/demo/storygraph-demo-draft.mp4)

Stills, in order:

| | |
|---|---|
| ![Title](docs/demo/01-title.png) | ![Continuity report](docs/demo/02-continuity-report.png) |
| ![Results](docs/demo/03-results.png) | ![Dead-character flag](docs/demo/04-dead-character-flag.png) |
| ![Writer brief](docs/demo/05-writer-brief.png) | ![How it works](docs/demo/06-how-it-works.png) |

## Quick start (about 2 minutes)

Python 3.10+ on macOS, Linux or Windows.

```bash
git clone https://github.com/sunzaimei/storygraph.git && cd storygraph
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt                        # just relate-db
python run.py                                          # rebuilds data/story.rl, prints the continuity report + eval
python server.py                                       # UI at http://localhost:8765
```

No API key is needed. With `ANTHROPIC_API_KEY` set, the continuity agent becomes a Claude tool-use loop over the same graph tools (see [AI usage](#ai-usage)). Judges bring their own key; none is committed.

```bash
python run.py --ask "红姐"                          # any alias resolves to one character
python run.py --ask "brief me for the next episode"
python run.py --ask "explain flag 2"
python run.py --ingest data/incoming/ep06.txt      # a new episode, checked on arrival
python -m unittest discover -s tests               # 9 tests
```

## How it works

```mermaid
flowchart LR
  B[Character bible<br/>names + aliases] --> G
  S[Episode scripts] --> P[Parser<br/>scenes, cast, outfits,<br/>props, events, callbacks]
  P --> G[(Relate story memory<br/>.rl file)]
  G --> C[Continuity checks<br/>one Cypher query each]
  C --> R[Continuity report<br/>with script lines]
  G --> A[Continuity agent<br/>tools = Cypher]
  A --> W[Writer brief<br/>before next episode]
  N[New episode] --> G
```

**Graph schema in Relate**

```
(:Episode)-[:HAS_SCENE]->(:Scene {id, order, place, slot, day, flashback, continuous})
(:Scene)-[:NEXT]->(:Scene)                                  story order
(:Alias {text})-[:ALIAS_OF]->(:Character {key, role, unknown})
(:Character)-[:APPEARS_IN {line, as_name} | WEARS {outfit} | DIES_IN]->(:Scene)
(:Prop)-[:SEEN_IN {holder, destroyed}]->(:Scene)
(:Event)-[:HAPPENS_IN]->(:Scene)      (:Scene)-[:CALLS_BACK]->(:Event)
```

**Continuity checks** ([`storygraph/graph.py`](storygraph/graph.py))

| Check | What memory sees that a single scene can't |
|---|---|
| `dead_character` | A character appears after their `DIES_IN` scene. Flashbacks are allowed |
| `timeline_clash` | The same character in two places on the same day and time slot |
| `destroyed_prop` | A prop `SEEN_IN` a scene after it was destroyed |
| `outfit_continuity` | The outfit changes across a `NEXT` edge into a continuous scene |
| `callback_before_event` | A scene `CALLS_BACK` to an event that only happens later |
| `dangling_callback` | A callback to an event that never happens |
| `unknown_character` | A name not in the bible, with a "did you mean" suggestion |

## How it uses Relate

**Mode: single file** — the persistent store is [`data/story.rl`](data/story.rl), committed to this repo (53 nodes, 149 relationships).

A story's memory belongs with the story. Like a SQLite file sitting next to the scripts, a single `.rl` file can be versioned with the episodes, copied between writers, and opened with no server. `relate.connect("data/story.rl")` gives the continuity checks and the agent openCypher in-process. That's fast enough to rebuild and re-check the whole series every time an episode is saved.

- `python run.py` rebuilds `data/story.rl` from `data/bible.txt` and `data/script/*.txt`, then runs the checks against it.
- `python server.py` serves the UI from the same file. "Episode 6 arrives" writes the new episode into it.
- The tests use `":memory:"` mode, so they never touch the committed store.
- To explore the committed graph directly: `python -c "import relate; c = relate.connect('data/story.rl'); print(c.execute('MATCH (c:Character)-[:DIES_IN]->(s) RETURN c.name, s.id').data())"`

**Memory for AI writers:** `writer_brief()` turns the graph into the context an LLM needs before drafting the next episode. Once the episode is written, `check_new_episode()` verifies it against the same memory. That closes the loop: memory feeds the writer, and the checker verifies what comes back.

## Script format

One `.txt` file per episode, in a lightweight breakdown format (see [`data/script`](data/script)):

```
SCENE 3.4 | EXT. HARBOUR - NIGHT | DAY 4 | CONTINUOUS
CAST: Lin Xiaohong, Chen Yu
OUTFIT: Lin Xiaohong - white blouse
PROPS: jade bracelet (Lin Xiaohong)
EVENT: Old Zhou dies          REF: the night at the harbour
红姐: Dialogue lines are "Speaker: text"; any alias works.
```

`storygraph.script.llm_to_breakdown()` can ask Claude to convert a free-form script into this format (optional).

## AI usage

- **In the product:** with `ANTHROPIC_API_KEY` set, Claude runs the continuity agent as a tool-use loop over read-only Cypher tools; write clauses are rejected. Claude can also convert free-form scripts with `llm_to_breakdown()`. Without a key, a rule-routed agent uses the same tools; the tests and demo video use that mode.
- **In development:** built with help from Claude (Anthropic) as a coding assistant.

## Data

"The Jade Bracelet" (玉镯) is a synthetic drama written for this demo; all characters and events are invented. `data/ground_truth.json` lists the 7 planted errors. The script also contains decoys that must *not* be flagged: a flashback featuring a dead character, alias spellings, and a correct callback.

## Limitations and next steps

- Time is modelled as day + time slot. Next: travel time between places.
- Character knowledge ("how does she know that?") needs a `KNOWS` relation per scene.
- Store writer accept/dismiss decisions in the graph, so memory learns which rules a show bends on purpose.

## License

MIT. See [LICENSE](LICENSE). Relate is Apache-2.0. vis-network (vendored in `web/vendor`) is Apache-2.0/MIT.
