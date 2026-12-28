# gdquiet-api (Cloudflare Worker)

GD Quiet's online helper, live at https://gdquiet-api.plugtopower.com

| Route | What it does |
|---|---|
| `GET /v1/releases`, `GET /v1/releases/latest` | GitHub's release info, cached, each app file with a `mirror_url` |
| `GET /dl/<tag>/<file>` | `GDQuiet-App.zip` / `GDQuiet-Setup.exe` from R2 (redirects to GitHub if R2 doesn't have it yet) |
| `GET /admin` | the developer dashboard: opt-in lag stats and reports (asks for `ADMIN_KEY`) |
| `GET /health` | for Instatus: `200` when the database, R2 and the release list all work, else `503` |
| `POST /v1/report` | crash reports, and "Send report" in older versions; 5 an hour per address |
| `POST /v1/bug`, `PUT /v1/bug/<id>/file/<n>`, `POST /v1/bug/<id>/done` | "Report a bug" in the app's Settings: the report (same 5-an-hour limit), up to 4 screenshots streamed into R2 with the token the first call gave, then "done", which posts it to Discord |
| `GET /v1/addons/confidence` | the staff's confidence in each beta add-on (the Add-ons tab shows it; 3 needed) |
| `POST /v1/races`, `/v1/races/join`, `/leave`, `/sync` | friend races (the Friend race add-on, `src/races.js`): needs the app's Discord sign-in; tables `races`, `race_members`, `race_posts` (a race started with `/race`) |
| `POST /v1/discord/link`, `/v1/discord/unlink` | roles from GD Quiet (GD Quiet User, the opt-in demon flair role) and the opt-in DMs (`src/link.js`): the app's Discord sign-in; table `discord_links` |
| `GET`/`POST /v1/help`, `POST /v1/help/<thread>/reply`, `GET`/`POST /v1/suggest` | Ask for help (#help forum threads) and Suggest something (#suggestions) from the app (`src/link.js`); tables `help_threads`, `bot_posts` |
| `GET /v1/challenge`, `POST /v1/challenge/best` | the weekly challenge (`src/challenge.js`, started with `/challenge start`); tables `challenges`, `challenge_entries` |
| `POST /v1/admin/addons/confidence` | give or take back confidence in an add-on (needs `ADMIN_KEY`; the owner counts as 3 staff) |
| `POST /v1/admin/releases`, `PUT /v1/admin/file/<sha256>` | used by the release workflow (needs `PUBLISH_KEY`) |

The app and launcher always fall back to GitHub and check every download
against GitHub's SHA-256, so the Worker being down only makes things a little slower.

Resources: D1 database `gdquiet` (reports), R2 bucket `gdquiet-files`.
Secrets: `REPORT_SALT`, `ADMIN_KEY` (the dashboard's key), `PUBLISH_KEY` (the same value is the repo secret `GDQUIET_API_KEY`),
`BUG_WEBHOOK_URL` (optional: a Discord webhook; each bug report is posted there with its screenshots and diagnostics,
and a link to it on `/admin`. Without it, bug reports are only on `/admin`).

## Bug reports to Discord
1. In your Discord server: a private channel → Edit Channel → Integrations → Webhooks → New Webhook → Copy Webhook URL.
2. `npx wrangler secret put BUG_WEBHOOK_URL` and paste it.

Once a report is answered Fixed or Can't reproduce, its post there is deleted, and so are its posts in the staff's
#bug-inbox (`src/community.js`, table `bug_posts`; the cron tries again when Discord doesn't answer). It stays on
`/admin` and in GD Quiet's Staff > Bugs.

## After changing schema.sql
```
npx wrangler d1 execute gdquiet --remote --file schema.sql
```
(Every table is `CREATE TABLE IF NOT EXISTS`: safe to run again. Do it before deploying a Worker that uses a new table.)

## Deploy
```
cd cloudflare
npx wrangler deploy
```

## Read reports
```
npx wrangler d1 execute gdquiet --remote --command "SELECT substr(id,1,8) AS id, datetime(created_at,'unixepoch') AS at, kind, app_version, note FROM reports ORDER BY created_at DESC LIMIT 20"
npx wrangler d1 execute gdquiet --remote --command "SELECT report FROM reports WHERE id LIKE '<id>%'"
```
Or in the Cloudflare dashboard: Storage & Databases → D1 → gdquiet → Console.

## Discord bot

The GD Quiet bot lives in this Worker too (`src/bot.js`), the way the school status bot
does it: Discord sends slash commands to `POST /v1/discord/interactions` (checked
against the app's public key in `wrangler.toml`), so there's nothing else to keep running.

- Commands: `/status`, `/latest`, `/addons`, and `/setup` (Manage Server) to pick the
  status channel, the releases channel and a role to ping for new versions.
- Status channel: one status message (the status page's parts merged with the `/admin`
  flags), edited whenever something changes, and a message per incident, edited as it
  changes, with a reply for each new status. `/admin` changes go out right away; changes
  made on Instatus directly come from the Google Apps Script `gas/status-watcher.js`
  (every minute), which calls `POST /v1/bot/status-hook` (Bearer `STATUS_HOOK_SECRET`).
  The Worker's cron looks again every 5 minutes while an incident is open or only just changed.
- Releases channel: each new GD Quiet and add-on version, once, when the release workflow
  pushes the release list. Releases from before `/setup` aren't posted.
- Secrets: `DISCORD_BOT_TOKEN` (posting; nothing is posted without it), `STATUS_HOOK_SECRET`, and
  `DISCORD_CLIENT_ID` / `DISCORD_CLIENT_SECRET`. Tables: `bot_guilds`, `bot_incidents`,
  `bot_announced` (in `schema.sql`).
- Applications (`src/applications.js`): buttons on a permanent message open a form (Staff,
  or Beta Tester for members with Beta Interested); answers go to the applications channel
  with Approve and Deny (staff ones only an Administrator decides). Table `bot_applications`.
- Commands are registered from `scripts/commands_schema.json` by
  `.github/workflows/register_commands.yml` when they change (or
  `node cloudflare/scripts/register_commands.mjs`), with the bot token or the client secret.
- In the Developer Portal, General Information > Interactions Endpoint URL is
  `https://gdquiet-api.plugtopower.com/v1/discord/interactions`.
