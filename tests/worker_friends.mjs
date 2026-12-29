// Friends, messages, /goal, /remind and /compare (cloudflare/src/friends.js, pocket.js), run under
// Node: D1 is SQLite, Supabase and Discord are fakes. Run by tests/test_known_problems.py; prints
// "ok" or exits non-zero.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const worker = (await import(new URL("src/index.js", ROOT))).default;
const { InboxLine, MAX_LINES } = await import(new URL("src/line.js", ROOT));
const { tidyInbox, LIMITS, areFriends } = await import(new URL("src/friends.js", ROOT));

const sqlite = new DatabaseSync(":memory:");
sqlite.exec(readFileSync(new URL("schema.sql", ROOT), "utf8"));
const stmt = (sql, args = []) => ({
  bind: (...a) => stmt(sql, a),
  first: async () => sqlite.prepare(sql).get(...args) ?? null,
  all: async () => ({ results: sqlite.prepare(sql).all(...args) }),
  run: async () => ({ meta: { changes: Number(sqlite.prepare(sql).run(...args).changes) } }),
});
const keys = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
const env = {
  DB: { prepare: (sql) => stmt(sql), batch: async (list) => { const all = []; for (const s of list) all.push(await s.run()); return all; } },
  DISCORD_PUBLIC_KEY: Buffer.from(await crypto.subtle.exportKey("raw", keys.publicKey)).toString("hex"),
  DISCORD_BOT_TOKEN: "bot", DISCORD_GUILD_ID: "555555", DISCORD_APPLICATION_ID: "424242", BUG_INBOX_CHANNEL_ID: "650001",
  SUPABASE_URL: "https://proj.supabase.co", SUPABASE_KEY: "k", BOT_DATA_SECRET: "botsecret",
};
// Each player's open line (src/line.js): who was told, and that something's down with it for a while.
const told = [];
let lineDown = false;
env.LINES = { idFromName: (id) => id, get: (id) => ({ fetch: async (what, init) => {
  if (lineDown) throw new Error("no lines today");
  if (what instanceof Request) return Response.json({ line: id });
  assert.equal(init.method, "POST");
  told.push(id);
  return Response.json({ told: 1 });
} }) };
const waits = [];
const ctx = { waitUntil: (p) => waits.push(p) };
const settle = async () => { while (waits.length) await waits.shift(); };
const now = () => Math.floor(Date.now() / 1000);

const ANA = "930000000000000001", BO = "930000000000000004", CY = "930000000000000005", GONE = "930000000000000006", BOT = "930000000000000009";
const NAMES = { [ANA]: "Ana", [BO]: "Bo_*x*", [CY]: "Cy", [GONE]: "Gone", [BOT]: "A bot" };
const TOKENS = { "tok-ana": ANA, "tok-bo": BO, "tok-cy": CY };
const lv = (name, id, difficulty, best, attempts) => ({ name, level_id: id, difficulty, stars: 10, gd_best: best, gd_attempts: attempts });
const LEVELS = {
  [ANA]: { leaderboard: false, levels: { "id:1": lv("Bloodbath", "10565740", "extreme_demon", 74, 4128), "id:2": lv("Clubstep", "14", "easy_demon", 100, 300) } },
  [BO]: { leaderboard: false, levels: { "id:2": lv("Clubstep", "14", "easy_demon", 60, 612) } },
  [CY]: { leaderboard: true, levels: { "x": lv("Bloodbath", "10565740", "extreme_demon", 100, 9000) } },
};
const dms = [], posts = [], closed = new Set();
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  const body = init.body && typeof init.body === "string" ? JSON.parse(init.body) : undefined;
  if (url.endsWith("/auth/v1/user")) {
    const id = TOKENS[(init.headers.Authorization || "").replace("Bearer ", "")];
    return id ? Response.json({ identities: [{ provider: "discord", identity_data: { sub: id, full_name: NAMES[id] } }] }) : new Response("{}", { status: 401 });
  }
  if (url.includes("/rpc/gdquiet_bot_levels")) return Response.json(LEVELS[body.p_discord_id] || null);
  const path = url.replace("https://discord.com/api/v10", "");
  if (path === "/users/@me/channels") return closed.has(body.recipient_id) ? new Response("{}", { status: 403 }) : Response.json({ id: `dm${body.recipient_id}` });
  if (path === `/channels/${env.BUG_INBOX_CHANNEL_ID}/messages`) { posts.push(body); return Response.json({ id: "1" }); }
  const m = /^\/channels\/dm(\d+)\/messages$/.exec(path);
  if (m) { assert.deepEqual(body.allowed_mentions, { parse: [] }); dms.push({ to: m[1], ...body }); return Response.json({ id: "2" }); }
  if (/\/members\/|\/roles$/.test(path)) return Response.json([]);
  throw new Error("unexpected fetch " + url);
};
const call = async (method, path, token, body) => {
  const r = await worker.fetch(new Request("https://x" + path, { method, body: body === undefined ? undefined : JSON.stringify(body), headers: token ? { Authorization: "Bearer " + token } : {} }), env, ctx);
  await settle();
  return { status: r.status, ...(await r.json()) };
};
const user = (id) => ({ id, global_name: NAMES[id], username: "u" + id.slice(-1), ...(id === BOT ? { bot: true } : {}) });
async function interact(body) {
  const text = JSON.stringify(body), ts = String(now());
  const sig = Buffer.from(await crypto.subtle.sign({ name: "Ed25519" }, keys.privateKey, new TextEncoder().encode(ts + text))).toString("hex");
  const r = await (await worker.fetch(new Request("https://x/v1/discord/interactions", { method: "POST", body: text, headers: { "x-signature-ed25519": sig, "x-signature-timestamp": ts } }), env, ctx)).json();
  await settle();
  return r;
}
const command = (who, name, options, target) => interact({ type: 2, member: { user: user(who) }, data: { name, options,
  resolved: target ? { users: { [target]: user(target) }, members: target === GONE ? {} : { [target]: { roles: [] } } } : {} } });
const pick = (id) => ({ name: "user", value: id });
const friend = (who, sub, target) => command(who, "friend", [{ name: sub, options: target ? [pick(target)] : [] }], target);
const press = (who, custom_id, message = {}) => interact({ type: 3, user: user(who), data: { custom_id }, message });   // (in a DM: no member)
const said = (r) => r.data.content;
const buttons = (m) => m.components[0].components;

// ---- asking, and who can't be asked
assert.match(said(await friend(ANA, "add", ANA)), /That's you/);
assert.match(said(await friend(ANA, "add", BOT)), /a bot/);
assert.match(said(await friend(ANA, "add", GONE)), /isn't in this server/);
let r = await friend(ANA, "add", BO);
assert.equal(r.data.flags, 64);
assert.match(said(r), /^Sent\. Bo\\_\\\*x\\\*/, "a name's formatting is only text");
assert.equal(dms.length, 1);
assert.equal(dms[0].to, BO);
assert.match(dms[0].content, /\*\*Ana\*\* wants to be friends/);
assert.deepEqual(buttons(dms[0]).map((b) => b.custom_id), [`friend:yes:${ANA}`, `friend:no:${ANA}`, `friend:block:${ANA}`]);
assert.match(said(await friend(ANA, "add", BO)), /already/);
assert.equal(dms.length, 1);
let list = await call("GET", "/v1/friends", "tok-bo");
assert.deepEqual([list.requests[0].id, list.requests[0].name, list.friends.length], [ANA, "Ana", 0]);
assert.equal((await call("GET", "/v1/inbox?popups=1", "tok-bo")).requests, 1);
assert.equal((await call("GET", "/v1/friends")).status, 401);

// ---- not friends yet: no messages, no comparing; only the one asked can say yes
assert.match(said(await command(ANA, "message", [pick(BO), { name: "text", value: "hi" }], BO)), /only message friends/);
assert.match(said(await command(ANA, "compare", [pick(BO)], BO)), /compare with friends/);
assert.match(said(await press(ANA, `friend:yes:${BO}`)), /isn't there any more/);
assert.match(said(await press(CY, `friend:yes:${ANA}`)), /isn't there any more/);
assert.equal(await areFriends(env, ANA, BO), false);
r = await press(BO, `friend:yes:${ANA}`);
assert.equal(r.type, 7);
assert.deepEqual(r.data.components, []);
assert.equal(await areFriends(env, BO, ANA), true);
assert.match(dms.at(-1).content, /accepted/);
assert.equal(dms.at(-1).to, ANA);
assert.match(said(await press(BO, `friend:yes:${ANA}`)), /isn't there any more/, "pressed twice");

// ---- /message: how should they get it?
const message = (who, to, text) => command(who, "message", [pick(to), { name: "text", value: text }], to);
for (const link of ["look https://bad.example/x", "free nitro discord.gg/abc", "go to steamgift.ru now"]) assert.match(said(await message(ANA, BO, link)), /Links/);
r = await message(ANA, BO, "gl on\nyour  run @everyone");
assert.equal(r.data.embeds[0].description, "gl on your run @everyone");
assert.deepEqual(buttons(r.data).map((b) => [b.custom_id.split(":")[1], b.disabled]), [["dm", false], ["app", false], ["no", false]], "Bo's GD Quiet asked for its inbox: both ways");
r = await message(BO, ANA, "ty");
assert.equal(buttons(r.data)[1].disabled, true, "Ana's never did: a DM only");
assert.match(said(r), /lately/);
await call("GET", "/v1/inbox?popups=0", "tok-ana");
assert.match(said(await message(BO, ANA, "ty")), /turned messages in GD Quiet off/);
const draft = { embeds: [{ description: "gl on your run" }] };
assert.equal(said(await press(ANA, `msg:no:0`, draft)), "Not sent.");
let before = dms.length;
assert.equal(said(await press(ANA, `msg:dm:${BO}`, draft)), "Sent as a DM.");
assert.equal(dms.length, before + 1);
assert.equal(dms.at(-1).embeds[0].description, "gl on your run");
told.length = 0;
assert.match(said(await press(ANA, `msg:app:${BO}`, draft)), /shows up in their GD Quiet/);
assert.deepEqual(told, [BO], "their GD Quiet hears it at once");
assert.equal(dms.length, before + 1);
let box = await call("GET", "/v1/inbox?popups=1", "tok-bo");
assert.equal(box.items.length, 1, "the DM isn't in there");
assert.deepEqual([box.items[0].kind, box.items[0].name, box.items[0].text, box.items[0].from, box.friends], ["message", "Ana", "gl on your run", ANA, 1]);
assert.equal((await call("POST", "/v1/inbox/done", "tok-cy", { ids: [box.items[0].id] })).ok, true);
assert.equal((await call("GET", "/v1/inbox?popups=1", "tok-bo")).items.length, 1, "someone else's sign-in changes nothing");
await call("POST", "/v1/inbox/done", "tok-bo", { ids: [box.items[0].id, "x", 5] });
assert.equal((await call("GET", "/v1/inbox?popups=1", "tok-bo")).items.length, 0);
closed.add(BO);
assert.match(said(await press(ANA, `msg:dm:${BO}`, draft)), /DMs are closed/);
closed.clear();

// ---- a reply, and a report
const [reply, , reportButton] = buttons(dms.findLast((d) => d.to === BO && d.embeds));
r = await press(BO, reply.custom_id);
assert.equal(r.type, 9);
r = await interact({ type: 5, user: user(BO), data: { custom_id: r.data.custom_id, components: [{ components: [{ custom_id: "text", value: "thanks!" }] }] } });
assert.equal(r.data.embeds[0].description, "thanks!");
assert.equal(buttons(r.data)[0].custom_id, `msg:dm:${ANA}`);
assert.match(said(await press(CY, reportButton.custom_id)), /too old/, "only who got it can report it");
assert.match(said(await press(BO, reportButton.custom_id)), /staff can see/);
assert.match(said(await press(BO, reportButton.custom_id)), /have it already/);
assert.equal(posts.length, 1);
assert.equal(posts[0].embeds[0].description, "gl on your run");

// ---- the Watcher's key: messages and reminders, nothing else
const key = (await call("POST", "/v1/inbox/key", "tok-bo")).key;
assert.match(key, /^gdqm_[0-9a-f]{48}$/);
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM inbox_keys WHERE key_hash = ?").get(key).n, 0, "only its hash is kept");
assert.equal((await call("GET", "/v1/friends", key)).status, 401);
assert.equal((await call("POST", "/v1/inbox/key", key)).status, 401);
await press(ANA, `msg:app:${BO}`, draft);

// ---- /goal and /remind
const goal = (who, level, percent, days) => command(who, "goal", [{ name: "level", value: level }, ...(percent ? [{ name: "percent", value: percent }] : []), ...(days ? [{ name: "days", value: days }] : [])]);
assert.match(said(await goal(BO, "nothing like it")), /isn't one of your synced levels/);
assert.match(said(await goal(BO, "club", 50)), /You've got 60% on \*\*Clubstep\*\* already/);
assert.match(said(await goal(ANA, "Clubstep")), /You've beaten \*\*Clubstep\*\* already/);
assert.match(said(await goal(GONE, "x")), /No GD Quiet levels/);
assert.match(said(await goal(BO, "club", 80, 7)), /Goal set: \*\*80% on Clubstep\*\* within 7 days/);
assert.match(said(await command(BO, "remind", [{ name: "text", value: "turn off  click sounds" }])), /next time/);
assert.deepEqual((await call("GET", "/v1/inbox?popups=1", "tok-bo")).items.map((i) => i.kind), ["message", "goal"], "a reminder waits for the game");
box = await call("GET", "/v1/inbox?popups=1&playing=1", "tok-bo");
const theGoal = box.items.find((i) => i.kind === "goal");
assert.deepEqual([theGoal.key, theGoal.name, theGoal.level_id, theGoal.target, theGoal.days], ["id:2", "Clubstep", "14", 80, 7]);
assert.deepEqual((await call("GET", "/v1/inbox?playing=1", key)).items.map((i) => i.kind), ["message", "remind"]);
await call("POST", "/v1/inbox/done", key, { ids: box.items.map((i) => i.id) });
assert.deepEqual((await call("GET", "/v1/inbox?playing=1", key)).items, [], "what the Watcher showed, it doesn't get again");
box = await call("GET", "/v1/inbox?popups=1&playing=1", "tok-bo");
assert.deepEqual(box.items.map((i) => [i.kind, i.shown]), [["message", true], ["goal", undefined]], "GD Quiet still gets the message, for Last messages");
await call("POST", "/v1/inbox/done", "tok-bo", { ids: box.items.map((i) => i.id) });
assert.deepEqual((await call("GET", "/v1/inbox?popups=1&playing=1", "tok-bo")).items, []);
// One key a PC: another PC's doesn't end this one, and each is taken back on its own.
const other = (await call("POST", "/v1/inbox/key", "tok-bo")).key;
assert.equal((await call("GET", "/v1/inbox", key)).status, 200);
await call("DELETE", "/v1/inbox/key", other);
assert.deepEqual([(await call("GET", "/v1/inbox", other)).status, (await call("GET", "/v1/inbox", key)).status], [401, 200]);
for (let i = 0; i < 12; i++) await call("POST", "/v1/inbox/key", "tok-cy");
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM inbox_keys WHERE discord_id = ?").get(CY).n, 10);
before = dms.length;
assert.equal((await call("POST", "/v1/goals/reached", "tok-ana", { id: theGoal.id })).told, false, "someone else's");
assert.equal((await call("POST", "/v1/goals/reached", "tok-bo", { id: theGoal.id })).told, true);
assert.equal((await call("POST", "/v1/goals/reached", "tok-bo", { id: theGoal.id })).told, false, "told once");
assert.equal(dms.length, before + 1);
assert.match(dms.at(-1).content, /80% on Clubstep/);
for (let i = 0; i < 10; i++) await command(BO, "remind", [{ name: "text", value: `r${i}` }]);
assert.match(said(await command(BO, "remind", [{ name: "text", value: "one more" }])), /10 are waiting/);
// Goals and reminders that can't go to the Watcher now never keep a message from it.
for (let i = 0; i < 10; i++) await goal(BO, "club", 81 + i);
await press(ANA, `msg:app:${BO}`, draft);
sqlite.prepare("UPDATE app_inbox SET at = at + 5 WHERE kind = 'message' AND done_at IS NULL").run();
assert.deepEqual((await call("GET", "/v1/inbox", key)).items.map((i) => i.kind), ["message"]);
sqlite.prepare("DELETE FROM app_inbox WHERE kind = 'goal'").run();

// ---- /compare
r = await command(ANA, "compare", [pick(BO)], BO);
assert.equal(r.data.flags, 64, "neither is on the leaderboard: only Ana sees it");
assert.match(r.data.embeds[0].fields[2].value, /Clubstep:\*\* beaten \/ 60%/);
r = await command(ANA, "compare", [pick(CY), { name: "level", value: "bloodb" }], CY);
assert.deepEqual(r.data.embeds[0].fields.map((f) => f.value), ["74%\n4,128 attempts", "beaten\n9,000 attempts"]);
r = await command(BO, "compare", [pick(CY), { name: "level", value: "bloodb" }], CY);
assert.equal(r.data.embeds[0].fields[0].value, "not played");
// Thousands of levels each: quick (Discord waits 3 seconds, and the Worker has little time).
const kept = [LEVELS[ANA], LEVELS[BO]], many = (best) => ({ leaderboard: false, levels: Object.fromEntries(Array.from({ length: 4000 }, (_, i) => [`k${i}`, lv(`Level ${i}`, i % 3 ? String(1000 + i) : "", "insane", best, 5)])) });
[LEVELS[ANA], LEVELS[BO]] = [many(50), many(60)];
const began = performance.now();
r = await command(ANA, "compare", [pick(BO)], BO);
assert.match(r.data.embeds[0].fields[2].name, /\(4000\)/);
assert.ok(performance.now() - began < 1000, `/compare took ${Math.round(performance.now() - began)} ms`);
[LEVELS[ANA], LEVELS[BO]] = kept;

// ---- saying no, blocking
await friend(CY, "add", BO);
assert.equal((await call("POST", "/v1/friends/decline", "tok-bo", { id: CY })).ok, true);
before = dms.length;
assert.match(said(await friend(CY, "add", BO)), /couldn't be sent/);
await friend(CY, "block", BO);
assert.match(said(await friend(CY, "unblock", BO)), /again/);
assert.match(said(await friend(CY, "add", BO)), /couldn't be sent/, "blocking and unblocking doesn't start it over");
assert.equal(dms.length, before);
assert.match(said(await friend(BO, "add", CY)), /^Sent/, "the one who said no can still ask");
assert.equal((await call("POST", "/v1/friends/accept", "tok-cy", { id: BO })).friends.length, 1);
await press(ANA, `msg:app:${BO}`, draft);
r = await press(BO, `friend:block:${ANA}`);
assert.match(said(r), /Ana is blocked/);
assert.equal((await call("GET", "/v1/inbox?popups=1", "tok-bo")).items.length, 0, "what was waiting from them is gone");
assert.match(said(await press(ANA, `msg:app:${BO}`, draft)), /aren't friends any more/);
assert.match(said(await friend(ANA, "add", BO)), /couldn't be sent/);
assert.match(said(await friend(BO, "add", ANA)), /unblock/);
assert.match(said(await friend(BO, "list")), /\*\*Friends:\*\* Cy\n\*\*Blocked:\*\* Ana/);
assert.match(said(await friend(BO, "unblock", ANA)), /again/);
assert.match(said(await friend(BO, "remove", CY)), /any more/);
assert.match(said(await friend(BO, "remove", CY)), /aren't friends/);
assert.equal((await call("POST", "/v1/friends/remove", "tok-bo", { id: CY })).status, 409);
assert.equal((await call("POST", "/v1/friends/nothing", "tok-bo", { id: CY })).status, 404);
// Taken back: not again right away, and it's in nobody's list.
assert.match(said(await friend(ANA, "add", CY)), /^Sent/);
assert.equal((await call("POST", "/v1/friends/remove", "tok-ana", { id: CY })).sent.length, 0);
assert.equal((await call("GET", "/v1/friends", "tok-cy")).requests.length, 0);
before = dms.length;
assert.match(said(await friend(ANA, "add", CY)), /took it back/);
await friend(ANA, "block", CY);
await friend(ANA, "unblock", CY);
assert.match(said(await friend(ANA, "add", CY)), /took it back/);
assert.equal(dms.length, before);
sqlite.prepare("UPDATE friends SET at = at - 8 * 86400 WHERE status = 'back'").run();
// Both asked: that's a yes.
await friend(ANA, "add", CY);
assert.match(said(await friend(CY, "add", ANA)), /friends now/);
assert.equal(await areFriends(env, ANA, CY), true);

// ---- a day's limits, signing out, and tidying up
await call("GET", "/v1/inbox?popups=1", "tok-cy");
sqlite.prepare("DELETE FROM bot_posts WHERE kind = 'message'").run();
for (let i = 0; i < LIMITS.message; i++) assert.match(said(await press(ANA, `msg:app:${CY}`, draft)), /^Sent/);
assert.match(said(await press(ANA, `msg:app:${CY}`, draft)), /messages today/);
await call("POST", "/v1/discord/unlink", "tok-bo", {});
assert.equal((await call("GET", "/v1/inbox", key)).status, 200, "another PC's sign-out doesn't end this one's");
await call("DELETE", "/v1/inbox/key", key);
assert.equal((await call("GET", "/v1/inbox", key)).status, 401);
sqlite.prepare("UPDATE app_inbox SET done_at = ? WHERE kind = 'message' AND discord_id = ?").run(now() - 8 * 86400, CY);
assert.equal(await tidyInbox(env), LIMITS.message);
sqlite.prepare("UPDATE app_inbox SET at = 1, done_at = NULL").run();
await tidyInbox(env);
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM app_inbox").get().n, 0);
// ---- the open line: only for who's signed in, and nothing it's used for fails without it
const live = async (token, upgrade = true) => {
  const r = await worker.fetch(new Request("https://x/v1/inbox/live", { headers: { ...(token ? { Authorization: "Bearer " + token } : {}), ...(upgrade ? { Upgrade: "websocket" } : {}) } }), env, ctx);
  return { status: r.status, ...(await r.json()) };
};
const watcherKey = (await call("POST", "/v1/inbox/key", "tok-cy")).key;
assert.equal((await live("tok-ana")).line, ANA);
assert.equal((await live(watcherKey)).line, CY, "the Watcher's key: its player's");
assert.deepEqual([(await live("")).status, (await live("nope")).status, (await live("gdqm_" + "0".repeat(48))).status, (await live("tok-ana", false)).status], [401, 401, 401, 426]);
told.length = 0;
assert.match(said(await command(ANA, "remind", [{ name: "text", value: "stretch" }])), /^OK/);
assert.deepEqual(told, [ANA]);
lineDown = true;
const wasError = console.error;
console.error = () => {};
assert.match(said(await command(ANA, "remind", [{ name: "text", value: "stretch again" }])), /^OK/);
console.error = wasError;
const lines = env.LINES;
delete env.LINES;
assert.match(said(await command(ANA, "remind", [{ name: "text", value: "and again" }])), /^OK/);
assert.equal((await live("tok-ana")).status, 503);
env.LINES = lines;

// The object itself: everyone on the line is told, and there are never too many.
const sockets = [];
const fakeSocket = (at) => ({ at, sent: [], closed: false, send(s) { if (this.closed) throw new Error("closed"); this.sent.push(s); }, close() { this.closed = true; }, serializeAttachment(v) { this.at = v; }, deserializeAttachment() { return this.at; } });
globalThis.WebSocketPair = class { constructor() { this[0] = {}; this[1] = fakeSocket(0); } };
const RealResponse = globalThis.Response;
globalThis.Response = class extends RealResponse { constructor(body, init = {}) { super(body, init.status === 101 ? {} : init); if (init.status === 101) this.upgraded = init.webSocket; } };
const object = new InboxLine({ getWebSockets: () => sockets.filter((s) => !s.closed), acceptWebSocket: (s) => sockets.push(s) });
for (let i = 0; i < MAX_LINES + 3; i++) assert.ok((await object.fetch(new Request("https://line/", { headers: { Upgrade: "websocket" } }))).upgraded);
assert.equal(sockets.filter((s) => !s.closed).length, MAX_LINES);
assert.deepEqual(sockets.slice(0, 4).map((s) => s.closed), [true, true, true, false], "the oldest ones go");
assert.equal((await (await object.fetch(new Request("https://line/new", { method: "POST" }))).json()).told, MAX_LINES);
assert.deepEqual(sockets.at(-1).sent, ["new"]);
globalThis.Response = RealResponse;

console.log("ok");
