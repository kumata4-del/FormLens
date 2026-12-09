// Compare phase timing for One Euro parameter sets (dev tool).
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
const here = dirname(fileURLToPath(import.meta.url));
const exDir = join(here, "..", "js", "exercises");
for (const f of readdirSync(exDir)) if (f.endsWith(".js") && !["base.js","common.js","press.js","index.js"].includes(f)) await import(pathToFileURL(join(exDir, f)).href);
const { REGISTRY } = await import(pathToFileURL(join(exDir, "base.js")).href);
const { LivePipeline } = await import(pathToFileURL(join(here, "..", "js", "engine", "pipeline.js")).href);
const data = JSON.parse(readFileSync(process.argv[2], "utf-8"));
for (const filter of [{minCutoff:1.2,beta:0.04,dCutoff:1}, {minCutoff:2.5,beta:0.05,dCutoff:1}, {minCutoff:4,beta:0.05,dCutoff:1}, {minCutoff:8,beta:0.1,dCutoff:1}]) {
  const pipe = new LivePipeline(REGISTRY[data.key], { heightCm: data.heightCm, filter });
  for (const f of data.frames) pipe.process(f.lm.map(([x,y,v]) => ({x,y,visibility:v})), f.t, data.width, data.height, f.z.map(z=>({z})));
  const r = pipe.finish();
  const m = (k) => (r.units.reduce((s,u)=>s+u.features[k],0)/r.units.length).toFixed(2);
  console.log(JSON.stringify(filter), "n", r.units.length, "ecc", m("ecc_time"), "con", m("con_time"), "turn", m("turn_time"), "scores", r.units.map(u=>Math.round(u.score)).join(","));
}
