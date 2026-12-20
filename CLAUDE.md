# GD Quiet: notes for Claude

## Status page: post problems to Instatus without asking

Standing permission from the developer: whenever a problem affecting players
comes up, post it to the public status page (Instatus) right away, without
asking first, and keep it updated until it's fixed.

**What counts:** a bug or failure in a *released* version that players can hit
(something broken, crashing, lagging, not muting, failing to update or download),
an online service down (`/health` failing, Cloudflare, R2, D1), or a release that
went out broken. Not: bugs only in unreleased code, failing tests on a branch,
or ideas and small cosmetic issues.

**How:** through GD Quiet's server, never with the Instatus key directly. The
admin key is in `%USERPROFILE%\.gdquiet-admin-key` (outside the repo: never copy
it into the repo, a commit, a log or a message).

```bash
B=https://gdquiet-api.plugtopower.com
K=$(tr -d '\r\n ' < "$USERPROFILE/.gdquiet-admin-key")
# Components (ids and names) and open incidents:
curl -s -H "Authorization: Bearer $K" $B/v1/admin/instatus
# New incident (status: INVESTIGATING | IDENTIFIED | MONITORING;
# impact: DEGRADEDPERFORMANCE | PARTIALOUTAGE | MAJOROUTAGE | UNDERMAINTENANCE):
curl -s -X POST -H "Authorization: Bearer $K" -H "Content-Type: application/json" $B/v1/admin/instatus/incident \
  -d '{"name":"...","message":"...","status":"INVESTIGATING","notify":false,"statuses":[{"id":"<component id>","status":"PARTIALOUTAGE"}]}'
# Update or resolve (status RESOLVED + the parts back to OPERATIONAL):
curl -s -X POST -H "Authorization: Bearer $K" -H "Content-Type: application/json" $B/v1/admin/instatus/incident/<incident id>/update \
  -d '{"message":"...","status":"RESOLVED","notify":false,"statuses":[{"id":"<component id>","status":"OPERATIONAL"}]}'
# Also flag the part (working | problems | down). Only "down" makes its /health/<part>
# monitor report it down (Instatus then opens its own "is down" incident): use it only
# when the part doesn't work at all. A bug in a part that works is "problems".
curl -s -X POST -H "Authorization: Bearer $K" -H "Content-Type: application/json" $B/v1/admin/status \
  -d '{"component":"screen-reading","status":"problems","message":"..."}'
```

**Rules:**
- Write for players: what's wrong, who it affects, what to do for now. No
  internal details, file paths, stack traces, or anyone's personal info.
- Pick only the components actually affected, and the smallest honest impact.
- `notify` stays `false`, except for a major outage (GD Quiet can't update,
  download or start for most players).
- Post an update when the cause is found (IDENTIFIED) and when a fix is
  released (MONITORING or RESOLVED, naming the version to update to). Resolve
  it, and set the `/admin` status flag back to `working`, once the fix is out.
- Only real problems: never test, made-up or backdated incidents.
- Tell the developer in the reply what was posted (title and link to the
  status page).
- If the admin key file is missing, say so and ask for the key; don't guess.

## Other standing rules

- Never put the developer's full name in anything public (URLs, pages, docs).
  The online helper lives only at `gdquiet-api.plugtopower.com`; never use a
  `*.workers.dev` address.
- Releases (pushing a `v*` tag) only when the developer asks.
- Never make a feature that would directly violate Pointercrate's or AREDL's
  record submission rules. If I ask for something that would, tell me directly
  before proceeding.
- Version numbers: neither the middle number nor the last number ever reaches 10.
  When the last one would, bump the middle one instead and reset the last to 0
  (after 8.3.9 comes 8.4.0, not 8.3.10). When the middle one would, bump the first
  one instead and reset the middle to 0 (after 6.9.x comes 7.0.0, not 6.10.0).
  A beta's count rolls over the same way: after -beta.9, the next beta moves the
  version's middle number up and starts again at beta.1 (after 8.4.0-beta.9 comes
  8.5.0-beta.1, not 8.4.0-beta.10). `scripts/release_both.py` refuses a version that
  breaks any of this.
- Shortcuts: "P-C" means commit and push the changes. "PCR" means commit,
  push, and make a new release the same way as previous releases.
- Stable and beta: the BETA ONLY INCLUDES THE BETA FEATURE (right now the
  Headphones tab). Everything else comes from the newest stable: a beta update is
  just a beta pack laid on top of the stable app, so as long as the stable has
  something, the beta has it too. Nothing but the beta feature is ever made for
  the beta alone. Every other change is made for stable (the `stable` branch) and
  copied to `main` too, so the two branches only differ by the beta feature and
  the version/notes (check `git diff stable main` before releasing).
  A beta pack only works on the exact stable version it was built for, and beta
  players stay on the newest beta release, so each stable release gets a new beta
  pack built on it: `python scripts/release_both.py STABLE BETA` releases both.
  That beta release is only the pack (a few hundred KB), and its notes just say
  which stable it's on top of, plus the beta feature's own changes.