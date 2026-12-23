// Staff and Beta Tester applications in the Discord bot (cloudflare/src/applications.js), run
// under Node: D1 is SQLite (cloudflare/schema.sql), Discord is a fake.
// Run by tests/test_known_problems.py; prints "ok" or exits non-zero.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const worker = (await import(new URL("src/index.js", ROOT))).default;
const apps = await import(new URL("src/applications.js", ROOT));

const sqlite = new DatabaseSync(":memory:");
sqlite.exec(readFileSync(new URL("schema.sql", ROOT), "utf8"));
function stmt(sql, args = []) {
  return {
    bind: (...a) => stmt(sql, a),
    first: async () => sqlite.prepare(sql).get(...args) ?? null,
    all: async () => ({ results: sqlite.prepare(sql).all(...args) }),
    run: async () => ({ meta: { changes: sqlite.prepare(sql).run(...args).changes } }),
  };
}
const keys = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
const pub = Buffer.from(await crypto.subtle.exportKey("raw", keys.publicKey)).toString("hex");
const env = { DB: { prepare: (sql) => stmt(sql) }, DISCORD_PUBLIC_KEY: pub, DISCORD_BOT_TOKEN: "token-1" };
const waits = [];
const ctx = { waitUntil: (p) => waits.push(p) };
const settle = async () => { while (waits.length) await waits.shift(); };
sqlite.prepare("INSERT INTO bot_guilds (guild_id, applications_channel, updated_at) VALUES ('555555', '777777', 1)").run();

// ---- fake Discord
const ROLES = [{ id: "801", name: "Staff" }, { id: "802", name: "Beta Tester" }, { id: "803", name: "Beta Interested" }];
const calls = [];
const messages = new Map();
let nextId = 5000;
let dmsClosed = false;
globalThis.fetch = async (url, init = {}) => {
  const path = String(url).replace("https://discord.com/api/v10", "");
  const body = init.body ? JSON.parse(init.body) : undefined;
  calls.push({ method: init.method, path, body });
  if (path === "/guilds/555555/roles") return Response.json(ROLES);
  if (/^\/guilds\/555555\/members\/\d+\/roles\/\d+$/.test(path)) return new Response(null, { status: 204 });
  if (path === "/users/@me/channels") return Response.json({ id: "999999" });
  if (path === "/channels/999999/messages" && dmsClosed) return new Response('{"code":50278}', { status: 400 });
  if (path === "/channels/777700/threads") return Response.json({ id: "666666" });
  if (path === "/channels/666666/thread-members/1001") return new Response(null, { status: 204 });
  const m = /^\/channels\/(\d+)\/messages(?:\/(\d+))?$/.exec(path);
  if (m && init.method === "POST") { const id = String(nextId++); messages.set(id, body); return Response.json({ id }); }
  if (m && init.method === "PATCH") { messages.set(m[2], body); return Response.json({ id: m[2] }); }
  throw new Error("unexpected fetch " + init.method + " " + path);
};
async function send(body) {
  const text = JSON.stringify(body), ts = String(Math.floor(Date.now() / 1000));
  const sig = Buffer.from(await crypto.subtle.sign({ name: "Ed25519" }, keys.privateKey, new TextEncoder().encode(ts + text))).toString("hex");
  const r = await worker.fetch(new Request("https://x/v1/discord/interactions", { method: "POST", body: text,
    headers: { "x-signature-ed25519": sig, "x-signature-timestamp": ts } }), env, ctx);
  return r.json();
}
const member = (id, roles = [], permissions = "0") => ({ user: { id, username: "player" + id }, roles, permissions, joined_at: "2026-12-01T00:00:00Z" });
const press = (m, custom_id, message) => send({ type: 3, guild_id: "555555", channel_id: "777777", member: m, data: { custom_id }, message });
const fill = (m, kind, answers) => send({ type: 5, guild_id: "555555", channel_id: "777700", member: m, data: { custom_id: `form:${kind}`,
  components: Object.entries(answers).map(([custom_id, value]) => ({ type: 1, components: [{ type: 4, custom_id, value }] })) } });

// ---- the panel: two buttons
const panel = apps.panelMessage();
assert.deepEqual(panel.components[0].components.map((b) => b.custom_id), ["apply:staff", "apply:beta"]);

// ---- Staff: anyone opens the form (5 fields at most)
const anyone = member("1001");
let out = await press(anyone, "apply:staff");
assert.equal(out.type, 9);
assert.equal(out.data.custom_id, "form:staff");
assert.equal(out.data.components.length, 5);
assert.ok(out.data.title.length <= 45);
for (const f of Object.values(apps.FORMS)) for (const [, label] of f.fields) assert.ok(label.length <= 45, label);

// ---- Beta: only with Beta Interested
out = await press(anyone, "apply:beta");
assert.equal(out.type, 4);
assert.equal(out.data.flags, 64);
assert.match(out.data.content, /Beta Interested/);
const keen = member("1002", ["803"]);
out = await press(keen, "apply:beta");
assert.equal(out.type, 9);
assert.equal((await press(member("1003", ["803", "802"]), "apply:beta")).data.content, "You're already a Beta Tester.");
assert.equal((await press(member("1004", ["801"]), "apply:staff")).data.content, "You're already staff.");

// ---- sent: posted for the staff, with Approve and Deny
calls.length = 0;
out = await fill(keen, "beta", { pc: "Windows 11, fast", addons: "Lights and Mic", reading: "game memory", often: "every day", extra: "" });
assert.match(out.data.content, /^Sent!/);
assert.equal(out.data.flags, 64);
const post = calls.find((c) => c.method === "POST" && c.path === "/channels/777777/messages");
const embed = post.body.embeds[0];
assert.equal(embed.title, "Beta tester application");
assert.ok(embed.fields.some((f) => f.name === "Which add-ons do you want to test?" && f.value === "Lights and Mic"));
assert.equal(embed.fields.some((f) => f.name === "Anything else we should know?"), false, "empty answers are left out");
assert.deepEqual(post.body.allowed_mentions, { parse: [] }, "never pings");
const [approveId, denyId] = post.body.components[0].components.map((b) => b.custom_id);
assert.match(approveId, /^app:approve:[a-f0-9]{16}$/);
const appMsg = { id: [...messages.keys()].pop(), embeds: [embed] };

// One at a time.
assert.match((await press(keen, "apply:beta")).data.content, /already sent one/);
assert.match((await fill(keen, "beta", { pc: "x", addons: "y", reading: "z", often: "w" })).data.content, /already sent one/);

// ---- deciding: not for members; Staff can do beta ones
assert.equal((await press(anyone, approveId, appMsg)).data.content, "Only staff can decide applications.");
const staffer = member("2001", ["801"]);
calls.length = 0;
out = await press(staffer, approveId, appMsg);
assert.equal(out.type, 6);
await settle();
assert.ok(calls.some((c) => c.method === "PUT" && c.path === "/guilds/555555/members/1002/roles/802"), "gets Beta Tester");
const edited = calls.find((c) => c.method === "PATCH" && c.path === `/channels/777777/messages/${appMsg.id}`);
assert.deepEqual(edited.body.components, [], "its buttons are gone");
assert.match(edited.body.embeds[0].fields.at(-1).value, /^by <@2001>/);
assert.equal(edited.body.embeds[0].fields.at(-1).name, "Approved");
const dm = calls.find((c) => c.path === "/channels/999999/messages");
assert.match(dm.body.content, /approved/);
assert.match(edited.body.embeds[0].fields.at(-1).value, /told them by DM/);
assert.equal((await press(staffer, approveId, appMsg)).data.content, "That one was already approved.");

// ---- Staff applications: only an administrator decides
calls.length = 0;
await fill(anyone, "staff", { why: "I like helping", experience: "Modded two servers", gdquiet: "A month", online: "EST, evenings" });
const staffPost = calls.find((c) => c.method === "POST" && c.path === "/channels/777777/messages");
const [sApprove, sDeny] = staffPost.body.components[0].components.map((b) => b.custom_id);
const sMsg = { id: [...messages.keys()].pop(), embeds: staffPost.body.embeds };
assert.equal((await press(staffer, sApprove, sMsg)).data.content, "Only an administrator can decide staff applications.");
const admin = member("3001", [], String(0x8));
calls.length = 0;
dmsClosed = true;   // their DMs from server members are off: a private thread in the apply channel instead
assert.equal((await press(admin, sDeny, sMsg)).type, 6);
await settle();
assert.equal(calls.some((c) => c.method === "PUT" && c.path.includes("/roles/")), false, "denied: no role");
const thread = calls.find((c) => c.path === "/channels/777700/threads");
assert.equal(thread.body.type, 12, "a private thread");
assert.ok(calls.some((c) => c.method === "PUT" && c.path === "/channels/666666/thread-members/1001"), "with them in it");
const note = calls.find((c) => c.path === "/channels/666666/messages");
assert.match(note.body.content, /^<@1001> .*wasn't accepted/);
assert.deepEqual(note.body.allowed_mentions, { users: ["1001"] }, "pings only them");
const deniedMsg = calls.find((c) => c.method === "PATCH" && c.path === `/channels/777777/messages/${sMsg.id}`);
assert.match(deniedMsg.body.embeds[0].fields.at(-1).value, /private thread \(DMs closed\)/);
dmsClosed = false;
// After a no: wait 7 days.
assert.match((await press(anyone, "apply:staff")).data.content, /You can apply again <t:\d+:R>/);
sqlite.prepare("UPDATE bot_applications SET decided_at = decided_at - 8 * 86400 WHERE user_id = '1001'").run();
assert.equal((await press(anyone, "apply:staff")).type, 9, "after 7 days: again");

// ---- old or unknown buttons
assert.match((await press(staffer, "app:approve:0000000000000000", appMsg)).data.content, /wasn't found/);
assert.match((await press(staffer, "nonsense", appMsg)).data.content, /doesn't do anything/);

console.log("ok");
