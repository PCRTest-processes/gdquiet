// GD Quiet's Discord bot, in the same Worker as the online helper (index.js).
//
// Discord sends slash commands here over HTTP (POST /v1/discord/interactions, checked
// against the app's public key), the way the school status bot does it: nothing to keep
// running. Posting in channels uses the bot token (the DISCORD_BOT_TOKEN secret).
//
//   /status   what's working and what isn't (the /admin flags and the status page's incidents)
//   /latest   the newest GD Quiet, its patch notes and where to get it
//   /addons   the add-ons, newest version of each (Beta marked)
//   /setup    (Manage Server) the channels it posts in (status, releases) and a role to ping for each
//             kind of post: new versions, problems and outages, new add-on versions
//   /mystats, /level, /leaderboard (community.js), /profile (link.js), /race (races.js),
//   /challenge (challenge.js)
//
// What it posts, in each server that ran /setup:
//   - status channel: one "GD Quiet status" message, edited in place whenever a part's flag or
//     an incident changes (its "Previous status" button shows the clicker the latest resolved
//     incidents, only to them); and a message per open incident (edited as it changes, with a
//     reply for each new status, so people get notified). Once an incident is resolved its
//     message and replies are deleted, and anything else the bot left there is tidied away: the
//     status message is the only thing that stays.
//   - releases channel: each new GD Quiet version, once, saying which kind it is (major, medium or
//     small, by which number changed) and pinging that kind's role (update_roles.js); add-on versions
//     too, unless an add-ons channel was picked (then they go there)
//
// The status comes from the status page (its public summary.json and v2/components.json)
// and the /admin flags. It's checked when the Google Apps Script watching the status page
// (gas/status-watcher.js, every minute) says it changed (POST /v1/bot/status-hook), and
// right away after /v1/admin/instatus/incident (index.js calls incidentPosted) or a flag.
// New releases come from the release workflow's push (index.js calls announceReleases).

import { onFriendCommand, onMessageCommand, onFriendButton, onMessageForm } from "./friends.js";
import { onGoalCommand, onRemindCommand, onCompareCommand } from "./pocket.js";
import { COMPONENTS, STATUS_PAGE, readFlags, loadReleaseCache, whatsNew, additionalInfo, newestFirst, pastIncidents, incidentName } from "./index.js";
import { onButton, onForm } from "./applications.js";
import { offered, readGoBack } from "./go_back.js";
import { onBugButton, onBugForm, onStatsCommand } from "./community.js";
import { onProfileCommand, dmAddonUpdate } from "./link.js";
import { onRaceCommand, onRaceButton, finishRaces } from "./races.js";
import { onChallengeCommand, finishChallenges } from "./challenge.js";
import { dmUpdate } from "./notify.js";
import { updateKind, updateRoles, updateButtons, updateRolesMenu, setUpdateRoles } from "./update_roles.js";

const API = "https://discord.com/api/v10";
const MANAGE_GUILD = 0x20n;
const EPHEMERAL = 64;
const MAX_SKEW_S = 300;
const RECENT_S = 300;             // an incident changed here this recently isn't changed back from a stale summary
const RECHECK_S = 3 * RECENT_S;   // and it's looked at again (recheckStatus) until this long after
const ANNOUNCE_MAX_AGE_S = 3 * 86400;   // older releases are never announced (a first push, a re-push)

const COLORS = { working: 0x3ba55c, problems: 0xf0b232, down: 0xed4245, accent: 0x5bc0d8, maintenance: 0x5865f2 };
const DOT = { working: "🟢", problems: "🟡", down: "🔴" };
const INCIDENT_LOOK = {
  INVESTIGATING: ["Investigating", 0xed4245, "🔴"],
  IDENTIFIED: ["Cause found", 0xf0b232, "🟠"],
  MONITORING: ["Fix released, watching", 0x5865f2, "🔵"],
  RESOLVED: ["Resolved", 0x3ba55c, "🟢"],
  MAINTENANCE: ["Maintenance", 0x5865f2, "🔧"],
};
const IMPACT_NAMES = {
  DEGRADEDPERFORMANCE: "Slower or partly broken", PARTIALOUTAGE: "Partly down", MAJOROUTAGE: "Down",
  UNDERMAINTENANCE: "Maintenance", OPERATIONAL: "Working",
};

const clean = (s, n) => String(s ?? "").replace(/[\u0000-\u0008\u000b-\u001f]+/g, " ").trim().slice(0, n);
const now = () => Math.floor(Date.now() / 1000);
const reply = (body) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });

// ---------------------------------------------------------------- requests from Discord

function hexBytes(hex) {
  const s = String(hex || "");
  if (!/^[0-9a-fA-F]*$/.test(s) || s.length % 2) return new Uint8Array(0);
  return new Uint8Array(s.match(/../g)?.map((b) => parseInt(b, 16)) || []);
}

/** Discord signs each request (Ed25519 over timestamp + body) with the app's key. */
export async function verifyDiscord(body, signature, timestamp, publicKey, nowMs = Date.now()) {
  try {
    const ts = Number(timestamp);
    if (!Number.isFinite(ts) || Math.abs(nowMs / 1000 - ts) > MAX_SKEW_S) return false;
    const key = await crypto.subtle.importKey("raw", hexBytes(publicKey), { name: "Ed25519" }, false, ["verify"]);
    const data = new TextEncoder().encode(String(timestamp) + body);
    return await crypto.subtle.verify({ name: "Ed25519" }, key, hexBytes(signature), data);
  } catch (_) {
    return false;
  }
}

export async function interactions(request, env, ctx) {
  if (!env.DISCORD_PUBLIC_KEY) return new Response("not set up", { status: 503 });
  const body = await request.text();
  const ok = await verifyDiscord(body, request.headers.get("x-signature-ed25519"),
                                 request.headers.get("x-signature-timestamp"), env.DISCORD_PUBLIC_KEY);
  if (!ok) return new Response("Invalid request signature", { status: 401 });
  let it;
  try { it = JSON.parse(body); } catch (_) { return new Response("bad json", { status: 400 }); }
  if (it.type === 1) return reply({ type: 1 });   // Discord checking the address
  // Buttons and forms: the applications (src/applications.js).
  if ((it.type === 3 || it.type === 5) && !env.DISCORD_BOT_TOKEN) {
    return reply({ type: 4, data: { content: "That isn't set up yet.", flags: EPHEMERAL } });
  }
  try {
    const cid = String((it.data && it.data.custom_id) || "");
    if (it.type === 3 && cid === "status:history") {
      // (Asking Instatus can take longer than Discord's 3 seconds: answer "thinking" now, then edit it.)
      ctx.waitUntil(historyReply(env).then((r) => editOriginal(env, it.token, r.data))
        .catch((err) => console.error("bot previous status:", String(err && err.message || err))));
      return reply({ type: 5, data: { flags: EPHEMERAL } });
    }
    if (it.type === 3 && cid === "status:roles") return reply(await alertRolesMenu(env, it));
    if (it.type === 3 && cid === "status:roles:set") return reply(await setAlertRoles(env, it));
    if (it.type === 3 && cid === "updates:roles") return reply(await updateRolesMenu(env, it));
    if (it.type === 3 && cid === "updates:roles:set") return reply(await setUpdateRoles(env, it));
    if (it.type === 3 && cid.startsWith("bug:")) return await onBugButton(it, env);
    if (it.type === 5 && cid.startsWith("bugform:")) return await onBugForm(it, env, ctx);
    if (it.type === 3 && cid.startsWith("race:")) return await onRaceButton(it, env, ctx);
    if (it.type === 3 && /^(friend|msg):/.test(cid)) return await onFriendButton(it, env, ctx);
    if (it.type === 5 && cid.startsWith("msgform:")) return await onMessageForm(it, env);
    if (it.type === 3) return await onButton(it, env, ctx);
    if (it.type === 5) return await onForm(it, env);
  } catch (err) {
    console.error("bot button or form failed:", err && err.stack || String(err));
    return reply({ type: 4, data: { content: "Something went wrong there. Try again in a minute.", flags: EPHEMERAL } });
  }
  if (it.type !== 2) return reply({ type: 4, data: { content: "That isn't something I know.", flags: EPHEMERAL } });
  const name = it.data && it.data.name;
  try {
    if (name === "status") return reply({ type: 4, data: { embeds: [await statusEmbed(env)], components: statusButtons() } });
    if (name === "latest") return reply({ type: 4, data: { embeds: [await latestEmbed(env)] } });
    if (name === "addons") return reply({ type: 4, data: { embeds: [await addonsEmbed(env)] } });
    if (name === "setup") return reply({ type: 4, data: { content: await setup(it, env, ctx), flags: EPHEMERAL } });
    if (name === "mystats" || name === "level" || name === "leaderboard") return await onStatsCommand(it, env);
    if (name === "profile") return await onProfileCommand(it, env);
    if (name === "race") return await onRaceCommand(it, env);
    if (name === "challenge") return await onChallengeCommand(it, env);
    if (name === "friend") return await onFriendCommand(it, env, ctx);
    if (name === "message") return await onMessageCommand(it, env);
    if (name === "goal") return await onGoalCommand(it, env);
    if (name === "remind") return await onRemindCommand(it, env);
    if (name === "compare") return await onCompareCommand(it, env);
  } catch (err) {
    console.error("bot command failed:", name, err && err.stack || String(err));
    return reply({ type: 4, data: { content: "Something went wrong there. Try again in a minute.", flags: EPHEMERAL } });
  }
  return reply({ type: 4, data: { content: "That isn't something I know.", flags: EPHEMERAL } });
}

function option(it, name) {
  const o = ((it.data && it.data.options) || []).find((x) => x && x.name === name);
  return o ? String(o.value) : "";
}

// The roles /setup can ping, each for its own kind of post (bot_guilds column, option name, what it's for).
export const PING_ROLES = [
  ["ping_role", "releases_role", "new GD Quiet versions"],   // (every version: without one, the three of update_roles.js)
  ["status_role", "status_role", "problems and outages (each new incident)"],
  ["addon_role", "addons_role", "new add-on versions"],
];

async function setup(it, env, ctx) {
  const guild = String(it.guild_id || "");
  if (!guild) return "Run /setup in a server.";
  let perms = 0n;
  try { perms = BigInt((it.member && it.member.permissions) || "0"); } catch (_) { perms = 0n; }
  if (!(perms & MANAGE_GUILD) && !(perms & 0x8n)) return "Only people who can manage this server can run /setup.";
  const id = (v) => (/^\d{5,25}$/.test(v) ? v : "");
  const status = id(option(it, "status_channel"));
  const releases = id(option(it, "releases_channel"));
  const addons = id(option(it, "addons_channel"));
  const apps = id(option(it, "applications_channel"));
  // (ping_role: the one role the first /setup had, for new versions.)
  const picked = Object.fromEntries(PING_ROLES.map(([col, opt]) => [col, id(option(it, opt)) || (col === "ping_role" ? id(option(it, "ping_role")) : "")]));
  const old = await env.DB.prepare("SELECT * FROM bot_guilds WHERE guild_id = ?").bind(guild).first();
  if (!status && !releases && !addons && !apps && !Object.values(picked).some(Boolean) && !old) return "Pick a status channel, a releases channel, or both.";
  const statusChannel = status || (old && old.status_channel) || null;
  const releasesChannel = releases || (old && old.releases_channel) || null;
  const addonsChannel = addons || (old && old.addons_channel) || null;   // (none: add-ons go in the releases channel)
  const appsChannel = apps || (old && old.applications_channel) || null;   // where Staff and Beta Tester applications go
  const roles = Object.fromEntries(PING_ROLES.map(([col]) => [col, picked[col] || (old && old[col]) || null]));
  const moved = old && old.status_channel !== statusChannel;
  await env.DB.prepare(
    `INSERT INTO bot_guilds (guild_id, status_channel, releases_channel, addons_channel, applications_channel, ping_role, status_role, addon_role, live_message, live_hash, updated_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
     ON CONFLICT(guild_id) DO UPDATE SET status_channel = excluded.status_channel, releases_channel = excluded.releases_channel,
       addons_channel = excluded.addons_channel, applications_channel = excluded.applications_channel,
       ping_role = excluded.ping_role, status_role = excluded.status_role, addon_role = excluded.addon_role,
       live_message = excluded.live_message, live_hash = excluded.live_hash, updated_at = excluded.updated_at`
  ).bind(guild, statusChannel, releasesChannel, addonsChannel, appsChannel, roles.ping_role, roles.status_role, roles.addon_role,
         moved || !old ? null : old.live_message, moved || !old ? null : old.live_hash, now()).run();
  await seedAnnounced(env);   // releases from before /setup aren't announced; the next one is
  if (env.DISCORD_BOT_TOKEN) ctx.waitUntil(syncStatus(env).catch((e) => console.error("status sync:", String(e))));
  const lines = ["Set up."];
  if (statusChannel) lines.push(`Status: <#${statusChannel}> (a status message that stays up to date, and each incident)`);
  if (releasesChannel) lines.push(`Releases: <#${releasesChannel}> (each new GD Quiet${addonsChannel ? "" : " and add-on"} version)`);
  if (addonsChannel) lines.push(`Add-ons: <#${addonsChannel}> (each new add-on version)`);
  if (appsChannel) lines.push(`Applications: <#${appsChannel}> (Staff and Beta Tester applications, for the staff)`);
  for (const [col, , what] of PING_ROLES) {
    if (roles[col]) lines.push(`Pinged for ${what}: <@&${roles[col]}>`);
  }
  if (releasesChannel && !roles.ping_role) lines.push("Update roles (Major, Medium and Small Updates, by which number changed) are made by the bot; members pick theirs with the Update roles button under each new version.");
  if (statusChannel) lines.push("Alert roles by severity (Outage, Partial Outage, Slowdown and Maintenance Alerts) are made by the bot; members pick theirs with the status message's Alert roles button.");
  if (!env.DISCORD_BOT_TOKEN) lines.push("Posting starts once the bot's token is added to the server (DISCORD_BOT_TOKEN).");
  return lines.join("\n");
}

// ---------------------------------------------------------------- what it shows

let pageCache = { at: 0, ok: false, incidents: [], components: [] };

/** The status page's open incidents, with their ids (index.js's openIncidents drops them). */
export function summaryIncidents(summary) {
  const link = (u) => (typeof u === "string" && u.startsWith(STATUS_PAGE + "/") ? u : STATUS_PAGE);
  const list = (summary && Array.isArray(summary.activeIncidents) ? summary.activeIncidents : [])
    .map((i) => ({ id: clean(i && i.id, 60), name: clean(i && i.name, 200), status: clean(i && i.status, 20).toUpperCase(),
                   impact: clean(i && i.impact, 30).toUpperCase(), url: link(i && i.url) }));
  const maint = (summary && Array.isArray(summary.activeMaintenances) ? summary.activeMaintenances : [])
    .map((i) => ({ id: clean(i && i.id, 60), name: clean(i && i.name, 200), status: "MAINTENANCE",
                   impact: "UNDERMAINTENANCE", url: link(i && i.url) }));
  return [...list, ...maint].filter((i) => i.id && i.name && i.status !== "RESOLVED" && i.status !== "COMPLETED").slice(0, 10);
}

/** The status page's parts and how each is (its public v2/components.json). */
export function pageComponents(data) {
  const list = data && Array.isArray(data.components) ? data.components : [];
  return list.map((c) => ({ name: clean(c && c.name, 100), status: clean(c && c.status, 30).toUpperCase() }))
    .filter((c) => c.name).slice(0, 50);
}

/** The status page right now: its incidents and its parts (both public, no key needed). */
async function pageNow(fresh = false) {
  if (!fresh && Date.now() - pageCache.at < 60_000) return pageCache;
  const get = async (path) => {
    const resp = await fetch(`${STATUS_PAGE}/${path}`, { headers: { "Accept": "application/json", "User-Agent": "GDQuiet-Bot" } });
    if (!resp.ok) throw new Error(`${path}: ${resp.status}`);
    return resp.json();
  };
  const [summary, comps] = await Promise.allSettled([get("summary.json"), get("v2/components.json")]);
  pageCache = {
    at: summary.status === "fulfilled" ? Date.now() : Date.now() - 30_000,
    ok: summary.status === "fulfilled",
    incidents: summary.status === "fulfilled" ? summaryIncidents(summary.value) : pageCache.incidents,
    components: comps.status === "fulfilled" ? pageComponents(comps.value) : pageCache.components,
  };
  return pageCache;
}

// How each part can be, worst last: the status page's own words, and the /admin flags'.
const LEVELS = ["working", "maintenance", "degraded", "partial", "down"];
const LOOK = {
  working: ["🟢", "Working"], maintenance: ["🔧", "Maintenance"], degraded: ["🟡", "Problems"],
  partial: ["🟠", "Partly down"], down: ["🔴", "Down"],
};
const FROM_PAGE = { OPERATIONAL: "working", UNDERMAINTENANCE: "maintenance", DEGRADEDPERFORMANCE: "degraded",
                    PARTIALOUTAGE: "partial", MAJOROUTAGE: "down" };
const FROM_FLAG = { working: "working", problems: "degraded", down: "down" };
const worse = (a, b) => (LEVELS.indexOf(b) > LEVELS.indexOf(a) ? b : a);
const key = (name) => String(name || "").toLowerCase().replace(/[^a-z0-9]+/g, "");

// The two columns of the status message (by part; anything else goes under Online).
const IN_THE_APP = new Set(["windows-app", "memory-reading", "screen-reading", "obs", "discord-deafen", "heart-rate"]);

/** Every part: GD Quiet's own list (index.js COMPONENTS), each as the worse of its /admin flag
 *  and the status page's part of the same name (set on Instatus directly, or by its monitors). */
export function partsNow(flags, components) {
  const page = new Map((components || []).map((c) => [key(c.name), c]));
  const parts = COMPONENTS.map(([id, name]) => {
    const f = flags[id];
    const fromFlag = f && f.status !== "working" ? FROM_FLAG[f.status] || "degraded" : "working";
    const c = page.get(key(name));
    page.delete(key(name));
    const fromPage = c ? FROM_PAGE[c.status] || "working" : "working";
    return { id, name, level: worse(fromFlag, fromPage), message: f && f.status !== "working" ? clean(f.message, 200) : "",
             app: IN_THE_APP.has(id) };
  });
  // Parts only the status page has.
  for (const c of page.values()) parts.push({ id: "", name: c.name, level: FROM_PAGE[c.status] || "working", message: "", app: false });
  return parts;
}

export function buildStatusEmbed(flags, incidents, components = [], changedAt = 0) {
  const parts = partsNow(flags, components);
  const worst = parts.reduce((w, p) => worse(w, p.level), "working");
  const bad = parts.filter((p) => p.level !== "working");
  const color = worst === "working" ? (incidents.length ? COLORS.problems : COLORS.working)
    : worst === "maintenance" ? COLORS.maintenance : worst === "down" ? COLORS.down : COLORS.problems;
  const title = worst === "working" && !incidents.length ? "All systems working"
    : worst === "down" ? "Something is down"
    : worst === "maintenance" && bad.every((p) => p.level === "maintenance") ? "Maintenance in progress"
    : "Some things have problems";
  const summary = !bad.length && !incidents.length ? "Everything in GD Quiet is working normally."
    : bad.length ? `${bad.length} ${bad.length === 1 ? "part has" : "parts have"} problems right now. The rest is working.`
    : "Everything is working, and there's an open incident below.";
  const line = (p) => `${LOOK[p.level][0]} ${p.name}`;
  const embed = {
    author: { name: "GD Quiet status" },
    title: `${LOOK[worst === "working" && incidents.length ? "degraded" : worst][0]} ${title}`,
    url: STATUS_PAGE,
    color,
    description: summary + (changedAt ? `\n-# Last change <t:${changedAt}:R>` : ""),
    fields: [],
    footer: { text: "Updates on its own · gd-quiet-status.instatus.com" },
  };
  if (bad.length) {
    embed.fields.push({
      name: "Problems",
      value: bad.map((p) => `${LOOK[p.level][0]} **${p.name}**: ${LOOK[p.level][1]}${p.message ? `\n-# ${p.message}` : ""}`).join("\n").slice(0, 1024),
    });
  }
  if (incidents.length) {
    embed.fields.push({
      name: "Open incidents",
      value: incidents.map((i) => {
        const [label, , dot] = INCIDENT_LOOK[i.status] || INCIDENT_LOOK.INVESTIGATING;
        return `${dot} [${i.name}](${i.url})\n-# ${label}`;
      }).join("\n").slice(0, 1024),
    });
  }
  embed.fields.push({ name: "In the app", value: parts.filter((p) => p.app).map(line).join("\n").slice(0, 1024) || "-", inline: true });
  embed.fields.push({ name: "Online", value: parts.filter((p) => !p.app).map(line).join("\n").slice(0, 1024) || "-", inline: true });
  return embed;
}

/** A button under the status message: the status page (a link: nothing comes back to the bot). */
// (A function: STATUS_PAGE comes from index.js, which is still loading when this file is.)
export const statusButtons = () => [{ type: 1, components: [
  { type: 2, style: 2, label: "Previous status", custom_id: "status:history", emoji: { name: "🕘" } },
  { type: 2, style: 2, label: "Alert roles", custom_id: "status:roles", emoji: { name: "🔔" } },
  { type: 2, style: 5, label: "Open the status page", url: STATUS_PAGE },
] }];

/** The reply to an interaction answered with "thinking" (type 5), filled in. */
export async function editOriginal(env, token, data) {
  const app = String(env.DISCORD_APPLICATION_ID || "");
  if (!app || !token) return;
  const { flags, ...body } = data || {};
  await fetch(`${API}/webhooks/${app}/${token}/messages/@original`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json", "User-Agent": "GDQuiet-Bot (gdquiet-api.plugtopower.com, 1)" },
    body: JSON.stringify(body),
  });
}

/** How long something took, in words ("2h 15m", "40m", "3 days"). */
export function took(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h${s % 3600 >= 60 ? ` ${Math.round((s % 3600) / 60)}m` : ""}`;
  const d = Math.round(s / 86400);
  return `${d} day${d === 1 ? "" : "s"}`;
}

/** A time from Instatus (an ISO string, "2026-12-25 21:40:00.000" in UTC, or milliseconds) in seconds. */
export function instatusSeconds(v) {
  if (typeof v === "number" && Number.isFinite(v)) return Math.floor(v > 1e12 ? v / 1000 : v);
  const t = String(v || "");
  if (!t) return 0;
  const ms = Date.parse(/T/.test(t) ? t : t.replace(" ", "T") + (/[Zz]|[+-]\d\d:?\d\d$/.test(t) ? "" : "Z"));
  return Number.isFinite(ms) ? Math.floor(ms / 1000) : 0;
}

/** The "Previous status" button: the latest resolved incidents, shown only to whoever clicked. */
export async function historyReply(env) {
  let list = [];
  try {
    list = await pastIncidents(env);
  } catch (err) {
    console.error("bot previous status:", String(err && err.message || err));
    return { type: 4, data: { content: "Couldn't get the previous incidents just now. They're on the status page.", flags: EPHEMERAL,
                              components: [{ type: 1, components: [{ type: 2, style: 5, label: "Open the status page", url: `${STATUS_PAGE}/history` }] }] } };
  }
  const lines = list.slice(0, 8).map((i) => {
    const from = instatusSeconds(i.started), to = instatusSeconds(i.resolved);
    const when = [from ? `<t:${from}:d>` : "", to ? `fixed <t:${to}:R>` : "", from && to && to >= from ? `lasted ${took(to - from)}` : ""].filter(Boolean).join(" · ");
    const said = clean(i.message, 160);
    return `🟢 **${clean(i.name, 120)}**${when ? `\n-# ${when}` : ""}${said ? `\n-# ${said.length >= 160 ? said.slice(0, 157).replace(/\s+\S*$/, "") + "…" : said}` : ""}`;
  });
  const embed = {
    author: { name: "GD Quiet status" },
    title: "Previous incidents",
    url: `${STATUS_PAGE}/history`,
    color: COLORS.working,
    description: lines.length ? lines.join("\n\n").slice(0, 4000) : "No incidents yet. Everything has been working.",
    footer: { text: "Only you can see this · the full history is on the status page" },
  };
  return { type: 4, data: { embeds: [embed], flags: EPHEMERAL,
                            components: [{ type: 1, components: [{ type: 2, style: 5, label: "Full history", url: `${STATUS_PAGE}/history` }] }] } };
}

async function statusEmbed(env) {
  const [flags, page] = await Promise.all([readFlags(env), pageNow()]);
  return { ...buildStatusEmbed(flags, page.incidents, page.components), timestamp: new Date().toISOString() };
}

const STABLE_TAG = /^v(\d+)\.(\d+)\.(\d+)$/;
const ADDON_TAG = /^v(\d+)\.(\d+)\.(\d+)-([a-z][a-z0-9]*)$/;

/** The add-on's details from its release's marker (<!-- gdquiet-addon {...} -->). */
export function addonMarker(body) {
  const m = /<!--\s*gdquiet-addon\s+(\{[\s\S]*?\})\s*-->/.exec(String(body || ""));
  if (!m) return null;
  try { const d = JSON.parse(m[1]); return d && typeof d === "object" ? d : null; } catch (_) { return null; }
}

const versionOf = (m) => [Number(m[1]), Number(m[2]), Number(m[3])];
const newer = (a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2];

async function releases(env) {
  const cached = await loadReleaseCache(env);
  return cached && Array.isArray(cached.releases) ? newestFirst(cached.releases) : [];
}

function notesText(r, max) {
  const text = whatsNew(r.body).replace(/<!--[\s\S]*?-->/g, "").trim();
  return text.length > max ? text.slice(0, max - 1).replace(/\s+\S*$/, "") + "…" : text;
}

/** What else there is to know about a GD Quiet version, like a new installer: its release's "Additional
 *  information" (the options of addinfo.md that fit). "None" when there's nothing; "" for a release
 *  from before it had one (nobody can say, then). */
function moreInfo(r) {
  const text = additionalInfo(r.body);
  if (text === null) return "";
  const own = clean(text, 5000) || "None";
  if (own.length <= 1000) return own;   // (Discord takes 1024: whole lines, as many as fit)
  const lines = own.split("\n");
  while (lines.length > 1 && lines.join("\n").length > 960) lines.pop();
  const some = lines.join("\n");
  return (some.length > 960 ? some.slice(0, 959).replace(/\s+\S*$/, "") + "…" : some) + "\n- The rest is in GD Quiet, with the update's notes.";
}

// Where a post's title leads: the website, never the repo.
const SITE_URL = "https://plugtopower.com/gdquiet/";

/** (kind: which of the three it is, update_roles.js updateKind: said above the title.) */
export function releaseEmbed(r, kind = null) {
  const tag = String(r.tag_name || "");
  const notes = notesText(r, 3500);
  const more = moreInfo(r);
  return {
    author: kind ? { name: kind.one } : undefined,
    title: `GD Quiet ${tag.slice(1)} is out`,
    url: SITE_URL,
    color: kind ? kind.color : COLORS.accent,
    description: (notes || "No notes for this version.") + "\n\nGD Quiet updates itself: open it, or use Check for updates.",
    fields: more ? [{ name: "Additional information", value: more }] : undefined,   // (at the bottom)
    timestamp: r.published_at || r.created_at || undefined,
  };
}

export function addonEmbed(r) {
  const m = ADDON_TAG.exec(String(r.tag_name || ""));
  const d = addonMarker(r.body) || {};
  const name = clean(d.name || (m && m[4]) || "Add-on", 80);
  const beta = Boolean(d.beta);
  const notes = notesText(r, 1500);
  return {
    title: `Add-on: ${name} ${m ? versionOf(m).join(".") : ""}${beta ? " (Beta)" : ""}`.trim(),
    url: SITE_URL,
    color: beta ? COLORS.problems : COLORS.accent,
    description: [clean(d.description, 400), notes].filter(Boolean).join("\n\n") || "A new version of this add-on.",
    footer: { text: beta ? "Beta add-ons show for players who turned on Beta add-ons on the Add-ons tab." : "Install or update it on GD Quiet's Add-ons tab." },
    timestamp: r.published_at || r.created_at || undefined,
  };
}

/** The add-on releases a release was made together with (<!-- gdquiet-together [tags] -->, from
 *  release.py through the tag's message): one post and one ping for all of them. Its own tag
 *  alone when it was released on its own. */
export function releasedTogether(r) {
  const own = String(r && r.tag_name || "");
  const m = /<!--\s*gdquiet-together\s+(\[[^\]]*\])\s*-->/.exec(String(r && r.body || ""));
  let tags = [];
  try { tags = m ? JSON.parse(m[1]) : []; } catch (_) { /* on its own */ }
  tags = [...new Set(tags.filter((t) => typeof t === "string" && ADDON_TAG.test(t) && !t.endsWith("-beta")))];
  return tags.length > 1 && tags.includes(own) ? tags : [own];
}

/** One post for add-ons released together: each with what changed. */
export function addonsTogetherEmbed(list) {
  const lines = list.map((r) => notesText(r, 1500).split("\n").map((l) => l.trim()).filter(Boolean));
  // The same line in most of them ("More of it is in Spanish"): said once, at the end.
  const count = new Map();
  for (const own of lines) for (const l of new Set(own)) count.set(l, (count.get(l) || 0) + 1);
  const shared = [...count].filter(([, n]) => n >= 3 && n * 2 >= list.length);
  const isShared = new Set(shared.map(([l]) => l));
  const text = (max) => [
    ...list.map((r, i) => {
      const m = ADDON_TAG.exec(r.tag_name);
      const d = addonMarker(r.body) || {};
      const notes = lines[i].filter((l) => !isShared.has(l)).join("\n");
      return `**${clean(d.name || m[4], 80)} ${versionOf(m).join(".")}**${d.beta ? " (Beta)" : ""}\n${notes.length > max ? notes.slice(0, max - 1) + "…" : notes}`.trim();
    }),
    ...shared.map(([l, n]) => `**In ${n === list.length ? "all" : n} of them**\n${l}`),
  ].join("\n\n");
  // Discord takes 4096 characters: past that, each add-on's notes are cut to the same length.
  const full = text(1500);
  return {
    title: `${list.length} add-on updates`,
    color: COLORS.accent,
    description: full.length <= 4000 ? full : text(Math.max(20, Math.floor(3400 / list.length) - 60)).slice(0, 4000),
    footer: { text: "Update them on GD Quiet's Add-ons tab. Beta add-ons show for players who turned on Beta add-ons there." },
    timestamp: list.map((r) => r.published_at || r.created_at).filter(Boolean).sort().pop(),
  };
}

async function latestEmbed(env) {
  const all = await releases(env);
  const list = offered(all, await readGoBack(env)).filter((r) => !r.prerelease && STABLE_TAG.test(String(r.tag_name || "")));
  list.sort((a, b) => newer(versionOf(STABLE_TAG.exec(b.tag_name)), versionOf(STABLE_TAG.exec(a.tag_name))));
  if (!list.length) return { title: "GD Quiet", description: "Couldn't find the newest version just now.", color: COLORS.problems };
  return releaseEmbed(list[0], updateKind(list[0].tag_name, all));
}

export function addonsList(list) {
  const best = new Map();
  for (const r of list) {
    const m = ADDON_TAG.exec(String(r && r.tag_name || ""));
    if (!m || m[4] === "beta") continue;   // (add-on releases are GitHub pre-releases, so they never count as GD Quiet's latest)
    const have = best.get(m[4]);
    if (!have || newer(versionOf(m), have.v) > 0) best.set(m[4], { v: versionOf(m), r });
  }
  return [...best.entries()].map(([id, { v, r }]) => {
    const d = addonMarker(r.body) || {};
    return { id, name: clean(d.name || id, 60), version: v.join("."), beta: Boolean(d.beta), description: clean(d.description, 400) };
  }).sort((a, b) => a.name.localeCompare(b.name));
}

async function addonsEmbed(env) {
  const all = addonsList(await releases(env));
  const short = (t) => (t.length > 140 ? t.slice(0, 139).replace(/\s+\S*$/, "") + "…" : t);   // (the embed's 4,000 characters, for 20+ add-ons)
  const lines = all.map((a) => `**${a.name}** ${a.version}${a.beta ? " · Beta" : ""}${a.description ? `\n${short(a.description)}` : ""}`);
  return {
    title: `GD Quiet add-ons (${all.length})`,
    color: COLORS.accent,
    description: (lines.join("\n").slice(0, 4000)) || "No add-ons found just now.",
    footer: { text: "Install them on GD Quiet's Add-ons tab. Beta ones show after turning on Beta add-ons." },
  };
}

// ---------------------------------------------------------------- posting (bot token)

export async function discord(env, method, path, body) {
  for (let attempt = 0; attempt < 2; attempt++) {
    const resp = await fetch(API + path, {
      method,
      headers: { "Authorization": `Bot ${env.DISCORD_BOT_TOKEN}`, "Content-Type": "application/json", "User-Agent": "GDQuiet-Bot (gdquiet-api.plugtopower.com, 1)" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (resp.status === 429 && attempt === 0) {
      const wait = Math.min(5, Number((await resp.json().catch(() => ({}))).retry_after) || 1);
      await new Promise((r) => setTimeout(r, wait * 1000));
      continue;
    }
    const text = await resp.text();
    if (!resp.ok) {
      const err = new Error(`Discord said ${resp.status}: ${text.slice(0, 200)}`);
      err.status = resp.status;
      throw err;
    }
    return text ? JSON.parse(text) : null;
  }
  throw new Error("Discord kept saying slow down");
}

export const NO_PINGS = { parse: [] };

async function guilds(env) {
  const { results } = await env.DB.prepare("SELECT * FROM bot_guilds").all();
  return results || [];
}

async function hashOf(value) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(JSON.stringify(value)));
  return [...new Uint8Array(bytes)].slice(0, 12).map((b) => b.toString(16).padStart(2, "0")).join("");
}

export function incidentEmbed(i, message = "") {
  const [label, color] = INCIDENT_LOOK[i.status] || INCIDENT_LOOK.INVESTIGATING;
  const embed = {
    title: clean(i.name, 250),
    url: i.url || STATUS_PAGE,
    color,
    fields: [{ name: "Status", value: label, inline: true }],
    footer: { text: "GD Quiet status" },
    timestamp: new Date().toISOString(),
  };
  if (i.impact && IMPACT_NAMES[i.impact] && i.status !== "RESOLVED") embed.fields.push({ name: "Impact", value: IMPACT_NAMES[i.impact], inline: true });
  if (message) embed.description = clean(message, 2000);
  return embed;
}

function updateEmbed(i, message) {
  const [label, color, dot] = INCIDENT_LOOK[i.status] || INCIDENT_LOOK.INVESTIGATING;
  return { color, description: `${dot} **${label}**${message ? `\n${clean(message, 1800)}` : ""}`, url: i.url || STATUS_PAGE };
}

// ---------------------------------------------------------------- alert roles by severity

/** A role for each of Instatus's impacts, made by the bot in each server with a status channel.
 *  An incident pings the Status Alerts role (everything, from /setup) and the one for how bad it is. */
export const SEVERITY_ROLES = [
  { impact: "MAJOROUTAGE", name: "Outage Alerts", color: 0xed4245, label: "Outages", about: "Something is down" },
  { impact: "PARTIALOUTAGE", name: "Partial Outage Alerts", color: 0xe67e22, label: "Partial outages", about: "Something is partly down" },
  { impact: "DEGRADEDPERFORMANCE", name: "Slowdown Alerts", color: 0xf0b232, label: "Slowdowns", about: "Something is slower or partly broken" },
  { impact: "UNDERMAINTENANCE", name: "Maintenance Alerts", color: 0x5865f2, label: "Maintenance", about: "Planned maintenance" },
];
const SEVERITY_RANK = { DEGRADEDPERFORMANCE: 1, PARTIALOUTAGE: 2, MAJOROUTAGE: 3 };

/** The impact an incident pings for (maintenance is its own kind; an unknown impact pings no severity role). */
export const incidentImpact = (i) => (i.status === "MAINTENANCE" ? "UNDERMAINTENANCE" : SEVERITY_ROLES.some((r) => r.impact === i.impact) ? i.impact : "");

// The tables that remember the roles the bot made, and what each role in them is for.
const ROLE_TABLES = { bot_status_roles: "impact", bot_update_roles: "kind" };

/** Roles the bot has in a server ({key: role id}), made the first time they're needed: a role of
 *  the same name already in the server is used rather than a second one made. */
export async function ownRoles(env, g, table, wanted) {
  const col = ROLE_TABLES[table];
  const { results } = await env.DB.prepare(`SELECT ${col} AS key, role_id FROM ${table} WHERE guild_id = ?`).bind(g.guild_id).all();
  const have = Object.fromEntries((results || []).map((r) => [r.key, String(r.role_id)]));
  const missing = wanted.filter((r) => !have[r.key]);
  if (!missing.length || !env.DISCORD_BOT_TOKEN) return have;
  const existing = (await discord(env, "GET", `/guilds/${g.guild_id}/roles`)) || [];
  for (const r of missing) {
    let role = existing.find((x) => x && x.name === r.name);
    if (!role) role = await discord(env, "POST", `/guilds/${g.guild_id}/roles`, { name: r.name, color: r.color, mentionable: true, permissions: "0" });
    if (!role || !role.id) continue;
    have[r.key] = String(role.id);
    await env.DB.prepare(`INSERT OR REPLACE INTO ${table} (guild_id, ${col}, role_id) VALUES (?, ?, ?)`).bind(g.guild_id, r.key, String(role.id)).run();
  }
  return have;
}

/** This server's severity roles ({impact: role id}). */
export const severityRoles = (env, g) => ownRoles(env, g, "bot_status_roles", SEVERITY_ROLES.map((r) => ({ ...r, key: r.impact })));

/** A roles menu's picks: of the roles it manages, the picked ones given and the others taken back.
 *  The picked ones, or null when Discord said no. */
export async function matchRoles(env, g, it, managed) {
  const user = String(it.member.user.id);
  const want = new Set(((it.data && it.data.values) || []).map(String).filter((v) => managed.includes(v)));
  const mine = new Set((it.member.roles || []).map(String));
  try {
    for (const role of managed) {
      if (want.has(role) && !mine.has(role)) await discord(env, "PUT", `/guilds/${g.guild_id}/members/${user}/roles/${role}`);
      if (!want.has(role) && mine.has(role)) await discord(env, "DELETE", `/guilds/${g.guild_id}/members/${user}/roles/${role}`);
    }
  } catch (err) {
    console.error("bot roles menu:", String(err && err.message || err));
    return null;
  }
  return [...want];
}

/** Who a new incident pings: Status Alerts (not for maintenance) and its severity's role. */
async function newIncidentPings(env, g, i) {
  const roles = [];
  if (g.status_role && i.status !== "MAINTENANCE") roles.push(String(g.status_role));
  const impact = incidentImpact(i);
  if (impact) {
    const sev = await severityRoles(env, g).catch((err) => { console.error("bot severity roles:", String(err && err.message || err)); return {}; });
    if (sev[impact] && !roles.includes(sev[impact])) roles.push(sev[impact]);
  }
  return { roles, impact };
}

/** Status Alerts (the one role for every incident) replaced by the severity roles, once, by the
 *  admin: everyone who had it gets Outage, Partial Outage and Slowdown Alerts (what it pinged them
 *  for: never maintenance), the bot stops pinging it, and the role itself is deleted. */
export async function retireStatusRole(env) {
  if (!env.DISCORD_BOT_TOKEN) return { error: "no bot token" };
  const out = [];
  for (const g of (await guilds(env)).filter((x) => x.status_role)) {
    const old = String(g.status_role);
    const sev = await severityRoles(env, g);
    const give = ["MAJOROUTAGE", "PARTIALOUTAGE", "DEGRADEDPERFORMANCE"].map((k) => sev[k]).filter(Boolean);
    if (give.length < 3) { out.push({ guild: g.guild_id, error: "the severity roles aren't all made yet" }); continue; }
    let moved = 0, after = "0";
    for (let page = 0; page < 25; page++) {
      const members = (await discord(env, "GET", `/guilds/${g.guild_id}/members?limit=1000&after=${after}`)) || [];
      for (const m of members) {
        const roles = (m.roles || []).map(String);
        if (!roles.includes(old)) continue;
        for (const r of give) if (!roles.includes(r)) await discord(env, "PUT", `/guilds/${g.guild_id}/members/${m.user.id}/roles/${r}`);
        moved += 1;
      }
      if (members.length < 1000) break;
      after = members[members.length - 1].user.id;
    }
    await env.DB.prepare("UPDATE bot_guilds SET status_role = NULL WHERE guild_id = ?").bind(g.guild_id).run();
    let deleted = false;
    try { await discord(env, "DELETE", `/guilds/${g.guild_id}/roles/${old}`); deleted = true; } catch (err) { if (err.status === 404) deleted = true; }
    out.push({ guild: g.guild_id, moved, deleted });
  }
  return { ok: true, servers: out };
}

/** The "Alert roles" button: pick which status alerts to get (only the clicker sees it). */
async function alertRolesMenu(env, it) {
  const g = await env.DB.prepare("SELECT * FROM bot_guilds WHERE guild_id = ?").bind(String(it.guild_id || "")).first();
  if (!g) return { type: 4, data: { content: "Status alerts aren't set up in this server.", flags: EPHEMERAL } };
  const sev = await severityRoles(env, g);
  const mine = new Set(((it.member && it.member.roles) || []).map(String));
  const options = [];
  if (g.status_role) options.push({ label: "Every problem", description: "Each new incident, whatever it is", value: String(g.status_role) });
  for (const r of SEVERITY_ROLES) if (sev[r.impact]) options.push({ label: r.label, description: r.about, value: sev[r.impact] });
  if (!options.length) return { type: 4, data: { content: "There are no alert roles here yet.", flags: EPHEMERAL } };
  for (const o of options) o.default = mine.has(o.value);
  return { type: 4, data: { flags: EPHEMERAL, content: "Which problems should ping you? Pick any (or none), then click away.",
    components: [{ type: 1, components: [{ type: 3, custom_id: "status:roles:set", placeholder: "No status alerts", min_values: 0,
      max_values: options.length, options }] }] } };
}

/** The picks from the alert roles menu: roles given and taken back to match. */
async function setAlertRoles(env, it) {
  const g = await env.DB.prepare("SELECT * FROM bot_guilds WHERE guild_id = ?").bind(String(it.guild_id || "")).first();
  if (!g || !(it.member && it.member.user)) return { type: 7, data: { content: "Status alerts aren't set up in this server.", components: [] } };
  const sev = await severityRoles(env, g);
  const picked = await matchRoles(env, g, it, [String(g.status_role || ""), ...SEVERITY_ROLES.map((r) => sev[r.impact] || "")].filter(Boolean));
  if (!picked) return { type: 7, data: { content: "Couldn't change your roles just now. Try again in a minute.", components: [] } };
  const names = picked.map((r) => `<@&${r}>`);
  return { type: 7, data: { content: names.length ? `Saved. You'll be pinged for: ${names.join(", ")}` : "Saved. You won't be pinged for status alerts.",
                            components: [], allowed_mentions: NO_PINGS } };
}

/** One incident in one server: posted the first time, then edited, with a reply for a new status;
 *  once it's resolved, its message and every reply under it are deleted (the status message, with
 *  its "Previous status" button, is what stays). */
async function postIncident(env, g, i, message, row) {
  if (!row) {
    if (i.status === "RESOLVED") return;   // (resolved before it was ever posted: nothing to say)
    // A new problem pings Status Alerts (if one was picked) and the role for how bad it is;
    // maintenance pings only Maintenance Alerts. Its updates don't, unless one makes it worse.
    const { roles, impact } = await newIncidentPings(env, g, i);
    const msg = await discord(env, "POST", `/channels/${g.status_channel}/messages`, {
      content: roles.length ? roles.map((r) => `<@&${r}>`).join(" ") : undefined,
      embeds: [incidentEmbed(i, message)],
      allowed_mentions: roles.length ? { roles } : NO_PINGS,
    });
    await env.DB.prepare("INSERT OR REPLACE INTO bot_incidents (guild_id, incident_id, message_id, status, updated_at) VALUES (?, ?, ?, ?, ?)")
      .bind(g.guild_id, i.id, msg.id, i.status, now()).run();
    await env.DB.prepare("INSERT OR REPLACE INTO bot_incident_pings (guild_id, incident_id, impact) VALUES (?, ?, ?)")
      .bind(g.guild_id, i.id, impact).run();
    return;
  }
  if (row.status === "RESOLVED") {
    if (i.status === "RESOLVED") return;   // (already cleared away)
    return postIncident(env, g, i, message, null);   // (reopened: a new message, with this update)
  }
  if (i.status === "RESOLVED") {
    await clearIncident(env, g, row);
    return;
  }
  // Worse than anything it pinged for so far (partly down, now down): that severity's role hears it.
  const pinged = await env.DB.prepare("SELECT impact FROM bot_incident_pings WHERE guild_id = ? AND incident_id = ?").bind(g.guild_id, i.id).first();
  const impact = incidentImpact(i);
  const worse = SEVERITY_RANK[impact] && SEVERITY_RANK[impact] > (SEVERITY_RANK[pinged && pinged.impact] || 0);
  if (row.status === i.status && !message && !worse) return;
  try {
    await discord(env, "PATCH", `/channels/${g.status_channel}/messages/${row.message_id}`, { embeds: [incidentEmbed(i, message || "")] });
  } catch (err) {
    if (err.status !== 404) throw err;   // (deleted in Discord: the reply still says it)
  }
  let escalate = "";
  if (worse) {
    const sev = await severityRoles(env, g).catch(() => ({}));
    escalate = sev[impact] || "";
    await env.DB.prepare("INSERT OR REPLACE INTO bot_incident_pings (guild_id, incident_id, impact) VALUES (?, ?, ?)").bind(g.guild_id, i.id, impact).run();
  }
  const sent = await discord(env, "POST", `/channels/${g.status_channel}/messages`, {
    content: escalate ? `<@&${escalate}>` : undefined,
    embeds: [updateEmbed(i, message)],
    message_reference: { message_id: row.message_id, fail_if_not_exists: false },
    allowed_mentions: escalate ? { roles: [escalate] } : NO_PINGS,
  });
  if (sent && sent.id) {
    await env.DB.prepare("INSERT OR IGNORE INTO bot_incident_msgs (guild_id, incident_id, message_id) VALUES (?, ?, ?)")
      .bind(g.guild_id, i.id, String(sent.id)).run();
  }
  await env.DB.prepare("UPDATE bot_incidents SET status = ?, updated_at = ? WHERE guild_id = ? AND incident_id = ?")
    .bind(i.status, now(), g.guild_id, i.id).run();
}

/** A resolved incident's message and its replies, deleted (already gone in Discord is fine). */
async function clearIncident(env, g, row) {
  const { results } = await env.DB.prepare("SELECT message_id FROM bot_incident_msgs WHERE guild_id = ? AND incident_id = ?")
    .bind(g.guild_id, row.incident_id).all();
  for (const id of [...(results || []).map((r) => r.message_id), row.message_id]) {
    try {
      await discord(env, "DELETE", `/channels/${g.status_channel}/messages/${id}`);
    } catch (err) {
      if (err.status !== 404) throw err;
    }
  }
  await env.DB.prepare("DELETE FROM bot_incident_msgs WHERE guild_id = ? AND incident_id = ?").bind(g.guild_id, row.incident_id).run();
  await env.DB.prepare("DELETE FROM bot_incident_pings WHERE guild_id = ? AND incident_id = ?").bind(g.guild_id, row.incident_id).run();
  await env.DB.prepare("UPDATE bot_incidents SET status = 'RESOLVED', updated_at = ? WHERE guild_id = ? AND incident_id = ?")
    .bind(now(), g.guild_id, row.incident_id).run();
}

const TIDY_MAX = 15;   // (deleted per check, so a channel full of old posts is cleared over a few checks)
const TIDY_EVERY_MS = 3600_000;   // (looked at after anything changed there, otherwise at most hourly)
const tidiedAt = new Map();

const TIDY_MIN_AGE_MS = 5 * 60_000;   // (a post this new may be an incident still being saved)
const DISCORD_EPOCH = 1420070400000n;
/** When a Discord message was posted, from its id (a snowflake). */
export const postedAt = (id) => { try { return Number((BigInt(String(id)) >> 22n) + DISCORD_EPOCH); } catch (_) { return 0; } };

/** Old status-channel posts of the bot's that are known to be status posts: an earlier status
 *  message, a resolved incident, or a reply under one. Nothing else is ever touched, so a channel
 *  that's also the releases or add-ons channel keeps its announcements, and other people's
 *  messages stay. Nothing posted in the last few minutes (an incident whose message is up before
 *  its row is saved). The status message and open incidents (and their replies) are kept. */
async function tidyStatusChannel(env, g, liveId, nowMs = Date.now()) {
  const me = String(env.DISCORD_APPLICATION_ID || "");
  if (!me) return 0;
  const { results: incidents } = await env.DB.prepare("SELECT message_id, status FROM bot_incidents WHERE guild_id = ?").bind(g.guild_id).all();
  const { results: replies } = await env.DB.prepare("SELECT message_id FROM bot_incident_msgs WHERE guild_id = ?").bind(g.guild_id).all();
  const open = new Set((incidents || []).filter((r) => r.status !== "RESOLVED").map((r) => String(r.message_id)));
  const resolved = new Set((incidents || []).filter((r) => r.status === "RESOLVED").map((r) => String(r.message_id)));
  const keep = new Set([String(liveId || ""), ...open, ...(replies || []).map((r) => String(r.message_id))]);
  const recent = (await discord(env, "GET", `/channels/${g.status_channel}/messages?limit=50`)) || [];
  let gone = 0;
  for (const m of recent) {
    if (gone >= TIDY_MAX) { tidiedAt.delete(g.guild_id); break; }   // (more left: again next time)
    if (!m || !m.author || String(m.author.id) !== me) continue;
    const id = String(m.id);
    if (keep.has(id) || nowMs - postedAt(id) < TIDY_MIN_AGE_MS) continue;
    const ref = m.message_reference && String(m.message_reference.message_id || "");
    const oldStatus = Array.isArray(m.embeds) && m.embeds.some((e) => e && e.author && e.author.name === "GD Quiet status");
    const isIncident = resolved.has(id) || (ref && resolved.has(ref)) ||
      (Array.isArray(m.embeds) && m.embeds.some((e) => e && e.footer && e.footer.text === "GD Quiet status") && !open.has(id));
    const isOrphanReply = ref && !open.has(ref) && !keep.has(ref) && Array.isArray(m.embeds) && m.embeds.length === 1 && !m.embeds[0].title &&
      /^(🔴|🟠|🔵|🟢|🔧) \*\*/.test(String(m.embeds[0].description || ""));   // (an update reply under an incident since deleted)
    if (!oldStatus && !isIncident && !isOrphanReply) continue;
    try {
      await discord(env, "DELETE", `/channels/${g.status_channel}/messages/${id}`);
      gone += 1;
    } catch (err) {
      if (err.status !== 404) throw err;
    }
  }
  return gone;
}

/** The status message (edited in place) and the incidents, in every server set up. Run by the
 *  cron every 2 minutes, after /setup and after a flag changes. */
export async function syncStatus(env) {
  if (!env.DISCORD_BOT_TOKEN) return { posted: false };
  const list = (await guilds(env)).filter((g) => g.status_channel);
  if (!list.length) return { posted: false };
  const [flags, sum] = await Promise.all([readFlags(env), pageNow(true)]);
  // (Without the time it changed; with its buttons, so a new button reaches the message already up.)
  const hash = await hashOf([buildStatusEmbed(flags, sum.incidents, sum.components), statusButtons()]);
  const open = new Map(sum.incidents.map((i) => [i.id, i]));
  for (const g of list) {
    try {
      let changed = false;   // (an incident cleared, or a new status message: a look for leftovers)
      if (g.live_hash !== hash || !g.live_message) {
        const stamped = { ...buildStatusEmbed(flags, sum.incidents, sum.components, now()), timestamp: new Date().toISOString() };
        let id = g.live_message;
        if (id) {
          try {
            await discord(env, "PATCH", `/channels/${g.status_channel}/messages/${id}`, { embeds: [stamped], components: statusButtons() });
          } catch (err) {
            if (err.status !== 404) throw err;
            id = null;   // deleted: a new one
          }
        }
        if (!id) {
          id = (await discord(env, "POST", `/channels/${g.status_channel}/messages`, { embeds: [stamped], components: statusButtons(), allowed_mentions: NO_PINGS })).id;
          changed = true;
        }
        await env.DB.prepare("UPDATE bot_guilds SET live_message = ?, live_hash = ? WHERE guild_id = ?").bind(id, hash, g.guild_id).run();
      }
      await severityRoles(env, g).catch((err) => console.error("bot severity roles:", String(err && err.message || err)));
      if (!sum.ok) continue;   // (the status page didn't answer: incidents are left as they are)
      // (With the ones resolved a moment ago: a summary that still lists one is out of date, not news.)
      const { results } = await env.DB.prepare("SELECT * FROM bot_incidents WHERE guild_id = ? AND (status != 'RESOLVED' OR updated_at > ?)")
        .bind(g.guild_id, now() - RECENT_S).all();
      const rows = new Map((results || []).map((r) => [r.incident_id, r]));
      for (const i of open.values()) {
        const row = rows.get(i.id);
        if (row && now() - row.updated_at < RECENT_S) continue;   // (just posted from /admin: the summary may lag)
        await postIncident(env, g, i, "", row);
      }
      for (const row of rows.values()) {
        if (row.status === "RESOLVED" || open.has(row.incident_id) || now() - row.updated_at < RECENT_S) continue;
        await clearIncident(env, g, row);   // (gone from the status page: resolved there)
        changed = true;
      }
      if (changed || Date.now() - (tidiedAt.get(g.guild_id) || 0) >= TIDY_EVERY_MS) {
        tidiedAt.set(g.guild_id, Date.now());
        await tidyStatusChannel(env, g, (await env.DB.prepare("SELECT live_message FROM bot_guilds WHERE guild_id = ?").bind(g.guild_id).first() || {}).live_message);
      }
    } catch (err) {
      console.error("bot status sync failed for a server:", String(err && err.message || err));
    }
  }
  return { posted: true };
}

/** The Worker's cron: another look at the status page while an incident is open or only just changed.
 *  What syncStatus left alone for being too recent is put right here, even if the status page itself
 *  doesn't change again (nothing else would ask). The rest of the time it doesn't look. */
export async function recheckStatus(env) {
  const row = await env.DB.prepare("SELECT 1 AS yes FROM bot_incidents WHERE status != 'RESOLVED' OR updated_at > ? LIMIT 1").bind(now() - RECHECK_S).first();
  return row ? (await syncStatus(env)).posted : false;
}

async function sha256(text) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(String(text)));
  return [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function hookAllowed(request, env) {
  const given = (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "");
  return Boolean(env.STATUS_HOOK_SECRET && given && (await sha256(given)) === (await sha256(env.STATUS_HOOK_SECRET)));
}
const hookJson = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

/** POST /v1/bot/status-hook (Bearer STATUS_HOOK_SECRET): the Google Apps Script that watches the
 *  status page (gas/status-watcher.js) saw it change. The status message and incidents are
 *  brought up to date right away. */
export async function statusHook(request, env, ctx) {
  if (!(await hookAllowed(request, env))) return hookJson({ error: "unauthorized" }, 401);
  return hookJson({ ok: true, ...(await syncStatus(env)) });
}

// "New to GD Quiet": given by the server's onboarding ("Do you use GD Quiet yet?" > Not yet),
// taken away again this many days after joining (dailyHook).
export const NEW_ROLE = "New to GD Quiet";
export const NEW_ROLE_DAYS = 14;

/** Take NEW_ROLE away from everyone who joined more than NEW_ROLE_DAYS ago, in every server set up. */
export async function expireNewRole(env, nowMs = Date.now()) {
  if (!env.DISCORD_BOT_TOKEN) return { removed: 0 };
  let removed = 0;
  for (const g of await guilds(env)) {
    try {
      const role = ((await discord(env, "GET", `/guilds/${g.guild_id}/roles`)) || []).find((r) => r && r.name === NEW_ROLE);
      if (!role) continue;
      let after = "0";
      for (let page = 0; page < 25; page++) {
        const members = (await discord(env, "GET", `/guilds/${g.guild_id}/members?limit=1000&after=${after}`)) || [];
        for (const m of members) {
          const joined = Date.parse((m && m.joined_at) || "");
          if (!(m.roles || []).includes(role.id) || !Number.isFinite(joined) || nowMs - joined < NEW_ROLE_DAYS * 86400_000) continue;
          await discord(env, "DELETE", `/guilds/${g.guild_id}/members/${m.user.id}/roles/${role.id}`);
          removed += 1;
        }
        if (members.length < 1000) break;
        after = members[members.length - 1].user.id;
      }
    } catch (err) {
      console.error("bot new-role cleanup failed for a server:", String(err && err.message || err));
    }
  }
  return { removed };
}

/** POST /v1/bot/daily-hook (Bearer STATUS_HOOK_SECRET): once a day from gas/status-watcher.js. Also
 *  the races and the weekly challenge that ended with nobody asking since (their results). */
export async function dailyHook(request, env) {
  if (!(await hookAllowed(request, env))) return hookJson({ error: "unauthorized" }, 401);
  const races = await finishRaces(env).catch((err) => { console.error("daily races:", String(err)); return 0; });
  const challenges = await finishChallenges(env).catch((err) => { console.error("daily challenge:", String(err)); return 0; });
  return hookJson({ ok: true, ...(await expireNewRole(env)), races_finished: races, challenges_finished: challenges });
}

/** /v1/admin/instatus/incident went through: post it now, with its message (the summary
 *  the cron reads has no messages, and can lag a minute behind). */
export async function incidentPosted(env, incident) {
  if (!env.DISCORD_BOT_TOKEN || !incident || !incident.id) return;
  const list = (await guilds(env)).filter((g) => g.status_channel);
  for (const g of list) {
    try {
      const row = await env.DB.prepare("SELECT * FROM bot_incidents WHERE guild_id = ? AND incident_id = ?").bind(g.guild_id, incident.id).first();
      let i = { url: STATUS_PAGE, impact: "", ...incident };
      if (!i.name && row && i.status !== "RESOLVED") {   // (a resolved one is deleted: no name needed)
        let name = "";
        if (row.status !== "RESOLVED") {
          const msg = await discord(env, "GET", `/channels/${g.status_channel}/messages/${row.message_id}`).catch(() => null);
          const old = msg && msg.embeds && msg.embeds[0];
          name = (old && old.title) || "";
          if (old && old.url) i.url = old.url;
        }
        // (Reopened after its message was deleted: the status page knows its name.)
        if (!name) name = await incidentName(env, incident.id).catch(() => "");
        i = { ...i, name: name || "Incident" };
      }
      if (!i.name && !(row && i.status === "RESOLVED")) continue;
      await postIncident(env, g, i, incident.message || "", row);
    } catch (err) {
      console.error("bot incident post failed for a server:", String(err && err.message || err));
    }
  }
}

// ---------------------------------------------------------------- releases

/** Mark every release there is as announced, the first time (so /setup doesn't post old ones). */
async function seedAnnounced(env) {
  const row = await env.DB.prepare("SELECT COUNT(*) AS n FROM bot_announced").first();
  if (row && row.n > 0) return;
  const tags = (await releases(env)).map((r) => String(r.tag_name || "")).filter(Boolean);
  if (!tags.length) return;
  await env.DB.prepare("INSERT OR IGNORE INTO bot_announced (tag, announced_at) SELECT value, ? FROM json_each(?)")
    .bind(now(), JSON.stringify(tags)).run();
}

/** The release workflow pushed the list: post each new GD Quiet and add-on version, once.
 *  Add-ons released together wait for the last one's build, then share one post and one ping. */
export async function announceReleases(env, list) {
  if (!env.DISCORD_BOT_TOKEN) return { announced: 0 };
  const targets = (await guilds(env)).filter((g) => g.releases_channel || g.addons_channel);
  if (!targets.length) return { announced: 0 };
  let announced = 0;
  const byTag = new Map((list || []).filter((r) => r && !r.draft).map((r) => [String(r.tag_name || ""), r]));
  const fresh = newestFirst(list || []).filter((r) => {
    const tag = String(r && r.tag_name || "");
    const at = Date.parse(r.published_at || r.created_at || "") / 1000;
    // (Add-on releases are GitHub pre-releases: they're announced too; GD Quiet's own pre-releases aren't.)
    return !r.draft && ((STABLE_TAG.test(tag) && !r.prerelease) || (ADDON_TAG.test(tag) && !tag.endsWith("-beta")))
      && Number.isFinite(at) && now() - at < ANNOUNCE_MAX_AGE_S;
  }).reverse();   // oldest first, so a stable comes before the add-ons released after it
  for (const r of fresh) {
    const stable = STABLE_TAG.test(r.tag_name);
    const tags = stable ? [r.tag_name] : releasedTogether(r);
    if (!tags.every((t) => byTag.has(t))) continue;   // one is still building: its own push posts them all
    // Claimed before posting, all in one statement: of two pushes close together only one
    // adds rows, so only one announces.
    const claim = await env.DB.prepare("INSERT OR IGNORE INTO bot_announced (tag, announced_at) SELECT value, ? FROM json_each(?)")
      .bind(now(), JSON.stringify(tags)).run();
    if (!claim || !claim.meta || !(claim.meta.changes > 0)) continue;
    const kind = stable ? updateKind(r.tag_name, list) : null;   // (major, medium or small)
    const embed = stable ? releaseEmbed(r, kind) : tags.length > 1 ? addonsTogetherEmbed(tags.map((t) => byTag.get(t))) : addonEmbed(r);
    // Players who asked GD Quiet for a DM: a new GD Quiet version (notify.js), an add-on they have (link.js).
    if (stable) await dmUpdate(env, embed).catch((err) => console.error("update DMs:", String(err)));
    if (!stable) {
      for (const t of tags) {
        await dmAddonUpdate(env, ADDON_TAG.exec(t)[4], addonEmbed(byTag.get(t))).catch((err) => console.error("add-on DMs:", String(err)));
      }
    }
    for (const g of targets) {
      // Add-ons in their own channel when one was picked, else with the new versions.
      const channel = stable ? g.releases_channel : g.addons_channel || g.releases_channel;
      if (!channel) continue;
      try {
        // A new version pings its kind's role (or the one /setup picked for every version), an add-on
        // the add-on role (if picked).
        const three = stable && !g.ping_role ? await updateRoles(env, g).catch((err) => { console.error("bot update roles:", String(err && err.message || err)); return {}; }) : null;
        const role = !stable ? g.addon_role : three ? three[kind.kind] : g.ping_role;
        const msg = await discord(env, "POST", `/channels/${channel}/messages`, {
          content: role ? `<@&${role}>` : undefined,
          embeds: [embed],
          components: three && Object.keys(three).length ? updateButtons() : undefined,
          allowed_mentions: role ? { roles: [role] } : NO_PINGS,
        });
        announced += 1;
        // An announcement channel: published, so servers following it get it too. (In a plain
        // text channel Discord refuses, which is fine.)
        if (msg && msg.id) await discord(env, "POST", `/channels/${channel}/messages/${msg.id}/crosspost`).catch(() => null);
      } catch (err) {
        console.error("bot release post failed for a server:", String(err && err.message || err));
      }
    }
  }
  return { announced };
}
