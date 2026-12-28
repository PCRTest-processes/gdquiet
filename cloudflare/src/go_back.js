// Going back to an older GD Quiet, for a version with a major bug (Creator tools in the app, or the
// Staff console's `server`). Only ever by the developer's hand, and nobody is moved by it:
//
//   GET  /v1/admin/go-back                      what's approved now              } Bearer ADMIN_KEY
//   POST /v1/admin/go-back {"from": "v8.9.5", "to": "v8.9.3", "message": "..."} or {"off": true}   }
//        (`from`, the broken one, has to be the newest: a fix that came out meanwhile is never held back)
//
// While it's on, the versions after `good` up to the newest one there was then (`bad`) aren't offered to
// anyone (/v1/releases, /latest, /health): older versions of the app and the launcher take the newest
// one offered, so without this whoever went back would be updated to the broken one again. The good one
// carries `go_back` in the list, and the app of someone on a bad one shows a button. A version released
// after it (the fix) is newer than `bad`: everyone gets it as usual, with this still on or not.
import { compareTags, latestStable, loadReleaseCache } from "./index.js";

const TAG = /^v\d+\.\d+\.\d+$/;
const APP_TAG = /^v\d+(\.\d+)*(-(beta|rc)[0-9A-Za-z.]*)?$/;   // (never an add-on's: v1.0.0-lights)

const answer = (body, status = 200) => new Response(JSON.stringify(body), {
  status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
});

/** {good, bad, message, at}, or null. */
export async function readGoBack(env) {
  try {
    return (await env.DB.prepare("SELECT good, bad, message, at FROM go_back WHERE id = 1").first()) || null;
  } catch (err) {
    if (/no such table/i.test(String(err && err.message || err))) return null;   // (the server before its database)
    throw err;   // (never "nothing is held back": that would offer the broken version again)
  }
}

/** Is `tag` one of the versions held back? */
export const isHeld = (tag, back) => Boolean(back) && APP_TAG.test(tag) && compareTags(tag, back.good) > 0 && compareTags(tag, back.bad) <= 0;

/** The releases to offer, with the ones that are held back left out. */
export function offered(releases, back) {
  if (!back || !releases.some((r) => r && r.tag_name === back.good)) return releases;
  return releases.filter((r) => r && !isHeld(String(r.tag_name || ""), back))
    .map((r) => (r.tag_name === back.good ? { ...r, go_back: { from: back.bad, message: back.message } } : r));
}

/** The newest version there is, held back or not. (Creator tools marks the held back ones as pre-releases on
 *  GitHub too, so they aren't offered from there while this server is down: here they still count.) */
function newestOf(releases, back) {
  return latestStable(releases.map((r) => (r && TAG.test(String(r.tag_name || "")) && isHeld(r.tag_name, back) ? { ...r, prerelease: false } : r)));
}

async function now(env) {
  const cached = await loadReleaseCache(env), on = await readGoBack(env);
  const releases = cached && Array.isArray(cached.releases) ? cached.releases : [];
  const best = newestOf(releases, on);
  // (The ones held back, for Creator tools: it can still install them, to find the bug.)
  const held = releases.filter((r) => r && !r.draft && isHeld(String(r.tag_name || ""), on)).map((r) => ({
    tag_name: r.tag_name, published_at: r.published_at, assets: (r.assets || []).map((a) => ({ name: a.name, digest: a.digest })),
  }));
  return { on, newest: best ? best.tag_name : "", held };
}

/** (Asked for with the admin key only: index.js checks it.) */
export async function goBack(request, env) {
  if (request.method === "GET") return answer(await now(env));
  let body;
  try {
    body = await request.json();
  } catch (_) {
    return answer({ error: "bad json" }, 400);
  }
  if (body && body.off === true) {
    await env.DB.prepare("DELETE FROM go_back WHERE id = 1").run();
    return answer(await now(env));
  }
  const good = String((body && body.to) || "");
  const message = String((body && body.message) || "").replace(/[\u0000-\u001f]+/g, " ").trim().slice(0, 200);
  const cached = await loadReleaseCache(env);
  const releases = cached && Array.isArray(cached.releases) ? cached.releases : [];
  const release = TAG.test(good) && releases.find((r) => r && r.tag_name === good && !r.draft && !r.prerelease);
  if (!release || !(release.assets || []).some((a) => a && a.name === "GDQuiet-App.zip")) return answer({ error: "no such version to go back to" }, 400);
  const newest = newestOf(releases, await readGoBack(env));
  if (newest && String(body.from || "") !== newest.tag_name) {
    return answer({ error: body.from ? `${newest.tag_name} is the newest version now, not ${String(body.from).slice(0, 30)}` : "say which version is broken: from" }, 400);
  }
  if (!newest || compareTags(good, newest.tag_name) >= 0) return answer({ error: "that's the newest version already" }, 400);
  await env.DB.prepare("INSERT INTO go_back (id, good, bad, message, at) VALUES (1, ?, ?, ?, ?) " +
    "ON CONFLICT(id) DO UPDATE SET good = excluded.good, bad = excluded.bad, message = excluded.message, at = excluded.at")
    .bind(good, newest.tag_name, message, Math.floor(Date.now() / 1000)).run();
  return answer(await now(env));
}
