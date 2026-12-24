// Applications in the GD Quiet Discord server: Staff and Beta Tester (src/bot.js hands these
// interactions over).
//
// The apply channel has one permanent message with two buttons (postPanel). A button opens a
// form in Discord (a modal); what's sent is posted in the applications channel (only Staff
// see it) with Approve and Deny buttons. Approving gives the role and tells the applicant in
// a DM. Rules:
//   - Staff: anyone without the Staff role can apply; only an Administrator (the developer)
//     can approve or deny one, so staff can't make more staff themselves.
//   - Beta Tester: only members with the Beta Interested role (from onboarding) can apply;
//     Staff or an Administrator decide.
//   - One open application per person per kind; after a denial, again after 7 days.
//   - The applicant is told by DM, or in a private thread in the apply channel when their DMs are closed.
// Kept in D1: bot_applications (schema.sql); the applications channel is bot_guilds.applications_channel.

import { discord, NO_PINGS } from "./bot.js";
import { discordUser, staffStatus } from "./staff.js";

const EPHEMERAL = 64;
const ADMIN = 0x8n;
const DENIED_WAIT_S = 7 * 86400;
const now = () => Math.floor(Date.now() / 1000);
const reply = (body) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
const say = (content) => reply({ type: 4, data: { content, flags: EPHEMERAL, allowed_mentions: NO_PINGS } });
const clean = (s, n) => String(s ?? "").replace(/[\u0000-\u0008\u000b-\u001f]+/g, " ").trim().slice(0, n);

export const ROLE_NAMES = { staff: "Staff", beta: "Beta Tester", interested: "Beta Interested" };

// The forms (Discord allows 5 fields; titles up to 45 characters, labels up to 45).
export const FORMS = {
  staff: {
    title: "Staff application",
    role: "staff",
    color: 0x3ba55c,
    fields: [
      ["why", "Why do you want to be staff?", 2, true, 1000],
      ["experience", "Moderation experience (servers, what you did)", 2, true, 1000],
      ["gdquiet", "How long have you used GD Quiet?", 1, true, 100],
      ["online", "Your time zone, and when you're usually on", 1, true, 100],
      ["extra", "Anything else we should know?", 2, false, 1000],
    ],
  },
  beta: {
    title: "Beta tester application",
    role: "beta",
    color: 0xf0b232,
    fields: [
      ["pc", "Your PC (Windows version, how fast it is)", 1, true, 150],
      ["addons", "Which add-ons do you want to test?", 2, true, 600],
      ["reading", "Screen reading or game memory for your %?", 1, true, 100],
      ["often", "How often do you play Geometry Dash?", 1, true, 100],
      ["extra", "Anything else we should know?", 2, false, 1000],
    ],
  },
};

// Role ids by name, per server (looked up with the bot token; kept 10 minutes).
const roleCache = new Map();
export async function roleIds(env, guild) {
  const hit = roleCache.get(guild);
  if (hit && Date.now() - hit.at < 600_000) return hit.ids;
  const roles = (await discord(env, "GET", `/guilds/${guild}/roles`)) || [];
  const byName = Object.fromEntries(roles.map((r) => [r.name, r.id]));
  const ids = Object.fromEntries(Object.entries(ROLE_NAMES).map(([k, name]) => [k, byName[name] || ""]));
  roleCache.set(guild, { at: Date.now(), ids });
  return ids;
}

function perms(member) {
  try { return BigInt((member && member.permissions) || "0"); } catch (_) { return 0n; }
}

/** The permanent message in the apply channel: what each role is, and its button. */
export function panelMessage() {
  return {
    embeds: [{
      title: "Apply to help with GD Quiet",
      color: 0x5bc0d8,
      description: [
        "**Staff**",
        "Keep the server friendly and helpful: answer questions in the help forum, keep channels on topic, and deal with spam. Anyone can apply.",
        "",
        "**Beta Tester**",
        "Try new add-ons on your own PC before everyone else and say what works and what doesn't. Only for members with the **Beta Interested** role (pick it in Channels & Roles).",
        "",
        "Press a button to open the form. Your answers only go to the staff, and you'll get a DM when it's decided.",
      ].join("\n"),
      footer: { text: "One application at a time. After a no, you can apply again after 7 days." },
    }],
    components: [{ type: 1, components: [
      { type: 2, style: 1, label: "Apply for Staff", custom_id: "apply:staff" },
      { type: 2, style: 2, label: "Apply for Beta Tester", custom_id: "apply:beta" },
    ] }],
    allowed_mentions: NO_PINGS,
  };
}

/** Post the panel (from a setup script or a test). */
export async function postPanel(env, channel) {
  return discord(env, "POST", `/channels/${channel}/messages`, panelMessage());
}

async function openApplication(env, guild, user, kind) {
  return env.DB.prepare("SELECT * FROM bot_applications WHERE guild_id = ? AND user_id = ? AND kind = ? ORDER BY created_at DESC LIMIT 1")
    .bind(guild, user, kind).first();
}

/** A button was pressed (apply:<kind>, or app:<approve|deny>:<id>). */
export async function onButton(it, env, ctx) {
  const id = String((it.data && it.data.custom_id) || "");
  const guild = String(it.guild_id || "");
  const member = it.member || {};
  const user = String((member.user && member.user.id) || "");
  if (!guild || !user) return say("This only works in the server.");
  const roles = new Set(member.roles || []);

  const apply = /^apply:(staff|beta)$/.exec(id);
  if (apply) {
    const kind = apply[1];
    const ids = await roleIds(env, guild);
    if (kind === "staff" && ids.staff && roles.has(ids.staff)) return say("You're already staff.");
    if (kind === "beta") {
      if (ids.beta && roles.has(ids.beta)) return say("You're already a Beta Tester.");
      if (!ids.interested || !roles.has(ids.interested)) {
        return say("Beta tester applications are for members with the **Beta Interested** role. Pick \"Yes\" for testing beta add-ons in <id:customize>, then press the button again.");
      }
    }
    const last = await openApplication(env, guild, user, kind);
    if (last && last.status === "pending") return say("You already sent one. The staff will look at it, and you'll get a DM when it's decided.");
    if (last && last.status === "denied" && now() - (last.decided_at || 0) < DENIED_WAIT_S) {
      return say(`You can apply again <t:${(last.decided_at || 0) + DENIED_WAIT_S}:R>.`);
    }
    const form = FORMS[kind];
    return reply({ type: 9, data: {
      custom_id: `form:${kind}`,
      title: form.title,
      components: form.fields.map(([key, label, style, required, max]) => ({ type: 1, components: [
        { type: 4, custom_id: key, label, style, required, max_length: max, min_length: required ? 2 : 0 },
      ] })),
    } });
  }

  const decide = /^app:(approve|deny):([a-z0-9]{8,40})$/.exec(id);
  if (decide) {
    const app = await env.DB.prepare("SELECT * FROM bot_applications WHERE id = ? AND guild_id = ?").bind(decide[2], guild).first();
    if (!app) return say("That application wasn't found.");
    if (app.status !== "pending") return say(`That one was already ${app.status}.`);
    const ids = await roleIds(env, guild);
    const admin = Boolean(perms(member) & ADMIN);
    const staff = Boolean(ids.staff && roles.has(ids.staff));
    if (app.kind === "staff" && !admin) return say("Only an administrator can decide staff applications.");
    if (!admin && !staff) return say("Only staff can decide applications.");
    const approve = decide[1] === "approve";
    // Taken first, so two staff pressing at once don't both act on it.
    const claim = await env.DB.prepare("UPDATE bot_applications SET status = ?, decided_by = ?, decided_at = ? WHERE id = ? AND status = 'pending'")
      .bind(approve ? "approved" : "denied", user, now(), app.id).run();
    if (!claim || !claim.meta || claim.meta.changes !== 1) return say("Someone else just decided that one.");
    ctx.waitUntil(finish(env, it, app, approve, user, ids).catch((err) => console.error("application decision:", String(err && err.message || err))));
    return reply({ type: 6 });   // (the message is edited in finish)
  }
  return say("That button doesn't do anything any more.");
}

/** Tell the applicant: a DM, or when that's refused (DMs from server members switched off,
 *  which many players have), a private thread in the apply channel with just them and the
 *  staff. Returns how they were told. */
async function tell(env, app, text) {
  try {
    const dm = await discord(env, "POST", "/users/@me/channels", { recipient_id: app.user_id });
    await discord(env, "POST", `/channels/${dm.id}/messages`, { content: text, allowed_mentions: NO_PINGS });
    return "told them by DM";
  } catch (_) { /* DMs closed: the thread below */ }
  if (!app.apply_channel) return "couldn't tell them (DMs closed)";
  try {
    const what = app.kind === "staff" ? "staff" : "beta tester";
    const thread = await discord(env, "POST", `/channels/${app.apply_channel}/threads`, {
      name: `Your ${what} application`, type: 12, invitable: false, auto_archive_duration: 1440,
    });
    await discord(env, "PUT", `/channels/${thread.id}/thread-members/${app.user_id}`);
    await discord(env, "POST", `/channels/${thread.id}/messages`, {
      content: `<@${app.user_id}> ${text}\n-# You're seeing this here because your DMs from this server are off. Only you and the staff can see this thread.`,
      allowed_mentions: { users: [app.user_id] },
    });
    return "told them in a private thread (DMs closed)";
  } catch (_) {
    return "couldn't tell them (DMs closed)";
  }
}

async function finish(env, it, app, approve, decider, ids) {
  const form = FORMS[app.kind];
  const roleId = ids[form.role];
  let roleNote = "";
  if (approve && roleId) {
    try {
      await discord(env, "PUT", `/guilds/${app.guild_id}/members/${app.user_id}/roles/${roleId}`);
    } catch (err) {
      roleNote = " (couldn't give the role: they may have left, or the bot's role is below it)";
    }
  }
  const what = app.kind === "staff" ? "staff" : "beta tester";
  const told = await tell(env, app, approve
    ? `Your ${what} application in the GD Quiet server was **approved**. Welcome aboard!${app.kind === "beta" ? " You can now see the beta channels." : ""}`
    : `Your ${what} application in the GD Quiet server wasn't accepted this time. You can apply again in 7 days.`);
  // The application message: decided, and its buttons gone. (From the app's Staff tab there's no
  // message in hand: it's fetched from the applications channel.)
  let msg = it.message || {};
  if (!msg.id && it.channel_id && app.message_id) {
    msg = (await discord(env, "GET", `/channels/${it.channel_id}/messages/${app.message_id}`).catch(() => null)) || {};
  }
  if (!msg.id || !it.channel_id) return;
  const embed = { ...((msg.embeds && msg.embeds[0]) || {}) };
  embed.color = approve ? 0x3ba55c : 0xed4245;
  embed.fields = [...(embed.fields || []), { name: approve ? "Approved" : "Denied", value: `by <@${decider}> <t:${now()}:R>${roleNote}\n-# ${told}` }];
  await discord(env, "PATCH", `/channels/${it.channel_id}/messages/${msg.id}`, { embeds: [embed], components: [], allowed_mentions: NO_PINGS });
}

function randomId() {
  const bytes = crypto.getRandomValues(new Uint8Array(8));
  return [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** A form was sent (form:<kind>): posted in the applications channel for the staff. */
export async function onForm(it, env) {
  const kind = (/^form:(staff|beta)$/.exec(String((it.data && it.data.custom_id) || "")) || [])[1];
  const guild = String(it.guild_id || "");
  const member = it.member || {};
  const u = member.user || {};
  if (!kind || !guild || !u.id) return say("That form didn't come through. Try again.");
  const g = await env.DB.prepare("SELECT applications_channel FROM bot_guilds WHERE guild_id = ?").bind(guild).first();
  if (!g || !g.applications_channel) return say("Applications aren't set up in this server yet.");
  const last = await openApplication(env, guild, u.id, kind);
  if (last && last.status === "pending") return say("You already sent one. You'll get a DM when it's decided.");
  const answers = {};
  for (const row of (it.data.components || [])) {
    for (const c of (row.components || [])) answers[c.custom_id] = clean(c.value, 1000);
  }
  const form = FORMS[kind];
  const appId = randomId();
  const created = Number((BigInt(u.id) >> 22n) + 1420070400000n) / 1000 | 0;   // (from the user id)
  const joined = Date.parse(member.joined_at || "") / 1000 | 0;
  const avatar = u.avatar ? `https://cdn.discordapp.com/avatars/${u.id}/${u.avatar}.png?size=128` : undefined;
  const embed = {
    author: { name: clean(u.global_name || u.username || "Someone", 80), icon_url: avatar },
    title: form.title,
    color: form.color,
    fields: [
      { name: "Member", value: `<@${u.id}>`, inline: true },
      { name: "Account made", value: `<t:${created}:R>`, inline: true },
      ...(joined ? [{ name: "Joined the server", value: `<t:${joined}:R>`, inline: true }] : []),
      ...form.fields.filter(([key]) => answers[key]).map(([key, label]) => ({ name: label, value: answers[key].slice(0, 1024) })),
    ],
    footer: { text: `Application ${appId}${kind === "staff" ? " · only an administrator can decide this one" : ""}` },
    timestamp: new Date().toISOString(),
  };
  const msg = await discord(env, "POST", `/channels/${g.applications_channel}/messages`, {
    embeds: [embed],
    components: [{ type: 1, components: [
      { type: 2, style: 3, label: "Approve", custom_id: `app:approve:${appId}` },
      { type: 2, style: 4, label: "Deny", custom_id: `app:deny:${appId}` },
    ] }],
    allowed_mentions: NO_PINGS,
  });
  // (apply_channel: where the form was opened, for the private thread if their DMs are closed.)
  await env.DB.prepare("INSERT INTO bot_applications (id, guild_id, user_id, kind, status, answers, message_id, apply_channel, created_at) VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?)")
    .bind(appId, guild, u.id, kind, JSON.stringify(answers), msg && msg.id || "", String(it.channel_id || ""), now()).run();
  return say("Sent! Only the staff can see it, and you'll get a DM when it's decided.");
}

// ---------------------------------------------------------------- the app's Staff tab

const out = (body, status = 200) => new Response(JSON.stringify(body), {
  status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
const names = new Map();   // user id -> { at, name }

async function userName(env, id) {
  const hit = names.get(id);
  if (hit && Date.now() - hit.at < 3600_000) return hit.name;
  const u = await discord(env, "GET", `/users/${id}`).catch(() => null);
  const name = clean((u && (u.global_name || u.username)) || "", 60);
  names.set(id, { at: Date.now(), name });
  if (names.size > 500) names.delete(names.keys().next().value);
  return name;
}

async function staffWho(request, env) {
  const user = await discordUser(env, (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "").trim());
  if (!user) return [null, null, out({ error: "not signed in" }, 401)];
  const who = await staffStatus(env, user.discord_id);
  if (!who.staff && !who.admin) return [null, null, out({ error: "Only staff in the GD Quiet Discord can see applications." }, 403)];
  return [user, who, null];
}

/** GET /v1/staff/applications[?show=all]: pending ones (or the latest 50), with the form's answers. */
export async function staffApplications(request, env) {
  const [, who, refused] = await staffWho(request, env);
  if (refused) return refused;
  const all = new URL(request.url).searchParams.get("show") === "all";
  const { results } = await env.DB.prepare(
    `SELECT * FROM bot_applications WHERE guild_id = ? ${all ? "" : "AND status = 'pending'"} ORDER BY created_at DESC LIMIT 50`)
    .bind(String(env.DISCORD_GUILD_ID || "")).all();
  const apps = await Promise.all((results || []).map(async (a) => {
    let answers = {};
    try { answers = JSON.parse(a.answers) || {}; } catch (_) {}
    const form = FORMS[a.kind] || { title: a.kind, fields: [] };
    return {
      id: a.id, kind: a.kind, title: form.title, status: a.status, at: a.created_at, decided_at: a.decided_at || null,
      name: (await userName(env, a.user_id)) || "A member",
      answers: form.fields.map(([key, label]) => ({ label, text: clean(answers[key], 1000) })).filter((x) => x.text),
      // (Staff applications: only an Administrator decides; Beta Tester: Staff decide.)
      can_decide: a.status === "pending" && (a.kind === "staff" ? who.admin : who.staff || who.admin),
    };
  }));
  return out({ apps, admin: Boolean(who.admin) });
}

/** POST /v1/staff/applications/<id>/decide { approve: true | false } */
export async function staffDecide(id, request, env, ctx) {
  const [user, who, refused] = await staffWho(request, env);
  if (refused) return refused;
  let body;
  try { body = await request.json(); } catch (_) { return out({ error: "bad json" }, 400); }
  if (typeof (body && body.approve) !== "boolean") return out({ error: "Approve or deny?" }, 400);
  const app = await env.DB.prepare("SELECT * FROM bot_applications WHERE id = ? AND guild_id = ?").bind(id, String(env.DISCORD_GUILD_ID || "")).first();
  if (!app) return out({ error: "That application wasn't found." }, 404);
  if (app.status !== "pending") return out({ error: `That one was already ${app.status}.` }, 409);
  if (app.kind === "staff" && !who.admin) return out({ error: "Only an administrator can decide staff applications." }, 403);
  const claim = await env.DB.prepare("UPDATE bot_applications SET status = ?, decided_by = ?, decided_at = ? WHERE id = ? AND status = 'pending'")
    .bind(body.approve ? "approved" : "denied", user.discord_id, now(), app.id).run();
  if (!claim || !claim.meta || claim.meta.changes !== 1) return out({ error: "Someone else just decided that one." }, 409);
  const g = await env.DB.prepare("SELECT applications_channel FROM bot_guilds WHERE guild_id = ?").bind(app.guild_id).first();
  const ids = await roleIds(env, app.guild_id);
  ctx.waitUntil(finish(env, { message: null, channel_id: (g && g.applications_channel) || "" }, app, body.approve, user.discord_id, ids)
    .catch((err) => console.error("application decision:", String(err && err.message || err))));
  return out({ ok: true });
}
