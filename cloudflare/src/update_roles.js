// The three kinds of GD Quiet version, by which of its numbers changed, each with its own role:
//   8.9.9 -> 9.0.0  the first number:   Major Updates
//   8.8.9 -> 8.9.0  the middle number:  Medium Updates
//   8.8.5 -> 8.8.6  the last number:    Small Updates
//
// A new version's post says which kind it is and pings only that kind's role (bot.js,
// announceReleases). The bot makes the roles itself in a server with a releases channel, unless
// /setup picked one role for every version there (releases_role): then it pings that one. Members
// pick theirs with the "Update roles" button under each new version's post, or in Channels & Roles.
//
// They replaced the GD Quiet server's one "Updates" role (replaceUpdatesRole, run once by the admin).

import { discord, ownRoles, matchRoles, NO_PINGS } from "./bot.js";

const EPHEMERAL = 64;

export const UPDATE_KINDS = [
  { kind: "major", name: "Major Updates", color: 0x9b59b6, label: "Major updates", one: "Major update", about: "The first number changes, like 8.9.9 to 9.0.0" },
  { kind: "medium", name: "Medium Updates", color: 0x2ecc71, label: "Medium updates", one: "Medium update", about: "The middle number changes, like 8.8.9 to 8.9.0" },
  { kind: "small", name: "Small Updates", color: 0x5bc0d8, label: "Small updates", one: "Small update", about: "The last number changes, like 8.8.5 to 8.8.6 (most of them)" },
];

// Versions that are another kind than their number says. The last number never reaches 10, so what
// comes after 8.8.9 is 8.9.0, however little is new in it.
const SAID = { "v8.9.0": "small", "v9.0.0": "small" };

const STABLE = /^v(\d+)\.(\d+)\.(\d+)$/;
const numbers = (tag) => { const m = STABLE.exec(String(tag || "")); return m ? [Number(m[1]), Number(m[2]), Number(m[3])] : null; };
const compare = (a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2];

/** Which kind a version is: what SAID says, or the first of its numbers that isn't the version before's (from the list
 *  of releases; without one before it there, its own numbers say it: 9.0.0, 8.9.0). A version held back for a major bug
 *  is a pre-release on GitHub meanwhile (go_back.js), and still the version before its fix. */
export function updateKind(tag, list = []) {
  const own = numbers(tag);
  if (!own) return null;
  if (SAID[tag]) return UPDATE_KINDS.find((k) => k.kind === SAID[tag]);
  let before = null;
  for (const r of list || []) {
    const v = r && !r.draft ? numbers(r.tag_name) : null;
    if (v && compare(v, own) < 0 && (!before || compare(v, before) > 0)) before = v;
  }
  return UPDATE_KINDS[before ? own.findIndex((n, i) => n !== before[i]) : own[2] ? 2 : own[1] ? 1 : 0];
}

/** This server's three roles ({kind: role id}), made the first time they're needed. */
export const updateRoles = (env, g) => ownRoles(env, g, "bot_update_roles", UPDATE_KINDS.map((k) => ({ ...k, key: k.kind })));

/** The button under a new version's post. */
export const updateButtons = () => [{ type: 1, components: [
  { type: 2, style: 2, label: "Update roles", custom_id: "updates:roles", emoji: { name: "🔔" } },
] }];

async function server(env, it) {
  const g = await env.DB.prepare("SELECT * FROM bot_guilds WHERE guild_id = ?").bind(String(it.guild_id || "")).first();
  return g && g.releases_channel && !g.ping_role ? g : null;   // (one role for every version: nothing to pick)
}
const NOT_HERE = "There are no update roles to pick in this server.";

/** The "Update roles" button: pick which new versions to be pinged for (only the clicker sees it). */
export async function updateRolesMenu(env, it) {
  const g = await server(env, it);
  const roles = g ? await updateRoles(env, g) : {};
  const mine = new Set(((it.member && it.member.roles) || []).map(String));
  const options = UPDATE_KINDS.filter((k) => roles[k.kind])
    .map((k) => ({ label: k.label, description: k.about, value: roles[k.kind], default: mine.has(roles[k.kind]) }));
  if (!options.length) return { type: 4, data: { content: NOT_HERE, flags: EPHEMERAL } };
  return { type: 4, data: { flags: EPHEMERAL, content: "Which new versions of GD Quiet should ping you? Pick any (or none), then click away.",
    components: [{ type: 1, components: [{ type: 3, custom_id: "updates:roles:set", placeholder: "No update pings", min_values: 0,
      max_values: options.length, options }] }] } };
}

/** The picks from that menu: roles given and taken back to match. */
export async function setUpdateRoles(env, it) {
  const g = await server(env, it);
  if (!g || !(it.member && it.member.user)) return { type: 7, data: { content: NOT_HERE, components: [] } };
  const roles = await updateRoles(env, g);
  const picked = await matchRoles(env, g, it, UPDATE_KINDS.map((k) => roles[k.kind]).filter(Boolean));
  if (!picked) return { type: 7, data: { content: "Couldn't change your roles just now. Try again in a minute.", components: [] } };
  return { type: 7, data: { content: picked.length ? `Saved. You'll be pinged for: ${picked.map((r) => `<@&${r}>`).join(", ")}` : "Saved. New versions won't ping you.",
                            components: [], allowed_mentions: NO_PINGS } };
}

// ---------------------------------------------------------------- "Updates" replaced by the three, once

/** A question from the server's onboarding, the way Discord wants it back: an answer's emoji is one
 *  object when it's read and three fields when it's written. */
const question = (p) => ({
  id: p.id, type: p.type, title: p.title, single_select: Boolean(p.single_select), required: Boolean(p.required), in_onboarding: Boolean(p.in_onboarding),
  options: (p.options || []).map((o) => ({
    ...(o.id ? { id: o.id } : {}), title: o.title, description: o.description ?? null,
    role_ids: (o.role_ids || []).map(String), channel_ids: (o.channel_ids || []).map(String),
    ...(o.emoji && (o.emoji.id || o.emoji.name) ? { emoji_id: o.emoji.id || null, emoji_name: o.emoji.name || null, emoji_animated: Boolean(o.emoji.animated) } : {}),
  })),
});

/** The questions with the old role's answer replaced: one answer for each of the three, by their names
 *  (or all three in that one answer, when only one can be picked). */
export function swapQuestions(prompts, old, roles) {
  return (prompts || []).map(question).map((p) => ({ ...p, options: p.options.flatMap((o) => {
    if (!o.role_ids.includes(old)) return [o];
    const rest = o.role_ids.filter((r) => r !== old);
    if (p.single_select) return [{ ...o, role_ids: [...rest, ...UPDATE_KINDS.map((k) => roles[k.kind])] }];
    return UPDATE_KINDS.map((k, i) => {
      const own = { ...o, title: k.name, description: k.about, role_ids: [...rest, roles[k.kind]] };
      if (i) delete own.id;   // (the first keeps the old answer's id, the others are new)
      return own;
    });
  }) }));
}

/** Everything the join questions say, to compare: without the new answers' ids (Discord gives them
 *  theirs), and with the spaces at the end of a line left out, as Discord does. */
const said = (o, prompts) => JSON.stringify([Boolean(o.enabled), o.mode || 0, [...(o.default_channel_ids || [])].map(String).sort(),
  prompts.map((p) => ({ ...p, title: p.title.trim(), options: p.options.map(({ id, ...a }) => ({ ...a, title: a.title.trim(), description: (a.description || "").trim(),
    role_ids: [...a.role_ids].sort(), channel_ids: [...a.channel_ids].sort() })) }))]);

/** The server's join question changed over to the three roles: "" once it is, or what went wrong. What
 *  Discord has afterwards is compared with what was asked for; if anything else changed, the questions
 *  are put back as they were. (Only the questions are sent: the rest of the join settings stays.) */
async function swapOnboarding(env, guild, before, old, roles) {
  const path = `/guilds/${guild}/onboarding`;
  const wanted = swapQuestions(before.prompts, old, roles);
  const after = await discord(env, "PUT", path, { prompts: wanted });
  if (after && said(after, (after.prompts || []).map(question)) === said(before, wanted)) return "";
  await discord(env, "PUT", path, { prompts: (before.prompts || []).map(question) });
  return "Discord didn't keep the join question as asked, so it was put back as it was";
}

const MANAGE_SERVER = 0x20n, ADMINISTRATOR = 0x8n;
/** Whether the bot may change the join question (Manage Server), as far as Discord says. */
async function mayChangeQuestions(env, guild) {
  const here = ((await discord(env, "GET", "/users/@me/guilds?limit=200").catch(() => null)) || []).find((x) => String(x.id) === guild);
  const has = BigInt((here && here.permissions) || 0);
  return Boolean(has & (MANAGE_SERVER | ADMINISTRATOR));
}

/** The GD Quiet server's "Updates" role (one for every version) replaced by the three: the join question
 *  offers the three, everyone who had it gets all three (what it pinged them for), the bot stops
 *  pinging it, and the role is deleted. It stops at the first thing that goes wrong, with the old role
 *  still pinged, and can be run again from there. A dry run (the default) changes nothing and says
 *  what there is. */
export async function replaceUpdatesRole(env, { dry = true } = {}) {
  if (!env.DISCORD_BOT_TOKEN) return { error: "no bot token" };
  const guild = String(env.DISCORD_GUILD_ID || "");
  const g = await env.DB.prepare("SELECT * FROM bot_guilds WHERE guild_id = ?").bind(guild).first();
  const old = g && g.ping_role ? String(g.ping_role) : "";
  if (!old) return { ok: true, done: true, why: "no role for every version is set there" };
  const all = (await discord(env, "GET", `/guilds/${guild}/roles`)) || [];
  const role = all.find((r) => String(r.id) === old);
  const members = [];
  for (let page = 0, after = "0"; page < 25; page++) {
    const list = (await discord(env, "GET", `/guilds/${guild}/members?limit=1000&after=${after}`)) || [];
    members.push(...list.filter((m) => (m.roles || []).map(String).includes(old)));
    if (list.length < 1000) break;
    after = list[list.length - 1].user.id;
  }
  const join = (await discord(env, "GET", `/guilds/${guild}/onboarding`)) || {};
  const asked = (join.prompts || []).some((p) => (p.options || []).some((o) => (o.role_ids || []).map(String).includes(old)));
  const found = { role: role ? { id: old, name: role.name, color: role.color, position: role.position } : null, members: members.length, offered_when_joining: asked };
  if (dry) return { ok: true, dry: true, ...found, may_change_the_question: await mayChangeQuestions(env, guild), onboarding: join };

  const roles = await updateRoles(env, g);
  if (UPDATE_KINDS.some((k) => !roles[k.kind])) return { error: "the three roles aren't all made yet", ...found };
  const three = UPDATE_KINDS.map((k) => roles[k.kind]);
  // In the old one's place in the list (only these three move). Only looks: fine without it.
  if (role) await discord(env, "PATCH", `/guilds/${guild}/roles`, three.map((id) => ({ id, position: role.position }))).catch(() => null);
  if (asked) {
    const wrong = await swapOnboarding(env, guild, join, old, roles).catch((err) => `the join question couldn't be changed: ${String(err && err.message || err)}`);
    if (wrong) return { error: wrong, ...found, roles };
  }
  for (const m of members) {
    const has = (m.roles || []).map(String);
    for (const id of three) if (!has.includes(id)) await discord(env, "PUT", `/guilds/${guild}/members/${m.user.id}/roles/${id}`);
  }
  await env.DB.prepare("UPDATE bot_guilds SET ping_role = NULL WHERE guild_id = ?").bind(guild).run();
  let deleted = false;
  try { await discord(env, "DELETE", `/guilds/${guild}/roles/${old}`); deleted = true; } catch (err) { deleted = err.status === 404; }
  return { ok: true, ...found, roles, question_changed: asked, deleted };
}
