// The three kinds of new version and their roles (cloudflare/src/update_roles.js): which kind a version
// is, which role its post pings, the "Update roles" menu, and the one "Updates" role replaced by them.
// D1 is SQLite (with cloudflare/schema.sql), Discord is a fake. Prints "ok" or exits non-zero.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const worker = (await import(new URL("src/index.js", ROOT))).default;
const bot = await import(new URL("src/bot.js", ROOT));
const roles = await import(new URL("src/update_roles.js", ROOT));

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
const env = {
  DB: { prepare: (sql) => stmt(sql) }, ADMIN_KEY: "admin", PUBLISH_KEY: "pub", DISCORD_APPLICATION_ID: "999", DISCORD_GUILD_ID: "555555", DISCORD_BOT_TOKEN: "token-1",
  DISCORD_PUBLIC_KEY: Buffer.from(await crypto.subtle.exportKey("raw", keys.publicKey)).toString("hex"),
  FILES: { get: async () => null, put: async () => {}, list: async () => ({ objects: [], truncated: false }), delete: async () => {} },
};
const waits = [];
const ctx = { waitUntil: (p) => waits.push(p) };

// ---- a fake Discord: roles, members, messages, and the questions someone joining is asked
const OLD = "901", ADDONS = "902", STREAMER = "903";
let calls = [];
let nextId = 5000;
let guildRoles = [];
let members = [];
let onboarding = {};
let onPut = null;          // what Discord makes of new questions (null: takes them as asked)
let mayManage = "268435488";   // (Manage Roles and Manage Server)
let noRoleMaking = false;
const no = (status) => new Response('{"message": "no"}', { status });
globalThis.fetch = async (url, init = {}) => {
  const path = String(url).replace("https://discord.com/api/v10", "");
  assert.ok(path.startsWith("/"), `unexpected fetch ${url}`);
  const method = init.method, body = init.body ? JSON.parse(init.body) : undefined;
  calls.push({ method, path, body });
  if (path === "/guilds/555555/roles") {
    if (method === "GET") return Response.json(guildRoles);
    if (method === "POST") { if (noRoleMaking) return no(403); const r = { id: String(nextId++), position: 1, ...body }; guildRoles.push(r); return Response.json(r); }
    for (const x of body) guildRoles.find((r) => r.id === x.id).position = x.position;
    return Response.json(guildRoles);
  }
  let m = /^\/guilds\/555555\/roles\/(\d+)$/.exec(path);
  if (m && method === "DELETE") { guildRoles = guildRoles.filter((r) => r.id !== m[1]); return new Response(null, { status: 204 }); }
  if (path.startsWith("/guilds/555555/members?")) return Response.json(members);
  m = /^\/guilds\/555555\/members\/(\d+)\/roles\/(\d+)$/.exec(path);
  if (m) {
    const who = members.find((x) => x.user.id === m[1]);
    who.roles = who.roles.filter((r) => r !== m[2]);
    if (method === "PUT") who.roles.push(m[2]);
    return new Response(null, { status: 204 });
  }
  if (path === "/users/@me/guilds?limit=200") return Response.json([{ id: "444", permissions: "0" }, { id: "555555", permissions: mayManage }]);
  if (path === "/guilds/555555/onboarding") {
    if (method === "GET") return Response.json(onboarding);
    assert.deepEqual(Object.keys(body), ["prompts"], "only the questions are sent");
    const made = (onPut || ((b) => b))(body);
    if (!made) return no(403);
    // (Read back, an answer's emoji is one object again, new answers have an id, and spaces at the end are gone.)
    onboarding = { ...onboarding, ...made, prompts: made.prompts.map((p) => ({ ...p, title: p.title.trim(), options: p.options.map(({ emoji_id, emoji_name, emoji_animated, ...o }) =>
      ({ id: String(nextId++), ...o, emoji: { id: emoji_id ?? null, name: emoji_name ?? null, animated: emoji_animated ?? false } })) })) };
    return Response.json(onboarding);
  }
  if (/^\/channels\/\d+\/messages(\/\d+\/crosspost)?$/.test(path) && method === "POST") return Response.json({ id: String(nextId++) });
  throw new Error(`unexpected fetch ${method} ${path}`);
};
async function signed(body) {
  const text = JSON.stringify(body), ts = String(Math.floor(Date.now() / 1000));
  const sig = Buffer.from(await crypto.subtle.sign({ name: "Ed25519" }, keys.privateKey, new TextEncoder().encode(ts + text))).toString("hex");
  const resp = await worker.fetch(new Request("https://x/v1/discord/interactions", { method: "POST", body: text,
    headers: { "x-signature-ed25519": sig, "x-signature-timestamp": ts } }), env, ctx);
  return resp.json();
}
const rel = (tag, extra = {}) => ({ tag_name: tag, name: tag, body: "### What's New\n- A thing", html_url: `https://github.com/x/releases/tag/${tag}`, assets: [],
  published_at: new Date().toISOString(), created_at: new Date().toISOString(), prerelease: /-/.test(tag), ...extra });
let list = [];
const release = async (...tags) => {   // the build's push, and the posts it made in #releases
  list = [...tags.map((t) => rel(t)), ...list];
  calls = [];
  const r = await worker.fetch(new Request("https://x/v1/admin/releases", { method: "POST", body: JSON.stringify(list), headers: { Authorization: "Bearer pub" } }), env, ctx);
  assert.equal(r.status, 200, await r.clone().text());
  while (waits.length) await waits.shift();
  return calls.filter((c) => c.path === "/channels/222222/messages").map((c) => c.body);
};
const replace = async (body, key = "admin") => {
  calls = [];
  const r = await worker.fetch(new Request("https://x/v1/admin/update-roles/replace", { method: "POST", body: body && JSON.stringify(body), headers: { Authorization: `Bearer ${key}` } }), env, ctx);
  return { status: r.status, ...(await r.json()) };
};

// ---- which number changed, against the version before it
const kind = (tag, ...before) => (roles.updateKind(tag, before.map((t) => rel(t))) || {}).kind;
assert.equal(kind("v8.8.6", "v8.8.6", "v8.8.5", "v8.8.4", "v1.0.3-warmup"), "small");
assert.equal(kind("v9.1.0", "v9.0.9", "v9.0.8"), "medium");
assert.deepEqual([kind("v8.9.0", "v8.8.9"), kind("v8.9.0"), kind("v8.9.1", "v8.9.0")], ["small", "small", "small"], "8.9.0 only follows 8.8.9: said to be a small one");
assert.deepEqual([kind("v9.0.0", "v8.9.9"), kind("v9.0.0")], ["small", "small"], "9.0.0 too: it only follows 8.9.9");
assert.equal(kind("v10.0.0", "v9.9.9", "v9.9.8"), "major");
assert.equal(kind("v8.9.1", "v8.8.5"), "medium", "8.9.0 was skipped: the middle number is what changed");
assert.equal(kind("v8.8.6", "v8.9.0", "v8.8.5"), "small", "a newer one doesn't count");
assert.equal(roles.updateKind("v9.0.1", [rel("v9.0.0", { prerelease: true }), rel("v8.9.9")]).kind, "small", "the fix of one held back: a pre-release meanwhile");
assert.equal(roles.updateKind("v8.8.6", [rel("v8.8.5", { draft: true }), rel("v8.7.9")]).kind, "medium", "nor one that never came out");
assert.deepEqual([kind("v8.8.6"), kind("v9.1.0"), kind("v10.0.0")], ["small", "medium", "major"], "with nothing to compare, its own numbers");
assert.equal(kind("v1.0.3-warmup", "v8.8.5"), undefined, "an add-on isn't one of them");

// ---- /setup with one role for every version: that one is pinged, and there's nothing to pick
const setup = (options) => signed({ type: 2, guild_id: "555555", member: { permissions: "32" }, data: { name: "setup", options } });
guildRoles = [{ id: OLD, name: "Updates", color: 0x111111, position: 5 }, { id: ADDONS, name: "Add-on Updates", color: 0, position: 3 }, { id: STREAMER, name: "Streamer", color: 0, position: 15 }];
list = [rel("v8.8.4")];
sqlite.prepare("INSERT INTO bot_guilds (guild_id, releases_channel, ping_role, addon_role, updated_at) VALUES ('555555', '222222', ?, ?, 1)").run(OLD, ADDONS);
let out = await setup([{ name: "releases_role", value: OLD }]);
assert.match(out.data.content, /Pinged for new GD Quiet versions: <@&901>/);
assert.ok(!out.data.content.includes("Update roles"), out.data.content);
let [post] = await release("v8.8.5");
assert.equal(post.content, `<@&${OLD}>`);
assert.equal(post.components, undefined);
assert.equal(post.embeds[0].author.name, "Small update", "its kind is said either way");
const click = (id, extra = {}) => signed({ type: 3, guild_id: "555555", member: { user: { id: "1" }, roles: ["777"], ...extra.member }, data: { custom_id: id, component_type: 3, ...extra.data } });
out = await click("updates:roles");
assert.deepEqual([out.type, out.data.flags, out.data.content], [4, 64, "There are no update roles to pick in this server."]);
assert.equal(guildRoles.length, 3, "no roles made where one role does it all");

// ---- "Updates" replaced by the three: first a look, which changes nothing
const emoji = (name) => ({ id: null, name, animated: false });
const answer = (id, title, role_ids, e = null, more = {}) => ({ id, title, description: "", role_ids, channel_ids: [], emoji: e || { id: null, name: null, animated: false }, ...more });
const questions = () => [
  { id: "10", type: 0, title: "What do you want pings for?", single_select: false, required: true, in_onboarding: true,
    options: [answer("11", "New GD Quiet versions", [OLD], emoji("🎮")), answer("12", "New add-ons", [ADDONS], { id: "7001", name: "puzzle", animated: true })] },
  { id: "20", type: 0, title: "Do you stream? ", single_select: true, required: false, in_onboarding: true,
    options: [answer("21", "I stream", [STREAMER], null, { description: "Live" }), answer("22", "No", [], null, { channel_ids: ["222222"] })] },
];
const fresh = () => ({ guild_id: "555555", prompts: questions(), default_channel_ids: ["222222"], enabled: true, mode: 0, below_requirements: false });
const trimmed = () => { const o = fresh(); o.prompts[1].title = "Do you stream?"; return o; };
onboarding = fresh();
members = [{ user: { id: "1" }, roles: [OLD, "777"] }, { user: { id: "2" }, roles: [] }, { user: { id: "3" }, roles: [OLD, ADDONS] }];
assert.equal((await replace({ dry: false }, "wrong")).status, 401);
for (const body of [undefined, {}, { dry: true }, { dry: "false" }]) {
  out = await replace(body);
  assert.deepEqual([out.dry, out.role, out.members, out.offered_when_joining], [true, { id: OLD, name: "Updates", color: 0x111111, position: 5 }, 2, true]);
  assert.equal(out.may_change_the_question, true);
  assert.ok(calls.every((c) => c.method === "GET"), "a look changes nothing");
}
mayManage = "268435456";   // (Manage Roles only)
assert.equal((await replace({})).may_change_the_question, false);

// ---- the join question can't be changed, or Discord doesn't keep it as asked: it stops there, as it was
const untouched = () => [guildRoles.some((r) => r.id === OLD), sqlite.prepare("SELECT ping_role FROM bot_guilds").get().ping_role, members.map((m) => m.roles.length)];
onPut = () => null;
out = await replace({ dry: false });
assert.match(out.error, /^the join question couldn't be changed: Discord said 403/);
assert.deepEqual([untouched(), onboarding], [[true, OLD, [2, 0, 2]], fresh()]);
onPut = (b) => { onPut = null; return { ...b, prompts: b.prompts.slice(0, 1) }; };   // (loses a question, once)
out = await replace({ dry: false });
assert.match(out.error, /put back as it was$/);
assert.deepEqual([untouched(), onboarding], [[true, OLD, [2, 0, 2]], trimmed()], "every question and answer as it was, and the old role still pinged");

// ---- and for real
onboarding = fresh();
out = await replace({ dry: false });
assert.deepEqual([out.error, out.question_changed, out.deleted, out.members], [undefined, true, true, 2]);
const three = Object.fromEntries(sqlite.prepare("SELECT kind, role_id FROM bot_update_roles WHERE guild_id = '555555'").all().map((r) => [r.kind, r.role_id]));
assert.deepEqual(Object.keys(three).sort(), ["major", "medium", "small"]);
assert.deepEqual(out.roles, three);
assert.deepEqual(guildRoles.map((r) => [r.name, r.position]), [["Add-on Updates", 3], ["Streamer", 15], ["Major Updates", 5], ["Medium Updates", 5], ["Small Updates", 5]],
  "each made once however often it ran, in the old one's place, and no other role moved");
assert.ok(guildRoles.slice(2).every((r) => r.mentionable === true && r.permissions === "0" && typeof r.color === "number"));
const all3 = [three.major, three.medium, three.small];
assert.deepEqual(members.map((m) => m.roles.filter((r) => r !== OLD)), [["777", ...all3], [], [ADDONS, ...all3]], "whoever had it is pinged for the same as before, nobody else for anything");
assert.equal(sqlite.prepare("SELECT ping_role FROM bot_guilds").get().ping_role, null);
// The join question: an answer for each of the three in the old one's place, everything else as it was.
const [pings, stream] = onboarding.prompts;
assert.deepEqual(pings.options.map((o) => [o.title, o.role_ids, o.emoji.name]), [
  ["Major Updates", [three.major], "🎮"], ["Medium Updates", [three.medium], "🎮"], ["Small Updates", [three.small], "🎮"], ["New add-ons", [ADDONS], "puzzle"]]);
assert.equal(pings.options[0].id, "11");
assert.ok(new Set(pings.options.map((o) => o.id)).size === 4 && pings.options.every((o) => o.title.length <= 50 && (o.description || "").length <= 100), "within Discord's limits");
assert.deepEqual(stream, trimmed().prompts[1]);
assert.deepEqual([pings.title, pings.required, onboarding.enabled, onboarding.mode, onboarding.default_channel_ids], ["What do you want pings for?", true, true, 0, ["222222"]]);
// (A question with only one answer allowed: that answer gives all three.)
const one = roles.swapQuestions([{ ...questions()[0], single_select: true }], OLD, three)[0].options;
assert.deepEqual(one.map((o) => [o.id, o.title, o.role_ids]), [["11", "New GD Quiet versions", all3], ["12", "New add-ons", [ADDONS]]]);
// Run once more: nothing left to do.
out = await replace({ dry: false });
assert.equal(out.done, true);
assert.equal(calls.length, 0);

// ---- from now on a version pings its own kind's role, with a button to pick them
[post] = await release("v8.8.6");
assert.equal(post.content, `<@&${three.small}>`);
assert.deepEqual(post.allowed_mentions, { roles: [three.small] });
assert.deepEqual([post.embeds[0].author.name, post.embeds[0].title], ["Small update", "GD Quiet 8.8.6 is out"]);
assert.deepEqual(post.components[0].components.map((b) => [b.label, b.custom_id]), [["Update roles", "updates:roles"]]);
[post] = await release("v8.9.0");
assert.deepEqual([post.content, post.embeds[0].author.name], [`<@&${three.small}>`, "Small update"], "the kind it's said to be");
[post] = await release("v10.0.0");
assert.deepEqual([post.content, post.embeds[0].author.name], [`<@&${three.major}>`, "Major update"]);
[post] = await release("v1.0.4-warmup");
assert.deepEqual([post.content, post.components, post.embeds[0].author], [`<@&${ADDONS}>`, undefined, undefined], "an add-on's post is as it was");
out = await signed({ type: 2, data: { name: "latest" } });
assert.deepEqual([out.data.embeds[0].title, out.data.embeds[0].author.name], ["GD Quiet 10.0.0 is out", "Major update"]);
out = await setup([]);
assert.match(out.data.content, /Update roles \(Major, Medium and Small Updates, by which number changed\) are made by the bot/);
[post] = await release("v10.1.0");
assert.deepEqual([post.content, post.embeds[0].author.name], [`<@&${three.medium}>`, "Medium update"]);

// ---- the menu: what you have is ticked; the picks are given and the rest taken back
out = await click("updates:roles", { member: { roles: [three.small, "777"] } });
const menu = out.data.components[0].components[0];
assert.deepEqual([out.data.flags, menu.min_values, menu.max_values], [64, 0, 3]);
assert.deepEqual(menu.options.map((o) => [o.label, o.value, o.default]), [["Major updates", three.major, false], ["Medium updates", three.medium, false], ["Small updates", three.small, true]]);
assert.ok(menu.options.every((o) => o.description.length <= 100));
members = [{ user: { id: "1" }, roles: [three.small, "777"] }];
out = await click("updates:roles:set", { member: { roles: [three.small, "777"] }, data: { values: [three.major, "777", ADDONS] } });
assert.deepEqual(members[0].roles, ["777", three.major], "only its own three roles are ever given or taken");
assert.deepEqual([out.type, out.data.content, out.data.components], [7, `Saved. You'll be pinged for: <@&${three.major}>`, []]);
assert.deepEqual(out.data.allowed_mentions, bot.NO_PINGS);
out = await click("updates:roles:set", { member: { roles: [three.major] }, data: { values: [] } });
assert.equal(out.data.content, "Saved. New versions won't ping you.");
out = await signed({ type: 3, guild_id: "123456", member: { user: { id: "1" }, roles: [] }, data: { custom_id: "updates:roles" } });
assert.equal(out.data.content, "There are no update roles to pick in this server.", "a server that only follows the channel");

// ---- a server where the bot may not make roles still gets the post, without a ping
sqlite.exec("DELETE FROM bot_update_roles");
guildRoles = [];
noRoleMaking = true;
[post] = await release("v10.1.1");
assert.deepEqual([post.content, post.components, post.allowed_mentions, post.embeds[0].author.name], [undefined, undefined, bot.NO_PINGS, "Small update"]);

console.log("ok");
