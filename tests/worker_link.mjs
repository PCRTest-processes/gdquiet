// The app and the GD Quiet Discord linked further (cloudflare/src/link.js, challenge.js, races.js's
// /race), run under Node: D1 is SQLite, Supabase and Discord are fakes. Run by
// tests/test_known_problems.py; prints "ok" or exits non-zero.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const worker = (await import(new URL("src/index.js", ROOT))).default;
const bot = await import(new URL("src/bot.js", ROOT));
const racesMod = await import(new URL("src/races.js", ROOT));
const challengeMod = await import(new URL("src/challenge.js", ROOT));
const linkMod = await import(new URL("src/link.js", ROOT));
const staffMod = await import(new URL("src/staff.js", ROOT));
const notifyMod = await import(new URL("src/notify.js", ROOT));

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
  DB: { prepare: (sql) => stmt(sql), batch: async (list) => { const out = []; for (const s of list) out.push(await s.run()); return out; } },
  DISCORD_PUBLIC_KEY: pub, DISCORD_BOT_TOKEN: "bot", DISCORD_GUILD_ID: "555555", DISCORD_APPLICATION_ID: "424242",
  TEAM_ROLE_IDS: "801, 802, 803", ADMIN_KEY: "admin-key",   // (Staff, Developer, Beta Tester: by ID)
  SUPABASE_URL: "https://proj.supabase.co", SUPABASE_KEY: "sb_publishable_x", BOT_DATA_SECRET: "botsecret",
};
const waits = [];
const ctx = { waitUntil: (p) => waits.push(p) };
const settle = async () => { while (waits.length) await waits.shift(); };
const now = () => Math.floor(Date.now() / 1000);

const ID = { member: "930000000000000001", stranger: "930000000000000002", staff: "930000000000000003", friend: "930000000000000004" };
const TOKENS = { "tok-member": ID.member, "tok-stranger": ID.stranger, "tok-staff": ID.staff, "tok-friend": ID.friend,
  "eyJstaff.sign.in": ID.staff };   // (shaped like a real sign-in token: the status page only takes those)
const NAMES = { [ID.member]: "Ana", [ID.stranger]: "Sam", [ID.staff]: "Kit", [ID.friend]: "Bo" };
const ROLES = [
  { id: "555555", name: "@everyone", position: 0 }, { id: "801", name: "Staff", position: 9 }, { id: "803", name: "Beta Tester", position: 8 },
  { id: "810", name: "Extreme Demon", position: 7 }, { id: "811", name: "Insane Demon", position: 6 }, { id: "812", name: "Hard Demon", position: 5 },
  { id: "813", name: "Medium Demon", position: 4 }, { id: "814", name: "Easy Demon", position: 3 }, { id: "820", name: "GD Quiet User", position: 2 },
  { id: "899", name: "GD Quiet Bot", position: 10, managed: true },
  { id: "802", name: "Developer", position: 11 }, { id: "898", name: "Admins", position: 12, permissions: "8" },
];
const MEMBERS = { [ID.member]: ["814"], [ID.staff]: ["801"], [ID.friend]: [] };
const LEVELS = {
  [ID.member]: { levels: { "id:1": { name: "Bloodbath", level_id: "10565740", difficulty: "extreme_demon", stars: 10, gd_best: 100, gd_attempts: 4128 } }, leaderboard: false },
  [ID.friend]: { levels: { "id:2": { name: "Clubstep", level_id: "14", difficulty: "easy_demon", stars: 14, gd_best: 100, gd_attempts: 612 } }, leaderboard: true },
};
const FORUMS = [
  { id: "600001", type: 15, name: "help", flags: 16, available_tags: [{ id: "71", name: "Question" }, { id: "72", name: "Solved", moderated: true }] },
  { id: "600002", type: 15, name: "suggestions", flags: 0, available_tags: [{ id: "81", name: "Feature" }, { id: "82", name: "Add-on idea" }, { id: "83", name: "Planned", moderated: true }, { id: "84", name: "Done" }] },
  { id: "600003", type: 0, name: "general" },
];
const calls = [];
const threads = new Map();     // thread id -> its messages (newest first, as Discord gives them)
const messages = new Map();    // message id -> body
const dms = [];                // { to, body }
const dmChannels = new Map();
const threadState = new Map();   // thread id -> its last PATCH (tags, archived)
const NEWS = [];                 // #announcements, newest first
let nextId = 700000;
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  const body = init.body && typeof init.body === "string" ? JSON.parse(init.body) : undefined;
  if (url === "https://proj.supabase.co/auth/v1/user") {
    const id = TOKENS[(init.headers.Authorization || "").replace("Bearer ", "")];
    return id ? Response.json({ user_metadata: {}, identities: [{ provider: "discord", identity_data: { sub: id, full_name: NAMES[id] } }] })
      : new Response("{}", { status: 401 });
  }
  if (url.startsWith("https://proj.supabase.co/rest/v1/rpc/gdquiet_bot_levels")) {
    assert.equal(body.p_secret, "botsecret");
    return Response.json(LEVELS[body.p_discord_id] || null);
  }
  const path = url.replace("https://discord.com/api/v10", "");
  const method = init.method || "GET";
  calls.push({ method, path, body });
  if (path === "/guilds/555555/roles") return Response.json(ROLES);
  if (path === "/guilds/555555/channels") return Response.json(FORUMS);
  let m = /^\/guilds\/555555\/members\/(\d+)$/.exec(path);
  if (m) return MEMBERS[m[1]] ? Response.json({ roles: MEMBERS[m[1]] }) : new Response("{}", { status: 404 });
  m = /^\/guilds\/555555\/members\/(\d+)\/roles\/(\d+)$/.exec(path);
  if (m) {
    const held = MEMBERS[m[1]];
    if (method === "PUT" && !held.includes(m[2])) held.push(m[2]);
    if (method === "DELETE") MEMBERS[m[1]] = held.filter((r) => r !== m[2]);
    return new Response(null, { status: 204 });
  }
  m = /^\/channels\/(\d+)$/.exec(path);
  if (m && threads.has(m[1])) {
    if (method === "PATCH") { threadState.set(m[1], body); return Response.json({ id: m[1], ...body }); }
    return Response.json({ id: m[1], applied_tags: ["71"], last_message_id: threads.get(m[1])[0].id });
  }
  m = /^\/channels\/(\d+)\/messages\?after=(\d+)&limit=10$/.exec(path);
  if (m && threads.has(m[1])) return Response.json(threads.get(m[1]).filter((x) => BigInt(x.id) > BigInt(m[2])));
  if (path === "/channels/650009/messages?limit=5") return Response.json(NEWS);
  m = /^\/channels\/(\d+)\/threads$/.exec(path);
  if (m && method === "POST") {
    const id = String(nextId++);
    threads.set(id, [{ id, author: { id: "424242" }, content: body.message.content, embeds: body.message.embeds, timestamp: new Date().toISOString() }]);
    return Response.json({ id, parent_id: m[1], ...body });
  }
  if (path === "/users/@me/channels") {
    const id = String(nextId++);
    dmChannels.set(id, body.recipient_id);
    return Response.json({ id });
  }
  m = /^\/channels\/(\d+)\/messages(?:\?limit=50)?$/.exec(path);
  if (m && method === "GET") return threads.has(m[1]) ? Response.json(threads.get(m[1])) : new Response("{}", { status: 404 });
  if (m && method === "POST") {
    const id = String(nextId++);
    if (dmChannels.has(m[1])) dms.push({ to: dmChannels.get(m[1]), body });
    else if (threads.has(m[1])) threads.get(m[1]).unshift({ id, author: { id: "424242" }, content: body.content || "", embeds: body.embeds, timestamp: new Date().toISOString() });
    messages.set(id, { channel: m[1], ...body });
    return Response.json({ id });
  }
  m = /^\/channels\/(\d+)\/messages\/(\d+)(\/crosspost)?$/.exec(path);
  if (m && method === "PATCH") { messages.set(m[2], { channel: m[1], ...body }); return Response.json({ id: m[2] }); }
  if (m && m[3]) return Response.json({});
  throw new Error("unexpected fetch " + method + " " + url);
};
const call = (method, path, token, body) => worker.fetch(new Request("https://x" + path, { method, body: body === undefined ? undefined : JSON.stringify(body),
  headers: token ? { Authorization: "Bearer " + token } : {} }), env, ctx);
async function interact(body) {
  const text = JSON.stringify(body), ts = String(now());
  const sig = Buffer.from(await crypto.subtle.sign({ name: "Ed25519" }, keys.privateKey, new TextEncoder().encode(ts + text))).toString("hex");
  return (await worker.fetch(new Request("https://x/v1/discord/interactions", { method: "POST", body: text,
    headers: { "x-signature-ed25519": sig, "x-signature-timestamp": ts } }), env, ctx)).json();
}
const memberOf = (id, perms = "0") => ({ user: { id, global_name: NAMES[id], username: NAMES[id].toLowerCase() }, roles: MEMBERS[id] || [], permissions: perms });

// ---- 1. roles from GD Quiet: "GD Quiet User", and the demon flair role (opt-in)
let r = await (await call("POST", "/v1/discord/link", "tok-stranger", { demon_role: true, hardest_demon: "extreme_demon" })).json();
assert.equal(r.member, false, "not in the server: nothing to give");
assert.equal(calls.filter((c) => c.method === "PUT").length, 0);
assert.equal((await call("POST", "/v1/discord/link", "", {})).status, 401);

calls.length = 0;
r = await (await call("POST", "/v1/discord/link", "tok-member", { demon_role: true, hardest_demon: "extreme_demon", dm_addons: true, addons: ["lights", "Bad Id", "race"] })).json();
assert.equal(r.member, true);
assert.equal(r.demon_role, "Extreme Demon");
assert.deepEqual(MEMBERS[ID.member].sort(), ["810", "820"], "GD Quiet User and Extreme Demon given, the Easy Demon picked before taken off");
assert.deepEqual(r.roles, ["Extreme Demon", "GD Quiet User"], "the roles, top one first (not @everyone)");
assert.deepEqual(JSON.parse(sqlite.prepare("SELECT addons FROM discord_links WHERE discord_id = ?").get(ID.member).addons), ["lights", "race"]);
calls.length = 0;
await call("POST", "/v1/discord/link", "tok-member", { demon_role: true, hardest_demon: "extreme_demon", dm_addons: true, addons: ["lights"] });
assert.equal(calls.filter((c) => c.method === "PUT" || c.method === "DELETE").length, 0, "nothing changed: no role calls");
r = await (await call("POST", "/v1/discord/link", "tok-member", { demon_role: false, dm_addons: true, addons: ["lights"] })).json();
assert.equal(r.demon_role, "");
assert.deepEqual(MEMBERS[ID.member], ["820"], "turned off: the demon role GD Quiet gave goes");
r = await (await call("POST", "/v1/discord/link", "tok-friend", { demon_role: true, hardest_demon: "" })).json();
assert.deepEqual(MEMBERS[ID.friend], ["820"], "no demon beaten: just GD Quiet User");

// ---- 2. /v1/staff/me carries the role names
staffMod.forgetStaffCache();
r = await (await call("GET", "/v1/staff/me", "tok-staff")).json();
assert.deepEqual(r.roles, ["Staff"]);
assert.equal(r.staff, true);
assert.deepEqual([r.perks, r.gifted, r.booster], [staffMod.PERKS, false, false], "the team gets the perks, without being marked gifted");
r = await (await call("GET", "/v1/staff/me", "tok-member")).json();
assert.deepEqual(r.perks, [], "a member (GD Quiet User, a demon role) doesn't");
// A role that's only *called* Beta Tester (made by someone who can manage roles) gives nothing.
ROLES.push({ id: "877", name: "Beta Tester", position: 1 });
MEMBERS[ID.member].push("877");
staffMod.forgetStaffCache();
r = await (await call("GET", "/v1/staff/me", "tok-member")).json();
assert.deepEqual(r.perks, [], "not by a role's name: by its ID");
MEMBERS[ID.member] = MEMBERS[ID.member].filter((x) => x !== "877");
ROLES.pop();
staffMod.forgetStaffCache();
r = await (await call("GET", "/v1/admin/roles", "admin-key")).json();
assert.equal(r.roles[0].name, "Admins", "the server's roles, top first, with their IDs");
assert.ok(r.roles.some((x) => x.id === "803" && x.name === "Beta Tester"));
assert.equal((await call("GET", "/v1/admin/roles", "tok-staff")).status, 401);

// ---- 3. DMs: a new version of an add-on, to those who have it and asked
sqlite.prepare("INSERT INTO bot_guilds (guild_id, releases_channel, addons_channel, updated_at) VALUES ('555555', '650001', '650002', 0)").run();
sqlite.prepare("INSERT INTO bot_announced (tag, announced_at) VALUES ('v0.0.1', 0)").run();
const rel = (tag) => ({ tag_name: tag, prerelease: true, published_at: new Date().toISOString(), html_url: "https://github.com/x",
  body: `### What's New\n\nBetter\n\n<!-- gdquiet-addon {"id":"lights","name":"Lights"} -->` });
dms.length = 0;
await bot.announceReleases(env, [rel("v1.0.3-lights")]);
assert.deepEqual(dms.map((d) => d.to), [ID.member], "only the player with Lights who asked");
assert.match(dms[0].body.embeds[0].title, /Lights 1\.0\.3/);
assert.deepEqual(dms[0].body.allowed_mentions, { parse: [] });

// ---- 4. help from the app: a thread in #help, the answers back in the app, answering from the app
assert.equal((await call("POST", "/v1/help", "", { title: "x", text: "y" })).status, 401);
assert.equal((await call("POST", "/v1/help", "tok-stranger", { title: "Hi", text: "short" })).status, 400);
calls.length = 0;
r = await (await call("POST", "/v1/help", "tok-stranger", { title: "It doesn't mute Spotify", text: "I picked Spotify\n\nbut it keeps playing at 80%.",
  info: { app: "8.5.6", windows: "Windows 11 (26100)", addons: "lights 1.0.3" } })).json();
assert.equal(r.ok, true);
const made = calls.find((c) => c.path === "/channels/600001/threads");
assert.equal(made.body.name, "It doesn't mute Spotify");
assert.deepEqual(made.body.applied_tags, ["71"], "the forum needs a tag: Question (never a staff-only one)");
assert.equal(made.body.message.content, `Asked from GD Quiet by <@${ID.stranger}>`);
assert.equal(made.body.message.embeds[0].description, "I picked Spotify\n\nbut it keeps playing at 80%.", "line breaks kept");
assert.deepEqual(made.body.message.embeds[0].fields.map((f) => f.name), ["GD Quiet", "Windows", "Add-ons"]);
assert.deepEqual(made.body.message.allowed_mentions, { parse: [] });
threads.get(r.id).unshift({ id: "1", author: { id: ID.staff, global_name: "Kit" }, content: "Is Spotify in Apps to mute?", timestamp: "2026-12-24T10:00:00Z" });
let list = await (await call("GET", "/v1/help", "tok-stranger")).json();
assert.equal(list.threads.length, 1);
assert.deepEqual(list.threads[0].answers.map((a) => [a.name, a.text, a.you]), [["Kit", "Is Spotify in Apps to mute?", false]]);
assert.equal((await call("POST", `/v1/help/${r.id}/reply`, "tok-member", { text: "Not mine" })).status, 404, "only your own questions");
assert.equal((await call("POST", `/v1/help/${r.id}/reply`, "tok-stranger", { text: "Yes, it's ticked." })).status, 200);
list = await (await call("GET", "/v1/help", "tok-stranger")).json();
assert.deepEqual(list.threads[0].answers.map((a) => [a.text, a.you]), [["Is Spotify in Apps to mute?", false], ["Yes, it's ticked.", true]]);
// "This answered it": the Solved tag (staff-only, but the bot puts it on) and closed.
assert.equal((await call("POST", `/v1/help/${r.id}/solved`, "tok-member", {})).status, 404, "only your own");
assert.equal((await call("POST", `/v1/help/${r.id}/solved`, "tok-stranger", {})).status, 200);
assert.deepEqual(threadState.get(r.id), { applied_tags: ["71", "72"], archived: true });
assert.match(threads.get(r.id)[0].embeds[0].description, /says this answered it/);
list = await (await call("GET", "/v1/help", "tok-stranger")).json();
assert.equal(list.threads[0].solved, true);
await call("POST", "/v1/help", "tok-stranger", { title: "Second one", text: "Another question here" });
await call("POST", "/v1/help", "tok-stranger", { title: "Third one", text: "Another question here" });
assert.equal((await call("POST", "/v1/help", "tok-stranger", { title: "Fourth one", text: "Another question here" })).status, 429, "3 a day");

// ---- 5. suggestions: the forum's tags (not the staff-only ones), a post with the tag picked
r = await (await call("GET", "/v1/suggest")).json();
assert.deepEqual(r.tags.map((t) => t.name), ["Feature", "Add-on idea"]);   // (not Planned, staff-only, nor Done, a decision)
r = await (await call("POST", "/v1/suggest", "tok-member", { title: "Self-marked idea", text: "Trying to mark it done.", tag: "84" })).json();
assert.equal(calls.filter((c) => c.path === "/channels/600002/threads").pop().body.applied_tags, undefined, "a decision tag isn't put on");
calls.length = 0;
r = await (await call("POST", "/v1/suggest", "tok-member", { title: "A dark mode for the overlay", text: "The OBS overlay could have a dark look.", tag: "82" })).json();
assert.equal(r.ok, true);
let post = calls.find((c) => c.path === "/channels/600002/threads");
assert.deepEqual(post.body.applied_tags, ["82"]);
await call("POST", "/v1/suggest", "tok-member", { title: "Another idea", text: "Something else entirely.", tag: "83" });
post = calls.filter((c) => c.path === "/channels/600002/threads").pop();
assert.equal(post.body.applied_tags, undefined, "a staff-only tag isn't put on, and this forum needs none");

// ---- 6. /profile: your own always; someone else's only if they're on the leaderboard
let res = await interact({ type: 2, guild_id: "555555", member: memberOf(ID.member), data: { name: "profile" } });
assert.equal(res.data.embeds[0].fields[0].value, "**Bloodbath** (Extreme Demon)");
res = await interact({ type: 2, guild_id: "555555", member: memberOf(ID.friend), data: { name: "profile", options: [{ name: "user", value: ID.member }],
  resolved: { users: { [ID.member]: { id: ID.member, global_name: "Ana" } } } } });
assert.match(res.data.content, /Ana's card is private/);
res = await interact({ type: 2, guild_id: "555555", member: memberOf(ID.member), data: { name: "profile", options: [{ name: "user", value: ID.friend }],
  resolved: { users: { [ID.friend]: { id: ID.friend, global_name: "Bo", avatar: "abc" } }, members: { [ID.friend]: { roles: ["803"] } } } } });
assert.equal(res.data.embeds[0].author.name, "Bo · Beta Tester");
assert.equal(res.data.embeds[0].thumbnail.url, `https://cdn.discordapp.com/avatars/${ID.friend}/abc.png?size=128`);
res = await interact({ type: 2, guild_id: "555555", member: memberOf(ID.member), data: { name: "profile", options: [{ name: "user", value: ID.friend }],
  resolved: { users: { [ID.friend]: { id: ID.friend, global_name: "Bo" } }, members: { [ID.friend]: { roles: ["803"], premium_since: "2026-12-01T00:00:00Z" } } } } });
assert.equal(res.data.embeds[0].author.name, "Bo · Beta Tester · Booster", "boosting shows on the card");

// ---- 7. /race: a race with a Join button; joining there; the standings; the end, with DMs
calls.length = 0;
res = await interact({ type: 2, guild_id: "555555", channel_id: "640001", member: memberOf(ID.member),
  data: { name: "race", options: [{ name: "level", value: "Bloodbath" }, { name: "level_id", value: "10565740" }, { name: "hours", value: 3 }] } });
const code = /code \*\*([A-Z0-9]{8})\*\*/.exec(res.data.content)[1];
const racePost = calls.find((c) => c.path === "/channels/640001/messages" && c.method === "POST");
assert.equal(racePost.body.components[0].components[0].custom_id, `race:join:${code}`);
assert.match(racePost.body.embeds[0].description, new RegExp(`Code \\*\\*${code}\\*\\*`));
res = await interact({ type: 3, guild_id: "555555", channel_id: "640001", member: memberOf(ID.friend), data: { custom_id: `race:join:${code}` } });
assert.match(res.data.content, /You're in!/);
await settle();
// The race shows in GD Quiet for the same Discord account, and its numbers come in from there.
sqlite.prepare("UPDATE race_posts SET edited_at = 0").run();
r = await (await call("POST", "/v1/races/sync", "tok-friend", { progress: [{ code, best: 61.5, attempts: 40 }] })).json();
assert.deepEqual(r.races[0].members.map((m) => m.name).sort(), ["Ana", "Bo"]);
await settle();
const edited = [...messages.values()].filter((v) => v.channel === "640001" && v.embeds && v.embeds[0].author.name === "Friend race").pop();
assert.match(edited.embeds[0].description, /\*\*1\.\*\* Bo · 61\.5% · 40 attempts/);
// The end: final standings, and a DM for the one who asked (Ana has DMs for add-ons only).
sqlite.prepare("UPDATE discord_links SET dm_races = 1 WHERE discord_id = ?").run(ID.friend);
sqlite.prepare("UPDATE races SET ends_at = ? WHERE code = ?").run(now() - 5, code);
dms.length = 0;
assert.equal(await racesMod.finishRaces(env), 1);
assert.equal(await racesMod.finishRaces(env), 0, "once");
const final = [...messages.values()].filter((v) => v.channel === "640001" && v.embeds && v.embeds[0].author.name === "Friend race: final standings").pop();
assert.ok(final, "the message says the final standings");
assert.deepEqual(final.components, [], "no Join button any more");
assert.deepEqual(dms.map((d) => d.to), [ID.friend]);

// ---- 8. the weekly challenge
res = await interact({ type: 2, guild_id: "555555", channel_id: "640002", member: memberOf(ID.member),
  data: { name: "challenge", options: [{ name: "start", type: 1, options: [{ name: "level", value: "Clubstep" }, { name: "level_id", value: "14" }] }] } });
assert.match(res.data.content, /Only staff/);
res = await interact({ type: 2, guild_id: "555555", channel_id: "640002", member: memberOf(ID.staff),
  data: { name: "challenge", options: [{ name: "start", type: 1, options: [{ name: "level", value: "Clubstep" }, { name: "level_id", value: "14" }, { name: "days", value: 7 }] }] } });
assert.match(res.data.content, /Started: \*\*Clubstep\*\* for 7 days/);
let ch = (await (await call("GET", "/v1/challenge", "tok-member")).json()).challenge;
assert.deepEqual([ch.level, ch.level_id, ch.over, ch.standings.length, ch.you], ["Clubstep", "14", false, 0, null]);
assert.equal((await call("POST", "/v1/challenge/best", "", { id: ch.id, best: 50, attempts: 3 })).status, 401);
assert.equal((await call("POST", "/v1/challenge/best", "tok-member", { id: ch.id, best: 140, attempts: 3 })).status, 400);
await call("POST", "/v1/challenge/best", "tok-member", { id: ch.id, best: 72.25, attempts: 30 });
await call("POST", "/v1/challenge/best", "tok-member", { id: ch.id, best: 40, attempts: 10 });   // a PC that knows less
await call("POST", "/v1/challenge/best", "tok-friend", { id: ch.id, best: 100, attempts: 90 });
await settle();
ch = (await (await call("GET", "/v1/challenge", "tok-member")).json()).challenge;
assert.deepEqual(ch.standings.map((s) => [s.name, s.best, s.attempts, s.you]), [["Bo", 100, 90, false], ["Ana", 72.25, 30, true]]);
assert.deepEqual(ch.you, { best: 72.25, attempts: 30 }, "never down");
res = await interact({ type: 2, guild_id: "555555", member: memberOf(ID.friend), data: { name: "challenge", options: [{ name: "show", type: 1 }] } });
assert.match(res.data.embeds[0].description, /\*\*1\.\*\* Bo · beaten · 90 attempts/);
sqlite.prepare("UPDATE challenges SET ends_at = ?").run(now() - 5);
calls.length = 0;
assert.equal(await challengeMod.finishChallenges(env), 1);
assert.equal(await challengeMod.finishChallenges(env), 0, "once");
const winners = calls.find((c) => c.path === "/channels/640002/messages" && c.method === "POST");
assert.match(winners.body.content, new RegExp(`First: <@${ID.friend}> \\(beaten\\) · Second: <@${ID.member}> \\(72\\.25%\\)`));
assert.deepEqual(winners.body.allowed_mentions, { parse: [] }, "names, never pings");
ch = (await (await call("GET", "/v1/challenge")).json()).challenge;
assert.equal(ch.over, true, "the results still show in the app for a while");
assert.equal((await call("POST", "/v1/challenge/best", "tok-member", { id: ch.id, best: 99, attempts: 31 })).status, 409, "over: nothing more counts");

// ---- 8b. the queue: the next challenge starts by itself when the one running ends
res = await interact({ type: 2, guild_id: "555555", channel_id: "640003", member: memberOf(ID.member),
  data: { name: "challenge", options: [{ name: "queue", type: 1, options: [{ name: "level", value: "Nope" }, { name: "level_id", value: "1" }] }] } });
assert.match(res.data.content, /Only staff/);
res = await interact({ type: 2, guild_id: "555555", channel_id: "640003", member: memberOf(ID.staff),
  data: { name: "challenge", options: [{ name: "queue", type: 1, options: [{ name: "level", value: "Theory of Everything" }, { name: "level_id", value: "3" }] }] } });
assert.match(res.data.content, /Nothing was running, so \*\*Theory of Everything\*\* started now/);
res = await interact({ type: 2, guild_id: "555555", channel_id: "640003", member: memberOf(ID.staff),
  data: { name: "challenge", options: [{ name: "queue", type: 1, options: [{ name: "level", value: "Deadlocked" }, { name: "level_id", value: "20" }, { name: "days", value: 3 }] }] } });
assert.match(res.data.content, /Queued: \*\*Deadlocked\*\* \(3 days\), number 1 in line/);
res = await interact({ type: 2, guild_id: "555555", member: memberOf(ID.friend), data: { name: "challenge", options: [{ name: "show", type: 1 }] } });
assert.equal(res.data.embeds[0].footer.text, "Next up: Deadlocked");
sqlite.prepare("UPDATE challenges SET ends_at = ? WHERE finished = 0").run(now() - 5);
await challengeMod.finishChallenges(env);
ch = (await (await call("GET", "/v1/challenge")).json()).challenge;
assert.deepEqual([ch.level, ch.over], ["Deadlocked", false], "the next one started by itself");
assert.ok(ch.ends_at - ch.starts_at === 3 * 86400);
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM challenge_queue").get().n, 0);
// Two requests at the very moment one ends, with two queued: only one starts (the other stays queued).
for (const lv of ["Cataclysm", "Acu"]) {
  await interact({ type: 2, guild_id: "555555", channel_id: "640003", member: memberOf(ID.staff),
    data: { name: "challenge", options: [{ name: "queue", type: 1, options: [{ name: "level", value: lv }, { name: "level_id", value: "9" }] }] } });
}
sqlite.prepare("UPDATE challenges SET ends_at = ? WHERE finished = 0").run(now() - 5);
await Promise.all([challengeMod.finishChallenges(env), challengeMod.finishChallenges(env), call("GET", "/v1/challenge")]);
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM challenges WHERE finished = 0 AND ends_at > ?").get(now()).n, 1, "one running");
assert.deepEqual(sqlite.prepare("SELECT level FROM challenge_queue").all().map((r) => r.level), ["Acu"], "the other still waits");

// ---- 8c. the status page from the app: an Administrator of the server only (Staff > Status page)
staffMod.forgetStaffCache();
assert.equal((await call("GET", "/v1/admin/status", "eyJstaff.sign.in")).status, 401, "Staff alone can't");
MEMBERS[ID.staff].push("802");
staffMod.forgetStaffCache();
assert.equal((await call("GET", "/v1/admin/status", "eyJstaff.sign.in")).status, 401, "nor a role that's only called Developer");
MEMBERS[ID.staff].push("898");
staffMod.forgetStaffCache();
assert.equal((await call("GET", "/v1/admin/status", "tok-staff")).status, 401, "only something shaped like a sign-in token");
assert.equal((await call("GET", "/v1/admin/status", "eyJstaff.sign.in")).status, 200, "an Administrator can");
assert.equal((await call("POST", "/v1/admin/status", "eyJstaff.sign.in", { component: "windows-app", status: "problems", message: "Slow to open" })).status, 200);
await call("POST", "/v1/admin/status", "eyJstaff.sign.in", { component: "windows-app", status: "working" });
MEMBERS[ID.staff] = MEMBERS[ID.staff].filter((r) => r !== "802" && r !== "898");
staffMod.forgetStaffCache();

// ---- 8d. supporters' extras: a /profile card colour, bigger Friend races (Developer counts as a supporter here)
MEMBERS[ID.friend].push("802");
staffMod.forgetStaffCache();
await call("POST", "/v1/discord/link", "tok-friend", { profile_color: "#FF8800" });
res = await interact({ type: 2, guild_id: "555555", member: memberOf(ID.member), data: { name: "profile", options: [{ name: "user", value: ID.friend }],
  resolved: { users: { [ID.friend]: { id: ID.friend, global_name: "Bo" } }, members: { [ID.friend]: { roles: ["802"] } } } } });
assert.equal(res.data.embeds[0].color, 0xff8800, "their own colour");
await call("POST", "/v1/discord/link", "tok-stranger", { profile_color: "#123456" });
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM profile_prefs WHERE discord_id = ?").get(ID.stranger).n, 0, "not a supporter: not kept");
await call("POST", "/v1/discord/link", "tok-friend", { profile_color: "" });
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM profile_prefs WHERE discord_id = ?").get(ID.friend).n, 0, "back to the usual one");
// Bigger races: a supporter's race holds 20, and they can be in 10 at once.
r = await (await call("POST", "/v1/races", "tok-friend", { level: "Big race", level_id: "1", hours: 24 })).json();
const bigCode = r.races.find((x) => x.level === "Big race").code;
for (let i = 0; i < 12; i++) sqlite.prepare("INSERT INTO race_members (code, discord_id, name, joined_at) VALUES (?, ?, 'x', ?)").run(bigCode, String(990000 + i), now() + 10 + i);
r = await call("POST", "/v1/races/join", "tok-member", { code: bigCode });
assert.equal(r.status, 200, "past 10 players: still room in a supporter's race");
for (let i = 0; i < 4; i++) await call("POST", "/v1/races", "tok-friend", { level: "More " + i, level_id: "1", hours: 24 });
r = await (await call("POST", "/v1/races", "tok-friend", { level: "Sixth", level_id: "1", hours: 24 })).json();
assert.ok(!r.error, "a sixth race at once, for a supporter");
MEMBERS[ID.friend] = MEMBERS[ID.friend].filter((x) => x !== "802");
staffMod.forgetStaffCache();

// ---- 8e. more DMs, for those who asked: help answers, the challenge's end, new versions, news
await call("POST", "/v1/discord/link", "tok-stranger", { dm_help: true, dm_challenge: true, dm_updates: true, dm_news: true });
assert.deepEqual({ ...sqlite.prepare("SELECT help, challenge, updates, news FROM dm_more WHERE discord_id = ?").get(ID.stranger) },
                 { help: 1, challenge: 1, updates: 1, news: 1 });
// A help answer: someone else writes in the thread; the next look DMs the player once.
sqlite.prepare("DELETE FROM bot_posts").run();   // (a new day: they asked 3 questions above)
r = await (await call("POST", "/v1/help", "tok-stranger", { title: "DM me the answer", text: "Testing the DM for answers" })).json();
const tid = r.id;
assert.equal(sqlite.prepare("SELECT last_message FROM help_seen WHERE thread_id = ?").get(tid).last_message, tid);
dms.length = 0;
await notifyMod.checkHelpAnswers(env);
assert.equal(dms.length, 0, "nothing new yet");
threads.get(tid).unshift({ id: String(BigInt(tid) + 5n), author: { id: ID.staff, global_name: "Kit" }, content: "Try turning it off and on", timestamp: "x" });
await notifyMod.checkHelpAnswers(env);
assert.equal(dms.length, 1);
assert.equal(dms[0].to, ID.stranger);
assert.match(dms[0].body.content, /^Kit answered your question "DM me the answer" in the GD Quiet Discord:\nTry turning it off and on/);
await notifyMod.checkHelpAnswers(env);
assert.equal(dms.length, 1, "told once");
threads.get(tid).unshift({ id: String(BigInt(tid) + 9n), author: { id: ID.stranger }, content: "Thanks", timestamp: "x" });
await notifyMod.checkHelpAnswers(env);
assert.equal(dms.length, 1, "their own answer isn't news to them");
// News: the first look only remembers; a new post is DMed.
env.ANNOUNCEMENTS_CHANNEL_ID = "650009";
NEWS.push({ id: "900", content: "Old news" });
dms.length = 0;
await notifyMod.checkNews(env);
assert.equal(dms.length, 0, "the first look only remembers");
NEWS.unshift({ id: "901", content: "**8.6.3 is out!**" });
await notifyMod.checkNews(env);
assert.deepEqual(dms.map((d) => d.to), [ID.stranger]);
assert.match(dms[0].body.content, /^News from the GD Quiet Discord:\n\*\*8\.6\.3 is out!\*\*/);
// A new GD Quiet version.
dms.length = 0;
await bot.announceReleases(env, [{ tag_name: "v8.9.1", prerelease: false, published_at: new Date().toISOString(), body: "### What's New\n\nThings" }]);
assert.deepEqual(dms.map((d) => d.to), [ID.stranger]);
assert.match(dms[0].body.embeds[0].title, /GD Quiet 8\.9\.1 is out/);
// The weekly challenge ends: their place.
sqlite.prepare("INSERT INTO challenges (level, level_id, starts_at, ends_at, channel_id) VALUES ('Nine Circles', '4284013', ?, ?, '')").run(now() - 100, now() + 100);
const cid = sqlite.prepare("SELECT id FROM challenges ORDER BY id DESC LIMIT 1").get().id;
sqlite.prepare("INSERT INTO challenge_entries (challenge_id, discord_id, name, best, attempts, updated_at) VALUES (?, ?, 'Bo', 80, 50, 1), (?, ?, 'Sam', 42.5, 30, 2)")
  .run(cid, ID.friend, cid, ID.stranger);
sqlite.prepare("UPDATE challenges SET ends_at = ? WHERE id = ?").run(now() - 5, cid);
dms.length = 0;
const ran = await notifyMod.everyFewMinutes(env);
assert.equal(ran.challenges, 1, "the timer wraps it up");
assert.deepEqual(dms.map((d) => d.to), [ID.stranger], "only the one who asked");
assert.match(dms[0].body.content, /you came \*\*2\*\* of 2 \(you got 42\.5% in 30 attempts\)/);
delete env.ANNOUNCEMENTS_CHANNEL_ID;

// ---- 9. signed out of GD Quiet: the roles GD Quiet gave are taken back, no more DMs
MEMBERS[ID.member].push("812");
sqlite.prepare("UPDATE discord_links SET demon_role = 'Hard Demon' WHERE discord_id = ?").run(ID.member);
assert.equal((await call("POST", "/v1/discord/unlink", "tok-member", {})).status, 200);
assert.deepEqual(MEMBERS[ID.member], [], "GD Quiet User and the demon role it gave");
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM discord_links WHERE discord_id = ?").get(ID.member).n, 0);

linkMod.forgetLinkCaches();
console.log("ok");
