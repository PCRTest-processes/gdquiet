import { DASHBOARD_HTML } from "./dashboard.js";
import { HEART_PAGE_HTML } from "./heart_page.js";
import { friendsApi, inbox, inboxDone, inboxKey, inboxLive } from "./friends.js";
import { goalReached } from "./pocket.js";
import { interactions, syncStatus, incidentPosted, announceReleases, statusHook, dailyHook, addonsList, instatusSeconds, retireStatusRole } from "./bot.js";
import { replaceUpdatesRole } from "./update_roles.js";
import { staffMe, staffConfidence, discordUser, staffStatus, adminPerks, adminRoles } from "./staff.js";
import { addonTest, testCounts, news, shareCompletion, postBugToInbox, bugWebhook, rememberBugPost, bugReply, bugAnswerBack, bugAccount, staffBugs, staffBugAnswer } from "./community.js";
import { races } from "./races.js";
import { link, unlink, askHelp, helpList, helpReply, helpSolved, suggestTags, suggest } from "./link.js";
import { challengeNow, challengeBest } from "./challenge.js";
import { saves } from "./saves.js";
import { history } from "./history.js";
import { everyFewMinutes } from "./notify.js";
import { staffApplications, staffDecide } from "./applications.js";
import { listed, runJob } from "./console.js";
import { goBack, isHeld, offered, readGoBack } from "./go_back.js";

// GD Quiet's online helper (Cloudflare Worker).
//
//   GET  /v1/releases          GitHub's release list, cached (each asset gets a mirror_url;
//                              links=2: download links under the renamed account, see linksFor);
//                              ?per_page=N keeps the newest N, ?lite=1 only what the launcher reads
//   GET  /v1/releases/latest   the newest stable release, same shape as GitHub's /releases/latest
//   GET  /v1/addons            the newest version of each add-on: id, name, version, beta, description
//                              (for the website's add-on list; a few KB instead of the whole release list)
//   GET  /v1/notes             every version's own patch notes, newest first (kept in D1 for good);
//                              ?since=7.4.0 (after it) &until=7.7.0 (up to it) &betas=1
//   GET  /dl/<tag>/<file>      a release file from R2; the first request copies it from GitHub
//   POST /v1/report            a lag/crash report the player chose to send (stored in D1)
//   POST /v1/bug               "Report a bug" (Settings): the report, and a token to upload its screenshots with:
//   PUT  /v1/bug/<id>/file/<n>   one screenshot (raw PNG/JPEG/WebP/GIF), streamed into R2
//   POST /v1/bug/<id>/done       all sent: the developer is told (Discord webhook, BUG_WEBHOOK_URL)
//   POST /v1/stats             opt-in lag stats ("Share lag stats" in Settings), stored in D1
//   GET  /admin                the developer's dashboard (lag stats, reports): needs ADMIN_KEY
//   GET  /v1/admin/summary     its data; GET /v1/admin/report/<id> one report  } Bearer ADMIN_KEY
//   POST /v1/heart             Heart rate (beta) "Save online": a summary into D1; DELETE /v1/heart/<id> removes it
//   GET  /heart/<id>           that summary, read-only, for anyone with the link
//   GET  /health               for status pages (Instatus): 200 when D1, R2 and the release list work, else 503
//   GET  /health/<component>   one part of GD Quiet for its own Instatus monitor: 503 when its checks fail
//                              or the developer has flagged it on /admin (a bug the server can't see)
//   GET  /v1/status            the parts flagged right now, with their messages, and the status
//                              page's open incidents (read from its public summary)
//   GET/POST /v1/admin/status  read / set those flags (Bearer ADMIN_KEY)
//   GET  /v1/admin             these, listed; POST /v1/admin/run {job}: one of the server's jobs, now (Bearer ADMIN_KEY: src/console.js)
//   GET/POST /v1/admin/perks   the booster perks given without boosting, by username (Bearer ADMIN_KEY: src/staff.js)
//   GET/POST /v1/admin/go-back a version with a major bug held back, and the one to go back to (Bearer ADMIN_KEY: src/go_back.js)
//   GET  /v1/admin/roles       the GD Quiet server's roles and their IDs (Bearer ADMIN_KEY), for TEAM_ROLE_IDS
//   GET  /v1/addons/confidence the staff's confidence in each beta add-on (the Add-ons tab's
//                              "Staff confidence" step: CONFIDENCE_NEEDED to pass it)
//   POST /v1/admin/addons/confidence  the owner's confidence (Bearer ADMIN_KEY; counts as OWNER_WEIGHT staff)
//   POST /v1/addons/confidence/staff  a staff member's (1 each): Bearer the app's Supabase sign-in token,
//                              staff = the Staff or Developer role in the GD Quiet Discord (src/staff.js)
//   GET  /v1/staff/me          whether the signed-in app user is staff (same token)
//   GET  /v1/staff/bugs, POST /v1/staff/bugs/<id>/answer   the app's Staff tab: bug reports (staff only)
//   POST /v1/addons/test       a Beta Tester's "works on my PC" (or not); GET /v1/news (#announcements);
//   POST /v1/share/completion  (#completions, opt-in); GET /v1/bug/<ref>/reply (the staff's answer):
//                              all in src/community.js
//   POST /v1/races, /v1/races/join, /leave, /sync   friend races (the Friend race add-on): src/races.js
//   POST /v1/discord/link, /unlink   roles from GD Quiet (GD Quiet User, demon flair) and what to DM;
//   GET /v1/friends, POST /v1/friends/<what>, GET /v1/inbox, /v1/inbox/live, POST /v1/inbox/done, /v1/inbox/key   friends, and
//                                    what GD Quiet picks up from Discord (src/friends.js); POST /v1/goals/reached (src/pocket.js)
//   GET/POST /v1/help, POST /v1/help/<thread>/reply, GET/POST /v1/suggest   #help and #suggestions
//                              from the app: src/link.js
//   GET  /v1/challenge, POST /v1/challenge/best   the weekly challenge: src/challenge.js
//   GET/PUT /v1/saves, GET/DELETE /v1/saves/<id>   online save backups, a perk for boosters: src/saves.js
//   GET/PUT /v1/history/<levels|settings>[/<id>]   levels and settings history, a perk too: src/history.js
//   GET  /v1/admin/instatus    the Instatus page's components and open incidents      } Bearer ADMIN_KEY; passed on to
//   POST /v1/admin/instatus/incident             post an incident                    } Instatus's API with the
//   POST /v1/admin/instatus/incident/<id>/update post an update (or resolve it)      } INSTATUS_KEY secret
//     (these and /v1/admin/status also take the app's sign-in of an Administrator of the GD Quiet Discord:
//      the app's Staff > Status page)
//
//   POST /v1/discord/interactions  the Discord bot's slash commands (src/bot.js; signed by Discord).
//                              It also posts status and new releases in the servers that ran /setup
//   POST /v1/bot/status-hook   the status page changed (gas/status-watcher.js, Bearer STATUS_HOOK_SECRET):
//                              the bot's status message and incidents are brought up to date
//   POST /v1/bot/daily-hook    once a day (gas/status-watcher.js, same secret): the "New to GD Quiet"
//                              role is taken off members who joined more than 14 days ago
//
//   POST /v1/admin/releases    the release workflow pushes GitHub's release list  } Bearer
//   PUT  /v1/admin/file/<sha>  the release workflow uploads a release file         } PUBLISH_KEY
//
// GitHub rate-limits Cloudflare's shared addresses, so the list normally comes
// from the release workflow's push; asking GitHub directly is only a backup.
//
// The app and launcher always fall back to GitHub, and check every download
// against GitHub's SHA-256, so this Worker being down never stops anything.

const REPO = "PCRTest-processes/gdquiet";
const GITHUB_API = `https://api.github.com/repos/${REPO}/releases?per_page=100`;
const DOWNLOAD_PREFIX = `https://github.com/${REPO}/releases/download/`;
const MIRRORED_FILES = new Set(["GDQuiet-App.zip", "GDQuiet-Setup.exe"]);
const MAX_FILE_BYTES = 300 * 1024 * 1024;

const LEGACY_RELEASES_KEY = "cache/releases.json";   // where it was kept in R2 before D1 (moved on first read)
const MAX_RELEASE_ROW = 1_800_000;   // D1 rows hold up to 2 MB
const RELEASES_FRESH_S = 300;                 // ask GitHub at most every 5 minutes
const PUSHED_FRESH_S = 6 * 3600;              // a list the release workflow pushed is trusted this long
const EDGE_CACHE_S = 60;

const REPORT_MAX_BYTES = 200 * 1024;
const REPORTS_PER_HOUR = 5;

const VERSION_TAG = /^v\d+(\.\d+)*(-[0-9A-Za-z.-]+)?$/;

export default {
  // Every few minutes (wrangler.toml's cron): ended races and challenges, help answers and news to DM.
  async scheduled(event, env, ctx) {
    ctx.waitUntil(everyFewMinutes(env).catch((err) => console.error("cron:", String(err && err.message || err))));
  },
  async fetch(request, env, ctx) {
    try {
      return await route(request, env, ctx);
    } catch (err) {
      // What went wrong goes to the Worker's log (wrangler tail, the dashboard), not to
      // whoever asked: the message can name tables, bindings or other inner workings.
      console.error("unhandled error:", request.method, new URL(request.url).pathname, err && err.stack || String(err));
      return json({ error: "internal" }, 500);
    }
  },

};

async function route(request, env, ctx) {
  const url = new URL(request.url);
  const path = url.pathname.replace(/\/+$/, "") || "/";
  const method = request.method;

  if (path === "/" && method === "GET") return json({ ok: true, service: "gdquiet-api" });
  if (path === "/health" && (method === "GET" || method === "HEAD")) return health(env);
  let c = path.match(/^\/health\/([a-z-]{2,40})$/);
  if (c && (method === "GET" || method === "HEAD")) return componentHealth(c[1], env);
  if (path === "/v1/status" && method === "GET") return publicStatus(env);
  if (path === "/v1/addons/confidence" && method === "GET") return addonConfidence(env, await confidenceViewer(request, env));
  if (path === "/v1/admin/addons/confidence" && method === "POST") return setAddonConfidence(request, env);
  if (path === "/v1/addons/confidence/staff" && method === "POST") return staffConfidence(request, env, addonConfidence);
  if (path === "/v1/staff/me" && method === "GET") return staffMe(request, env);
  if (path === "/v1/staff/bugs" && method === "GET") return staffBugs(request, env);
  c = path.match(/^\/v1\/staff\/bugs\/([0-9a-f-]{36})\/answer$/);
  if (c && method === "POST") return staffBugAnswer(c[1], request, env, ctx);
  if (path === "/v1/staff/applications" && method === "GET") return staffApplications(request, env);
  c = path.match(/^\/v1\/staff\/applications\/([a-z0-9]{8,40})\/decide$/);
  if (c && method === "POST") return staffDecide(c[1], request, env, ctx);
  if (path === "/v1/addons/test" && method === "POST") return addonTest(request, env, ctx, await addonVersions(env));
  if (path === "/v1/news" && method === "GET") return news(env);
  if (path === "/v1/share/completion" && method === "POST") return shareCompletion(request, env);
  c = path.match(/^\/v1\/races(?:\/(join|leave|sync))?$/);
  if (c && method === "POST") return races(c[1] || "", request, env, ctx);
  if (path === "/v1/discord/link" && method === "POST") return link(request, env);
  if (path === "/v1/discord/unlink" && method === "POST") return unlink(request, env);
  if (path === "/v1/help" && method === "GET") return helpList(request, env);
  if (path === "/v1/help" && method === "POST") return askHelp(request, env);
  c = path.match(/^\/v1\/help\/(\d{5,25})\/(reply|solved)$/);
  if (c && method === "POST") return c[2] === "reply" ? helpReply(c[1], request, env) : helpSolved(c[1], request, env);
  if (path === "/v1/friends" && method === "GET") return friendsApi("", request, env, ctx);
  c = path.match(/^\/v1\/friends\/(accept|decline|remove|block|unblock)$/);
  if (c && method === "POST") return friendsApi(c[1], request, env, ctx);
  if (path === "/v1/inbox" && method === "GET") return inbox(request, env);
  if (path === "/v1/inbox/live" && method === "GET") return inboxLive(request, env);
  if (path === "/v1/inbox/done" && method === "POST") return inboxDone(request, env);
  if (path === "/v1/inbox/key" && (method === "POST" || method === "DELETE")) return inboxKey(request, env);
  if (path === "/v1/goals/reached" && method === "POST") return goalReached(request, env);
  if (path === "/v1/suggest" && method === "GET") return suggestTags(env);
  if (path === "/v1/suggest" && method === "POST") return suggest(request, env);
  if (path === "/v1/challenge" && method === "GET") return challengeNow(request, env);
  if (path === "/v1/challenge/best" && method === "POST") return challengeBest(request, env, ctx);
  c = path.match(/^\/v1\/history\/(levels|settings)(?:\/([0-9a-f-]{36}))?$/);
  if (c && (method === "GET" || method === "PUT")) return history(c[1], c[2] || "", request, env);
  c = path.match(/^\/v1\/saves(?:\/([0-9a-f-]{36}))?$/);
  if (c && ["GET", "PUT", "DELETE"].includes(method)) return saves(c[1] || "", request, env);
  if ((path === "/v1/admin" && method === "GET") || (path === "/v1/admin/run" && method === "POST")) {
    if (!(await isAdmin(request, env))) return json({ error: "unauthorized" }, 401);
    if (method === "GET") return json(listed());
    const body = await request.json().catch(() => null);
    const ran = await runJob(env, body && body.job);
    return ran ? json(ran) : json({ error: "no such job", jobs: listed().jobs }, 400);
  }
  if (path === "/v1/admin/go-back" && (method === "GET" || method === "POST")) {
    return (await isAdmin(request, env)) ? goBack(request, env) : json({ error: "unauthorized" }, 401);
  }
  if (path === "/v1/admin/status" && method === "GET") return adminStatus(request, env);
  if (path === "/v1/admin/status" && method === "POST") return setStatus(request, env, ctx);
  if (path === "/v1/admin/roles" && method === "GET") return (await isAdmin(request, env)) ? adminRoles(env) : json({ error: "unauthorized" }, 401);
  // (Once: Status Alerts replaced by the severity alert roles; src/bot.js retireStatusRole.)
  // (Once: Updates replaced by Major, Medium and Small Updates; src/update_roles.js. A dry run unless {"dry": false}.)
  if (path === "/v1/admin/update-roles/replace" && method === "POST") {
    if (!(await isAdmin(request, env))) return json({ error: "unauthorized" }, 401);
    const body = await request.json().catch(() => ({}));
    return json(await replaceUpdatesRole(env, { dry: !(body && body.dry === false) }));
  }
  if (path === "/v1/admin/status-roles/retire" && method === "POST") return (await isAdmin(request, env)) ? json(await retireStatusRole(env)) : json({ error: "unauthorized" }, 401);
  if (path === "/v1/admin/perks" && (method === "GET" || method === "POST")) {
    return (await isAdmin(request, env)) ? adminPerks(request, env) : json({ error: "unauthorized" }, 401);
  }
  if (path === "/v1/discord/interactions" && method === "POST") return interactions(request, env, ctx);
  if (path === "/v1/bot/status-hook" && method === "POST") return statusHook(request, env, ctx);
  if (path === "/v1/bot/daily-hook" && method === "POST") return dailyHook(request, env);
  if (path === "/v1/admin/instatus" && method === "GET") return instatusOverview(request, env);
  if (path === "/v1/admin/instatus/incident" && method === "POST") return instatusIncident(request, env, "", ctx);
  c = path.match(/^\/v1\/admin\/instatus\/incident\/([A-Za-z0-9_-]{5,60})\/update$/);
  if (c && method === "POST") return instatusIncident(request, env, c[1], ctx);
  if (path === "/v1/releases" && method === "GET") return releasesResponse(url, env, ctx, false, fromBrowser(request));
  if (path === "/v1/releases/latest" && method === "GET") return releasesResponse(url, env, ctx, true, fromBrowser(request));
  if (path === "/v1/notes" && method === "GET") return notesResponse(url, env, ctx);
  if (path === "/v1/addons" && method === "GET") return addonsResponse(env, ctx);

  let m = path.match(/^\/dl\/([^/]+)\/([^/]+)$/);
  if (m && (method === "GET" || method === "HEAD")) {
    let tag, name;
    try {
      tag = decodeURIComponent(m[1]);
      name = decodeURIComponent(m[2]);
    } catch (_) {
      return json({ error: "not found" }, 404);   // a broken %-escape: was an uncaught 500
    }
    return download(tag, name, env, ctx, method);
  }

  if (path === "/v1/report" && method === "POST") return report(request, env, ctx);
  if (path === "/v1/bug" && method === "POST") return bugReport(request, env, ctx);
  m = path.match(/^\/v1\/bug\/([0-9a-f-]{36})\/reply$/);
  if (m && method === "GET") return bugReply(m[1], request, env);
  m = path.match(/^\/v1\/bug\/([0-9a-f-]{36})\/answer-back$/);
  if (m && method === "POST") return bugAnswerBack(m[1], request, env, ctx);
  m = path.match(/^\/v1\/bug\/([0-9a-f-]{36})\/file\/([0-9])$/);
  if (m && method === "PUT") return bugFile(m[1], Number(m[2]), request, env);
  m = path.match(/^\/v1\/bug\/([0-9a-f-]{36})\/done$/);
  if (m && method === "POST") return bugDone(m[1], request, env, ctx);
  if (path === "/v1/stats" && method === "POST") return lagStats(request, env);
  if (path === "/v1/heart" && method === "POST") return heartSave(request, env);
  m = path.match(/^\/v1\/heart\/([0-9a-f]{20})$/);
  if (m && method === "DELETE") return heartDelete(m[1], request, env);
  m = path.match(/^\/heart\/([0-9a-f]{20})$/);
  if (m && method === "GET") return heartPage(m[1], env);

  if (path === "/admin" && method === "GET") return new Response(DASHBOARD_HTML, {
    headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", "X-Robots-Tag": "noindex",
               "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data: blob:" },
  });
  if (path === "/v1/admin/summary" && method === "GET") return adminSummary(request, env);
  m = path.match(/^\/v1\/admin\/report\/([0-9a-f-]{8,36})$/);
  if (m && method === "GET") return adminReport(m[1], request, env);
  m = path.match(/^\/v1\/admin\/report\/([0-9a-f-]{8,36})\/file\/([0-9])$/);
  if (m && method === "GET") return adminReportFile(m[1], Number(m[2]), request, env);
  if (path === "/v1/admin/releases" && method === "POST") return pushReleases(request, env, ctx);
  m = path.match(/^\/v1\/admin\/file\/([0-9a-f]{64})$/);
  if (m && method === "PUT") return uploadFile(m[1], request, env);

  return json({ error: "not found" }, 404);
}

// ---------------------------------------------------------------- releases

async function fetchGithubReleases(env) {
  const headers = { "Accept": "application/vnd.github+json", "User-Agent": "GDQuiet-API" };
  if (env.GITHUB_TOKEN) headers["Authorization"] = `Bearer ${env.GITHUB_TOKEN}`;
  const resp = await fetch(GITHUB_API, { headers });
  if (!resp.ok) throw new Error(`GitHub ${resp.status}`);
  const data = await resp.json();
  if (!Array.isArray(data)) throw new Error("GitHub sent something unexpected");
  // The permanent installer release is old: past the first 100 releases it would be
  // missing, and its file pruned from R2. Asked for by its tag.
  if (!data.some((r) => r && r.tag_name === "installer")) {
    try {
      const one = await fetch(`https://api.github.com/repos/${REPO}/releases/tags/installer`, { headers });
      if (one.ok) data.push(await one.json());
    } catch (_) { /* the list without it */ }
  }
  // The same for GD Quiet itself, after 100 add-on releases (those are pre-releases: "latest" is the app).
  if (!data.some((r) => r && !r.prerelease && VERSION_TAG.test(String(r.tag_name || "")))) {
    try {
      const one = await fetch(`https://api.github.com/repos/${REPO}/releases/latest`, { headers });
      if (one.ok) data.push(await one.json());
    } catch (_) { /* the list without it */ }
  }
  return data;
}

/** The release list: from R2 if it's fresh, else from GitHub (R2's copy if GitHub fails). */
/** Only the fields the app and launcher read (GitHub's full objects are mostly users and URLs). */
/** A release's notes without the "Earlier updates" list the workflow appends (the
 *  last 8 releases' notes, repeated in every release): GD Quiet builds that list
 *  itself from each release's own notes, and it was most of the list's size. */
function ownNotes(body) {
  const text = String(body || "");
  const cut = text.indexOf("### Earlier updates");
  return cut >= 0 ? text.slice(0, cut).replace(/\n-{3,}\s*$/, "").trimEnd() : text;
}

function trimRelease(r) {
  return {
    tag_name: r.tag_name, name: r.name, body: ownNotes(r.body), draft: Boolean(r.draft), prerelease: Boolean(r.prerelease),
    html_url: r.html_url, published_at: r.published_at, created_at: r.created_at,
    assets: (r.assets || []).map((a) => ({
      name: a.name, size: a.size, digest: a.digest, content_type: a.content_type,
      browser_download_url: a.browser_download_url,
    })),
  };
}

/** The release list, kept in D1 (one row). */
/** Newest first, whatever order the list came in: the app and launcher read the first
 *  ones as the newest (a list pushed oldest first offered no updates at all). */
function newestFirst(releases) {
  const when = (r) => Date.parse((r && (r.created_at || r.published_at)) || "") || 0;   // GitHub's own order
  return releases.slice().sort((a, b) => when(b) - when(a));
}

/** A release's own patch notes: its "What's New", without the install steps or the
 *  "Earlier updates" list older releases carried. */
function whatsNew(body) {
  let text = String(body || "").replace(/\r\n/g, "\n");
  const start = text.indexOf("### What's New");
  if (start >= 0) text = text.slice(start + "### What's New".length);
  for (const marker of ["\n---", "### Earlier updates", "### Install GD Quiet", "### Additional information"]) {
    const end = text.indexOf(marker);
    if (end >= 0) text = text.slice(0, end);
  }
  return text.trim();
}

/** A release's "Additional information" as it's written there (the options of addinfo.md that fit, like a
 *  new installer): "" when it says None, null for a release from before it had one. */
function additionalInfo(body) {
  const text = String(body || "").replace(/\r\n/g, "\n").split(/^### Additional information *$/m)[1];
  if (text === undefined) return null;
  const own = text.split(/^(?:#|---)/m)[0].replace(/<!--[\s\S]*?-->/g, "").trim();
  return own.toLowerCase() === "none" ? "" : own;
}

/** What GD Quiet shows for a version (/v1/notes): its notes, with the additional information under them
 *  (written as with_more_info in app/updater.py does it, for the version it reads from GitHub's list). */
function shownNotes(body) {
  const more = additionalInfo(body);
  return whatsNew(body) + (more ? `\n\n**Additional information**\n${more}` : "");
}

/** Keep each version's notes (one statement; rows are only written when they change). */
async function saveReleaseNotes(env, releases) {
  const rows = releases
    .filter((r) => r && !r.draft && VERSION_TAG.test(String(r.tag_name || "")))
    // Versions with no notes too: GD Quiet shows "No notes for this version" for them,
    // and a gap in the list would look like nothing was skipped.
    .map((r) => ({ tag: r.tag_name, pre: r.prerelease ? 1 : 0, at: r.published_at || r.created_at || null, notes: shownNotes(r.body).trim().slice(0, 20000) }));
  if (!rows.length) return;
  await env.DB.prepare(
    `INSERT INTO release_notes (tag, prerelease, published_at, notes)
     SELECT json_extract(value, '$.tag'), json_extract(value, '$.pre'), json_extract(value, '$.at'), json_extract(value, '$.notes')
     FROM json_each(?) WHERE true
     ON CONFLICT(tag) DO UPDATE SET prerelease = excluded.prerelease, published_at = excluded.published_at, notes = excluded.notes
     WHERE release_notes.notes IS NOT excluded.notes OR release_notes.prerelease IS NOT excluded.prerelease`
  ).bind(JSON.stringify(rows)).run();
}

async function addonsResponse(env, ctx) {
  const list = addonsList(await releaseList(env, ctx));
  return json({ addons: list }, 200, { "Cache-Control": `public, max-age=${EDGE_CACHE_S}`, "Access-Control-Allow-Origin": "*" });
}

const NOTES_MAX = 200;   // versions in one /v1/notes answer

async function notesResponse(url, env, ctx) {
  const cache = caches.default;
  const since = String(url.searchParams.get("since") || "").replace(/^[vV]/, "");
  const until = String(url.searchParams.get("until") || "").replace(/^[vV]/, "");
  const betas = url.searchParams.get("betas") === "1";
  // with_since=1: the `since` version itself too (last: it is the oldest), so GD Quiet
  // can tell the list reaches back to the version it has (no versions missing).
  const withSince = url.searchParams.get("with_since") === "1";
  const ok = (v) => !v || /^\d+(\.\d+)*(-[0-9A-Za-z.-]+)?$/.test(v);
  if (!ok(since) || !ok(until) || since.length > 30 || until.length > 30) return json({ error: "bad version" }, 400);
  const cacheKey = new Request(`${url.origin}/v1/notes?since=${since}&until=${until}&betas=${betas ? 1 : 0}&with_since=${withSince ? 1 : 0}`, { method: "GET" });
  const hit = await cache.match(cacheKey);
  if (hit) return hit;
  let rows = [];
  try {
    rows = (await env.DB.prepare("SELECT tag, prerelease, published_at, notes FROM release_notes").all()).results || [];
  } catch (_) {
    rows = [];   // the table isn't there yet: no notes
  }
  // (The ones held back for a major bug are pre-releases on GitHub meanwhile: what they changed is in the fix too.)
  const back = await readGoBack(env);
  const isSince = (r) => withSince && since && compareTags(r.tag, "v" + since) === 0;
  const list = rows
    .filter((r) => isSince(r) || ((betas || !r.prerelease || isHeld(r.tag, back))
      && (!since || compareTags(r.tag, "v" + since) > 0)
      && (!until || compareTags(r.tag, "v" + until) <= 0)))
    .sort((a, b) => compareTags(b.tag, a.tag))
    .slice(0, NOTES_MAX)
    .map((r) => ({ tag: r.tag, version: r.tag.replace(/^[vV]/, ""), prerelease: Boolean(r.prerelease) && !isHeld(r.tag, back), published_at: r.published_at, notes: r.notes }));
  const resp = json(list, 200, { "Cache-Control": `public, max-age=${EDGE_CACHE_S}`, "Access-Control-Allow-Origin": "*" });
  ctx.waitUntil(cache.put(cacheKey, resp.clone()));
  return resp;
}

async function saveReleaseCache(env, releases, pushed) {
  try {
    await saveReleaseNotes(env, releases);
  } catch (err) {
    console.log("release notes not saved:", String(err && err.message || err));
  }
  let list = releases.map(trimRelease);
  let body = JSON.stringify(list);
  if (body.length > MAX_RELEASE_ROW) {
    // Too big for a row: older releases lose their notes (the newest keep theirs).
    list = list.map((r, i) => (i < 30 ? r : { ...r, body: "" }));
    body = JSON.stringify(list);
  }
  await env.DB.prepare("INSERT OR REPLACE INTO release_cache (id, at, pushed, body) VALUES (1, ?, ?, ?)")
    .bind(Math.floor(Date.now() / 1000), pushed ? 1 : 0, body).run();
  return list;
}

async function loadReleaseCache(env) {
  const row = await env.DB.prepare("SELECT at, pushed, body FROM release_cache WHERE id = 1").first();
  if (row) {
    // trimRelease again: a row saved by an older version of this Worker may hold more.
    try { return { at: row.at, pushed: Boolean(row.pushed), releases: JSON.parse(row.body).map(trimRelease) }; } catch (_) { return null; }
  }
  // Before D1 it was kept in R2: move it over once.
  const legacy = await env.FILES.get(LEGACY_RELEASES_KEY);
  if (!legacy) return null;
  try {
    const old = await legacy.json();
    if (!old || !Array.isArray(old.releases)) return null;
    const releases = await saveReleaseCache(env, old.releases, old.pushed);
    await env.FILES.delete(LEGACY_RELEASES_KEY);
    return { at: old.at || 0, pushed: Boolean(old.pushed), releases };
  } catch (_) {
    return null;
  }
}

async function releaseList(env, ctx) {
  const cached = await loadReleaseCache(env);
  const now = Math.floor(Date.now() / 1000);
  const fresh = cached && cached.pushed ? PUSHED_FRESH_S : RELEASES_FRESH_S;
  if (cached && Array.isArray(cached.releases) && now - (cached.at || 0) < fresh) {
    return newestFirst(cached.releases);
  }
  try {
    const releases = (await fetchGithubReleases(env)).filter((r) => r && !r.draft);
    ctx.waitUntil(saveReleaseCache(env, releases, false));
    return newestFirst(releases.map(trimRelease));
  } catch (err) {
    if (cached && Array.isArray(cached.releases)) return newestFirst(cached.releases);   // GitHub down or rate-limited
    throw err;
  }
}

function withMirrors(releases, origin) {
  return releases.map((release) => ({
    ...release,
    assets: (release.assets || []).map((asset) =>
      MIRRORED_FILES.has(asset.name)
        ? { ...asset, mirror_url: `${origin}/dl/${encodeURIComponent(release.tag_name)}/${encodeURIComponent(asset.name)}` }
        : asset
    ),
  }));
}

function versionKey(tag) {
  // Split at the first "-" only ("6.8.0-rc-2" keeps "rc-2"; split("-", 2) dropped the rest).
  const text = String(tag).replace(/^[vV]/, "");
  const dash = text.indexOf("-");
  const main = dash < 0 ? text : text.slice(0, dash);
  const pre = dash < 0 ? "" : text.slice(dash + 1);
  return { parts: main.split(".").map((n) => parseInt(n, 10) || 0), pre: pre || null };
}

// Pre-release labels compared part by part, numbers as numbers (semver):
// beta.2 < beta.10, which comparing the text got backwards.
function comparePre(a, b) {
  const x = a.split("."), y = b.split(".");
  for (let i = 0; i < Math.max(x.length, y.length); i++) {
    if (x[i] === undefined) return -1;
    if (y[i] === undefined) return 1;
    const nx = /^\d+$/.test(x[i]), ny = /^\d+$/.test(y[i]);
    if (nx && ny) {
      const d = parseInt(x[i], 10) - parseInt(y[i], 10);
      if (d) return d;
    } else if (nx !== ny) {
      return nx ? -1 : 1;   // numbers sort before words
    } else if (x[i] !== y[i]) {
      return x[i] < y[i] ? -1 : 1;
    }
  }
  return 0;
}

function compareTags(a, b) {
  const x = versionKey(a), y = versionKey(b);
  for (let i = 0; i < Math.max(x.parts.length, y.parts.length); i++) {
    const d = (x.parts[i] || 0) - (y.parts[i] || 0);
    if (d) return d;
  }
  if (x.pre === y.pre) return 0;
  if (x.pre === null) return 1;   // 6.6.3 is newer than 6.6.3-beta1
  if (y.pre === null) return -1;
  return comparePre(x.pre, y.pre);
}

function latestStable(releases) {
  let best = null;
  for (const r of releases) {
    if (!r || r.draft || r.prerelease || !VERSION_TAG.test(String(r.tag_name || ""))) continue;
    if (!best || compareTags(r.tag_name, best.tag_name) > 0) best = r;
  }
  return best;
}

/** Only what the launcher reads: the full list with every release's notes is ~700 KB. */
function liteRelease(r) {
  return {
    tag_name: r.tag_name, name: r.name, draft: r.draft, prerelease: r.prerelease, published_at: r.published_at,
    ...(r.go_back ? { go_back: r.go_back } : {}),
    assets: (r.assets || []).map((a) => ({
      name: a.name, size: a.size, digest: a.digest, browser_download_url: a.browser_download_url,
      ...(a.mirror_url ? { mirror_url: a.mirror_url } : {}),
    })),
  };
}

/** The GitHub account was renamed. Launchers before 7.5.1 only install files whose
 *  link starts with the old account's address (it still redirects to the new one), so
 *  they get links in that form; launchers that ask with links=2 get the new form.
 *  The old address is a secret (OLD_DOWNLOAD_PREFIX), kept out of this public file. */
function oldPrefix(env) {
  const old = String((env && env.OLD_DOWNLOAD_PREFIX) || "");
  return old.startsWith("https://github.com/") && old.endsWith("/releases/download/") ? old : "";
}

function linksFor(releases, env, newLinks) {
  const old = oldPrefix(env);
  if (!old) return releases;
  const [from, to] = newLinks ? [old, DOWNLOAD_PREFIX] : [DOWNLOAD_PREFIX, old];
  return releases.map((release) => ({
    ...release,
    assets: (release.assets || []).map((asset) => {
      const link = String((asset && asset.browser_download_url) || "");
      return link.startsWith(from) ? { ...asset, browser_download_url: to + link.slice(from.length) } : asset;
    }),
  }));
}

const APP_TAG = /^v\d+(\.\d+)*(-(beta|rc)[0-9A-Za-z.]*)?$/;   // (an add-on's is v1.0.0-lights)
const APP_RELEASES_KEPT = 10;   // the app versions every release list has, however many add-ons came after

/** A web page or someone opening the address in a browser (which always sends these), not the app or launcher. */
function fromBrowser(request) {
  return Boolean(request.headers.get("Sec-Fetch-Mode") || request.headers.get("Origin"));
}

/** A release for a browser: no links to where it's built. (The app and launchers that are out only take a
 *  file with its original link, so they still get it.) */
function webRelease(r) {
  return {
    tag_name: r.tag_name, name: r.name, prerelease: Boolean(r.prerelease), published_at: r.published_at, created_at: r.created_at,
    body: String(r.body || "").replace(/https?:\/\/[^\s)>\]"']*github[^\s)>\]"']*/gi, "https://plugtopower.com/gdquiet/"),
    assets: (r.assets || []).map((a) => ({ name: a.name, size: a.size, digest: a.digest, ...(a.mirror_url ? { mirror_url: a.mirror_url } : {}) })),
  };
}

async function releasesResponse(url, env, ctx, latestOnly, web = false) {
  const cache = caches.default;
  // The query matters (per_page, lite): keep it, in a fixed order, in the cache key.
  const perPage = Math.max(1, Math.min(100, parseInt(url.searchParams.get("per_page") || "100", 10) || 100));
  const lite = url.searchParams.get("lite") === "1";
  const newLinks = url.searchParams.get("links") === "2";
  const cacheKey = new Request(`${url.origin}${url.pathname}?per_page=${perPage}&lite=${lite ? 1 : 0}&links=${newLinks ? 2 : 1}&web=${web ? 1 : 0}`, { method: "GET" });
  const hit = await cache.match(cacheKey);
  if (hit) return hit;

  const releases = linksFor(withMirrors(offered(await releaseList(env, ctx), await readGoBack(env)), url.origin), env, newLinks);
  let body;
  if (latestOnly) {
    body = latestStable(releases);
    if (!body) return json({ error: "no release" }, 404);
  } else {
    body = releases.slice(0, perPage);   // newest first
    // Add-ons release into the same list: a round of them pushed every app version out of
    // the newest 30, and GD Quiet (which looks for its update there) found none. The app's
    // newest versions are always in it.
    const apps = releases.filter((r) => APP_TAG.test(String(r.tag_name || ""))).slice(0, APP_RELEASES_KEPT);
    body = body.concat(apps.filter((r) => !body.includes(r)));
    if (lite) body = body.map(liteRelease);
  }
  if (web) body = latestOnly ? webRelease(body) : body.map(webRelease);
  // Public data: web pages may read it too (plugtopower.com/gdquiet shows the version from it).
  const resp = json(body, 200, { "Cache-Control": `public, max-age=${EDGE_CACHE_S}`, "Access-Control-Allow-Origin": "*", "Vary": "Sec-Fetch-Mode, Origin" });
  ctx.waitUntil(cache.put(cacheKey, resp.clone()));
  return resp;
}

// ---------------------------------------------------------------- downloads

async function download(tag, name, env, ctx, method) {
  if (!MIRRORED_FILES.has(name)) return json({ error: "not found" }, 404);
  const releases = await releaseList(env, ctx);
  const release = releases.find((r) => r && r.tag_name === tag && !r.draft);
  const asset = release && (release.assets || []).find((a) => a && a.name === name);
  if (!asset) return json({ error: "not found" }, 404);

  const github = String(asset.browser_download_url || "");
  const digest = String(asset.digest || "").toLowerCase();
  const ours = github.startsWith(DOWNLOAD_PREFIX) || (oldPrefix(env) && github.startsWith(oldPrefix(env)));
  if (!ours || !digest.startsWith("sha256:")) return ours ? passOn(github, name, method) : json({ error: "not found" }, 404);

  // Stored by content, so a rebuilt file (the permanent installer) never serves an old copy.
  const key = `assets/${digest.slice(7)}`;
  const object = method === "HEAD" ? await env.FILES.head(key) : await env.FILES.get(key);
  if (object) {
    const headers = new Headers({
      "Content-Type": "application/octet-stream",
      "Content-Disposition": `attachment; filename="${name}"`,
      "Content-Length": String(object.size),
      // A version's files never change, but the permanent installer is rebuilt under the same URL.
      "Cache-Control": /^v\d/.test(tag) ? "public, max-age=31536000, immutable" : "no-cache",
      "X-GDQuiet-Source": "r2",
    });
    return new Response(method === "HEAD" ? null : object.body, { headers });
  }
  // Not copied yet: pass it on from GitHub (never a redirect: that shows where it is) and copy it meanwhile.
  if ((asset.size || 0) > 0 && asset.size <= MAX_FILE_BYTES) ctx.waitUntil(mirror(github, key, asset.size, env));
  return passOn(github, name, method);
}

/** A file straight from GitHub, under GD Quiet's own address. */
async function passOn(github, name, method) {
  let resp;
  try {
    resp = await fetch(github, { method, headers: { "User-Agent": "GDQuiet-API" }, redirect: "follow" });
  } catch (_) {
    resp = null;
  }
  if (!resp || !resp.ok) return json({ error: "not available right now" }, 502);
  const headers = new Headers({
    "Content-Type": "application/octet-stream",
    "Content-Disposition": `attachment; filename="${name}"`,
    "Cache-Control": "no-cache",
    "X-GDQuiet-Source": "origin",
  });
  const length = resp.headers.get("Content-Length");
  if (length) headers.set("Content-Length", length);
  return new Response(method === "HEAD" ? null : resp.body, { headers });
}

async function mirror(github, key, size, env) {
  if (await env.FILES.head(key)) return;
  const resp = await fetch(github, { headers: { "User-Agent": "GDQuiet-API" }, redirect: "follow" });
  if (!resp.ok || !resp.body) return;
  const length = Number(resp.headers.get("Content-Length") || size);
  if (length !== size) return;
  // R2 needs the length up front; FixedLengthStream also refuses a short or long body.
  // Stored under its SHA-256 only once it's checked to have it: a file rebuilt on
  // GitHub under the same name (the permanent installer) was kept under the old
  // hash, and every download of it then failed its checksum.
  const pending = `pending/${key.slice(7)}-${crypto.randomUUID()}`;
  const [toStore, toHash] = resp.body.tee();
  const digest = new crypto.DigestStream("SHA-256");
  const { readable, writable } = new FixedLengthStream(length);
  const hashing = toHash.pipeTo(digest);
  const pumping = toStore.pipeTo(writable);
  await env.FILES.put(pending, readable, { httpMetadata: { contentType: "application/octet-stream" } });
  await Promise.all([pumping, hashing]);
  const got = [...new Uint8Array(await digest.digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
  if (got === key.slice(7)) {
    const checked = await env.FILES.get(pending);
    if (checked) await env.FILES.put(key, checked.body, { httpMetadata: { contentType: "application/octet-stream" } });
  }
  await env.FILES.delete(pending);
}

// ---------------------------------------------------------------- reports

async function sha256Hex(text) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function clip(value, max) {
  return typeof value === "string" ? value.slice(0, max) : "";
}

async function report(request, env, ctx) {
  const length = Number(request.headers.get("Content-Length") || 0);
  if (length > REPORT_MAX_BYTES) return json({ error: "too big" }, 413);
  const raw = await request.text();
  if (raw.length > REPORT_MAX_BYTES) return json({ error: "too big" }, 413);
  let data;
  try { data = JSON.parse(raw); } catch (_) { return json({ error: "bad json" }, 400); }
  if (!data || typeof data !== "object") return json({ error: "bad json" }, 400);

  const kind = ["lag", "crash", "bug", "other"].includes(data.kind) ? data.kind : "other";
  const text = clip(data.report, REPORT_MAX_BYTES);
  if (!text.trim()) return json({ error: "empty report" }, 400);

  // Only a salted hash of the address is kept, and only to stop floods.
  const ip = request.headers.get("CF-Connecting-IP") || "";
  const sender = await sha256Hex(`${env.REPORT_SALT || "gdquiet"}|${ip}`);
  const now = Math.floor(Date.now() / 1000);
  // Crash reports go by themselves, so they have a limit of their own: five of them used up the
  // one for the reports a player writes.
  const recent = await env.DB.prepare(`SELECT COUNT(*) AS n FROM reports WHERE sender = ? AND created_at > ?
     AND kind ${kind === "crash" ? "=" : "!="} 'crash'`)
    .bind(sender, now - 3600).first();
  if (recent && recent.n >= REPORTS_PER_HOUR) return json({ error: "too many reports, try again later" }, 429);

  const id = crypto.randomUUID();
  await env.DB.prepare(
    "INSERT INTO reports (id, created_at, kind, app_version, note, report, country, sender) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
  ).bind(
    id, now, kind, clip(data.app_version, 40), clip(data.note, 2000), text,
    clip(request.cf && request.cf.country, 4), sender,
  ).run();
  if (kind === "crash" && ctx) ctx.waitUntil(crashSpike(env, clip(data.app_version, 40), crashSignature(data, text), sender, now)
    .catch(() => {}));
  return json({ ok: true, id: id.slice(0, 8) });
}

// ---------------------------------------------------------------- crash spikes
//
// The same crash from SPIKE_PLAYERS different players on one version within SPIKE_WINDOW_S
// is posted to the status page by itself (once per crash and version, never notifying
// subscribers) and the developer is told on Discord with the details. Crash reports are
// only sent by players who turned on "Send crash reports". Only versions that are still
// current (the latest stable or newer) count: on older ones the answer is to update.

const SPIKE_PLAYERS = 5;
const SPIKE_WINDOW_S = 3 * 3600;
let spikeTablesReady = false;

/** What kind of crash this is: a signature the app sent, else the report's last
 *  "...Error: ..." line (or Windows' "fatal exception" line), without paths and numbers
 *  (which differ between players). */
function crashSignature(data, text) {
  const given = clip(data && data.signature, 160).replace(/[^\w .:<>()'"-]/g, "").trim();
  if (given) return given;
  const lines = String(text || "").split("\n").map((l) => l.trim()).filter(Boolean);
  const err = [...lines].reverse().find((l) => /^[A-Za-z_][\w.]*(Error|Exception|Exit|Interrupt|Fault)\b/.test(l))
    || lines.find((l) => /fatal exception|access violation|stack overflow/i.test(l));
  return (err || "unknown crash").replace(/[A-Za-z]:\\[^\s'"]+/g, "<path>").replace(/\d+/g, "#").slice(0, 160);
}

async function crashSpikeTables(env) {
  if (spikeTablesReady) return;
  await env.DB.batch([
    env.DB.prepare("CREATE TABLE IF NOT EXISTS crash_seen (signature TEXT NOT NULL, app_version TEXT NOT NULL, sender TEXT NOT NULL, created_at INTEGER NOT NULL)"),
    env.DB.prepare("CREATE INDEX IF NOT EXISTS crash_seen_by ON crash_seen (signature, app_version, created_at)"),
    env.DB.prepare("CREATE TABLE IF NOT EXISTS crash_alerts (signature TEXT NOT NULL, app_version TEXT NOT NULL, created_at INTEGER NOT NULL, incident_id TEXT, PRIMARY KEY (signature, app_version))"),
  ]);
  spikeTablesReady = true;
}

async function crashSpike(env, version, signature, sender, now) {
  if (!VERSION_TAG.test(`v${version}`)) return { counted: false };
  // Only versions that really came out: anyone can send a report with any version, and a
  // made-up one ("99.0.0") must never reach the public status page. Without the release
  // list nothing can be checked, so nothing counts.
  const cached = await loadReleaseCache(env);
  const releases = cached && Array.isArray(cached.releases) ? cached.releases : [];
  const published = releases.some((r) => r && !r.draft && String(r.tag_name || "") === `v${version}`);
  const best = latestStable(offered(releases, await readGoBack(env)));   // (what players get)
  if (!published || !best) return { counted: false };
  if (compareTags(`v${version}`, best.tag_name) < 0) return { counted: false };   // an old version
  await crashSpikeTables(env);
  await env.DB.batch([
    env.DB.prepare("INSERT INTO crash_seen (signature, app_version, sender, created_at) VALUES (?, ?, ?, ?)")
      .bind(signature, version, sender, now),
    env.DB.prepare("DELETE FROM crash_seen WHERE created_at < ?").bind(now - 7 * 86400),
  ]);
  const row = await env.DB.prepare(
    "SELECT COUNT(DISTINCT sender) AS n FROM crash_seen WHERE signature = ? AND app_version = ? AND created_at > ?"
  ).bind(signature, version, now - SPIKE_WINDOW_S).first();
  const players = row ? row.n : 0;
  if (players < SPIKE_PLAYERS) return { counted: true, players };
  // Claimed first, so two reports at the same moment never post twice.
  const claimed = await env.DB.prepare("INSERT OR IGNORE INTO crash_alerts (signature, app_version, created_at) VALUES (?, ?, ?)")
    .bind(signature, version, now).run();
  if (!claimed.meta || claimed.meta.changes !== 1) return { counted: true, players, posted: false };
  let incident = "";
  if (env.INSTATUS_KEY) {
    try {
      const page = await instatusPage(env);
      const components = await instatusCall(env, "GET", `/v2/${page}/components?per_page=100`);
      const app = (components || []).find((x) => /windows app/i.test(String(x.name || "")));
      const statuses = app ? [{ id: app.id, status: "PARTIALOUTAGE" }] : [];
      const result = await instatusCall(env, "POST", `/v1/${page}/incidents`, {
        name: `GD Quiet ${version} is closing unexpectedly for some players`,
        message: `Several players on GD Quiet ${version} sent the same crash report in the last few hours. `
          + "We're looking into it. If GD Quiet closes on you, opening it again usually works for now. "
          + "Turning on Send crash reports in Settings helps get it fixed sooner.",
        status: "INVESTIGATING", notify: false, started: instatusTime(),
        components: statuses.map((x) => x.id), statuses,
      });
      incident = String(result && (result.id || (result.incident && result.incident.id)) || "");
      await env.DB.prepare("UPDATE crash_alerts SET incident_id = ? WHERE signature = ? AND app_version = ?")
        .bind(incident, signature, version).run();
    } catch (_) { /* the Discord message still says it */ }
  }
  const webhook = bugWebhook(env);
  if (webhook) {
    const lines = [
      `**Crash spike on GD Quiet ${version}**: ${players} players sent the same crash in the last ${SPIKE_WINDOW_S / 3600} hours.`,
      "```" + signature.replace(/`/g, "'") + "```",
      incident ? `Posted to the status page (incident ${incident}, notify off): ${STATUS_PAGE}` : "Not posted to the status page (Instatus isn't set up or refused it).",
    ];
    await fetch(webhook, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content: lines.join("\n").slice(0, 1900), allowed_mentions: { parse: [] } }) }).catch(() => {});
  }
  return { counted: true, players, posted: true, incident };
}

// ---------------------------------------------------------------- bug reports ("Report a bug")
//
// Three steps, so a screenshot is never decoded here (a Worker has little CPU time):
// the report as JSON, each screenshot's raw bytes streamed into R2, then "done".

const BUG_MAX_BYTES = 260 * 1024;              // the JSON part: diagnostics (~180 KB) and the form
const BUG_FILES_MAX = 4;
const BUG_FILE_MAX_BYTES = 4 * 1024 * 1024;
const BUG_UPLOAD_WINDOW_S = 3600;              // screenshots and "done" only within an hour of the report
const BUG_NOTIFY_PER_HOUR = 30;                // Discord posts, all players together (the rest stay on /admin)
const BUG_OFTEN = ["every time", "sometimes", "once"];
const REPORT_KINDS = ["lag", "crash", "bug", "other"];
const KIND_LABELS = { bug: "Something's broken", lag: "Lag or slowness", crash: "Crash or closing", other: "Other" };
const IMAGE_EXT = { "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif" };

/** What the first bytes say a file is ("" when it isn't one of the image kinds taken). */
export function imageTypeOf(b) {
  if (b.length >= 8 && b[0] === 0x89 && b[1] === 0x50 && b[2] === 0x4e && b[3] === 0x47) return "image/png";
  if (b.length >= 3 && b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return "image/jpeg";
  if (b.length >= 12 && b[0] === 0x52 && b[1] === 0x49 && b[2] === 0x46 && b[3] === 0x46 &&
      b[8] === 0x57 && b[9] === 0x45 && b[10] === 0x42 && b[11] === 0x50) return "image/webp";
  if (b.length >= 6 && b[0] === 0x47 && b[1] === 0x49 && b[2] === 0x46 && b[3] === 0x38) return "image/gif";
  return "";
}

async function readJson(request, max) {
  const length = Number(request.headers.get("Content-Length") || 0);
  if (length > max) return [null, json({ error: "too big" }, 413)];
  const raw = await request.text();
  if (raw.length > max) return [null, json({ error: "too big" }, 413)];
  let data;
  try { data = JSON.parse(raw); } catch (_) { return [null, json({ error: "bad json" }, 400)]; }
  if (!data || typeof data !== "object" || Array.isArray(data)) return [null, json({ error: "bad json" }, 400)];
  return [data, null];
}

async function bugReport(request, env, ctx) {
  const [data, bad] = await readJson(request, BUG_MAX_BYTES);
  if (bad) return bad;
  const summary = clip(data.summary, 150).trim();
  if (!summary) return json({ error: "say what went wrong" }, 400);
  const kind = REPORT_KINDS.includes(data.kind) ? data.kind : "bug";
  const details = clip(data.details, 3000).trim();
  const steps = clip(data.steps, 2000).trim();
  const often = BUG_OFTEN.includes(data.often) ? data.often : "";
  const contact = clip(data.contact, 120).trim();
  const diagnostics = clip(data.report, REPORT_MAX_BYTES);
  const hasDiagnostics = Boolean(diagnostics.trim());
  const files = Math.max(0, Math.min(BUG_FILES_MAX, Math.floor(Number(data.files) || 0)));

  // The same limit as /v1/report (it counts both, but not the automatic crash reports): a salted hash of the address, only to stop floods.
  const ip = request.headers.get("CF-Connecting-IP") || "";
  const sender = await sha256Hex(`${env.REPORT_SALT || "gdquiet"}|${ip}`);
  const now = Math.floor(Date.now() / 1000);
  const recent = await env.DB.prepare("SELECT COUNT(*) AS n FROM reports WHERE sender = ? AND created_at > ? AND kind != 'crash'")
    .bind(sender, now - 3600).first();
  if (recent && recent.n >= REPORTS_PER_HOUR) return json({ error: "too many reports, try again later" }, 429);

  const id = crypto.randomUUID();
  const token = randomHex(24);
  const note = [
    summary,
    details && `What happened: ${details}`,
    steps && `Steps: ${steps}`,
    often && `How often: ${often}`,
    contact && `Contact: ${contact}`,
  ].filter(Boolean).join("\n\n");
  const meta = JSON.stringify({ summary, details, steps, often, contact, diagnostics: hasDiagnostics });
  await env.DB.batch([
    env.DB.prepare(
      "INSERT INTO reports (id, created_at, kind, app_version, note, report, country, sender) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
    ).bind(
      id, now, kind, clip(data.app_version, 40), note,
      hasDiagnostics ? diagnostics : "(The player chose not to attach diagnostics.)",
      clip(request.cf && request.cf.country, 4), sender,
    ),
    env.DB.prepare("INSERT INTO bug_reports (report_id, created_at, token_hash, files, notified, meta) VALUES (?, ?, ?, ?, 0, ?)")
      .bind(id, now, await sha256Hex(token), files, meta),
  ]);
  // Signed in (the app sends its sign-in token): who it is, so the staff's answer can come by DM too.
  // (In the background: the app's answer, with the token for the screenshots, mustn't wait on Supabase.)
  const account = (request.headers.get("X-GDQuiet-Account") || "").trim();
  if (account && ctx) ctx.waitUntil(bugAccount(env, id, account).catch(() => null));
  return json({ ok: true, id: id.slice(0, 8), ref: id, token, files });
}

/** The bug report this upload token was made for, if it's still within its hour. */
async function bugWithToken(id, request, env) {
  const given = (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "");
  if (!/^[0-9a-f]{48}$/.test(given)) return null;
  const row = await env.DB.prepare("SELECT * FROM bug_reports WHERE report_id = ?").bind(id).first();
  if (!row || row.created_at < Math.floor(Date.now() / 1000) - BUG_UPLOAD_WINDOW_S) return null;
  return (await sha256Hex(given)) === row.token_hash ? row : null;
}

async function bugFile(id, n, request, env) {
  const row = await bugWithToken(id, request, env);
  if (!row) return json({ error: "unauthorized" }, 401);
  if (n >= row.files) return json({ error: "not expected" }, 400);
  const declared = (request.headers.get("Content-Type") || "").split(";")[0].trim().toLowerCase();
  if (!IMAGE_EXT[declared]) return json({ error: "not an image" }, 415);
  const length = Number(request.headers.get("Content-Length") || 0);
  if (!length || !request.body) return json({ error: "length required" }, 411);
  if (length > BUG_FILE_MAX_BYTES) return json({ error: "too big" }, 413);
  if (await env.DB.prepare("SELECT 1 FROM report_files WHERE report_id = ? AND n = ?").bind(id, n).first()) {
    return json({ ok: true, stored: "already" });
  }
  const key = `reports/${id}/${n}`;
  const fixed = new FixedLengthStream(length);
  const piping = request.body.pipeTo(fixed.writable);
  await env.FILES.put(key, fixed.readable, { httpMetadata: { contentType: declared } });
  await piping;
  // Only its first bytes are read back, to check it really is an image.
  const head = await env.FILES.get(key, { range: { offset: 0, length: 12 } });
  const actual = head ? imageTypeOf(new Uint8Array(await head.arrayBuffer())) : "";
  if (!actual) {
    await env.FILES.delete(key);
    return json({ error: "not an image" }, 415);
  }
  await env.DB.prepare("INSERT OR REPLACE INTO report_files (report_id, n, type, bytes, created_at) VALUES (?, ?, ?, ?, ?)")
    .bind(id, n, actual, length, Math.floor(Date.now() / 1000)).run();
  return json({ ok: true, stored: "new" });
}

async function bugDone(id, request, env, ctx) {
  const row = await bugWithToken(id, request, env);
  if (!row) return json({ error: "unauthorized" }, 401);
  const { results } = await env.DB.prepare("SELECT n, type, bytes FROM report_files WHERE report_id = ? ORDER BY n").bind(id).all();
  const files = results || [];
  // Marked first, so a retried "done" never posts twice. notified: 1 told, 2 not told (no webhook, a flood, or it failed).
  const marked = await env.DB.prepare("UPDATE bug_reports SET notified = 1 WHERE report_id = ? AND notified = 0").bind(id).run();
  if (!marked.meta || marked.meta.changes !== 1) return json({ ok: true, files: files.length, notified: "already" });
  const hour = Math.floor(Date.now() / 1000) - 3600;
  const told = await env.DB.prepare("SELECT COUNT(*) AS n FROM bug_reports WHERE notified = 1 AND created_at > ?").bind(hour).first();
  // The staff inbox (the bot, with answer buttons: src/community.js), besides the developer's webhook,
  // and with the same hourly limit, so a flood of reports doesn't flood the channel.
  if (env.BUG_INBOX_CHANNEL_ID && (!told || told.n <= BUG_NOTIFY_PER_HOUR)) {
    let meta = {};
    try { meta = JSON.parse(row.meta) || {}; } catch (_) {}
    const rep = (await env.DB.prepare("SELECT app_version FROM reports WHERE id = ?").bind(id).first()) || {};
    ctx.waitUntil(postBugToInbox(env, id, meta, rep).catch((err) => console.error("bug inbox:", String(err && err.message || err))));
  }
  const webhook = bugWebhook(env);
  if (webhook && (!told || told.n <= BUG_NOTIFY_PER_HOUR)) {
    const origin = new URL(request.url).origin;
    ctx.waitUntil(notifyDiscord(env, webhook, id, row, files, origin).catch(async () => {
      await env.DB.prepare("UPDATE bug_reports SET notified = 2 WHERE report_id = ?").bind(id).run();
    }));
  } else {
    await env.DB.prepare("UPDATE bug_reports SET notified = 2 WHERE report_id = ?").bind(id).run();
  }
  return json({ ok: true, files: files.length });
}

/** The Discord message for one bug report (the webhook is the developer's own channel). */
export function discordBugPayload(meta, rep, short, fileCount, adminUrl, createdAt) {
  const fields = [
    { name: "Kind", value: KIND_LABELS[rep.kind] || "Other", inline: true },
    { name: "Version", value: clip(rep.app_version, 40) || "?", inline: true },
    { name: "How often", value: meta.often || "not said", inline: true },
    { name: "Diagnostics", value: meta.diagnostics ? "attached" : "not attached", inline: true },
    { name: "Screenshots", value: String(fileCount), inline: true },
  ];
  if (rep.country) fields.push({ name: "Country", value: clip(rep.country, 4), inline: true });
  if (meta.steps) fields.push({ name: "Steps", value: clip(meta.steps, 1000) });
  if (meta.contact) fields.push({ name: "Contact", value: clip(meta.contact, 200) });
  const embed = {
    title: clip(meta.summary, 250) || "Bug report",
    url: adminUrl,
    color: 0x2d7e8f,
    fields,
    footer: { text: `Report ${short}` },
    timestamp: new Date(createdAt * 1000).toISOString(),
  };
  if (meta.details) embed.description = clip(meta.details, 3500);
  // No pings, whatever the player typed (an "@everyone" in a note stays text).
  return { username: "GD Quiet bug reports", allowed_mentions: { parse: [] }, embeds: [embed] };
}

async function notifyDiscord(env, webhook, id, row, files, origin) {
  let meta = {};
  try { meta = JSON.parse(row.meta) || {}; } catch (_) {}
  const rep = (await env.DB.prepare("SELECT kind, app_version, country, report FROM reports WHERE id = ?").bind(id).first()) || {};
  const short = id.slice(0, 8);
  const payload = discordBugPayload(meta, rep, short, files.length, `${origin}/admin#report=${short}`, row.created_at);
  const form = new FormData();
  const attachments = [];
  let budget = 9 * 1024 * 1024;   // under Discord's upload limit; any left out are still on /admin
  for (const f of files) {
    if (f.bytes > budget) continue;
    const obj = await env.FILES.get(`reports/${id}/${f.n}`);
    if (!obj) continue;
    const name = `screenshot-${f.n + 1}.${IMAGE_EXT[f.type] || "png"}`;
    form.append(`files[${attachments.length}]`, new Blob([await obj.arrayBuffer()], { type: f.type }), name);
    attachments.push({ id: attachments.length, filename: name });
    budget -= f.bytes;
  }
  if (attachments.length) payload.embeds[0].image = { url: `attachment://${attachments[0].filename}` };
  if (meta.diagnostics && rep.report) {
    const name = `diagnostics-${short}.txt`;
    form.append(`files[${attachments.length}]`, new Blob([rep.report], { type: "text/plain; charset=utf-8" }), name);
    attachments.push({ id: attachments.length, filename: name });
  }
  payload.attachments = attachments;
  form.append("payload_json", JSON.stringify(payload));
  const r = await fetch(`${webhook}?wait=true`, { method: "POST", body: form });   // (wait: Discord answers with the message)
  if (!r.ok) throw new Error(`Discord said ${r.status}`);
  const sent = await r.json().catch(() => null);
  await rememberBugPost(env, id, sent, "webhook").catch((err) => console.error("bug post:", String(err && err.message || err)));
}

// ---------------------------------------------------------------- lag stats

const STATS_MAX_BYTES = 4096;
const STATS_MIN_GAP_S = 240;        // one summary per install every ~5 minutes
const STATS_PER_HOUR_PER_IP = 40;   // a few PCs behind one address is fine
const STATS_KEEP_DAYS = 90;

function num(v, lo, hi) {
  // Missing stays missing: Number(null) is 0, which stored FPS 0 for everyone
  // without game memory reading (and MIN(fps_low) showed 0).
  if (v === null || v === undefined || v === "" || typeof v === "boolean") return null;
  const n = Number(v);
  return Number.isFinite(n) && n >= lo && n <= hi ? n : null;
}

async function lagStats(request, env) {
  const raw = await request.text();
  if (raw.length > STATS_MAX_BYTES) return json({ error: "too big" }, 413);
  let d;
  try { d = JSON.parse(raw); } catch (_) { return json({ error: "bad json" }, 400); }
  if (!d || typeof d !== "object") return json({ error: "bad json" }, 400);
  const install = String(d.install || "");
  if (!/^[0-9a-f]{32}$/.test(install)) return json({ error: "bad install id" }, 400);
  const minutes = num(d.minutes, 0.5, 120);
  if (minutes === null) return json({ error: "bad minutes" }, 400);
  const mode = ["screen", "memory", "off"].includes(d.mode) ? d.mode : "off";

  const now = Math.floor(Date.now() / 1000);
  const ip = request.headers.get("CF-Connecting-IP") || "";
  const sender = await sha256Hex(`${env.REPORT_SALT || "gdquiet"}|stats|${ip}`);
  const recent = await env.DB.prepare(
    "SELECT (SELECT COUNT(*) FROM lag_stats WHERE install = ?1 AND created_at > ?2) AS mine, " +
    "(SELECT COUNT(*) FROM lag_stats WHERE sender = ?3 AND created_at > ?4) AS ours"
  ).bind(install, now - STATS_MIN_GAP_S, sender, now - 3600).first();
  if (recent && (recent.mine > 0 || recent.ours >= STATS_PER_HOUR_PER_IP)) return json({ error: "too soon" }, 429);

  await env.DB.prepare(
    "INSERT INTO lag_stats (created_at, install, app_version, windows, cpu_cores, mode, minutes, in_level, cpu_pct, " +
    "scan_ms_avg, scan_ms_p95, reads_per_s, fps_avg, fps_low, country, sender) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
  ).bind(
    now, install, clip(d.app_version, 40), clip(d.windows, 60), num(d.cpu_cores, 1, 512), mode, minutes,
    num(d.in_level, 0, 1), num(d.cpu_pct, 0, 6400), num(d.scan_ms_avg, 0, 60000), num(d.scan_ms_p95, 0, 60000),
    num(d.reads_per_s, 0, 1000), num(d.fps_avg, 0, 2000), num(d.fps_low, 0, 2000),
    clip(request.cf && request.cf.country, 4), sender,
  ).run();
  // Now and then, forget summaries older than STATS_KEEP_DAYS.
  if (Math.random() < 0.02) {
    await env.DB.prepare("DELETE FROM lag_stats WHERE created_at < ?").bind(now - STATS_KEEP_DAYS * 86400).run();
  }
  return json({ ok: true });
}

// ---------------------------------------------------------------- heart rate "Save online"

const HEART_MAX_BYTES = 64 * 1024;
const HEART_SAVES_PER_HOUR = 30;
const HEART_UPDATE_GAP_S = 60;      // one update of the same copy a minute

function randomHex(bytes) {
  return [...crypto.getRandomValues(new Uint8Array(bytes))].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Only the fields the page shows, as numbers and short text. */
function cleanHeart(summary) {
  const n = (v, lo, hi) => { if (v === null || v === undefined || v === "" || typeof v === "boolean") return null; const x = Number(v); return Number.isFinite(x) && x >= lo && x <= hi ? Math.round(x * 10) / 10 : null; };
  const levels = Array.isArray(summary && summary.levels) ? summary.levels.slice(0, 100) : [];
  return {
    saved_at: Math.floor(Date.now() / 1000),
    levels: levels.map((l) => ({
      name: clip(l && l.name, 80), attempts: n(l && l.attempts, 0, 1e7), avg_bpm: n(l && l.avg_bpm, 0, 300),
      max_bpm: n(l && l.max_bpm, 0, 300), death_bpm: n(l && l.death_bpm, 0, 300), best_pct: n(l && l.best_pct, 0, 100),
      by_pct: (Array.isArray(l && l.by_pct) ? l.by_pct.slice(0, 20) : []).map((b) => ({
        from: n(b && b.from, 0, 100), avg: n(b && b.avg, 0, 300), max: n(b && b.max, 0, 300) })),
    })),
  };
}

async function heartSave(request, env) {
  const raw = await request.text();
  if (raw.length > HEART_MAX_BYTES) return json({ error: "too big" }, 413);
  let d;
  try { d = JSON.parse(raw); } catch (_) { return json({ error: "bad json" }, 400); }
  if (!d || typeof d !== "object") return json({ error: "bad json" }, 400);
  const now = Math.floor(Date.now() / 1000);
  const sender = await sha256Hex(`${env.REPORT_SALT || "gdquiet"}|heart|${request.headers.get("CF-Connecting-IP") || ""}`);
  const recent = await env.DB.prepare("SELECT COUNT(*) AS n FROM heart_saves WHERE sender = ? AND updated_at > ?")
    .bind(sender, now - 3600).first();
  if (recent && recent.n >= HEART_SAVES_PER_HOUR) return json({ error: "too many saves, try again later" }, 429);
  const body = JSON.stringify(cleanHeart(d.summary));
  // Updating an existing copy needs its key.
  if (typeof d.id === "string" && /^[0-9a-f]{20}$/.test(d.id) && typeof d.key === "string") {
    const row = await env.DB.prepare("SELECT key_hash, updated_at FROM heart_saves WHERE id = ?").bind(d.id).first();
    if (row && row.key_hash === (await sha256Hex(d.key))) {
      // Updating doesn't add a row, so the hourly limit above never counted it.
      if (row.updated_at > now - HEART_UPDATE_GAP_S) return json({ error: "too many saves, try again later" }, 429);
      await env.DB.prepare("UPDATE heart_saves SET body = ?, updated_at = ?, sender = ? WHERE id = ?")
        .bind(body, now, sender, d.id).run();
      return json({ ok: true, id: d.id });
    }
    // The copy is there but the key is wrong: making a new copy instead left the
    // old one online for good, with nobody able to delete it.
    if (row) return json({ error: "wrong key for that copy" }, 403);
  }
  const id = randomHex(10), key = randomHex(24);
  await env.DB.prepare("INSERT INTO heart_saves (id, key_hash, created_at, updated_at, body, sender) VALUES (?, ?, ?, ?, ?, ?)")
    .bind(id, await sha256Hex(key), now, now, body, sender).run();
  return json({ ok: true, id, key });
}

async function heartDelete(id, request, env) {
  const key = (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "");
  const row = await env.DB.prepare("SELECT key_hash FROM heart_saves WHERE id = ?").bind(id).first();
  if (!row) return json({ error: "not found" }, 404);
  if (!key || row.key_hash !== (await sha256Hex(key))) return json({ error: "unauthorized" }, 401);
  await env.DB.prepare("DELETE FROM heart_saves WHERE id = ?").bind(id).run();
  return json({ ok: true });
}

async function heartPage(id, env) {
  const row = await env.DB.prepare("SELECT body FROM heart_saves WHERE id = ?").bind(id).first();
  const headers = { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", "X-Robots-Tag": "noindex",
                    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'" };
  if (!row) return new Response("<!DOCTYPE html><meta charset=utf-8><title>Not found</title><body style='background:#16171a;color:#c4c9d3;font-family:sans-serif;padding:40px'>This heart-rate summary was deleted or never existed.", { status: 404, headers });
  // The data goes in as JSON (with < escaped) and is drawn with textContent only.
  const data = row.body.split("<").join("\\u003c");
  return new Response(HEART_PAGE_HTML.replace("__DATA__", () => data), { headers });
}

// ---------------------------------------------------------------- developer dashboard

async function isAdmin(request, env) {
  const given = (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "");
  if (!env.ADMIN_KEY || !given) return false;
  return (await sha256Hex(given)) === (await sha256Hex(env.ADMIN_KEY));
}

/** The status page and its flags: the admin key, or the app's sign-in of an Administrator of the GD
 *  Quiet Discord (or its owner): the app's Staff > Status page. Not by a role's name: anyone who can
 *  manage roles could make one called "Developer"; Administrator can only be given by someone who has
 *  it. Only something shaped like a sign-in token (a JWT) is ever sent on to Supabase. */
const JWT = /^eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;

async function isStatusAdmin(request, env) {
  if (await isAdmin(request, env)) return true;
  const token = (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "").trim();
  if (!JWT.test(token) || !env.SUPABASE_URL) return false;
  const user = await discordUser(env, token).catch(() => null);
  if (!user) return false;
  const who = await staffStatus(env, user.discord_id).catch(() => null);
  return Boolean(who && who.admin);
}

async function adminSummary(request, env) {
  if (!(await isAdmin(request, env))) return json({ error: "unauthorized" }, 401);
  const now = Math.floor(Date.now() / 1000);
  const day = 86400;
  const q = (sql, ...args) => env.DB.prepare(sql).bind(...args);
  const [totals, versions, modes, daily, cores, reports] = await env.DB.batch([
    q(`SELECT
         (SELECT COUNT(DISTINCT install) FROM lag_stats WHERE created_at > ?1) AS installs_7d,
         (SELECT COUNT(DISTINCT install) FROM lag_stats WHERE created_at > ?2) AS installs_24h,
         (SELECT COUNT(*) FROM lag_stats WHERE created_at > ?2) AS summaries_24h,
         (SELECT COUNT(*) FROM reports WHERE created_at > ?1) AS reports_7d,
         (SELECT AVG(cpu_pct) FROM lag_stats WHERE created_at > ?1) AS cpu_7d,
         (SELECT AVG(scan_ms_avg) FROM lag_stats WHERE created_at > ?1 AND mode = 'screen') AS scan_7d`, now - 7 * day, now - day),
    q(`SELECT app_version, COUNT(*) AS n, COUNT(DISTINCT install) AS installs, AVG(cpu_pct) AS cpu,
         AVG(scan_ms_avg) AS scan, AVG(scan_ms_p95) AS scan95, AVG(reads_per_s) AS reads, AVG(fps_avg) AS fps, MIN(fps_low) AS fps_low
       FROM lag_stats WHERE created_at > ?1 GROUP BY app_version ORDER BY MAX(created_at) DESC LIMIT 12`, now - 30 * day),
    q(`SELECT mode, COUNT(*) AS n, COUNT(DISTINCT install) AS installs, AVG(cpu_pct) AS cpu, AVG(scan_ms_avg) AS scan
       FROM lag_stats WHERE created_at > ?1 GROUP BY mode ORDER BY n DESC`, now - 30 * day),
    q(`SELECT (created_at / 86400) * 86400 AS day, COUNT(DISTINCT install) AS installs, AVG(cpu_pct) AS cpu, AVG(scan_ms_avg) AS scan
       FROM lag_stats WHERE created_at > ?1 GROUP BY day ORDER BY day`, now - 30 * day),
    q(`SELECT CASE WHEN cpu_cores <= 4 THEN '4 or fewer' WHEN cpu_cores <= 8 THEN '5-8' WHEN cpu_cores <= 16 THEN '9-16' ELSE '17+' END AS cores,
         COUNT(DISTINCT install) AS installs, AVG(cpu_pct) AS cpu, AVG(scan_ms_avg) AS scan
       FROM lag_stats WHERE created_at > ?1 AND cpu_cores IS NOT NULL GROUP BY cores ORDER BY MIN(cpu_cores)`, now - 30 * day),
    q(`SELECT substr(id, 1, 8) AS id, created_at, kind, app_version, note, country,
         (SELECT COUNT(*) FROM report_files f WHERE f.report_id = reports.id) AS files
       FROM reports ORDER BY created_at DESC LIMIT 30`),
  ]);
  return json({
    now, totals: totals.results[0] || {}, versions: versions.results, modes: modes.results,
    daily: daily.results, cores: cores.results, reports: reports.results,
  }, 200, { "Cache-Control": "no-store" });
}

async function adminReport(id, request, env) {
  if (!(await isAdmin(request, env))) return json({ error: "unauthorized" }, 401);
  const row = await env.DB.prepare("SELECT * FROM reports WHERE id LIKE ?1 ORDER BY created_at DESC LIMIT 1")
    .bind(`${id}%`).first();
  if (!row) return json({ error: "not found" }, 404);
  delete row.sender;
  const { results } = await env.DB.prepare("SELECT n, type, bytes FROM report_files WHERE report_id = ? ORDER BY n").bind(row.id).all();
  row.files = results || [];
  return json(row, 200, { "Cache-Control": "no-store" });
}

async function adminReportFile(id, n, request, env) {
  if (!(await isAdmin(request, env))) return json({ error: "unauthorized" }, 401);
  const row = await env.DB.prepare("SELECT id FROM reports WHERE id LIKE ?1 ORDER BY created_at DESC LIMIT 1").bind(`${id}%`).first();
  const obj = row && await env.FILES.get(`reports/${row.id}/${n}`);
  if (!obj) return json({ error: "not found" }, 404);
  return new Response(obj.body, { headers: {
    "Content-Type": (obj.httpMetadata && obj.httpMetadata.contentType) || "application/octet-stream",
    "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
  } });
}

// ---------------------------------------------------------------- admin (release workflow)

async function authorized(request, env) {
  const given = (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "");
  if (!env.PUBLISH_KEY || !given) return false;
  // Compare hashes, so the time taken says nothing about the key.
  return (await sha256Hex(given)) === (await sha256Hex(env.PUBLISH_KEY));
}

async function pushReleases(request, env, ctx) {
  if (!(await authorized(request, env))) return json({ error: "unauthorized" }, 401);
  let releases;
  try { releases = await request.json(); } catch (_) { return json({ error: "bad json" }, 400); }
  if (!Array.isArray(releases)) return json({ error: "expected a list" }, 400);
  const kept = await saveReleaseCache(env, releases.filter((r) => r && !r.draft), true);
  const pruned = await pruneFiles(env, kept);
  // New versions in the Discord servers the bot was set up in (each once: src/bot.js).
  if (ctx) ctx.waitUntil(announceReleases(env, kept).catch((err) => console.error("bot releases:", String(err && err.message || err))));
  return json({ ok: true, releases: releases.length, pruned });
}

// Files kept in R2: those of the newest KEEP_RELEASES releases (and the permanent
// installer). Each release adds a ~64 MB zip; kept forever they'd pass R2's free
// 10 GB in a few months. Older versions still download, passed on from GitHub.
const KEEP_RELEASES = 30;

async function pruneFiles(env, releases) {
  const keep = new Set();
  const versions = releases.filter((r) => r && VERSION_TAG.test(String(r.tag_name || "")));
  versions.sort((a, b) => compareTags(b.tag_name, a.tag_name));
  const kept = versions.slice(0, KEEP_RELEASES).concat(releases.filter((r) => r && r.tag_name === "installer"));
  for (const r of kept) {
    for (const a of r.assets || []) {
      const d = String(a.digest || "").toLowerCase();
      if (d.startsWith("sha256:")) keep.add(`assets/${d.slice(7)}`);
    }
  }
  if (!keep.size) return 0;   // a list without digests: never delete everything
  let removed = 0;
  let cursor;
  do {
    const page = await env.FILES.list({ prefix: "assets/", cursor });
    const stale = page.objects.map((o) => o.key).filter((k) => !keep.has(k));
    if (stale.length) {
      await env.FILES.delete(stale);
      removed += stale.length;
    }
    cursor = page.truncated ? page.cursor : undefined;
  } while (cursor);
  // Half-done uploads (the upload failed between storing and checking the file)
  // were never removed. An hour old is long past any upload still running.
  const cutoff = Date.now() - 3600 * 1000;
  cursor = undefined;
  do {
    const page = await env.FILES.list({ prefix: "pending/", cursor });
    const old = page.objects.filter((o) => !o.uploaded || new Date(o.uploaded).getTime() < cutoff).map((o) => o.key);
    if (old.length) {
      await env.FILES.delete(old);
      removed += old.length;
    }
    cursor = page.truncated ? page.cursor : undefined;
  } while (cursor);
  return removed;
}

/** Store a release file under its SHA-256, checking it really has that hash. */
async function uploadFile(sha, request, env) {
  if (!(await authorized(request, env))) return json({ error: "unauthorized" }, 401);
  const key = `assets/${sha}`;
  if (await env.FILES.head(key)) return json({ ok: true, stored: "already" });
  const length = Number(request.headers.get("Content-Length") || 0);
  if (!length || length > MAX_FILE_BYTES || !request.body) return json({ error: "bad length" }, 400);
  const pending = `pending/${sha}-${crypto.randomUUID()}`;
  const [toStore, toHash] = request.body.tee();
  const digest = new crypto.DigestStream("SHA-256");
  const fixed = new FixedLengthStream(length);
  const hashing = toHash.pipeTo(digest);
  const piping = toStore.pipeTo(fixed.writable);
  await env.FILES.put(pending, fixed.readable, { httpMetadata: { contentType: "application/octet-stream" } });
  await Promise.all([piping, hashing]);
  const got = [...new Uint8Array(await digest.digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
  if (got !== sha) {
    await env.FILES.delete(pending);
    return json({ error: "sha256 mismatch" }, 400);
  }
  // R2 has no rename: copy by streaming the checked object to its final key.
  const checked = await env.FILES.get(pending);
  await env.FILES.put(key, checked.body, { httpMetadata: { contentType: "application/octet-stream" } });
  await env.FILES.delete(pending);
  return json({ ok: true, stored: "new" });
}

// ---------------------------------------------------------------- health

/** Everything the app relies on, checked for real (no caching), for a status page. */
// ---------------------------------------------------------------- status flags

// The parts of GD Quiet on the status page. `checks`: which of health()'s automatic
// checks also count for that part (the rest only change when flagged on /admin).
export const COMPONENTS = [
  ["download-link", "Download link", ["installer"]],
  ["main-page", "Main page", []],
  ["windows-app", "Windows app", []],
  ["discord-sync", "Discord sign-in & level sync", []],
  ["app-updating", "App updating", ["releases", "files"]],
  ["memory-reading", "Game memory reading", []],
  ["screen-reading", "Screen reading", []],
  ["obs", "OBS overlay & auto-clips", []],
  ["discord-deafen", "Discord auto-deafen", []],
  ["updating-server", "Updating server", ["database", "releases", "files"]],
  ["heart-rate", "Heart rate (beta)", []],
  ["heart-online", "Heart rate Save online", ["database"]],
  ["reports", "Report a problem", ["database"]],
  ["lag-stats", "Lag stats", ["database"]],
  ["level-lookup", "Online difficulty lookup", []],
];
const STATUSES = ["working", "problems", "down"];

async function readFlags(env) {
  try {
    const { results } = await env.DB.prepare("SELECT component, status, message, updated_at FROM status_flags").all();
    return Object.fromEntries((results || []).map((r) => [r.component, r]));
  } catch (_) {
    return {};
  }
}

async function componentHealth(id, env) {
  const part = COMPONENTS.find((p) => p[0] === id);
  if (!part) return json({ error: "not found" }, 404);
  const flag = (await readFlags(env))[id];
  let checks = {};
  if (part[2].length) {
    const all = await (await health(env)).json();
    checks = Object.fromEntries(part[2].map((k) => [k, all.checks[k] || "failing"]));
  }
  const checksOk = Object.values(checks).every((v) => v === "ok");
  const status = flag && flag.status !== "working" ? flag.status : checksOk ? "working" : "down";
  const message = flag && flag.status !== "working" ? flag.message : checksOk ? "" : "An automatic check failed.";
  const ok = status === "working";
  // Only "down" answers 503. Instatus only knows up/down: "problems" (a part that works
  // but has a bug) answering 503 made it open its own "... is down" incident on top of
  // the one posted for the bug. The posted incident says what's wrong.
  return json({ ok, component: id, name: part[1], status, message, checks, updated_at: flag ? flag.updated_at : null },
              status === "down" ? 503 : 200, { "Cache-Control": "no-store" });
}

// The public status page. Its summary (open incidents) is read here, so players' PCs
// only ever talk to GD Quiet's own server.
export const STATUS_PAGE = "https://gd-quiet-status.instatus.com";
const STATUS_SUMMARY_FRESH_MS = 60_000;
let statusSummary = { at: 0, incidents: [] };

export function openIncidents(summary) {
  const list = summary && Array.isArray(summary.activeIncidents) ? summary.activeIncidents : [];
  const maint = summary && Array.isArray(summary.activeMaintenances) ? summary.activeMaintenances : [];
  const clean = (s, n) => String(s || "").replace(/[\u0000-\u001f]+/g, " ").trim().slice(0, n);
  const link = (u) => (typeof u === "string" && u.startsWith(STATUS_PAGE + "/") ? u : STATUS_PAGE);
  return [
    ...list.map((i) => ({ name: clean(i && i.name, 160), status: clean(i && i.status, 20).toUpperCase(),
      impact: clean(i && i.impact, 30).toUpperCase(), url: link(i && i.url), started: clean(i && i.started, 40) })),
    ...maint.map((i) => ({ name: clean(i && i.name, 160), status: "MAINTENANCE", impact: "UNDERMAINTENANCE",
      url: link(i && i.url), started: clean(i && i.start, 40) })),
  ].filter((i) => i.name && i.status !== "RESOLVED" && i.status !== "COMPLETED").slice(0, 5);
}

async function statusIncidents() {
  if (Date.now() - statusSummary.at < STATUS_SUMMARY_FRESH_MS) return statusSummary.incidents;
  try {
    const resp = await fetch(`${STATUS_PAGE}/summary.json`, { headers: { "Accept": "application/json", "User-Agent": "GDQuiet-API" } });
    if (!resp.ok) throw new Error(String(resp.status));
    statusSummary = { at: Date.now(), incidents: openIncidents(await resp.json()) };
  } catch (_) {
    statusSummary.at = Date.now() - STATUS_SUMMARY_FRESH_MS / 2;   // try again in 30 s, keep the last answer
  }
  return statusSummary.incidents;
}

async function publicStatus(env) {
  const [flags, incidents] = await Promise.all([readFlags(env), statusIncidents()]);
  const flagged = COMPONENTS.filter(([id]) => flags[id] && flags[id].status !== "working")
    .map(([id, name]) => ({ component: id, name, status: flags[id].status, message: flags[id].message, updated_at: flags[id].updated_at }));
  return json({ flagged, incidents, page: STATUS_PAGE }, 200, { "Cache-Control": "public, max-age=30" });
}

async function adminStatus(request, env) {
  if (!(await isStatusAdmin(request, env))) return json({ error: "unauthorized" }, 401);
  const flags = await readFlags(env);
  return json({
    components: COMPONENTS.map(([id, name, checks]) => ({
      id, name, auto: checks, status: flags[id] ? flags[id].status : "working",
      message: flags[id] ? flags[id].message : "", updated_at: flags[id] ? flags[id].updated_at : null,
    })),
  }, 200, { "Cache-Control": "no-store" });
}

async function setStatus(request, env, ctx) {
  if (!(await isStatusAdmin(request, env))) return json({ error: "unauthorized" }, 401);
  let body;
  try {
    body = await request.json();
  } catch (_) {
    return json({ error: "bad json" }, 400);
  }
  const id = String(body && body.component || "");
  const status = String(body && body.status || "");
  const message = String(body && body.message || "").replace(/[\u0000-\u001f]+/g, " ").trim().slice(0, 300);
  if (!COMPONENTS.some((p) => p[0] === id) || !STATUSES.includes(status)) return json({ error: "bad component or status" }, 400);
  const now = Math.floor(Date.now() / 1000);
  if (status === "working") {
    await env.DB.prepare("DELETE FROM status_flags WHERE component = ?").bind(id).run();
  } else {
    await env.DB.prepare("INSERT INTO status_flags (component, status, message, updated_at) VALUES (?, ?, ?, ?) " +
      "ON CONFLICT(component) DO UPDATE SET status = excluded.status, message = excluded.message, updated_at = excluded.updated_at")
      .bind(id, status, message, now).run();
  }
  // The bot's status message follows right away (not at the next cron).
  if (ctx) ctx.waitUntil(syncStatus(env).catch((err) => console.error("bot status sync:", String(err && err.message || err))));
  return adminStatus(request, env);
}

// ---------------------------------------------------------------- Instatus

const INSTATUS_API = "https://api.instatus.com";
const INCIDENT_STATUSES = ["INVESTIGATING", "IDENTIFIED", "MONITORING", "RESOLVED"];
const IMPACTS = ["OPERATIONAL", "UNDERMAINTENANCE", "DEGRADEDPERFORMANCE", "PARTIALOUTAGE", "MAJOROUTAGE"];
let instatusPageId = "";

async function instatusCall(env, method, path, body) {
  const resp = await fetch(INSTATUS_API + path, {
    method,
    headers: { "Authorization": `Bearer ${env.INSTATUS_KEY}`, "Content-Type": "application/json", "User-Agent": "GDQuiet-API" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await resp.text();
  if (!resp.ok) throw new Error(`Instatus said ${resp.status}: ${text.slice(0, 200)}`);
  return text ? JSON.parse(text) : null;
}

async function instatusPage(env) {
  if (env.INSTATUS_PAGE_ID) return env.INSTATUS_PAGE_ID;
  if (!instatusPageId) {
    const pages = await instatusCall(env, "GET", "/v2/pages");
    if (!Array.isArray(pages) || !pages.length) throw new Error("No status page found for this Instatus key.");
    instatusPageId = String(pages[0].id);
  }
  return instatusPageId;
}

// Instatus's example times look like "2020-09-12 05:38:47.998" (UTC).
const instatusTime = () => new Date().toISOString().replace("T", " ").replace("Z", "");

/** The status page's latest resolved incidents (for the Discord status message's "Previous status"
 *  button): [{ id, name, started, resolved, impact, message }], newest first. Kept a minute. */
let pastCache = { at: 0, list: null };
export async function pastIncidents(env) {
  if (pastCache.list && Date.now() - pastCache.at < 60_000) return pastCache.list;
  if (!env.INSTATUS_KEY) return [];
  const page = await instatusPage(env);
  const all = await instatusCall(env, "GET", `/v1/${page}/incidents?per_page=20`);
  const when = (v) => instatusSeconds(v);
  const list = (Array.isArray(all) ? all : []).filter((i) => i && i.status === "RESOLVED").map((i) => {
    const updates = Array.isArray(i.updates) ? i.updates : [];
    const last = updates.find((u) => u && u.status === "RESOLVED") || updates[0] || {};
    return { id: String(i.id || ""), name: String(i.name || ""), started: i.started || i.createdAt || null,
             resolved: i.resolved || null, impact: String(i.impact || ""), message: String(last.message || "") };
  });
  // Newest first, whatever order Instatus answers in.
  list.sort((a, b) => (when(b.resolved) || when(b.started)) - (when(a.resolved) || when(a.started)));
  pastCache = { at: Date.now(), list };
  return list;
}

/** An incident's name from the status page (a reopened one whose Discord message was deleted). */
export async function incidentName(env, id) {
  if (!env.INSTATUS_KEY || !id) return "";
  const page = await instatusPage(env);
  const i = await instatusCall(env, "GET", `/v1/${page}/incidents/${encodeURIComponent(String(id))}`);
  return String((i && i.name) || "");
}

async function instatusOverview(request, env) {
  if (!(await isStatusAdmin(request, env))) return json({ error: "unauthorized" }, 401);
  if (!env.INSTATUS_KEY) return json({ configured: false });
  try {
    const page = await instatusPage(env);
    // Open incidents however old (the newest 20 alone dropped older open ones, which
    // then couldn't be updated or resolved here), plus the latest few resolved.
    const [components, open, recent] = await Promise.all([
      instatusCall(env, "GET", `/v2/${page}/components?per_page=100`),
      instatusCall(env, "GET", `/v1/${page}/incidents?per_page=100&status=INVESTIGATING,IDENTIFIED,MONITORING`),
      instatusCall(env, "GET", `/v1/${page}/incidents?per_page=10`),
    ]);
    const seen = new Set();
    const incidents = [...(open || []), ...(recent || [])].filter((i) => i && !seen.has(i.id) && seen.add(i.id));
    return json({
      configured: true,
      components: (components || []).map((x) => ({ id: x.id, name: x.name, status: x.status })),
      incidents: (incidents || []).map((i) => ({
        id: i.id, name: i.name, status: i.status, started: i.started, resolved: i.resolved || null,
        components: (i.components || []).map((x) => x.id || x),
        updates: (i.updates || []).map((u) => ({ status: u.status, message: u.message, started: u.started || u.createdAt })),
      })),
    }, 200, { "Cache-Control": "no-store" });
  } catch (exc) {
    return json({ configured: true, error: String(exc.message || exc) }, 502);
  }
}

async function instatusIncident(request, env, incidentId, ctx) {
  if (!(await isStatusAdmin(request, env))) return json({ error: "unauthorized" }, 401);
  if (!env.INSTATUS_KEY) return json({ error: "Instatus isn't set up (no INSTATUS_KEY)." }, 400);
  let body;
  try {
    body = await request.json();
  } catch (_) {
    return json({ error: "bad json" }, 400);
  }
  if (!body || typeof body !== "object") return json({ error: "bad json" }, 400);
  const clean = (v, n) => String(v || "").replace(/[\u0000-\u0008\u000b-\u001f]+/g, " ").trim().slice(0, n);
  const name = clean(body.name, 120);
  const message = clean(body.message, 2000);
  const status = String(body.status || "");
  const statuses = (Array.isArray(body.statuses) ? body.statuses : [])
    .filter((x) => x && typeof x.id === "string" && IMPACTS.includes(x.status))
    .map((x) => ({ id: x.id.slice(0, 60), status: x.status }));
  if (!message || !INCIDENT_STATUSES.includes(status) || (!incidentId && !name)) {
    return json({ error: "A title (for a new incident), a message and a status are needed." }, 400);
  }
  const payload = { message, status, notify: Boolean(body.notify), started: instatusTime(),
                    components: statuses.map((x) => x.id), statuses };
  try {
    const page = await instatusPage(env);
    const result = incidentId
      ? await instatusCall(env, "POST", `/v1/${page}/incidents/${incidentId}/incident-updates`, payload)
      : await instatusCall(env, "POST", `/v1/${page}/incidents`, { name, ...payload });
    const id = result && (result.id || (result.incident && result.incident.id)) || incidentId;
    // In Discord right away, with its message (src/bot.js). (An update's answer is the update's
    // own id: the incident is the one in the address.)
    const worst = IMPACTS.filter((x) => statuses.some((y) => y.status === x)).pop() || "";
    const incident = incidentId || id;
    if (ctx && incident) ctx.waitUntil(incidentPosted(env, { id: String(incident), name, status, message, impact: worst })
      .catch((err) => console.error("bot incident:", String(err && err.message || err))));
    return json({ ok: true, id });
  } catch (exc) {
    return json({ error: String(exc.message || exc) }, 502);
  }
}

async function health(env) {
  const checks = {};
  try {
    const row = await env.DB.prepare("SELECT COUNT(*) AS n FROM reports").first();
    checks.database = row && typeof row.n === "number" ? "ok" : "failing";
  } catch (_) {
    checks.database = "failing";
  }
  let latest = null;
  try {
    const cached = await loadReleaseCache(env);
    const releases = cached && Array.isArray(cached.releases) ? cached.releases : [];
    const best = latestStable(offered(releases, await readGoBack(env)));   // (what players get)
    checks.releases = best ? "ok" : "failing";
    latest = best ? best.tag_name : null;
    // The newest release's app zip must be in R2, or every download falls back to GitHub.
    const asset = best && (best.assets || []).find((a) => a && a.name === "GDQuiet-App.zip");
    const digest = String(asset && asset.digest || "").toLowerCase();
    checks.files = digest.startsWith("sha256:") && (await env.FILES.head(`assets/${digest.slice(7)}`)) ? "ok" : "failing";
    // The download link (plugtopower.com/gdquiet) serves the permanent installer.
    const inst = releases.find((r) => r && r.tag_name === "installer");
    const setup = inst && (inst.assets || []).find((a) => a && a.name === "GDQuiet-Setup.exe");
    const sd = String(setup && setup.digest || "").toLowerCase();
    checks.installer = sd.startsWith("sha256:") && (await env.FILES.head(`assets/${sd.slice(7)}`)) ? "ok" : "failing";
  } catch (_) {
    checks.releases = checks.releases || "failing";
    checks.files = "failing";
  }
  // The installer has its own monitor (/health/download-link): not part of "ok" here.
  const ok = Object.entries(checks).every(([k, v]) => k === "installer" || v === "ok");
  return json({ ok, latest, checks }, ok ? 200 : 503, { "Cache-Control": "no-store" });
}

// ---------------------------------------------------------------- helpers

// ---- staff confidence in beta add-ons ----

export const CONFIDENCE_NEEDED = 3;
export const OWNER_WEIGHT = 3;   // (the owner counts as three staff members)
const ADDON_ID = /^[a-z][a-z0-9_]{0,39}$/;
const STAFF_ID = /^[a-z0-9_-]{1,40}$/;

// Who's asking for /v1/addons/confidence: the signed-in app user's Discord id (Bearer the app's
// Supabase sign-in token), or "" for everyone else. Only used to give them back their own votes.
async function confidenceViewer(request, env) {
  const auth = request.headers.get("Authorization") || "";
  const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
  if (!token) return "";
  try {
    const user = await discordUser(env, token);
    return user ? user.discord_id : "";
  } catch (_) {
    return "";
  }
}

// Each add-on's newest version, from the release list kept here (nothing is asked for it).
async function addonVersions(env) {
  try {
    const cached = await loadReleaseCache(env);
    return Object.fromEntries(addonsList((cached && cached.releases) || []).map((a) => [a.id, a.version]));
  } catch (_) {
    return {};
  }
}

// The counts for every beta add-on. Who gave them stays private: everyone sees the totals and
// whether the owner gave theirs, the signed-in viewer also sees their own vote and test, and only
// the admin key (setAddonConfidence) sees every vote.
async function addonConfidence(env, viewer = "", all = false) {
  const rows = (await env.DB.prepare("SELECT addon, staff, weight, version, updated_at FROM addon_confidence ORDER BY addon, updated_at").all()).results || [];
  const mine = viewer ? `discord:${viewer}` : "";
  const addons = {};
  for (const r of rows) {
    const a = addons[r.addon] || (addons[r.addon] = { total: 0, votes: [] });
    a.total += Number(r.weight) || 0;
    if (all || r.staff === "owner" || (mine && r.staff === mine)) {
      a.votes.push({ staff: r.staff, weight: Number(r.weight) || 0, version: r.version, updated_at: r.updated_at });
    }
  }
  // (tests: how many Beta Testers said it works on their PC, for the Tested step: src/community.js)
  const headers = viewer || all ? { "Cache-Control": "private, no-store" } : { "Cache-Control": "public, max-age=60" };
  return json({ needed: CONFIDENCE_NEEDED, addons, tests: await testCounts(env, viewer, all, await addonVersions(env)) }, 200, headers);
}

async function setAddonConfidence(request, env) {
  if (!(await isAdmin(request, env))) return json({ error: "unauthorized" }, 401);
  let body;
  try { body = await request.json(); } catch (_) { return json({ error: "bad json" }, 400); }
  const addon = String(body && body.addon || "");
  const staff = String(body && body.staff || "owner");
  const version = String(body && body.version || "").slice(0, 20);
  if (!ADDON_ID.test(addon) || !STAFF_ID.test(staff)) return json({ error: "bad add-on or staff" }, 400);
  if (body.confident === false) {
    await env.DB.prepare("DELETE FROM addon_confidence WHERE addon = ? AND staff = ?").bind(addon, staff).run();
  } else {
    const weight = staff === "owner" ? OWNER_WEIGHT : 1;
    await env.DB.prepare("INSERT INTO addon_confidence (addon, staff, weight, version, updated_at) VALUES (?, ?, ?, ?, ?) " +
      "ON CONFLICT(addon, staff) DO UPDATE SET weight = excluded.weight, version = excluded.version, updated_at = excluded.updated_at")
      .bind(addon, staff, weight, version, Math.floor(Date.now() / 1000)).run();
  }
  return addonConfidence(env, "", true);
}

function json(body, status = 200, headers = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", ...headers },
  });
}

export { compareTags, latestStable, readFlags, loadReleaseCache, whatsNew, additionalInfo, newestFirst };
