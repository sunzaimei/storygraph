# Devpost submission draft: StoryGraph

*Edit freely before pasting into Devpost. Fill in the [brackets].*

**Project name:** StoryGraph – Plot-Hole Radar

**Elevator pitch:** Continuity memory for AI-written short dramas: Relate tracks every character, place and prop across episodes, so an agent catches plot holes before you render.

## Inspiration
I make 漫剧, short serialised dramas with 3D characters. Episodes get written quickly, one scene at a time, often with AI help, and the mistakes that hurt most only exist across scenes: a character who died two episodes ago walks back in, someone is in two places at once, a shattered jade bracelet reappears on a wrist. A writer or an LLM looking at the current scene can't see any of that. It needs memory.

## What it does
StoryGraph loads a character bible and every episode script into a Relate graph: characters with all their aliases (红姐 = Red Lady = Lin Xiaohong), scenes in story order, outfits, props, events and callbacks. Seven continuity rules, each a single Cypher query, produce a continuity report. Every flag points to the exact script lines behind it.

A continuity agent answers questions such as "who is 红姐?" or "explain flag 2" by querying the graph, and shows its Cypher. Before the next episode, it writes a **brief** for the writer, human or AI: who is alive, where everyone was last seen, what they last wore, which props still exist, and which events can be called back to. When the new episode arrives, it is checked against memory immediately.

On a synthetic 5-episode drama with 7 planted errors and several decoys (a flashback, alias spellings, a valid callback), StoryGraph catches 7/7 with no false alarms. Scene-by-scene checking catches 0/7.

## How we built it
- **Relate** (`relate-db`) as embedded story memory in a single `.rl` file, queried with openCypher in-process
- Parser for a lightweight script breakdown format, plus an optional Claude converter for free-form scripts
- Seven continuity checks written as Cypher: `DIES_IN` vs later `APPEARS_IN`, same-slot different-place, `NEXT` + `CONTINUOUS` outfit diffs, destroyed `SEEN_IN`, `CALLS_BACK` ordering and dangling callbacks, and unknown names with "did you mean"
- Continuity agent: Claude tool-use loop over read-only Cypher tools, with a deterministic offline mode
- Local UI: story-timeline graph (vis-network), script viewer and agent chat; demo recorded with Playwright

## Challenges
- Avoiding false alarms that would make writers ignore the tool: flashbacks, aliases in two languages, and valid callbacks all had to stay quiet
- Keeping each rule small enough to read. A continuity rule that fits in one Cypher query is one a writer can trust

## What's next
- `KNOWS` relations so the agent can catch "how does she know that?" errors
- Travel time between places
- Learn from writers' dismissals, since some shows break rules on purpose

## Built with
relate-db, Cypher, Python, Claude (Anthropic API), vis-network, Playwright

## AI tools used (required statement)
Claude (Anthropic) runs the optional continuity agent and script converter when `ANTHROPIC_API_KEY` is set. Judges supply their own key; offline mode needs none. Claude was also used as a coding assistant to build the project.

**Links:** GitHub https://github.com/sunzaimei/storygraph (topic: `relate`) · Video https://www.youtube.com/watch?v=vUPI0IyLPEo
