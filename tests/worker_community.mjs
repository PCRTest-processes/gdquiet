// GD Quiet and its Discord server (cloudflare/src/community.js), run under Node: D1 is SQLite,
// Supabase and Discord are fakes. Run by tests/test_known_problems.py; prints "ok" or exits non-zero.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const worker = (await import(new URL("src/index.js", ROOT))).default;
const community = await import(new URL("src/community.js", ROOT));
const { everyFewMinutes } = await import(new URL("src/notify.js", ROOT));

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
const env = {
  DB: { prepare: (sql) => stmt(sql), batch: async (list) => Promise.all(list.map((s) => s.run())) },
  DISCORD_PUBLIC_KEY: pub, DISCORD_BOT_TOKEN: "bot", DISCORD_GUILD_ID: "555555",
  SUPABASE_URL: "https://proj.supabase.co", SUPABASE_KEY: "sb_publishable_x", BOT_DATA_SECRET: "botsecret",
  BETA_FEEDBACK_CHANNEL_ID: "700001", ANNOUNCEMENTS_CHANNEL_ID: "700002", COMPLETIONS_CHANNEL_ID: "700003", BUG_INBOX_CHANNEL_ID: "700004",
};
const waits = [];
const ctx = { waitUntil: (p) => waits.push(p) };
const settle = async () => { while (waits.length) await waits.shift(); };

const ID = { tester: "920000000000000001", member: "920000000000000002", stranger: "920000000000000003", staff: "920000000000000004" };
const TOKENS = { "tok-tester": ID.tester, "tok-member": ID.member, "tok-stranger": ID.stranger, "tok-staff": ID.staff };
const MEMBERS = { [ID.tester]: ["803"], [ID.member]: [], [ID.staff]: ["801"] };
const ROLES = [{ id: "801", name: "Staff" }, { id: "802", name: "Developer" }, { id: "803", name: "Beta Tester" }];
const LEVELS = { [ID.member]: {
  "id:10565740": { name: "Bloodbath", level_id: "10565740", difficulty: "extreme_demon", stars: 10, gd_best: 100, gd_attempts: 4128 },
  "id:14": { name: "Clubstep", level_id: "14", difficulty: "easy_demon", stars: 14, gd_best: 100, gd_attempts: 612 },
  "id:1": { name: "Stereo Madness", level_id: "1", difficulty: "easy", stars: 1, gd_best: 100, attempts: 30 },
  "id:26681070": { name: "Sonic Wave", level_id: "26681070", difficulty: "extreme_demon", stars: 10, gd_best: 43.5, gd_attempts: 2210 },
} };
const calls = [];
const messages = new Map();
const HOOK = "https://discord.com/api/webhooks/123456/abc-DEF_789";   // (the developer's own copy of bug reports)
let discordDown = false;
const realError = console.error;
const down = (on) => { discordDown = on; console.error = on ? () => {} : realError; };   // (what it logs then is expected)
let nextId = 9000;
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  const body = init.body && typeof init.body === "string" ? JSON.parse(init.body) : undefined;
  if (url === "https://proj.supabase.co/auth/v1/user") {
    const id = TOKENS[(init.headers.Authorization || "").replace("Bearer ", "")];
    return id ? Response.json({ user_metadata: { full_name: "p" + id.slice(-1) }, identities: [{ provider: "discord", identity_data: { sub: id } }] })
      : new Response("{}", { status: 401 });
  }
  if (url.startsWith("https://proj.supabase.co/rest/v1/rpc/")) {
    assert.equal(body.p_secret, "botsecret", "the bot's secret goes with every read");
    if (url.endsWith("gdquiet_bot_levels")) return Response.json(LEVELS[body.p_discord_id] ? { levels: LEVELS[body.p_discord_id] } : null);
    if (url.endsWith("gdquiet_bot_leaderboard")) return Response.json([{ discord_id: ID.member, demons: 2, beaten: 3 }]);
  }
  const path = url.replace("https://discord.com/api/v10", "");
  calls.push({ method: init.method, path, body });
  if (init.method === "DELETE") {
    if (discordDown) return new Response("{}", { status: 500 });
    if (path.startsWith(HOOK)) return new Response(null, { status: 204 });
    const id = /^\/channels\/700004\/messages\/(\d+)$/.exec(path)[1];
    return messages.delete(id) ? new Response(null, { status: 204 }) : new Response("{}", { status: 404 });
  }
  if (path === "/guilds/555555/roles") return Response.json(ROLES);
  const mm = /^\/guilds\/555555\/members\/(\d+)$/.exec(path);
  if (mm) return MEMBERS[mm[1]] ? Response.json({ roles: MEMBERS[mm[1]] }) : new Response("{}", { status: 404 });
  if (path === "/channels/700002/messages?limit=10") return Response.json([
    { id: "1", timestamp: "2026-12-23T10:00:00Z", content: "**8.5.3 is out!** <@&123> Faster with hundreds of levels. [Patch notes](https://plugtopower.com/gdquiet)" },
    { id: "2", timestamp: "2026-12-22T10:00:00Z", content: "", embeds: [{ title: "Server opened", description: "Welcome!" }] },
    { id: "3", timestamp: "2026-12-21T10:00:00Z", content: "" },
  ]);
  if (path === "/users/@me/channels") return Response.json({ id: "800001" });
  const m = /^\/channels\/(\d+)\/messages(?:\/(\d+))?$/.exec(path);
  if (m && init.method === "POST") { const id = String(nextId++); messages.set(id, body); return Response.json({ id }); }
  if (m && init.method === "PATCH") { messages.set(m[2], body); return Response.json({ id: m[2] }); }
  if (m && init.method === "GET" && m[2] && messages.has(m[2])) return Response.json({ id: m[2], ...messages.get(m[2]) });
  throw new Error("unexpected fetch " + init.method + " " + url);
};
const post = (path, token, body) => worker.fetch(new Request("https://x" + path, { method: "POST", body: JSON.stringify(body),
  headers: token ? { Authorization: "Bearer " + token } : {} }), env, ctx);
async function interact(body) {
  const text = JSON.stringify(body), ts = String(Math.floor(Date.now() / 1000));
  const sig = Buffer.from(await crypto.subtle.sign({ name: "Ed25519" }, keys.privateKey, new TextEncoder().encode(ts + text))).toString("hex");
  return (await worker.fetch(new Request("https://x/v1/discord/interactions", { method: "POST", body: text,
    headers: { "x-signature-ed25519": sig, "x-signature-timestamp": ts } }), env, ctx)).json();
}

// ---- 1. beta testing: only Beta Testers (or staff); posted in #beta-feedback; counts for the Tested step
assert.equal((await post("/v1/addons/test", "tok-member", { addon: "lights", works: true })).status, 403);
assert.equal((await post("/v1/addons/test", "tok-tester", { addon: "lights", works: "yes" })).status, 400);
calls.length = 0;
let r = await post("/v1/addons/test", "tok-tester", { addon: "lights", name: "Lights", version: "1.0.2", works: true,
  note: "Hue works great", pc: { windows: "Windows 11 (26100)", app: "8.5.3" } });
assert.equal(r.status, 200);
await settle();
const fb = calls.find((c) => c.path === "/channels/700001/messages");
assert.equal(fb.body.embeds[0].title, "Lights 1.0.2: works on my PC");
assert.equal(fb.body.embeds[0].description, "Hue works great");
assert.deepEqual(fb.body.allowed_mentions, { parse: [] });
await post("/v1/addons/test", "tok-staff", { addon: "lights", version: "1.0.2", works: false });
const confText = await (await worker.fetch(new Request("https://x/v1/addons/confidence"), env, ctx)).text();
const conf = JSON.parse(confText);
assert.deepEqual([conf.tests.lights.works, conf.tests.lights.broken, conf.tests.lights.needed], [1, 1, 3]);
assert.deepEqual(conf.tests.lights.votes, [], "who tested stays private");
for (const tok of ["tok-tester", "tok-staff"]) assert.ok(!confText.includes(TOKENS[tok]), "no Discord ids for everyone");
const own = await (await worker.fetch(new Request("https://x/v1/addons/confidence", { headers: { Authorization: "Bearer tok-tester" } }), env, ctx)).json();
assert.deepEqual(own.tests.lights.votes.map((v) => [v.tester, v.works]), [[TOKENS["tok-tester"], true]], "your own test");
calls.length = 0;
await post("/v1/addons/test", "tok-tester", { addon: "lights", version: "1.0.2", works: true });   // the same answer again
await settle();
assert.equal(calls.filter((c) => c.path === "/channels/700001/messages").length, 0, "nothing new: not posted again");

// ---- 4. news from #announcements: plain text, empty posts left out
community.forgetNews();
const n = await (await worker.fetch(new Request("https://x/v1/news"), env, ctx)).json();
assert.equal(n.items.length, 2);
assert.equal(n.items[0].text, "**8.5.3 is out!**  Faster with hundreds of levels. Patch notes (https://plugtopower.com/gdquiet)");
assert.equal(n.items[1].text, "Server opened\nWelcome!");
assert.equal(n.items[0].url, "https://discord.com/channels/555555/700002/1");

// ---- 5. completions: members only, once a level a day
assert.equal((await post("/v1/share/completion", "tok-stranger", { level: "Bloodbath" })).status, 403, "not in the server");
calls.length = 0;
r = await (await post("/v1/share/completion", "tok-member", { level: "Bloodbath", level_id: "10565740", difficulty: "extreme_demon", stars: 10, attempts: 4128 })).json();
assert.deepEqual(r, { ok: true, posted: true });
const share = calls.find((c) => c.path === "/channels/700003/messages");
assert.equal(share.body.embeds[0].description, `<@${ID.member}> beat **Bloodbath** (Extreme Demon) after 4,128 attempts!`);
assert.deepEqual(share.body.allowed_mentions, { parse: [] }, "shows the name, never pings");
r = await (await post("/v1/share/completion", "tok-member", { level: "Bloodbath", level_id: "10565740" })).json();
assert.equal(r.posted, false, "the same level again today: not posted");

// ---- 7. bug reports: the staff inbox, the answer, the app reads it; a resolved one is gone from Discord
const deleted = () => calls.filter((c) => c.method === "DELETE").map((c) => c.path.replace("https://discord.com/api/webhooks/123456/abc-DEF_789", "hook")).sort();
const inboxOf = (ref) => sqlite.prepare("SELECT inbox_message FROM bug_reports WHERE report_id = ?").get(ref).inbox_message;
const postsOf = (ref) => sqlite.prepare("SELECT message_id FROM bug_posts WHERE report_id = ? ORDER BY message_id").all(ref).map((x) => x.message_id);
const bug = await (await worker.fetch(new Request("https://x/v1/bug", { method: "POST",
  body: JSON.stringify({ summary: "Doesn't mute on Bloodbath", details: "It stays loud", often: "always", app_version: "8.5.3", files: 0 }),
  headers: { "X-GDQuiet-Account": "tok-member" } }), env, ctx)).json();
assert.match(bug.ref, /^[0-9a-f-]{36}$/);
await settle();   // (who sent it is looked up in the background: the answer doesn't wait for Supabase)
assert.equal(sqlite.prepare("SELECT discord_id FROM bug_reports").get().discord_id, ID.member, "signed in: who it was, for the DM");
calls.length = 0;
await worker.fetch(new Request(`https://x/v1/bug/${bug.ref}/done`, { method: "POST", headers: { Authorization: "Bearer " + bug.token } }),
  { ...env, FILES: { get: async () => null } }, ctx);
await settle();
const inbox = calls.find((c) => c.path === "/channels/700004/messages");
assert.equal(inbox.body.embeds[0].title, "Doesn't mute on Bloodbath");
assert.deepEqual(inbox.body.components[0].components.map((b) => b.custom_id), [`bug:fixed:${bug.ref}`, `bug:info:${bug.ref}`, `bug:norepro:${bug.ref}`]);
const inboxMsg = { id: sqlite.prepare("SELECT inbox_message FROM bug_reports").get().inbox_message, embeds: inbox.body.embeds };
// Only staff answer; the button opens a form.
const member = (id, roles = [], perms = "0") => ({ user: { id }, roles, permissions: perms });
let it = await interact({ type: 3, guild_id: "555555", channel_id: "700004", member: member(ID.member), data: { custom_id: `bug:fixed:${bug.ref}` }, message: inboxMsg });
assert.match(it.data.content, /Only staff/);
it = await interact({ type: 3, guild_id: "555555", channel_id: "700004", member: member(ID.staff, ["801"]), data: { custom_id: `bug:fixed:${bug.ref}` }, message: inboxMsg });
assert.equal(it.type, 9);
assert.equal(it.data.custom_id, `bugform:fixed:${bug.ref}`);
calls.length = 0;
it = await interact({ type: 5, guild_id: "555555", channel_id: "700004", member: member(ID.staff, ["801"]), message: inboxMsg,
  data: { custom_id: `bugform:fixed:${bug.ref}`, components: [{ type: 1, components: [{ custom_id: "text", value: "Fixed in 8.5.4" }] }] } });
assert.match(it.data.content, /Answered \(Fixed\).*off this channel now/);
await settle();
assert.deepEqual(deleted(), [`/channels/700004/messages/${inboxMsg.id}`], "resolved: off the channel");
assert.ok(!calls.some((c) => c.method === "PATCH"));
assert.deepEqual([inboxOf(bug.ref), postsOf(bug.ref)], [null, []]);
assert.match(calls.find((c) => c.path === "/channels/800001/messages").body.content, /\*\*Fixed\*\*\nFixed in 8\.5\.4/);
// The app (with the report's token) sees the answer; nobody else does.
const rep = (tok) => worker.fetch(new Request(`https://x/v1/bug/${bug.ref}/reply`, { headers: { Authorization: "Bearer " + tok } }), env, ctx);
assert.equal((await rep("0".repeat(48))).status, 401);
const firstAt = sqlite.prepare("SELECT replied_at FROM bug_reports").get().replied_at;
assert.deepEqual(await (await rep(bug.token)).json(), { status: "fixed", label: "Fixed", reply: "Fixed in 8.5.4", replied_at: firstAt,
  messages: [{ who: "staff", label: "Fixed", text: "Fixed in 8.5.4", at: firstAt }] });
// The player answers back: open again for the staff, so the report is in the inbox again, with their answer under it.
const back = (tok, body) => worker.fetch(new Request(`https://x/v1/bug/${bug.ref}/answer-back`, { method: "POST", body: JSON.stringify(body),
  headers: { Authorization: `Bearer ${tok}` } }), env, ctx);
assert.equal((await back("0".repeat(48), { text: "hi" })).status, 401);
assert.equal((await back(bug.token, { text: "" })).status, 400);
calls.length = 0;
r = await (await back(bug.token, { text: "Still happens on 8.5.4 for me" })).json();
assert.deepEqual(r.messages.map((m) => [m.who, m.text]), [["staff", "Fixed in 8.5.4"], ["player", "Still happens on 8.5.4 for me"]]);
await settle();
const inboxPosts = () => calls.filter((c) => c.path === "/channels/700004/messages" && c.method === "POST");
let [again, backPost] = inboxPosts();
assert.equal(again.body.embeds[0].title, "Doesn't mute on Bloodbath");
assert.deepEqual(again.body.embeds[0].fields.map((x) => x.name), ["Version", "How often", "Fixed"]);
assert.match(again.body.embeds[0].fields.at(-1).value, /^Fixed in 8\.5\.4\n-# by <@920000000000000004> <t:\d+:R>$/, "what the staff said");
assert.equal(again.body.embeds[0].timestamp, new Date(sqlite.prepare("SELECT created_at FROM bug_reports").get().created_at * 1000).toISOString(), "when it was sent");
assert.equal(backPost.body.embeds[0].description, "Still happens on 8.5.4 for me");
assert.equal(backPost.body.message_reference.message_id, inboxOf(bug.ref));
assert.deepEqual(backPost.body.allowed_mentions, { parse: [] });
assert.equal(backPost.body.components[0].components.length, 3, "with the buttons again");
// Another one: under the same message.
calls.length = 0;
await back(bug.token, { text: "On two PCs" });
await settle();
assert.deepEqual(inboxPosts().map((c) => c.body.message_reference.message_id), [inboxOf(bug.ref)]);
assert.equal(postsOf(bug.ref).length, 3, "the report and two answers");
assert.equal((await community.clearResolvedBugs(env)), 0, "open: the timer leaves it");

// ---- 6. /mystats, /level, /leaderboard from synced levels
const cmd = (name, id, options) => interact({ type: 2, guild_id: "555555", member: { user: { id, username: "p" + id.slice(-1) } }, data: { name, options } });
it = await cmd("mystats", ID.member);
const f = Object.fromEntries(it.data.embeds[0].fields.map((x) => [x.name, x.value]));
assert.deepEqual([f["Levels beaten"], f["Demons beaten"], f["Attempts"]], ["3", "2", "6,980"]);
assert.match(f["Hardest"], /^\*\*Bloodbath\*\* \(Extreme Demon\), \*\*Clubstep\*\* \(Easy Demon\)/);
it = await cmd("mystats", ID.stranger);
assert.match(it.data.content, /No GD Quiet levels are synced/);
assert.equal(it.data.flags, 64);
it = await cmd("level", ID.member, [{ name: "name", value: "sonic" }]);
assert.equal(it.data.embeds[0].title, "Sonic Wave");
assert.deepEqual(it.data.embeds[0].fields.slice(0, 2).map((x) => x.value), ["43.5%", "2,210"]);
it = await cmd("level", ID.member, [{ name: "name", value: "nope" }]);
assert.match(it.data.content, /isn't one of your synced levels/);
it = await cmd("leaderboard", ID.member);
assert.equal(it.data.embeds[0].description, `**1.** <@${ID.member}> · 2 demons · 3 levels beaten`);
assert.deepEqual(it.data.allowed_mentions, { parse: [] });

// ---- the app's Staff tab: the bug reports (staff only), answered from the app like from Discord
const staffGet = (tok, q = "") => worker.fetch(new Request("https://x/v1/staff/bugs" + q, { headers: tok ? { Authorization: `Bearer ${tok}` } : {} }), env, ctx);
assert.equal((await staffGet("tok-member")).status, 403, "not staff");
assert.equal((await staffGet("")).status, 401);
let sb = await (await staffGet("tok-staff")).json();
assert.equal(sb.bugs.length, 1, "answered, but the player answered back since: open again");
assert.deepEqual(sb.bugs[0].messages.map((m) => m.who), ["staff", "player", "player"], "staff see the whole conversation");
sqlite.prepare("DELETE FROM bug_messages WHERE who = 'player'").run();
// Resolved, but still in Discord (from before, or it didn't answer then): the timer sees to it, until it works.
const left = postsOf(bug.ref).map((id) => `/channels/700004/messages/${id}`);
down(true);
calls.length = 0;
assert.equal(await community.clearResolvedBugs(env), 0);
assert.deepEqual([deleted(), postsOf(bug.ref).length], [left, 3], "tried, and still written down");
down(false);
messages.delete(postsOf(bug.ref)[1]);   // (one was deleted by hand)
calls.length = 0;
assert.equal((await everyFewMinutes({ ...env, ANNOUNCEMENTS_CHANNEL_ID: "" })).bugs, 3);
assert.deepEqual([deleted(), postsOf(bug.ref), inboxOf(bug.ref)], [left, [], null], "the report and the player's answers");
calls.length = 0;
assert.equal(await community.clearResolvedBugs(env), 0);
assert.equal(calls.length, 0, "nothing left: Discord isn't asked");
sb = await (await staffGet("tok-staff")).json();
assert.deepEqual(sb.bugs, [], "open ones only: that report was answered");
sb = await (await staffGet("tok-staff", "?show=all")).json();
assert.equal(sb.bugs.length, 1);
assert.deepEqual([sb.bugs[0].status, sb.bugs[0].label, sb.bugs[0].reply], ["fixed", "Fixed", "Fixed in 8.5.4"]);
assert.ok(!("contact" in sb.bugs[0]) && !("diagnostics" in sb.bugs[0]), "staff see what the inbox shows, not the contact or diagnostics");
assert.deepEqual(sb.answers.map((x) => x.id), ["fixed", "info", "norepro"]);
// A new one, answered from the app.
const ref2 = "11111111-2222-4333-8444-555555555555";
sqlite.prepare("INSERT INTO reports (id, created_at, kind, app_version, note, report, country, sender) VALUES (?, 1, 'bug', '8.5.9', '', '', 'X', 'x')").run(ref2);
sqlite.prepare("INSERT INTO bug_reports (report_id, created_at, token_hash, files, notified, meta, discord_id, inbox_message) VALUES (?, 2, 'h', 0, 1, ?, ?, ?)")
  .run(ref2, JSON.stringify({ summary: "Mutes too late", details: "At 52% not 50%", contact: "me@example.com" }), ID.member, "8800");
messages.set("8800", { embeds: [{ title: "Mutes too late", fields: [] }] });
sqlite.prepare("INSERT INTO bug_posts (message_id, report_id, place) VALUES ('8801', ?, 'webhook')").run(ref2);   // (the developer's copy)
sb = await (await staffGet("tok-staff")).json();
assert.deepEqual(sb.bugs.map((b) => [b.summary, b.version, b.signed_in]), [["Mutes too late", "8.5.9", true]]);
const answer = (tok, ref, body) => post(`/v1/staff/bugs/${ref}/answer`, tok, body);
assert.equal((await answer("tok-member", ref2, { status: "info", text: "Which?" })).status, 403);
assert.equal((await answer("tok-staff", ref2, { status: "info", text: "" })).status, 400, "a few words for the player");
assert.equal((await answer("tok-staff", ref2, { status: "maybe", text: "x" })).status, 400);
assert.equal((await answer("tok-staff", "99999999-2222-4333-8444-555555555555", { status: "fixed" })).status, 404);
calls.length = 0;
r = await (await answer("tok-staff", ref2, { status: "info", text: "Which mute % do you have?" })).json();
assert.deepEqual(r, { ok: true, dm: true });
await settle();
const row2 = sqlite.prepare("SELECT status, reply, replied_by FROM bug_reports WHERE report_id = ?").get(ref2);
assert.deepEqual({ ...row2 }, { status: "info", reply: "Which mute % do you have?", replied_by: ID.staff });
const edited2 = calls.find((c) => c.method === "PATCH" && c.path === "/channels/700004/messages/8800");
assert.ok(edited2 && edited2.body.embeds[0].fields.some((x) => x.name === "Need more info"), "the inbox message says it too");
assert.deepEqual([deleted(), inboxOf(ref2)], [[], "8800"], "waiting for the player: it stays there");
assert.ok(calls.some((c) => c.path === "/channels/800001/messages" && /Need more info/.test(c.body.content)), "the player gets a DM");
assert.deepEqual((await (await staffGet("tok-staff")).json()).bugs, [], "answered: off the open list");
// Resolved in the app: gone from the inbox and from the developer's channel; Discord being down doesn't keep the DM back.
env.BUG_WEBHOOK_URL = HOOK;
down(true);
calls.length = 0;
r = await (await answer("tok-staff", ref2, { status: "norepro", text: "Works here" })).json();
assert.deepEqual(r, { ok: true, dm: true });
await settle();
assert.deepEqual(deleted(), ["/channels/700004/messages/8800", "hook/messages/8801"]);
assert.ok(calls.some((c) => c.path === "/channels/800001/messages" && /Can't reproduce/.test(c.body.content)), "the player still gets the DM");
assert.deepEqual([inboxOf(ref2), postsOf(ref2)], ["8800", ["8801"]], "not deleted yet");
down(false);
calls.length = 0;
await answer("tok-staff", ref2, { status: "fixed" });
await settle();
assert.deepEqual(deleted(), ["/channels/700004/messages/8800", "hook/messages/8801"]);
assert.deepEqual([inboxOf(ref2), postsOf(ref2), messages.has("8800")], [null, [], false]);
sb = await (await staffGet("tok-staff", "?show=all")).json();
assert.deepEqual(sb.bugs.map((b) => b.label), ["Fixed", "Fixed"], "still in GD Quiet");

// ---- a level's name is only text, and a new version of an add-on is tested again
calls.length = 0;
await post("/v1/share/completion", "tok-member", { level: "[free skins](https://evil.example)", difficulty: "easy" });
const posted = calls.find((c) => c.path === "/channels/700003/messages").body.embeds[0].description;
assert.ok(!/\[free skins\]\(/.test(posted) && !posted.includes("https://evil"), posted);
assert.ok(posted.includes("free skins"));

const lightsFor = async (tok) => (await (await worker.fetch(new Request("https://x/v1/addons/confidence", tok ? { headers: { Authorization: `Bearer ${tok}` } } : {}), env, ctx)).json()).tests.lights;
await post("/v1/addons/test", "tok-tester", { addon: "lights", version: "1.0.2", works: true });
const release = (tag) => ({ tag_name: tag, name: tag, prerelease: true, draft: false, published_at: "2026-12-24T00:00:00Z", body: "", assets: [] });
sqlite.prepare("INSERT OR REPLACE INTO release_cache (id, at, pushed, body) VALUES (1, ?, 1, ?)").run(Math.floor(Date.now() / 1000), JSON.stringify([release("v1.0.2-lights")]));
assert.equal((await lightsFor("tok-tester")).works, 1);
assert.equal((await lightsFor("tok-tester")).votes[0].works, true);
sqlite.prepare("UPDATE release_cache SET body = ?").run(JSON.stringify([release("v1.0.3-lights"), release("v1.0.2-lights")]));
let t2 = await lightsFor("tok-tester");
assert.deepEqual([t2.works, t2.broken, t2.votes], [0, 0, []], "votes for the old version don't count for the new one");
r = await (await post("/v1/addons/test", "tok-tester", { addon: "lights", version: "1.0.3", works: true })).json();
assert.equal(r.tests.lights.works, 1);

console.log("ok");
