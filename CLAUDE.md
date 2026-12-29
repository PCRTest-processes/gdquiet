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

- The docs: ALWAYS put every feature or anything else in the app into the website's docs
  (plugtopower.com/gdquiet/docs: repo `plugtopower.com`, file `gdquiet/docs/index.html`, a
  section plus its link in the contents list), in the same piece of work as the app change:
  new tabs, settings, add-ons, behaviour changes, player-facing bot commands, and update what
  changed. Leave out only sensitive information: role permissions (who can see or do what),
  the Staff/Developer/Status page/Creator parts and the Staff console, admin endpoints and keys, secrets.
  (The players' Console, under Settings, does go in.)
  Commit and push the docs when the app change is committed.
- Never put the developer's full name in anything public (URLs, pages, docs).
  The online helper lives only at `gdquiet-api.plugtopower.com`; never use a
  `*.workers.dev` address.
- Releases (pushing a `v*` tag) only when the developer asks.
  On GitHub a release is one run, "Release" (`release.yml`), from the checks and all the tests to being out: its jobs
  numbered in order, every job and step named in plain words (tests check that). It's done when that run is done.
  Never split it over more workflows again. What it pushes (main, tags) goes with GitHub's own token,
  which starts nothing else, so the tests (`tests.yml`), the server update (`deploy_server.yml`) and the bot's commands (`register_commands.yml`)
  are jobs in it; those only run by themselves for a push by hand. A tag starts nothing. By hand: Actions >
  Release > Run workflow, or `gh workflow run release.yml -f what="stable X.Y.Z addon all"` (`-f dry_run=true`: builds, nothing goes out).
- Tests: all of them run on GitHub, not on this PC. A release runs them itself. For a commit that isn't released: commit, then `python scripts/test_on_github.py`: it pushes the commit to
  the branch `tests` (no server update, no release), and `tests.yml` runs them two ways at the same time (together in one
  process on Python 3.14 with the version and made-up sign-in settings written in; and each file on its own on 3.12). Once
  it passed, push `main`: the same commit isn't tested again there, and a release only runs `BUILD_TESTS` itself
  (`scripts/full_run.py`: what depends on what it writes into the code). `python scripts/test_all.py` does both on this PC, for when GitHub can't. While working, only the few
  test files that are about the change.
- A whole release with the PC off: commit both repos, then `python scripts/ship.py start stable X.Y.Z [addon all]`. GitHub ("Release", `release.yml`)
  runs the tests, pushes to `main`, updates the server and asks it, pushes the website (the `RELEASE_PUSH_TOKEN` secret), builds and
  releases; it stops at the first thing that isn't right. Not for a commit that changes `.github/workflows` (the token can't push those):
  then `scripts/test_on_github.py`, push `main`, and `ship.py start` after that.
- Never make a feature that would directly violate Pointercrate's or AREDL's
  record submission rules. If I ask for something that would, tell me directly
  before proceeding.
- Version numbers: neither the middle number nor the last number ever reaches 10.
  When the last one would, bump the middle one instead and reset the last to 0
  (after 8.3.9 comes 8.4.0, not 8.3.10). When the middle one would, bump the first
  one instead and reset the middle to 0 (after 6.9.x comes 7.0.0, not 6.10.0).
  Each add-on has its own version (1.0.0 and up) and follows the same rule.
  `scripts/release.py` refuses a version that breaks it.
- Each stable version has its own `PATCH_NOTES` (next to `APP_VERSION` in `app/updater.py`): they're
  shown in the app, on GitHub and in the Discord releases channel. `scripts/release.py` refuses the
  last version's. `MORE_INFO` under it is what else players should know (empty for nothing): it's under
  "Additional information" at the bottom of the Discord post and the GitHub page ("None": nothing at all).
- Additional information: `addinfo.md` has the options (New installer, Updated terms, Added sub-tab, Known problem...),
  each with its check and what it says. The release build (`scripts/addinfo.py`) compares the version with the stable one
  before it and adds the ones that fit, so never write those in `MORE_INFO` too. `MORE_INFO` is for the ones "Only when
  you write them" (`Known problem: ...`), leaving one out (`Not: New tab`), and anything else. `python scripts/addinfo.py`
  shows what the next version would say (`release.py` shows it too). New in the app and worth saying there: a new option.
- How it's built: the app is a folder, never one exe (that unpacked itself at every start, for seconds):
  `scripts/app.spec` makes `GDQuietApp.exe` and `GDQuietWatcher.exe` sharing `_internal`;
  `scripts/launcher.spec` makes the one-file launcher. `scripts/version_info.py` has the names Windows shows.
- The loading window is the launcher's (`app/launcher.py`, `LoadingWindow`): one window from the update to
  GD Quiet being ready. The app only tells it how far it is (`app/opening.py`: settings, window, tabs,
  addons) and never has a loading window of its own. A change to it needs a higher `LAUNCHER_VERSION`.
  Its look is the updater window's from before 8.8.0 and stays that way (Windows' own dark title bar with minimize
  and X, 400 x 128 inside it): something new it has to show goes into that same look.
- GD Quiet Watcher (`app/background.py`, `gdquiet_background.py`; GD Quiet's side is `app/app_background.py`):
  the opt-in program that notes what's played while GD Quiet is closed. It only ever reads the game and
  writes its own file: it never mutes, presses keys or runs rules, and never sends what's played (tests check
  what it imports, `app.spec` leaves those modules out). Its one exception, with its own switch (off): "Messages while GD Quiet is
  closed" (`background_messages`), friends' messages and reminders in a small window, only while no level is being played.
  That's `app/friend_watch.py`, only loaded with the switch on: WinHTTP through ctypes, with a key that can only read those,
  and a connection kept open (`app/live_line.py`, below). If what it does changes, its terms change with it:
  `#bgd-terms` in `app/ui/index.html` with a higher `data-version`, the same `TERMS_VERSION` in
  `background.py` (everyone is then asked again), the website's privacy page and, if it makes a line of
  `installer/TERMS.txt` wrong, an entry in the website's `gdquiet/terms.txt` (next rule).
  What it noted comes up in a window as GD Quiet opens (`awayMaybe` in `app-background.js`, filled from
  `get_background_details`), never over another of GD Quiet's windows; with "Show me what it noted" off
  (`background_popup`), the Overview's card has it instead.
  What the Watcher does next to GD Quiet itself is a table (`#bgc-table` in `app/ui/index.html`, opened from Settings and the
  Watcher tab): something new either of them does or notes gets its row there (`tests/test_watcher_table.py` checks the notes).
- Time in Geometry Dash (the Overview's bars, GD Replay's hours): from when to when Geometry Dash was open, noted by GD Quiet
  (`app/app_play_time.py`, with the rules' game check) and, while it's closed, by the Watcher (its "open" lines). Kept in
  `play_time.json` (`app/play_time.py`: times that never overlap, so adding one twice is fine), on this PC only: the
  Watcher's terms and the privacy page say it's never sent anywhere, so it never goes into anything online.
- Messages while you play (`app/app_popup.py`, its window `app/popup.py`): rules and add-ons tell the player something with
  `app.tell_player(text, *args, kind=, quick=, overlay=)`, never with a window of their own (an add-on falls back to
  `_raise_alert` on a stable version without it). They come up on the screen Geometry Dash is on, unless the player
  picked another one, a spot or a size in Settings > Messages (`popup.Where`, `app-messages.js`; that tab is only there while
  messages are on). Nothing of GD Quiet's ever shows over a platformer level: the program list
  for Pemonlist, TPL and AREDL's platformer records allows no "visual overlaying software". Over other levels only if the player
  turned it on. The sound with them (`popup_sound`: friends' messages and reminders, all or off) is `popup.chime`: ctypes' winmm,
  the Watcher may not import winsound. GD Quiet often can't tell that a level is a platformer one, so "over a level" means one where a % was just
  seen (platformer levels never have one); the Mini window add-on goes by the same.
- Snow (`app/ui/app-snow.js`, Settings > Winter limited, with GD Replay's switches; `snow`: winter, always or off, and
  `snow_pile`: how much piles up): it stands on what it lies on and is never
  drawn over it or over a text, lets every click through, and only moves while GD Quiet is the window you're in, never
  while you play. The mouse pushes it like a shovel (over an end it slides and falls, never cut off in a line: `snowPour`), and held on an empty spot it's a snow blower (never on something to
  click: `SNOW_NOT_ON`). It finds the panels by itself (whatever is drawn as a box), so a new tab or add-on needs nothing for it.
- Terms: what's added to the terms goes in the website's `gdquiet/terms.txt` (repo `plugtopower.com`), never
  in `installer/TERMS.txt`: a change there rebuilds the permanent Setup, which then has to go to Microsoft
  again. An entry is a line `--- 2027-01-05 | A short title` with its text under it (the top of the file says
  how); the date is the day it applies from. GD Quiet (`app/app_terms.py`, `app/ui/app-terms.js`) reads the
  file every half hour, shows players what's new and asks them to agree; it never blocks anything. A changed
  date or title is asked about again, a changed text isn't. The page `gdquiet/terms.html` shows the same file:
  its `readTerms()` and `parse_terms()` must read it the same way. What GD Quiet sends online goes on the
  website's privacy page: the Setup's terms call that page the complete list, so keep it complete.
  The page shows the Setup's own terms from `gdquiet/setup-terms.txt`, a copy of `installer/TERMS.txt`.
- No links to the GitHub repo where players look: not on the website, in the app, in Discord posts or in what the server
  answers a browser (`webRelease`, `passOn` in `cloudflare/src/index.js`). Downloads go through
  `gdquiet-api.plugtopower.com/dl/`, never a redirect. Launchers and apps that are out still need the original
  links in `/v1/releases`, so what's asked without a browser keeps them.
- Going back a version: when a release has a major bug, the creator approves an older one in Creator tools > Going back a
  version (`cloudflare/src/go_back.js`, table `go_back`, `/v1/admin/go-back` with the admin key). It never moves anyone:
  players on the broken version get a banner and a button in Settings. Meanwhile the server stops offering the broken
  version (`offered`), or going back would update right back to it; Creator tools also marks it as a pre-release on GitHub
  (`mark_on_github`, with `gh` on the creator's PC), which is what's asked while the server is down: on the server, a
  held back version (`isHeld`) still counts as a version. A newer fix goes out as usual. Never approve one
  yourself: that's the creator's to do.
- Shortcuts: "P-C" means commit and push the changes. "PCR" means commit,
  push, and make a new release the same way as previous releases.
- Stable and add-ons: there is no beta channel any more. GD Quiet is the stable app,
  and extra features come as ADD-ONS, each its own download and its own release,
  picked by players on the Add-ons tab (a stable sidebar tab that lists them like
  Apps to mute lists apps: install, update, remove). Each installed add-on gets its
  own sub-tab under Add-ons. Right now (27): breaks, callouts, daily, dimmer, focus, headphones, inputs, levelinfo, lights, mic, milestones, mini, nextlevel, notes, performance, phone, race, recordcheck, reel, rumble, savebackup, shots, streamtext, tracker, twitch, voice, warmup.
  Each add-on is a folder `addons/<id>/` (`addon.json` with its id, name,
  description, version, tab and icon; its own code in `app/`, page parts in `ui/`,
  translations in `ui/i18n/`). `"beta": true` in its `addon.json` makes it a beta
  add-on: marked Beta, and only listed for players who turned on "Beta add-ons" above
  the list (after agreeing to its warning); one already installed always shows and
  updates. Every new add-on starts as beta, and only stops being beta once it has
  actually been tested on a real PC (or has been out a while without problems):
  untested code is never rated above 6 out of 10 for confidence, and anything rated 6
  or below stays beta. It only adds its own files and plugs into hooks every
  stable version has (`app/addons.py`); add-on code never goes in `app/`, and an
  add-on never reuses another one's module names. What all add-ons share (the
  Add-ons tab, `app/addon_kit.py`, the `.ad-*` styles and `addonRow`/`addonText`/
  `addonLoop` in `app-addons.js`) is stable. One branch, `main`, holds everything.
  An add-on works on every stable version with the same hooks, and GD Quiet keeps
  the installed ones up to date on its own. So a stable release goes out on its own
  (`python scripts/release.py stable X.Y.Z`), and an add-on is only released when it
  changes: bump the version in its `addon.json`, then
  `python scripts/release.py addon <id> A.B.C` (tagged `vA.B.C-<id>`; several:
  `addon lights 1.0.1 addon mic 1.0.2`; every add-on whose version isn't released
  yet: `addon all`; with a stable: `stable X.Y.Z addon all`, stable first). Each
  stable build checks the newest of every add-on still loads on it. If the hooks
  themselves change (bump `HOOKS` in `app/addons.py` and `ADDON_HOOKS` in
  `app/beta_overlay.py`), bump every add-on's version and `hooks`, and release them
  all right after that stable (`addon all`).

## Discord bot and server

- The GD Quiet bot runs inside the online helper's Worker (`cloudflare/src/bot.js`), the
  way the school status bot does it: Discord sends slash commands to
  `https://gdquiet-api.plugtopower.com/v1/discord/interactions`, signed and checked
  against the app's public key (app id and public key are in `cloudflare/wrangler.toml`).
- Secrets, on Cloudflare and GitHub: `DISCORD_BOT_TOKEN`, `DISCORD_CLIENT_ID`,
  `DISCORD_CLIENT_SECRET`, `STATUS_HOOK_SECRET` (also in the Apps Script's Script Properties;
  a copy is in `%USERPROFILE%\.gdquiet-status-hook-secret`). Never put them in the repo, a commit, a log or a message.
- Commands (`cloudflare/scripts/commands_schema.json`, registered by
  `.github/workflows/register_commands.yml` when they change, or
  `node cloudflare/scripts/register_commands.mjs`): `/status`, `/latest`, `/addons`,
  `/mystats`, `/level`, `/leaderboard`, `/profile`, `/race`, `/challenge`, `/friend`, `/message`, `/compare`, `/goal`, `/remind`, and `/setup` (Manage Server) with `status_channel`,
  `releases_channel`, `addons_channel`, `applications_channel`, `releases_role`,
  `status_role`, `addons_role`.
- It posts on its own, so there's nothing extra to do:
  - status channel: one status message edited in place (the only thing that stays there),
    and a message per open incident with a reply for each update. A new incident pings its
    severity's alert role (the /setup status_role too, if one is set: none is now). An update that
    makes it worse pings the worse one's role, once (table `bot_incident_pings`). Once an incident is resolved its message and replies are deleted (table
    `bot_incident_msgs`), and other old bot posts there are tidied away; the status message's
    "Previous status" button shows the clicker (only them) the latest resolved incidents, from
    Instatus. Incidents
    posted through `/v1/admin/instatus/incident` (the status page rules above) go out
    right away. Anything set on Instatus directly is caught by a Google Apps Script,
    `gas/status-watcher.js` (pasted into script.google.com, runs every minute): it
    fingerprints the status page's public `summary.json` and `v2/components.json` and
    calls `POST /v1/bot/status-hook` (Bearer `STATUS_HOOK_SECRET`) when they change. The
    Worker's own cron (every 5 minutes, `src/notify.js`) only wraps up ended races and challenges
    and sends the DMs players asked for (help answers, the weekly challenge's end, new versions,
    news; table `dm_more`), and looks at the status page again while an incident is open or only just changed
    (`recheckStatus`): the other status checks stay with the Apps Script. The status message shows the status page's parts merged with
    the `/admin` flags (the worse of the two wins).
  - releases channel: each new GD Quiet version, saying which of three kinds it is by which number changed
    against the version before it, and pinging only that kind's role (`src/update_roles.js`): Major Updates
    (9.0.0), Medium Updates (8.9.0), Small Updates (8.8.6). Under it an Update roles button, where members pick
    theirs. A version that's another kind than its number says (8.9.0: small, it only follows 8.8.9) goes in `SAID`
    there, pushed before it's released. (The /setup releases_role is one role for every version instead of the three: none is set now.)
    "Additional information" is at the bottom (from its GitHub release: `addinfo.md` and `MORE_INFO`, above); add-on
    releases channel: each new add-on version (pings the add-on role). Both come from
    the release workflow's push, each version once (`bot_announced`).
- The server: categories start here (welcome, rules, download, faq), updates (status,
  releases, add-on-releases, announcements), community, support (help, bug-reports,
  suggestions, add-ons), beta (Beta Tester and Staff only), staff (Staff only), voice
  (General, playing-gd, afk). In start here and updates only Staff, the developer and
  the bot can post. Roles, top to bottom: Developer, the bot, Staff, Beta Tester, the
  demon flair roles (Extreme to Easy Demon), Streamer, Content Creator, Level Creator,
  Beta Interested, GD Quiet User, New to GD Quiet, Classic, Platformer, Español,
  Português, then the ping roles Major Updates, Medium Updates and Small Updates (new versions, by which number
  changed: made by the bot, table `bot_update_roles`; they replaced the single Updates role) and Add-on Updates
  (add-on versions), and the bot's own alert roles by Instatus severity, which replaced the single Status Alerts role:
  Outage, Partial Outage, Slowdown and Maintenance Alerts (made by the bot, table `bot_status_roles`;
  members pick theirs with the status message's Alert roles button). The server's onboarding questions hand most of them
  out; Beta Tester is given through an application (#apply, below). "New to GD Quiet" is taken off 14 days after
  joining: the Apps Script calls `POST /v1/bot/daily-hook` (same secret) once a day.
- Community is on. help, bug-reports and suggestions are forum channels (with tags);
  releases, add-on-releases and announcements are announcement channels. Discord's
  Community updates go to #mod-log, AutoMod alerts too (Staff and Developer exempt;
  a rule blocks invite and scam links). Verification is Medium. The permanent invite
  is https://discord.gg/r9Rn27mSWa; the website and README use their own,
  https://discord.gg/ZbeF56aUQJ (so joins from the site can be counted). The server widget is on
  (the website shows how many are online).
- Applications (`cloudflare/src/applications.js`): the applications category has #apply (a
  permanent message with "Apply for Staff" and "Apply for Beta Tester" buttons; only Staff
  post there) and #applications (only Staff see it). A button opens a form in Discord; what's
  sent is posted in #applications with Approve and Deny. Anyone can apply for Staff, but only
  an Administrator can decide those; Beta Tester needs the Beta Interested role, and Staff
  decide. Approving gives the role; the applicant gets a DM. One open application per person
  per kind, 7 days after a denial. Table `bot_applications`; `/setup applications_channel`.
- The website (plugtopower.com/gdquiet, its own repo) lists the add-ons live from
  `GET /v1/addons`. GitHub marks add-on releases as pre-releases: the bot and `/v1/addons`
  count them anyway (GD Quiet's own pre-releases aren't announced).
- The app and the server together: someone with Staff (or Developer) in the server is staff
  in the app (`cloudflare/src/staff.js`: the app's Supabase sign-in token -> Discord account ->
  its roles; confidence votes 1 each, a "You're staff" banner). `cloudflare/src/community.js`
  and `app/app_community.py`: Beta Testers' "works on my PC" (#beta-feedback; enough of them
  tick an add-on's Tested step), #announcements as news in Recent notifications, levels beaten
  shared in #completions (opt-in), bug reports in the staff #bug-inbox with Fixed / Need more
  info / Can't reproduce (the player sees the answer in the app, and by DM if signed in; resolved, Fixed or
  Can't reproduce, in the app or in Discord: its posts there and the developer's webhook copy are deleted, table
  `bug_posts`, and it's posted again if the player answers back), and
  `/mystats`, `/level`, `/leaderboard` from synced levels. The bot reads Supabase only through
  two functions that need `BOT_DATA_SECRET` (`cloudflare/supabase_bot.sql`; Cloudflare secret,
  its hash in Supabase). The leaderboard is opt-in (account metadata `gdquiet_leaderboard`).
- Linked further (`cloudflare/src/link.js`, `challenge.js`, `/race` in `races.js`; the app's
  `app/app_discord_link.py` and `app/ui/app-community.js`): signed in and in the server, the bot gives
  "GD Quiet User" (taken back at sign-out, `/v1/discord/unlink`); opt-in, the demon flair role of the
  hardest demon beaten in GD Quiet (flair from the player's own levels, never a verified record); opt-in
  DMs (an installed add-on's new version, a race's results). The Report a bug page has Ask for help (a
  thread in the #help forum, answers shown in the app with a notification, answering back from the app)
  and Suggest something (#suggestions, with its tags); 3 questions and 5 suggestions a day each. `/profile`
  (others' only if they're on the leaderboard: `gdquiet_bot_levels` returns `leaderboard`), `/race` (a race
  with a Join button, its message showing the standings, the final standings when it ends), `/challenge
  start|show` (Staff start a weekly challenge in a channel; the Overview shows it; with "Weekly challenge"
  on, the app sends the best % and attempts since it started). Ended races and challenges are wrapped up
  on the next request or by the daily hook (no cron). Tables `discord_links`, `help_threads`, `bot_posts`,
  `race_posts`, `challenges`, `challenge_entries`. Tested by `tests/worker_link.mjs` and
  `tests/test_discord_link.py`.
- Friends (`cloudflare/src/friends.js`; `/goal`, `/remind` and `/compare` in `src/pocket.js`): `/friend` asks someone in the
  server (a DM with buttons, and in the app), `/message` asks whether to DM a friend or show it in their GD Quiet: only between friends,
  no links, reportable. One inbox (`app_inbox`) for messages, goals and reminders, picked up by `app/app_friends.py`
  (Settings > Friends, `app/ui/app-friends.js`) or the Watcher. Messages show with `tell_player(..., calm=True, overlay=False)`:
  never far into a level, never on the OBS overlay. They're there in about a second: GD Quiet and the Watcher each keep one
  WebSocket open (`app/live_line.py`) to the player's own Durable Object (`InboxLine`, `cloudflare/src/line.js`), which only ever
  says "new" and keeps nothing; the message itself is asked for with `/v1/inbox` as always (without a line: every minute or five).
  So the Worker's main file is `src/worker.js` (everything a main file exports must be a handler or a class), not `src/index.js`. Tables `friends`, `friend_blocks`, `app_inbox`, `inbox_seen`, `inbox_keys`.
  All of it is in the inbox: the envelope in the title bar (`app/ui/app-inbox.js`, `get_inbox`; `friend_inbox` in the settings, the last
  30 with their `kind`, never sent anywhere or handed to the page with the settings). Something new that comes from Discord goes in it too.
  Tested by `tests/worker_friends.mjs`, `tests/test_live_line.py`, `tests/test_friends.py` and `tests/page/inbox.mjs`.
- Changing the bot: test with `tests/worker_bot.mjs`, `worker_update_roles.mjs`, `worker_applications.mjs`,
  `worker_staff.mjs` and `worker_community.mjs` (a fake Discord). Pushing a change to `cloudflare/` on main deploys
  it: `.github/workflows/deploy_server.yml` runs every `worker_*.mjs`, applies `schema.sql` and
  runs `wrangler deploy` (secrets `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`; without the
  token it skips, and `npx wrangler deploy` from `cloudflare/` still works). New tables go in
  `schema.sql` (always `CREATE ... IF NOT EXISTS`: it's applied on every deploy); a new column
  on an existing table also needs an `ALTER TABLE` on the live database, by hand.
- Never post test messages in the real server.
- The app's Staff tab (`app/app_staff.py`, `app/ui/app-staff.js`) shows by the role in the GD Quiet
  Discord, never by a setting (the old right-click "developer settings" is gone): Staff see the Staff
  home and Bugs (every bug report staff may read, per the terms: title, what happened, steps, how often,
  version; answered with Fixed / Need more info / Can't reproduce, same as #bug-inbox:
  `/v1/staff/bugs`, `src/community.js answerBug`; the player can answer back from Report a bug, and
  the report is open again: table `bug_messages`), Applications (as #applications: `/v1/staff/applications`)
  and Beta testing; the Developer role sees Developer too; an Administrator of the server (or its owner)
  sees the Status page (the status page's incidents and flags: the `/v1/admin/instatus*` and
  `/v1/admin/status` endpoints take that sign-in, never a role's name, which anyone who manages roles
  could make); the creator's account sees Creator tools as well. A higher role shows the lower ones'
  parts. Right-click Inspect is read at start, so it's kept for the account the Developer role was last seen on (`dev_role_for`). `/challenge queue` lines up the next challenges (table `challenge_queue`):
  one starts by itself when the running one ends, by a guarded insert so it's only ever one.
- The Staff console (Staff > Staff console: the Developer role and the creator's account; `app/app_staff_console.py`) is a
  command prompt inside the running app. For the owner (the admin key file is on this PC) it has no limits, and never gets
  any: a line is one of GD Quiet's commands or goes to the real cmd.exe (`Shell` in `app/staff_shell.py`), and `|`, `>` and
  `&&` go between the two. Everyone else has barriers (`Guarded` there): no `py`, `js`, `api` or `restart`, a y/n before a
  command changes something, and from Windows only looking, in GD Quiet's own folders, never cmd.exe. A command is one
  function in `app/staff_commands.py` (`@command`); nothing else lists them. `server` sends anything to the online helper and
  runs its jobs (`cloudflare/src/console.js`: a new `/v1/admin` endpoint goes in `ENDPOINTS` there, a job in `JOBS`).
  `test <feature or tab> [rounds]` goes at one thing for longer than the tests before a release do: its tab in the running
  app (`app/staff_checks.py`), then its own tests, each round in another order (`python scripts/test_feature.py <feature>`
  does that part anywhere). `staffconsole.md` is the developer's guide to it: keep it complete (a test checks that every
  command is in it). English only, and never in the website's docs.
- The Console (Settings > Console, off until it's turned on; `app/app_console.py`) is for every player. It does only what
  `COMMANDS` and `SETTINGS` there list: it never runs code, never shows a key, a sign-in or where files are, and never
  changes what has terms to agree to first or what's sent online. `front` and `motion` have no switch anywhere
  else (`preload` has its own page, Settings > Preloading). Its texts are translated; the Staff console is English only. Both use the same page part, `app/ui/app-console.js`.
- Supporters: boosting the GD Quiet Discord (Discord's `premium_since`), a "Supporter" role, or the
  team's roles (Developer, Staff, Beta Tester, never marked gifted) gives the perks. Roles that give perks
  go by ID, never name (`TEAM_ROLE_IDS` / `SUPPORTER_ROLE_IDS` in wrangler.toml; `GET /v1/admin/roles`
  lists the IDs with the admin key) in `cloudflare/src/staff.js` (`PERKS`, in `/v1/staff/me`). A perk only
  ever adds something: nothing that existed before is taken away from anyone who doesn't support. Right
  now the perks are online save copies (`online_saves`: the Save backup add-on, `src/saves.js`, files
  in R2 under `saves/`, the newest 10 a player within 150 MB in all, the Geometry Dash login taken out before sending),
  `history` (levels once a day, the last 14, and settings when they change, the last 10: `src/history.js`,
  R2 under `history/`; going back to levels only brings back missing ones), `accent` (the app's own
  accent colour), `overlay_styles` (the OBS overlay's Glass, Neon and Minimal looks), `profile_color`
  (the `/profile` card's colour, table `profile_prefs`), `big_races` (Friend races of 20, and 10 at once),
  `save_insights` (the Save backup add-on's What's in your save and Clean up),
  the Booster theme (Settings > Look; Dark for anyone not boosting), a Booster badge by the name in the
  sidebar, and a Booster mark on `/leaderboard` and `/profile`. Perks can also be given without
  boosting (`POST /v1/admin/perks` with the admin key; table `perk_grants`): those members get a banner
  and a Selected tag. Never write a member's name into the repo, a commit or notes.
  Settings > Boost perks (`#boost-table` in `app/ui/index.html`) shows all of them next to what everyone has:
  a new perk, or another number on the server, gets its row there (`tests/test_boost_perks.py` compares them).
  Its first part says what stays free: nothing there ever moves to the extras.
