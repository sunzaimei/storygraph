# Devpost submission draft: StoryGraph

*Edit freely before pasting into Devpost. This mirrors the fields on the Devpost
submission form — paste each section into the matching box.*

**Project name:** StoryGraph – Plot-Hole Radar

**Elevator pitch:** Continuity memory for AI-written short dramas: Relate tracks every character, place and prop across episodes, so an agent catches plot holes before you render.

## Inspiration
I make 漫剧, short serialised dramas with 3D characters. Episodes get written quickly, one scene at a time, often with AI help, and the mistakes that hurt most only exist across scenes: a character who died two episodes ago walks back in, someone is in two places at once, a shattered jade bracelet reappears on a wrist. A writer or an LLM looking at the current scene can't see any of that. It needs memory.

## What it does
StoryGraph loads a character bible and every episode script into a Relate graph: characters with all their aliases (红姐 = Red Lady = Lin Xiaohong), scenes in story order, outfits, props, events and callbacks.

Seven continuity rules, each a single Cypher query, produce a continuity report. Every flag points to the exact script lines behind it:

- **Dead character returns:** appears after their death scene (flashbacks are allowed)
- **Timeline clash:** the same character in two places at the same time
- **Destroyed prop reused:** a prop seen after the scene where it was destroyed
- **Outfit continuity:** the outfit changes inside a continuous scene
- **Callback before event:** a reference to something that hasn't happened yet
- **Dangling callback:** a reference to something that never happens
- **Unknown character:** a name typo that would create a phantom character, with "did you mean…?"

A continuity agent answers questions such as "who is 红姐?" or "explain flag 2" by querying the graph, and shows the Cypher it ran. Before the next episode, it writes a **brief** for the writer, human or AI: who is alive, where everyone was last seen, what they last wore, which props still exist, and which events can be called back to. When a new episode arrives, it's checked against memory immediately.

The same story memory is exposed to any coding agent over **MCP**: a Claude Code or Cursor agent drafting episode 6 can ask the graph *"who is alive and where?"* before it writes, and *"did I just contradict anything?"* after — the model-context side of the same loop.

On a synthetic 5-episode drama with 7 planted errors and several decoys (a flashback, alias spellings in two languages, a valid callback), StoryGraph catches 7/7 with zero false alarms. Checking scene by scene catches 0/7.

## How we built it
- **Relate** (`relate-db`) as embedded story memory: one `.rl` file, openCypher run in-process, no server
- Graph schema: `Character`, `Alias`, `Scene`, `Episode`, `Prop`, `Event` nodes linked by `APPEARS_IN`, `WEARS`, `DIES_IN`, `SEEN_IN`, `HAPPENS_IN`, `CALLS_BACK`, `ALIAS_OF` and `NEXT` (story order)
- Seven continuity checks written as Cypher: `DIES_IN` vs later `APPEARS_IN`, same-slot different-place, `NEXT` + `CONTINUOUS` outfit diffs, destroyed `SEEN_IN`, `CALLS_BACK` ordering and dangling callbacks, and unknown names with "did you mean"
- A parser for a lightweight script breakdown format, plus an optional Claude converter for free-form scripts
- Continuity agent: a Claude tool-use loop over read-only Cypher tools (write clauses are rejected), with a deterministic offline mode so it runs without an API key
- **MCP server** (`mcp_server.py`): the same read-only Cypher tools exposed over the Model Context Protocol, opening the committed store with Relate's native read-only mode (`relate.connect(..., read_only=True)`, ADR-0136) so the engine refuses every write and checkpoint
- Local web UI: a story-timeline graph (vis-network), a script viewer with highlighted evidence lines, and agent chat
- 12 unit tests, including a scored evaluation against the planted-error ground truth and the read-only MCP path

## Challenges we ran into
- **False alarms kill trust.** A continuity tool that cries wolf gets ignored, so flashbacks, aliases in English and Chinese, and valid callbacks all had to stay quiet. Resolving aliases in the graph before running the checks was the key.
- **Keeping rules readable.** I kept every continuity rule to one Cypher query, so a writer (or judge) can read exactly why something was flagged.
- **Time in stories isn't linear.** Flashbacks and "continuous" scenes needed explicit flags in the graph so story order and in-world time don't get mixed up.
- **Serving the graph safely to an agent.** The MCP server runs tools on worker threads and Relate connections are thread-affine, so the read-only store is opened per serving thread; writes are refused by the engine itself, not just a guard.

## Accomplishments that we're proud of
- 7/7 planted continuity errors caught with zero false alarms, versus 0/7 for scene-by-scene checking
- Every flag is explainable: script file, line number, and the Cypher behind it
- The writer brief turns graph memory into usable context for an AI writer — over MCP, agents reach it themselves
- It runs fully locally, with `pip install relate-db` as the only runtime dependency (plus the `mcp` SDK for the agent server)

## What we learned
- Graph memory fits stories naturally: characters, places and props are entities, and continuity is relationships over time
- Relate makes a graph as easy to embed as SQLite. Re-checking a whole series on every save is instant.
- Giving an agent read-only Cypher tools — in-process or over MCP — keeps it grounded: it answers from the story's memory instead of guessing

## What's next
- Write → check → revise loop: the agent drafts the next episode from the brief, StoryGraph checks it, and the agent fixes flagged lines before you render
- More serialised fiction: web novels, comics and game quests, anything that can be broken into scenes
- `KNOWS` relations to catch "how does she know that?" errors, and travel time between places
- Learn from writers' dismissals, since some shows break rules on purpose

## Built with
relate-db, Cypher, MCP (Model Context Protocol), Python, Claude (Anthropic API), vis-network, Playwright

## AI tools used (required statement)
Claude (Anthropic) runs the optional continuity agent and script converter when `ANTHROPIC_API_KEY` is set, and any MCP client (Claude Code, Cursor, …) can query the story graph through the read-only MCP server. Judges supply their own key; offline mode needs none. Claude was also used as a coding assistant to build the project.

**Links:** GitHub https://github.com/sunzaimei/storygraph (topic: `relate`) · Video https://www.youtube.com/watch?v=vUPI0IyLPEo
