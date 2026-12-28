// What the Staff console's `server` command asks for (app/staff_commands.py): what the developer's
// endpoints are, and the server's own jobs, run now instead of when they're due. ADMIN_KEY only,
// checked by index.js.
//
//   GET  /v1/admin       { endpoints: [[method, path, what]], jobs: [[name, what]] }
//   POST /v1/admin/run   { job }

import { syncStatus, expireNewRole } from "./bot.js";
import { everyFewMinutes } from "./notify.js";

/** Every endpoint under /v1/admin (tests/worker_console.mjs compares them with index.js). */
export const ENDPOINTS = [
  ["GET", "/v1/admin", "this list"],
  ["POST", "/v1/admin/run", 'run a job now: {"job": "cron"}'],
  ["GET", "/v1/admin/summary", "lag stats, reports and counts (the dashboard's data)"],
  ["GET", "/v1/admin/report/<id>", "one report"],
  ["GET", "/v1/admin/report/<id>/file/<n>", "a file sent with it"],
  ["GET", "/v1/admin/status", "the parts' flags"],
  ["POST", "/v1/admin/status", 'flag a part: {"component": "website", "status": "working", "message": ""}'],
  ["GET", "/v1/admin/instatus", "the status page's parts and incidents"],
  ["POST", "/v1/admin/instatus/incident", "post an incident (everyone sees it)"],
  ["POST", "/v1/admin/instatus/incident/<id>/update", "update or resolve one"],
  ["GET", "/v1/admin/perks", "the boost perks given without boosting"],
  ["POST", "/v1/admin/perks", 'give or take them: {"username": "...", "remove": false}'],
  ["GET", "/v1/admin/go-back", "the version players may go back to, and the one held back"],
  ["POST", "/v1/admin/go-back", 'hold the newest version back: {"from": "v8.9.5", "to": "v8.9.3", "message": "what is wrong"}, or {"off": true}'],
  ["GET", "/v1/admin/roles", "the Discord server's roles and their IDs"],
  ["POST", "/v1/admin/addons/confidence", "the developer's confidence in an add-on"],
  ["POST", "/v1/admin/update-roles/replace", "once: the old Updates role replaced (a dry run unless dry is false)"],
  ["POST", "/v1/admin/status-roles/retire", "once: the old Status Alerts role retired"],
  ["POST", "/v1/admin/releases", "the release workflow's: its own key"],
  ["PUT", "/v1/admin/file/<sha>", "the release workflow's: its own key"],
];

export const JOBS = {
  "status": ["look at the status page now and bring #status up to date", (env) => syncStatus(env)],
  "cron": ["what runs every 5 minutes: ended races and challenges, help answers, news, resolved bugs", (env) => everyFewMinutes(env)],
  "new-members": ["take \"New to GD Quiet\" off members who joined long enough ago", (env) => expireNewRole(env)],
  "tables": ["how many rows each table of the database has", tables],
};

async function tables(env) {
  const { results } = await env.DB.prepare("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '_cf_%' AND name NOT LIKE 'd1_%' ORDER BY name").all();
  const out = {};
  for (const { name } of results || []) out[name] = (await env.DB.prepare(`SELECT COUNT(*) AS n FROM "${name}"`).first()).n;
  return out;
}

export const listed = () => ({ endpoints: ENDPOINTS, jobs: Object.entries(JOBS).map(([name, [what]]) => [name, what]) });

/** { job } run now: what it answered, or null for one there isn't. */
export async function runJob(env, name) {
  const job = Object.hasOwn(JOBS, String(name)) ? JOBS[name] : null;
  return job ? { job: name, result: await job[1](env) } : null;
}
