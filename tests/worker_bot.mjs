// The Discord bot in the Cloudflare helper (cloudflare/src/bot.js), run under Node: D1 is
// SQLite (node:sqlite, with cloudflare/schema.sql), and Discord and the status page are fakes.
// Run by tests/test_known_problems.py; prints "ok" or exits non-zero.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

const ROOT = new URL("../cloudflare/", import.meta.url);
const worker = (await import(new URL("src/index.js", ROOT))).default;
const bot = await import(new URL("src/bot.js", ROOT));
const { STATUS_PAGE } = await import(new URL("src/index.js", ROOT));

const sqlite = new DatabaseSync(":memory:");
sqlite.exec(readFileSync(new URL("schema.sql", ROOT), "utf8"));
function stmt(sql, args = []) {
  return {
    sql,
    bind: (...a) => stmt(sql, a),
    first: async () => sqlite.prepare(sql).get(...args) ?? null,
    all: async () => ({ results: sqlite.prepare(sql).all(...args) }),
    run: async () => ({ meta: { changes: sqlite.prepare(sql).run(...args).changes } }),
  };
}

// The app's key pair: Discord signs with the private one, the Worker checks with the public one.
const keys = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
const pub = Buffer.from(await crypto.subtle.exportKey("raw", keys.publicKey)).toString("hex");
const env = { DB: { prepare: (sql) => stmt(sql) }, DISCORD_PUBLIC_KEY: pub, ADMIN_KEY: "admin", DISCORD_APPLICATION_ID: "999" };
const waits = [];
const ctx = { waitUntil: (p) => waits.push(p) };
const settle = async () => { while (waits.length) await waits.shift(); };

// ---- fakes: the status page's summary and Discord's API
let summary = { activeIncidents: [] };
let components = { components: [{ name: "Download Link", status: "OPERATIONAL" }, { name: "Windows App", status: "OPERATIONAL" }] };
const calls = [];
let nextId = 100;
const messages = new Map();
const where = new Map();   // message id -> [channel, author id]
const deleted = [];
const webhookEdits = [];
// A Discord message id (snowflake) for a time: the clean-up leaves anything newer than a few minutes alone.
const snowflakeAt = (ms) => String((BigInt(ms) - 1420070400000n) << 22n);
let members = [];
const removedRoles = [];
const givenRoles = [];
const deletedGuildRoles = [];
const guildRoles = [{ id: "900", name: bot.NEW_ROLE }, { id: "901", name: "Updates" }, { id: "902", name: "Maintenance Alerts" }];
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  if (url === `${STATUS_PAGE}/summary.json`) return Response.json(summary);
  if (url === `${STATUS_PAGE}/v2/components.json`) return Response.json(components);
  if (url.startsWith("https://discord.com/api/v10/webhooks/")) {   // (filling in a "thinking" reply: the interaction's token, no bot token)
    webhookEdits.push({ path: url.slice("https://discord.com/api/v10".length), method: init.method, body: JSON.parse(init.body) });
    return Response.json({});
  }
  if (url.startsWith("https://discord.com/api/v10/")) {
    const path = url.slice("https://discord.com/api/v10".length);
    const body = init.body ? JSON.parse(init.body) : undefined;
    assert.equal(init.headers.Authorization, "Bot token-1");
    calls.push({ method: init.method, path, body });
    if (path === "/guilds/555555/roles" && init.method === "POST") { const role = { id: String(nextId++), name: body.name, color: body.color, mentionable: body.mentionable }; guildRoles.push(role); return Response.json(role); }
    if (path === "/guilds/555555/roles") return Response.json(guildRoles);
    const give = /^\/guilds\/555555\/members\/(\d+)\/roles\/(\d+)$/.exec(path);
    if (give && init.method === "PUT") { givenRoles.push([give[1], give[2]]); return new Response(null, { status: 204 }); }
    const delRole = /^\/guilds\/555555\/roles\/(\d+)$/.exec(path);
    if (delRole && init.method === "DELETE") { deletedGuildRoles.push(delRole[1]); return new Response(null, { status: 204 }); }
    if (path.startsWith("/guilds/555555/members?")) return Response.json(members);
    const rm = /^\/guilds\/555555\/members\/(\d+)\/roles\/(\d+)$/.exec(path);
    if (rm && init.method === "DELETE") { removedRoles.push([rm[1], rm[2]]); return new Response(null, { status: 204 }); }
    if (/^\/channels\/\d+\/messages\/\d+\/crosspost$/.test(path)) return Response.json({});
    const list = /^\/channels\/(\d+)\/messages\?limit=\d+$/.exec(path);
    if (list && init.method === "GET") {
      return Response.json([...where].filter(([id, [ch]]) => ch === list[1] && messages.has(id)).reverse()
        .map(([id, [, author]]) => ({ id, author: { id: author }, embeds: messages.get(id).embeds || [], message_reference: messages.get(id).message_reference })));
    }
    const m = /^\/channels\/(\d+)\/messages(?:\/(\d+))?$/.exec(path);
    if (m && init.method === "DELETE") { if (!messages.delete(m[2])) return new Response("{}", { status: 404 }); deleted.push(m[2]); return new Response(null, { status: 204 }); }
    if (m && init.method === "POST") { const id = String(nextId++); messages.set(id, body); where.set(id, [m[1], "999"]); return Response.json({ id }); }
    if (m && init.method === "PATCH") { if (!messages.has(m[2])) return new Response("{}", { status: 404 }); messages.set(m[2], body); return Response.json({ id: m[2] }); }
    if (m && init.method === "GET") return messages.has(m[2]) ? Response.json(messages.get(m[2])) : new Response("{}", { status: 404 });
  }
  throw new Error("unexpected fetch " + url);
};

async function signed(body, { bad = false, ts = Math.floor(Date.now() / 1000) } = {}) {
  const text = JSON.stringify(body);
  const sig = Buffer.from(await crypto.subtle.sign({ name: "Ed25519" }, keys.privateKey, new TextEncoder().encode(ts + text))).toString("hex");
  return worker.fetch(new Request("https://x/v1/discord/interactions", {
    method: "POST", body: text,
    headers: { "x-signature-ed25519": bad ? sig.replace(/^./, sig[0] === "a" ? "b" : "a") : sig, "x-signature-timestamp": String(ts) },
  }), env, ctx);
}

// ---- requests from Discord are checked
assert.deepEqual(await (await signed({ type: 1 })).json(), { type: 1 });
assert.equal((await signed({ type: 1 }, { bad: true })).status, 401);
assert.equal((await signed({ type: 1 }, { ts: Math.floor(Date.now() / 1000) - 3600 })).status, 401, "an old request is refused");
assert.equal((await worker.fetch(new Request("https://x/v1/discord/interactions", { method: "POST", body: "{}" }), env, ctx)).status, 401);

// ---- /status: the flags and the incidents
sqlite.prepare("INSERT INTO status_flags (component, status, message, updated_at) VALUES (?, ?, ?, ?)")
  .run("screen-reading", "problems", "Mutes a little early.", 1);
summary = { activeIncidents: [{ id: "inc1", name: "Screen reading mutes early", status: "IDENTIFIED", impact: "DEGRADEDPERFORMANCE", url: `${STATUS_PAGE}/inc1` },
                              { id: "old", name: "Old", status: "RESOLVED", url: "https://evil.example/" }] };
let out = await (await signed({ type: 2, data: { name: "status" } })).json();
let embed = out.data.embeds[0];
assert.equal(out.type, 4);
assert.equal(embed.title, "🟡 Some things have problems");
assert.match(embed.description, /^1 part has problems right now/);
const field = (e, name) => (e.fields.find((f) => f.name === name) || {}).value || "";
assert.match(field(embed, "Problems"), /🟡 \*\*Screen reading\*\*: Problems\n-# Mutes a little early\./);
assert.match(field(embed, "Open incidents"), /\[Screen reading mutes early\]\(https:\/\/gd-quiet-status\.instatus\.com\/inc1\)\n-# Cause found/);
assert.equal(field(embed, "Open incidents").includes("Old"), false, "resolved ones aren't listed");
assert.match(field(embed, "In the app"), /🟡 Screen reading/);
assert.match(field(embed, "Online"), /🟢 Download link/);
assert.deepEqual(out.data.components[0].components.map((b) => b.label), ["Previous status", "Alert roles", "Open the status page"]);
assert.equal(out.data.components[0].components[0].custom_id, "status:history");
assert.equal(out.data.components[0].components[2].url, STATUS_PAGE, "a button to the status page");

// A part set on the status page itself (not through /admin) shows too, the worse one winning.
components.components[1].status = "PARTIALOUTAGE";
embed = bot.buildStatusEmbed({}, [], components.components);
assert.match(field(embed, "Problems"), /🟠 \*\*Windows app\*\*: Partly down/);
assert.match(field(embed, "In the app"), /🟠 Windows app/);
components.components[1].status = "OPERATIONAL";
embed = bot.buildStatusEmbed({}, [], components.components);
assert.equal(embed.title, "🟢 All systems working");
assert.equal(embed.fields.some((f) => f.name === "Problems"), false);

// ---- /latest and /addons, from the release list
const day = 86400_000;
const iso = (msAgo) => new Date(Date.now() - msAgo).toISOString();
// (Add-on releases are GitHub pre-releases, as the release workflow makes them.)
const rel = (tag, body, msAgo = 0, extra = {}) => ({ tag_name: tag, name: tag, body, html_url: `https://github.com/x/releases/tag/${tag}`,
  published_at: iso(msAgo), created_at: iso(msAgo), assets: [], prerelease: /-[a-z][a-z0-9]*$/.test(tag) && !tag.includes("-beta"), ...extra });
const marker = (d) => `Notes\n<!-- gdquiet-addon ${JSON.stringify(d)} -->`;
let list = [
  rel("v8.5.2", "### What's New\n- Old thing\n\n---\n### Install GD Quiet\nsteps", 5 * day),
  rel("v1.0.1-lights", marker({ id: "lights", name: "Lights", description: "Lights follow your runs.", beta: true }), 5 * day),
  rel("v1.0.0-lights", marker({ id: "lights", name: "Lights", beta: true }), 9 * day),
  rel("v1.0.0-mic", marker({ id: "mic", name: "Mic check", description: "Checks your mic." }), 9 * day),
  rel("v9.0.0-beta.1", "beta", 1 * day, { prerelease: true }),
];
const push = async (l) => {
  const r = await worker.fetch(new Request("https://x/v1/admin/releases", { method: "POST", body: JSON.stringify(l), headers: { Authorization: "Bearer pub" } }),
                               { ...env, PUBLISH_KEY: "pub", FILES: { list: async () => ({ objects: [], truncated: false }), delete: async () => {} } }, ctx);
  assert.equal(r.status, 200, await r.clone().text());
  await settle();
};
await push(list);
embed = (await (await signed({ type: 2, data: { name: "latest" } })).json()).data.embeds[0];
assert.equal(embed.title, "GD Quiet 8.5.2 is out");
assert.match(embed.description, /- Old thing/);
assert.equal(embed.description.includes("Install GD Quiet"), false);
// The website's add-on list: the newest of each, small, and readable from another site.
const addonsResp = await worker.fetch(new Request("https://x/v1/addons"), env, ctx);
assert.equal(addonsResp.headers.get("Access-Control-Allow-Origin"), "*");
assert.deepEqual((await addonsResp.json()).addons.map((a) => [a.id, a.version, a.beta]), [["lights", "1.0.1", true], ["mic", "1.0.0", false]]);
embed = (await (await signed({ type: 2, data: { name: "addons" } })).json()).data.embeds[0];
assert.equal(embed.title, "GD Quiet add-ons (2)");
assert.match(embed.description, /\*\*Lights\*\* 1\.0\.1 · Beta\nLights follow your runs\./);
assert.match(embed.description, /\*\*Mic check\*\* 1\.0\.0\nChecks your mic\./);

// ---- /setup: only for people who can manage the server; saved; nothing posted without a token
const setup = (perms, options) => signed({ type: 2, guild_id: "555555", member: { permissions: perms }, data: { name: "setup", options } });
out = await (await setup("0", [{ name: "status_channel", value: "111111" }])).json();
assert.match(out.data.content, /Only people who can manage/);
assert.equal(out.data.flags, 64);
out = await (await setup(String(0x20), [{ name: "status_channel", value: "111111" }, { name: "releases_channel", value: "222222" },
                                         { name: "ping_role", value: "333333" }])).json();
assert.match(out.data.content, /Status: <#111111>/);
assert.match(out.data.content, /Releases: <#222222>/);
assert.match(out.data.content, /Posting starts once the bot's token/);
await settle();
assert.equal(calls.length, 0);
const g = sqlite.prepare("SELECT * FROM bot_guilds").get();
assert.deepEqual([g.guild_id, g.status_channel, g.releases_channel, g.ping_role], ["555555", "111111", "222222", "333333"]);   // (the old one-role option)
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM bot_announced").get().n, list.length, "releases from before /setup count as announced");
// A role for each kind of post: /setup again with only the roles keeps the channels.
out = await (await setup(String(0x20), [{ name: "status_role", value: "444444" }, { name: "addons_role", value: "666666" }])).json();
assert.match(out.data.content, /Status: <#111111>/);
assert.match(out.data.content, /Pinged for new GD Quiet versions: <@&333333>/);
assert.match(out.data.content, /Pinged for problems and outages \(each new incident\): <@&444444>/);
assert.match(out.data.content, /Pinged for new add-on versions: <@&666666>/);
out = await (await setup(String(0x20), [{ name: "releases_role", value: "777777" }])).json();
assert.match(out.data.content, /Pinged for new GD Quiet versions: <@&777777>/);
out = await (await setup(String(0x20), [{ name: "releases_role", value: "333333" }])).json();
const g2 = sqlite.prepare("SELECT * FROM bot_guilds").get();
assert.deepEqual([g2.status_channel, g2.releases_channel, g2.ping_role, g2.status_role, g2.addon_role], ["111111", "222222", "333333", "444444", "666666"]);
await settle();

// ---- with the token: the status message, then the incidents
env.DISCORD_BOT_TOKEN = "token-1";
await bot.syncStatus(env);
assert.deepEqual(calls.map((c) => `${c.method} ${c.path}`), ["POST /channels/111111/messages",
  "GET /guilds/555555/roles", "POST /guilds/555555/roles", "POST /guilds/555555/roles", "POST /guilds/555555/roles",
  "POST /channels/111111/messages", "GET /channels/111111/messages?limit=50"],
  "the status message, the alert roles made (one already there by name is used), the incident, a look for old posts");
// The bot made the severity roles: mentionable, coloured, one reused by name.
const sevRows = Object.fromEntries(sqlite.prepare("SELECT impact, role_id FROM bot_status_roles WHERE guild_id = '555555'").all().map((r) => [r.impact, r.role_id]));
assert.deepEqual(Object.keys(sevRows).sort(), ["DEGRADEDPERFORMANCE", "MAJOROUTAGE", "PARTIALOUTAGE", "UNDERMAINTENANCE"]);
assert.equal(sevRows.UNDERMAINTENANCE, "902", "an existing Maintenance Alerts role is used, not a second one");
const madeRoles = calls.filter((c) => c.method === "POST" && c.path === "/guilds/555555/roles").map((c) => c.body);
assert.deepEqual(madeRoles.map((b) => b.name), ["Outage Alerts", "Partial Outage Alerts", "Slowdown Alerts"]);
assert.ok(madeRoles.every((b) => b.mentionable === true && b.permissions === "0" && typeof b.color === "number"));
const live = sqlite.prepare("SELECT live_message FROM bot_guilds").get().live_message;
assert.equal(messages.get(live).embeds[0].title, "🟡 Some things have problems");
assert.match(messages.get(live).embeds[0].description, /Last change <t:\d+:R>/);
assert.deepEqual(messages.get(live).components[0].components.map((b) => b.style), [2, 2, 5], "Previous status, Alert roles, and the status page");
assert.equal(messages.get(live).allowed_mentions.parse.length, 0, "never pings");
const incMsg = sqlite.prepare("SELECT * FROM bot_incidents WHERE incident_id = 'inc1'").get();
assert.equal(messages.get(incMsg.message_id).embeds[0].title, "Screen reading mutes early");
assert.equal(messages.get(incMsg.message_id).content, `<@&444444> <@&${sevRows.DEGRADEDPERFORMANCE}>`, "a new incident pings Status Alerts and its severity's role");
assert.deepEqual(messages.get(incMsg.message_id).allowed_mentions, { roles: ["444444", sevRows.DEGRADEDPERFORMANCE] });
calls.length = 0;
await bot.syncStatus(env);
assert.equal(calls.filter((c) => c.path.startsWith("/guilds/555555/roles")).length, 0, "the roles are only made once");

calls.length = 0;
await bot.syncStatus(env);
assert.equal(calls.length, 0, "nothing changed: nothing posted or edited");

// A flag cleared: the status message is edited (the same message).
sqlite.prepare("DELETE FROM status_flags").run();
await bot.syncStatus(env);
assert.deepEqual(calls.map((c) => `${c.method} ${c.path}`), [`PATCH /channels/111111/messages/${live}`]);

// The incident moved on (on the status page itself): its message edited, and a reply.
summary.activeIncidents[0].status = "MONITORING";
sqlite.prepare("UPDATE bot_incidents SET updated_at = updated_at - 1000").run();
calls.length = 0;
await bot.syncStatus(env);
const paths = calls.map((c) => `${c.method} ${c.path}`);
assert.ok(paths.includes(`PATCH /channels/111111/messages/${incMsg.message_id}`), paths.join());
const replyCall = calls.find((c) => c.method === "POST" && c.body.message_reference);
assert.equal(replyCall.body.message_reference.message_id, incMsg.message_id);
assert.match(replyCall.body.embeds[0].description, /Fix released, watching/);
const incReplies = sqlite.prepare("SELECT message_id FROM bot_incident_msgs WHERE incident_id = 'inc1'").all().map((r) => r.message_id);
assert.equal(incReplies.length, 1, "its reply is kept track of (to be deleted with it)");

// ---- the status page changed (gas/status-watcher.js): only with the hook's secret
const hook = (auth) => worker.fetch(new Request("https://x/v1/bot/status-hook", { method: "POST", body: "{}", headers: auth ? { Authorization: auth } : {} }), env, ctx);
assert.equal((await hook("")).status, 401);
env.STATUS_HOOK_SECRET = "hook-secret";
assert.equal((await hook("Bearer wrong")).status, 401);
components.components[0].status = "MAJOROUTAGE";   // set on Instatus directly
calls.length = 0;
let hr = await hook("Bearer hook-secret");
assert.equal(hr.status, 200);
assert.deepEqual(calls.map((c) => `${c.method} ${c.path}`), [`PATCH /channels/111111/messages/${live}`], "the status message follows it");
assert.equal(messages.get(live).embeds[0].title, "🔴 Something is down");
assert.match(messages.get(live).embeds[0].fields.find((f) => f.name === "Problems").value, /🔴 \*\*Download link\*\*: Down/);
components.components[0].status = "OPERATIONAL";
await hook("Bearer hook-secret");

// ---- /admin posts an incident: in Discord right away, with its message
const admin = (path, body) => worker.fetch(new Request("https://x" + path, { method: "POST", body: JSON.stringify(body), headers: { Authorization: "Bearer admin" } }), env, ctx);
const realFetch = globalThis.fetch;
globalThis.fetch = async (url, init) => {
  if (String(url).startsWith("https://api.instatus.com/")) {
    if (String(url).endsWith("/v2/pages")) return Response.json([{ id: "page1" }]);
    return Response.json({ id: String(url).includes("incident-updates") ? "upd" : "inc2x" });
  }
  return realFetch(url, init);
};
env.INSTATUS_KEY = "k";
calls.length = 0;
let r = await admin("/v1/admin/instatus/incident", { name: "Updates fail", message: "Updating fails for some players.", status: "INVESTIGATING",
  statuses: [{ id: "c1", status: "PARTIALOUTAGE" }] });
assert.equal(r.status, 200, await r.clone().text());
await settle();
let posted = calls.find((c) => c.method === "POST" && c.body.embeds && c.body.embeds[0].title === "Updates fail");
assert.ok(posted, JSON.stringify(calls));
assert.equal(posted.body.embeds[0].description, "Updating fails for some players.");
assert.deepEqual(posted.body.embeds[0].fields.map((f) => f.value), ["Investigating", "Partly down"]);
assert.equal(posted.body.content, `<@&444444> <@&${sevRows.PARTIALOUTAGE}>`, "partly down: Status Alerts and Partial Outage Alerts");
// ...its update: the message edited and a reply with the update's text...
const inc2 = sqlite.prepare("SELECT message_id FROM bot_incidents WHERE incident_id = 'inc2x'").get().message_id;
calls.length = 0;
r = await admin("/v1/admin/instatus/incident/inc2x/update", { message: "Found it.", status: "IDENTIFIED", statuses: [{ id: "c1", status: "PARTIALOUTAGE" }] });
await settle();
const updReply = calls.find((c) => c.body && c.body.message_reference);
assert.deepEqual(updReply.body.allowed_mentions, { parse: [] }, "updates don't ping");
// ...an update that makes it worse (partly down, now down) pings Outage Alerts, once.
calls.length = 0;
r = await admin("/v1/admin/instatus/incident/inc2x/update", { message: "It's down for everyone now.", status: "IDENTIFIED", statuses: [{ id: "c1", status: "MAJOROUTAGE" }] });
await settle();
const worseReply = calls.find((c) => c.body && c.body.message_reference);
assert.equal(worseReply.body.content, `<@&${sevRows.MAJOROUTAGE}>`, "worse: the outage role hears it");
assert.deepEqual(worseReply.body.allowed_mentions, { roles: [sevRows.MAJOROUTAGE] });
calls.length = 0;
r = await admin("/v1/admin/instatus/incident/inc2x/update", { message: "Still down.", status: "IDENTIFIED", statuses: [{ id: "c1", status: "MAJOROUTAGE" }] });
await settle();
assert.equal(calls.find((c) => c.body && c.body.message_reference).body.content, undefined, "the same again: no second ping");
assert.match(updReply.body.embeds[0].description, /Cause found\*\*\nFound it\./);
assert.equal(messages.get(inc2).embeds[0].title, "Updates fail", "edited with its name kept");
const inc2Reply = sqlite.prepare("SELECT message_id FROM bot_incident_msgs WHERE incident_id = 'inc2x'").get().message_id;
// ...and resolved: its message and its reply are deleted, nothing new is posted.
calls.length = 0;
r = await admin("/v1/admin/instatus/incident/inc2x/update", { message: "Fixed in 8.5.3.", status: "RESOLVED", statuses: [{ id: "c1", status: "OPERATIONAL" }] });
assert.equal(r.status, 200, await r.clone().text());
await settle();
assert.equal(calls.filter((c) => c.method === "POST" && c.path.startsWith("/channels/")).length, 0, "no Resolved reply");
assert.ok(!messages.has(inc2) && !messages.has(inc2Reply), "the incident's message and reply are gone");
assert.equal(sqlite.prepare("SELECT status FROM bot_incidents WHERE incident_id = 'inc2x'").get().status, "RESOLVED");
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM bot_incident_msgs WHERE incident_id = 'inc2x'").get().n, 0);
calls.length = 0;
r = await admin("/v1/admin/instatus/incident/inc2x/update", { message: "Still fine.", status: "RESOLVED", statuses: [] });
await settle();
assert.equal(calls.filter((c) => c.path.startsWith("/channels/")).length, 0, "resolved again: nothing to do");
globalThis.fetch = realFetch;

// An incident gone from the status page (resolved there): its message and replies are deleted, and
// whatever else the bot left in the channel (an old incident from before) is tidied away; other
// people's messages and the status message stay.
// (An old incident from before, which nothing tracks any more; a release posted in the same channel;
// and an incident message that's only just gone up.)
const leftover = String(nextId++); messages.set(leftover, { embeds: [{ title: "Old incident", footer: { text: "GD Quiet status" } }] }); where.set(leftover, ["111111", "999"]);
const oldReply = String(nextId++); messages.set(oldReply, { embeds: [{ description: "🟢 **Resolved**" }], message_reference: { message_id: "4" } }); where.set(oldReply, ["111111", "999"]);
const releasePost = String(nextId++); messages.set(releasePost, { content: "<@&333333>", embeds: [{ title: "GD Quiet 8.5.2 is out" }] }); where.set(releasePost, ["111111", "999"]);
const brandNew = snowflakeAt(Date.now() - 10_000); messages.set(brandNew, { embeds: [{ title: "Just posted", footer: { text: "GD Quiet status" } }] }); where.set(brandNew, ["111111", "999"]);
const staffMsg = String(nextId++); messages.set(staffMsg, { content: "Hi" }); where.set(staffMsg, ["111111", "12345"]);
summary = { activeIncidents: [] };
sqlite.prepare("UPDATE bot_incidents SET updated_at = updated_at - 1000").run();
calls.length = 0;
await bot.syncStatus(env);
assert.equal(calls.filter((c) => c.method === "POST" && c.path.startsWith("/channels/111111")).length, 0, "no Resolved reply");
assert.ok(!messages.has(incMsg.message_id) && !messages.has(incReplies[0]), "the incident and its reply are gone");
assert.ok(!messages.has(leftover), "an old incident is tidied away");
assert.ok(!messages.has(oldReply), "and a reply left under a deleted incident");
assert.ok(messages.has(releasePost), "a release posted in the same channel stays");
assert.ok(messages.has(brandNew), "something posted a moment ago stays (an incident still being saved)");
assert.ok(messages.has(staffMsg), "someone else's message stays");
assert.ok(messages.has(live), "the status message stays");
assert.deepEqual([...where].filter(([id, [ch, a]]) => ch === "111111" && a === "999" && messages.has(id)).map(([id]) => id).sort(),
                 [live, releasePost, brandNew].sort(), "only the status message is left of the status posts");
messages.delete(brandNew);

// A resolved incident reopened from /admin: posted again, with the update's text (and the name the
// status page has, its old message being gone).
let reopenedAsked = 0;
const realFetch3 = globalThis.fetch;
globalThis.fetch = async (url, init) => {
  if (String(url).startsWith("https://api.instatus.com/")) {
    if (String(url).endsWith("/v2/pages")) return Response.json([{ id: "page1" }]);
    if (String(url).endsWith("/incidents/inc2x") && (!init || !init.method || init.method === "GET")) { reopenedAsked += 1; return Response.json({ id: "inc2x", name: "Updates fail" }); }
    return Response.json({ id: "upd" });
  }
  return realFetch3(url, init);
};
calls.length = 0;
r = await admin("/v1/admin/instatus/incident/inc2x/update", { message: "It's back for some players.", status: "INVESTIGATING", statuses: [{ id: "c1", status: "PARTIALOUTAGE" }] });
assert.equal(r.status, 200, await r.clone().text());
await settle();
const reposted = calls.find((c) => c.method === "POST" && c.body.embeds && c.body.embeds[0].title === "Updates fail");
assert.ok(reposted, "reopened: posted again " + JSON.stringify(calls.map((c) => c.method + " " + c.path)));
assert.equal(reposted.body.embeds[0].description, "It's back for some players.");
assert.equal(reopenedAsked, 1, "its name from the status page");
assert.equal(sqlite.prepare("SELECT status FROM bot_incidents WHERE incident_id = 'inc2x'").get().status, "INVESTIGATING");
r = await admin("/v1/admin/instatus/incident/inc2x/update", { message: "Fixed again.", status: "RESOLVED", statuses: [] });
await settle();
globalThis.fetch = realFetch3;

// ---- "Previous status": the latest resolved incidents, only to whoever clicked
const realFetch2 = globalThis.fetch;
let pastAsked = 0;
globalThis.fetch = async (url, init) => {
  if (String(url).startsWith("https://api.instatus.com/")) {
    if (String(url).endsWith("/v2/pages")) return Response.json([{ id: "page1" }]);
    if (String(url).includes("/incidents?per_page=20")) {
      pastAsked += 1;
      return Response.json([
        { id: "a", name: "Heart rate tab can freeze", status: "RESOLVED", started: "2026-12-25T20:00:00.000Z", resolved: "2026-12-25T22:15:00.000Z",
          updates: [{ status: "RESOLVED", message: "Fixed in GD Quiet 8.6.8." }, { status: "IDENTIFIED", message: "Found it." }] },
        { id: "b", name: "Still open", status: "INVESTIGATING", started: "2026-12-25T23:00:00.000Z", updates: [] },
        { id: "c", name: "Updates fail", status: "RESOLVED", started: "2026-12-20 10:00:00.000", resolved: "2026-12-21 10:00:00.000", updates: [] },
        { id: "d", name: "The newest one", status: "RESOLVED", started: "2026-12-25T23:10:00.000Z", resolved: "2026-12-25T23:40:00.000Z", updates: [] },
      ]);
    }
  }
  return realFetch2(url, init);
};
out = await (await signed({ type: 3, token: "tok-42", guild_id: "555555", member: { user: { id: "42" } }, data: { custom_id: "status:history", component_type: 2 } })).json();
assert.deepEqual(out, { type: 5, data: { flags: 64 } }, "answered at once (only the clicker sees it), filled in after");
await settle();
const filled = webhookEdits.find((e) => e.path === "/webhooks/999/tok-42/messages/@original");
assert.ok(filled, JSON.stringify(webhookEdits));
assert.equal(filled.method, "PATCH");
out = { data: filled.body };
const past = out.data.embeds[0];
assert.equal(past.title, "Previous incidents");
assert.match(past.description, /^🟢 \*\*The newest one\*\*/, "newest first, whatever order Instatus answers in");
assert.match(past.description, /🟢 \*\*Heart rate tab can freeze\*\*\n-# <t:\d+:d> · fixed <t:\d+:R> · lasted 2h 15m\n-# Fixed in GD Quiet 8\.6\.8\./);
assert.match(past.description, /\*\*Updates fail\*\*\n-# <t:\d+:d> · fixed <t:\d+:R> · lasted 1 day/);
assert.equal(past.description.includes("Still open"), false, "open ones aren't previous");
assert.equal(out.data.components[0].components[0].url, `${STATUS_PAGE}/history`);
await signed({ type: 3, token: "tok-43", guild_id: "555555", member: { user: { id: "43" } }, data: { custom_id: "status:history", component_type: 2 } });
await settle();
assert.equal(pastAsked, 1, "kept a minute (many clicks, one ask)");
globalThis.fetch = realFetch2;
assert.equal(bot.took(40 * 60), "40m");

// ---- "Alert roles": pick which status alerts ping you (only you see it)
assert.ok(messages.get(live).components[0].components.some((b) => b.custom_id === "status:roles"), "a button on the status message");
out = await (await signed({ type: 3, guild_id: "555555", member: { user: { id: "77" }, roles: ["444444"] }, data: { custom_id: "status:roles", component_type: 2 } })).json();
assert.equal(out.data.flags, 64);
const menu = out.data.components[0].components[0];
assert.equal(menu.type, 3);
assert.deepEqual(menu.options.map((o) => [o.label, o.value, o.default]), [
  ["Every problem", "444444", true], ["Outages", sevRows.MAJOROUTAGE, false], ["Partial outages", sevRows.PARTIALOUTAGE, false],
  ["Slowdowns", sevRows.DEGRADEDPERFORMANCE, false], ["Maintenance", sevRows.UNDERMAINTENANCE, false]]);
assert.equal(menu.min_values, 0);
removedRoles.length = 0;
out = await (await signed({ type: 3, guild_id: "555555", member: { user: { id: "77" }, roles: ["444444"] },
  data: { custom_id: "status:roles:set", component_type: 3, values: [sevRows.MAJOROUTAGE, sevRows.UNDERMAINTENANCE, "999999"] } })).json();
assert.equal(out.type, 7);
assert.deepEqual(givenRoles.filter(([u]) => u === "77").map(([, r]) => r).sort(), [sevRows.MAJOROUTAGE, sevRows.UNDERMAINTENANCE].sort(), "the picked ones given");
assert.deepEqual(removedRoles.filter(([u]) => u === "77").map(([, r]) => r), ["444444"], "the unpicked one taken back; a role it doesn't manage is ignored");
assert.match(out.data.content, /^Saved\. You'll be pinged for:/);
removedRoles.length = 0;
assert.equal(bot.instatusSeconds("2026-12-25 22:15:00.000"), Date.UTC(2026, 11, 25, 22, 15) / 1000);

// ---- new releases: each once, a stable pings the role, an add-on doesn't, old ones never
calls.length = 0;
list = [rel("v8.5.3", "### What's New\n- New thing", 60_000), rel("v1.0.2-lights", marker({ id: "lights", name: "Lights", description: "Lights.", beta: true }), 30_000),
        rel("v1.0.5-old", marker({ name: "Old" }), 10 * day), ...list];
await push(list);
const posts = calls.filter((c) => c.path === "/channels/222222/messages");
assert.equal(posts.length, 2, JSON.stringify(calls.map((c) => c.path)));
assert.equal(posts[0].body.embeds[0].title, "GD Quiet 8.5.3 is out", "the stable first");
assert.equal(posts[0].body.content, "<@&333333>");
assert.deepEqual(posts[0].body.allowed_mentions, { roles: ["333333"] });
assert.equal(posts[0].body.embeds[0].fields, undefined, "a release from before it had additional information");
assert.equal(posts[1].body.embeds[0].title, "Add-on: Lights 1.0.2 (Beta)");
assert.equal(posts[1].body.content, "<@&666666>", "an add-on pings the add-on role");
assert.deepEqual(posts[1].body.allowed_mentions, { roles: ["666666"] });
calls.length = 0;
await push(list);
assert.equal(calls.filter((c) => c.path === "/channels/222222/messages").length, 0, "announced once");

// ---- "Additional information" at the bottom of a new version's post: a new installer, something else, or None
{
  const body = (more) => `### What's New\n\n- A thing\n\n---\n\n### Install GD Quiet\nsteps\n\n### Additional information\n\n${more}\n`;
  const bottom = (more) => bot.releaseEmbed(rel("v8.5.3", body(more), 1000)).fields;
  assert.deepEqual(bottom("None"), [{ name: "Additional information", value: "None" }]);
  assert.deepEqual(bottom(""), [{ name: "Additional information", value: "None" }]);
  assert.deepEqual(bottom("- **Installer update:** a new one.\r\n- New terms.\n<!-- x -->"), [{ name: "Additional information", value: "- **Installer update:** a new one.\n- New terms." }]);
  assert.ok(bottom("word ".repeat(400))[0].value.length <= 1024);
  const long = Array.from({ length: 30 }, (_, i) => `- **Thing ${i + 1}:** a line that says something about it, in full.`);
  const cut = bottom(long.join("\n"))[0].value.split("\n");
  assert.ok(cut.length > 10 && cut.join("\n").length <= 1024);
  assert.deepEqual([cut.slice(0, -1), cut.at(-1)], [long.slice(0, cut.length - 1), "- The rest is in GD Quiet, with the update's notes."], "whole lines only");
  assert.equal(bottom('None\n\n<!-- gdquiet-site {"terms": [], "privacy": "December 27, 2026"} -->')[0].value, "None", "what the next version compares with isn't shown");
  assert.ok(!bot.releaseEmbed(rel("v8.5.3", body("- New terms."), 1000)).description.includes("New terms"), "not among what's new");
}

// ---- an add-ons channel: add-on versions go there, new GD Quiet versions stay in releases
out = await (await setup(String(0x20), [{ name: "addons_channel", value: "888888" }])).json();
assert.match(out.data.content, /Add-ons: <#888888>/);
assert.match(out.data.content, /Releases: <#222222> \(each new GD Quiet version\)/);
calls.length = 0;
list = [rel("v8.5.4", "### What's New\n- Newer", 20_000), rel("v1.0.3-lights", marker({ name: "Lights", beta: true }), 10_000), ...list];
await push(list);
assert.deepEqual(calls.filter((c) => c.method === "POST" && !c.path.endsWith("/crosspost")).map((c) => [c.path, c.body.embeds[0].title]),
  [["/channels/222222/messages", "GD Quiet 8.5.4 is out"], ["/channels/888888/messages", "Add-on: Lights 1.0.3 (Beta)"]]);
assert.equal(calls.filter((c) => c.path.endsWith("/crosspost")).length, 2, "each published for servers following the channel");

// ---- add-ons released together: one post and one ping, once the last one is built
const trio = ["v1.0.4-lights", "v1.0.1-mic", "v1.0.2-notes"];
const together = (tag, name, notes, extra = {}) => rel(tag, `### What's New\n\n${notes}\n\n---\n\nInstall it\n\n<!-- gdquiet-addon ${JSON.stringify({ name, ...extra })} -->\n<!-- gdquiet-together ${JSON.stringify(trio)} -->`, 5_000);
const same = "- More of it is in Spanish";
const made = [together(trio[0], "Lights", `- Lights go back\n${same}`, { beta: true }), together(trio[1], "Microphone", `- Unmutes again\n${same}`),
              together(trio[2], "Level notes", `- Notes stay\n${same}`)];
const posted3 = () => calls.filter((c) => c.method === "POST" && /\/messages$/.test(c.path));
calls.length = 0;
await push([made[1], ...list]);                 // the quickest build
await push([made[1], made[0], ...list]);
await push([made[1], made[0], ...list]);        // ...tried again
await push([made[0], { ...made[2], draft: true }, made[1], ...list]);
assert.equal(posted3().length, 0, "nothing until the slowest one is built");
list = [...made, ...list];
await Promise.all([push(list), push(list), push(list.slice().reverse())]);   // builds that end at the same moment
await push(list);
await push(list.filter((r) => r !== made[1]));  // an old list pushed late
await push(list);
assert.equal(posted3().length, 1, "one post, however often the list is pushed");
const batch = posted3()[0];
assert.equal(batch.path, "/channels/888888/messages");
assert.equal(batch.body.content, "<@&666666>");
assert.deepEqual(batch.body.allowed_mentions, { roles: ["666666"] });
assert.equal(batch.body.embeds.length, 1);
assert.equal(batch.body.embeds[0].title, "3 add-on updates");
assert.equal(batch.body.embeds[0].description,
  "**Lights 1.0.4** (Beta)\n- Lights go back\n\n**Microphone 1.0.1**\n- Unmutes again\n\n**Level notes 1.0.2**\n- Notes stay\n\n**In all of them**\n- More of it is in Spanish");
// One released on its own right after: its own post and ping, as always.
calls.length = 0;
list = [rel("v1.0.5-lights", marker({ name: "Lights", beta: true }), 1_000), ...list];
await push(list);
assert.deepEqual(posted3().map((c) => [c.path, c.body.content, c.body.embeds[0].title]), [["/channels/888888/messages", "<@&666666>", "Add-on: Lights 1.0.5 (Beta)"]]);
// Long notes are cut to fit Discord's limit, with every add-on still named.
const long = Array.from({ length: 25 }, (_, i) => rel(`v1.0.0-a${String.fromCharCode(97 + i)}`, `### What's New\n- ${String(i).repeat(900)}\n<!-- gdquiet-addon ${JSON.stringify({ name: `Add-on ${i}` })} -->`));
const longText = bot.addonsTogetherEmbed(long).description;
assert.ok(longText.length <= 4096, String(longText.length));
for (let i = 0; i < 25; i++) assert.ok(longText.includes(`**Add-on ${i} 1.0.0**`), `add-on ${i} is named`);
// A line that doesn't name the release itself, or can't be read: on its own.
assert.deepEqual(bot.releasedTogether({ tag_name: "v1.0.0-mic", body: '<!-- gdquiet-together ["v1.0.0-a","v1.0.0-b"] -->' }), ["v1.0.0-mic"]);
assert.deepEqual(bot.releasedTogether({ tag_name: "v1.0.0-mic", body: "<!-- gdquiet-together [oops] -->" }), ["v1.0.0-mic"]);

// ---- "New to GD Quiet" comes off 14 days after joining (the daily hook, same secret)
const daysAgo = (d) => new Date(Date.now() - d * 86400_000).toISOString();
members = [
  { user: { id: "1001" }, roles: ["900"], joined_at: daysAgo(20) },          // joined 20 days ago: taken off
  { user: { id: "1002" }, roles: ["900", "901"], joined_at: daysAgo(3) },    // 3 days: kept
  { user: { id: "1003" }, roles: ["901"], joined_at: daysAgo(40) },          // doesn't have it
];
const daily = (auth) => worker.fetch(new Request("https://x/v1/bot/daily-hook", { method: "POST", body: "{}", headers: auth ? { Authorization: auth } : {} }), env, ctx);
assert.equal((await daily("Bearer wrong")).status, 401);
assert.deepEqual(await (await daily("Bearer hook-secret")).json(), { ok: true, removed: 1, races_finished: 0, challenges_finished: 0 });
assert.deepEqual(removedRoles, [["1001", "900"]]);

// ---- pieces
assert.equal(bot.addonMarker("x <!-- gdquiet-addon {bad json} -->"), null);
assert.deepEqual(bot.summaryIncidents({ activeIncidents: [{ id: "a", name: "n", status: "investigating", url: "https://evil.example" }] })[0].url, STATUS_PAGE);
assert.deepEqual(bot.summaryIncidents(null), []);

// ---- Status Alerts retired for the severity roles (once, by the admin)
members = [{ user: { id: "501" }, roles: ["444444"] }, { user: { id: "502" }, roles: ["444444", sevRows.MAJOROUTAGE] }, { user: { id: "503" }, roles: [] }];
givenRoles.length = 0;
const retireReq = (auth) => worker.fetch(new Request("https://x/v1/admin/status-roles/retire", { method: "POST", headers: auth ? { Authorization: auth } : {} }), env, ctx);
assert.equal((await retireReq("Bearer nope")).status, 401);
const retired = await (await retireReq("Bearer admin")).json();
assert.deepEqual(retired.servers, [{ guild: "555555", moved: 2, deleted: true }]);
const problemRoles = [sevRows.MAJOROUTAGE, sevRows.PARTIALOUTAGE, sevRows.DEGRADEDPERFORMANCE];
assert.deepEqual(givenRoles.filter(([u]) => u === "501").map(([, r]) => r).sort(), [...problemRoles].sort(), "what Status Alerts pinged them for (never maintenance)");
assert.deepEqual(givenRoles.filter(([u]) => u === "502").map(([, r]) => r).sort(), [sevRows.PARTIALOUTAGE, sevRows.DEGRADEDPERFORMANCE].sort(), "none given twice");
assert.equal(givenRoles.some(([u]) => u === "503"), false, "someone without it gets nothing");
assert.deepEqual(deletedGuildRoles, ["444444"], "the old role is deleted");
assert.equal(sqlite.prepare("SELECT status_role FROM bot_guilds").get().status_role, null);
out = await (await signed({ type: 3, guild_id: "555555", member: { user: { id: "77" }, roles: [] }, data: { custom_id: "status:roles", component_type: 2 } })).json();
assert.deepEqual(out.data.components[0].components[0].options.map((o) => o.label), ["Outages", "Partial outages", "Slowdowns", "Maintenance"], "only the severity roles");
// A new incident now pings only its severity's role.
summary = { activeIncidents: [{ id: "inc9", name: "Downloads down", status: "INVESTIGATING", impact: "MAJOROUTAGE", url: `${STATUS_PAGE}/inc9` }] };
await bot.syncStatus(env);
const inc9 = sqlite.prepare("SELECT message_id FROM bot_incidents WHERE incident_id = 'inc9'").get().message_id;
assert.equal(messages.get(inc9).content, `<@&${sevRows.MAJOROUTAGE}>`);

// Resolved from /admin while the status page's public summary still lists it: it isn't posted (and
// nobody pinged) again, and the cron's look afterwards leaves the channel right.
await bot.incidentPosted(env, { id: "inc9", status: "RESOLVED", message: "Fixed." });
assert.ok(!messages.has(inc9), "its message is deleted");
const statusPosts = () => calls.filter((c) => c.method === "POST" && c.path.startsWith("/channels/111111"));
calls.length = 0;
await bot.syncStatus(env);
await bot.recheckStatus(env);
assert.equal(statusPosts().length, 0, "an out-of-date summary posts nothing");
assert.equal(sqlite.prepare("SELECT status FROM bot_incidents WHERE incident_id = 'inc9'").get().status, "RESOLVED");
// Still open there minutes later (reopened on the status page itself): that is news.
const age = (s) => sqlite.prepare("UPDATE bot_incidents SET updated_at = updated_at - ? WHERE incident_id = 'inc9'").run(s);
age(400);
await bot.recheckStatus(env);
const again = sqlite.prepare("SELECT message_id, status FROM bot_incidents WHERE incident_id = 'inc9'").get();
assert.equal(again.status, "INVESTIGATING");
assert.equal(statusPosts().length, 1, "reopened: posted, once");
// Gone from the status page just after it was posted: left alone at first, then cleared by the cron
// without the status page changing again.
summary = { activeIncidents: [] };
await bot.syncStatus(env);
assert.ok(messages.has(again.message_id), "too recent: left for now");
age(400);
await bot.recheckStatus(env);
assert.ok(!messages.has(again.message_id), "the cron clears it");
// Nothing open and nothing recent: the cron doesn't even ask the status page.
sqlite.prepare("UPDATE bot_incidents SET updated_at = updated_at - 5000").run();
calls.length = 0;
const realFetch9 = globalThis.fetch;
globalThis.fetch = async (url) => { throw new Error("asked " + url); };
assert.equal(await bot.recheckStatus(env), false);
globalThis.fetch = realFetch9;

console.log("ok");
