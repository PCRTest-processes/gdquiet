// GD Replay's intro level (app/ui/app-replay-world.js): run the cube for a while at several frame rates
// and check it never touches a spike or a block's side, lands on the block, and takes the pad and orb.
// node replay_runner_check.js path/to/app-replay-world.js   (prints FAIL lines; exits 1 on any)
const fs = require("fs");
const vm = require("vm");

const ctx = { Math, Number, String, Object, JSON, Float32Array, console, $: () => null, document: {} };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8") + "\n;globalThis.__run = { rpRunNew, rpRunStep, rpRunHit, P: RP_RUN_PHYS };", ctx);
const { rpRunNew, rpRunStep, rpRunHit, P } = ctx.__run;

let bad = 0;
const fail = (msg) => {
  bad += 1;
  console.log("FAIL " + msg);
};
for (const fps of [20, 30, 60, 75, 120, 144, 240]) {
  const st = rpRunNew();
  let onBlock = 0, jumps = 0, worst = "";
  const seconds = 40;
  for (let i = 0; i < fps * seconds; i++) {
    rpRunStep(st, 1 / fps);
    if (st.events.includes("jump")) jumps += 1;
    const hit = rpRunHit(st);
    if (hit && !worst) worst = `${hit} (block ${st.s.toFixed(2)}, height ${st.y.toFixed(2)})`;
    if (st.ground && st.y > 0.5) onBlock += 1;
  }
  const laps = Math.floor(st.s / P.LENGTH);
  if (worst) fail(`${fps} fps: the cube hit a ${worst}`);
  if (laps < 4) fail(`${fps} fps: only ${laps} laps in ${seconds} s`);
  if (!onBlock) fail(`${fps} fps: it never stood on the block`);
  if (st.pads < laps) fail(`${fps} fps: the pad threw it ${st.pads} times in ${laps} laps`);
  if (st.orbs < laps) fail(`${fps} fps: the orb threw it ${st.orbs} times in ${laps} laps`);
  if (jumps < laps * 4) fail(`${fps} fps: ${jumps} jumps in ${laps} laps`);
  console.log(`${fps} fps: ${laps} laps, ${jumps} jumps, pads ${st.pads}, orbs ${st.orbs}${worst ? "" : ", no hits"}`);
}
process.exit(bad ? 1 : 0);
