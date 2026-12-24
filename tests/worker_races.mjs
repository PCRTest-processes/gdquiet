// Friend races (cloudflare/src/races.js), run under Node: D1 is SQLite, Supabase is a fake.
// Run by tests/test_play_addons.py; prints "ok" or exits non-zero.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const worker = (await import(new URL("src/index.js", ROOT))).default;
const { MAX_ACTIVE, MAX_MEMBERS } = await import(new URL("src/races.js", ROOT));
const sqlite = new DatabaseSync(":memory:");
sqlite.exec(readFileSync(new URL("schema.sql", ROOT), "utf8"));
const stmt = (sql, args = []) => ({
  bind: (...a) => stmt(sql, a),
  first: async () => sqlite.prepare(sql).get(...args) ?? null,
  all: async () => ({ results: sqlite.prepare(sql).all(...args) }),
  run: async () => ({ meta: { changes: sqlite.prepare(sql).run(...args).changes } }),
});
const env = {
  DB: { prepare: (sql) => stmt(sql), batch: async (list) => { const o = []; for (const s of list) o.push(await s.run()); return o; } },
  SUPABASE_URL: "https://proj.supabase.co", SUPABASE_KEY: "k",
};
const idOf = (n) => `9200000000000000${String(n).padStart(2, "0")}`;
globalThis.fetch = async (url, init) => {
  assert.equal(String(url), "https://proj.supabase.co/auth/v1/user", "nothing else is asked (no Discord server needed)");
  const m = /^Bearer p(\d+)$/.exec(init.headers.Authorization || "");
  return m ? Response.json({ user_metadata: { full_name: m[1] === "2" ? "Bo\u202e\nb" : `P${m[1]}` }, identities: [{ provider: "discord", identity_data: { sub: idOf(m[1]) } }] })
    : new Response("{}", { status: 401 });
};
let clock = Date.now();
Date.now = () => clock;
async function call(action, who, body, status = 200) {
  const r = await worker.fetch(new Request("https://x/v1/races" + action, { method: "POST", body: typeof body === "string" ? body : JSON.stringify(body),
    headers: who ? { Authorization: "Bearer p" + who } : {} }), env, { waitUntil() {} });
  const data = await r.json();
  assert.equal(r.status, status, `${action} ${JSON.stringify(data)}`);
  return data;
}
const BB = { level: "Bloodbath", level_id: "10565740", hours: 24 };

// Signed in only, and real answers only.
await call("", null, BB, 401);
await call("", 1, "{", 400);
await call("", 1, "null", 400);
await call("", 1, { ...BB, hours: 9999 }, 400);
await call("", 1, { ...BB, level: " " }, 400);

// Start, join (the code typed loosely), and see each other.
let d = await call("", 1, BB);
const code = d.races[0].code;
assert.match(code, /^[A-HJKMNP-Z2-9]{8}$/);
await call("/join", 2, { code: "AAAAAAAA" }, 400);
await call("/join", 2, { code: "../x" }, 400);
d = await call("/join", 2, { code: ` ${code.slice(0, 4).toLowerCase()}-${code.slice(4)} ` });
assert.deepEqual(d.races[0].members.map((m) => [m.name, m.you, m.best]), [["P1", false, 0], ["Bo b", true, 0]]);
assert.ok(!JSON.stringify(d).includes(idOf(1)), "no Discord ids in the answer");
assert.equal((await call("/join", 2, { code })).races[0].members.length, 2, "joining twice changes nothing");

// Numbers: only your own, never down, nonsense ignored.
await call("/sync", 1, { progress: [{ code, best: 54.5, attempts: 20 }] });
await call("/sync", 1, { progress: [{ code, best: 10, attempts: 25 }, { code, best: 101, attempts: 1 }, { code, best: "99", attempts: 1 }, null, { code, best: 60, attempts: 1.5 }] });
d = await call("/sync", 2, { progress: [] });
let p1 = d.races[0].members.find((m) => !m.you);
assert.deepEqual([p1.best, p1.attempts, p1.finished_at], [54.5, 25, null]);
await call("/sync", 3, { progress: [{ code, best: 100, attempts: 1 }] });   // (not in it)
assert.equal((await call("/sync", 3, {})).races.length, 0, "a race is only seen by who's in it");
await call("/sync", 2, { progress: [{ code, best: 100, attempts: 80 }] });
const finished = (await call("/sync", 2, {})).races[0].members.find((m) => m.you).finished_at;
assert.ok(finished > 0);
clock += 60_000;
await call("/sync", 2, { progress: [{ code, best: 100, attempts: 81 }] });
assert.equal((await call("/sync", 2, {})).races[0].members.find((m) => m.you).finished_at, finished, "the first time counts");

// Full, and too many at once.
for (let i = 3; i <= MAX_MEMBERS; i++) await call("/join", i, { code });
assert.match((await call("/join", 11, { code }, 400)).error, /full/);
for (let i = 0; i < MAX_ACTIVE; i++) await call("", 12, BB);
assert.match((await call("", 12, BB, 400)).error, /at once/);

// Leaving; the last one out ends it.
const own = (await call("/sync", 12, {})).races[0].code;
await call("/leave", 12, { code: own });
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM races WHERE code = ?").get(own).n, 0);
await call("/leave", 1, { code });
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM race_members WHERE code = ?").get(code).n, MAX_MEMBERS - 1);

// Over: still shown, nothing counts any more, nobody joins; removed later.
clock += 25 * 3600_000;
await call("/sync", 3, { progress: [{ code, best: 90, attempts: 5 }] });
assert.equal((await call("/sync", 3, {})).races[0].members.find((m) => m.you).best, 0);
await call("/join", 1, { code }, 400);
clock += 4 * 86400_000;
assert.equal((await call("/sync", 3, {})).races.length, 0);
await call("", 13, BB);
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM races").get().n, 1);
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM race_members").get().n, 1);
console.log("ok");
