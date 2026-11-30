// Records a captioned demo of the local UI (python server.py must be running).
//   node docs/record_demo.js [outDir]
const { chromium } = require('playwright');
const out = process.argv[2] || 'docs/video';
(async () => {
  await fetch('http://localhost:8765/api/reset', { method: 'POST', body: '{}' });
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1280, height: 720 }, recordVideo: { dir: out, size: { width: 1280, height: 720 } } });
  const p = await ctx.newPage();
  const cap = t => p.evaluate(t => window.caption(t), t);
  const wait = s => p.waitForTimeout(s * 1000);
  const flag = async (id, text, s) => { await p.click(`.flag[data-id="${id}"]`); await cap(text); await wait(s); };
  await p.goto('http://localhost:8765'); await wait(2.5);
  await cap('StoryGraph: continuity memory for 漫剧 scripts, built on Relate'); await wait(5);
  await cap('5 episodes · 20 scenes · characters with aliases (红姐 = Red Lady = Lin Xiaohong), all in one Relate graph'); await wait(6);
  await cap('Writers, human or AI, work one scene at a time. Plot holes live between scenes.'); await wait(5);
  await flag(2, 'Old Zhou dies in 3.2, then speaks in 4.3. The 4.1 flashback is allowed: no false alarm.', 7);
  await flag(1, 'Chen Yu is in two places on the same evening.', 6);
  await flag(3, 'The jade bracelet shatters in 4.2… then Madam Su wears it in 5.2.', 6.5);
  await flag(5, 'A red qipao turns into a white blouse in the middle of a continuous scene.', 6);
  await flag(6, 'A typo, "Chen Yo", would quietly create a phantom character.', 5);
  await p.evaluate(() => undim());
  await cap('Ask about anyone, by any alias. Answers come from the graph, with the Cypher shown.');
  await p.click('.sugg button[data-q="红姐"]'); await wait(7);
  await cap('Before Episode 6, the writer gets a brief from memory: who is dead, where everyone is, what can be called back.');
  await p.click('.sugg button[data-q="Brief me for the next episode"]'); await wait(8.5);
  await cap('Episode 6 arrives…'); await wait(2);
  await p.click('#ingest'); await wait(2);
  await cap('…and story memory catches it on arrival: Madam Su is in two places at once.'); await wait(6.5);
  await p.evaluate(() => undim());
  await cap('7/7 planted errors caught, 0 false alarms. Scene-by-scene checking catches 0/7.'); await wait(6);
  await cap('Open source · runs locally · pip install relate-db'); await wait(4.5);
  await cap(''); await wait(1);
  await ctx.close(); await b.close();
})();
