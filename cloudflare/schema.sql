-- GD Quiet's online helper: D1 tables. Apply with
--   npx wrangler d1 execute gdquiet --remote --file schema.sql

-- Reports players chose to send ("Send report" in Settings).
CREATE TABLE IF NOT EXISTS reports (
  id          TEXT PRIMARY KEY,
  created_at  INTEGER NOT NULL,   -- unix seconds
  kind        TEXT NOT NULL,      -- lag | crash | bug | other
  app_version TEXT NOT NULL,
  note        TEXT NOT NULL,      -- what the player typed
  report      TEXT NOT NULL,      -- the diagnostics text (paths already scrubbed by the app)
  country     TEXT NOT NULL,
  sender      TEXT NOT NULL       -- salted hash of the IP address, only for rate limiting
);
CREATE INDEX IF NOT EXISTS reports_sender ON reports (sender, created_at);
CREATE INDEX IF NOT EXISTS reports_created ON reports (created_at);

-- "Report a bug" (Settings): the extra parts of a bug report. The report itself
-- (note, diagnostics) is a row in `reports` with the same id. Screenshots go to R2
-- (reports/<id>/<n>), uploaded one by one with a token made for this report only.
CREATE TABLE IF NOT EXISTS bug_reports (
  report_id   TEXT PRIMARY KEY,   -- reports.id
  created_at  INTEGER NOT NULL,
  token_hash  TEXT NOT NULL,      -- SHA-256 of the upload token the app was given
  files       INTEGER NOT NULL,   -- how many screenshots the app said it would upload (0-4)
  notified    INTEGER NOT NULL DEFAULT 0,   -- 1 once the developer was told (Discord)
  meta        TEXT NOT NULL,      -- JSON: summary, details, steps, often, contact, diagnostics
  -- The staff's answer (src/community.js; these came later: added with ALTER TABLE on the live database)
  status        TEXT,             -- fixed | info | norepro
  reply         TEXT,
  replied_by    TEXT,
  replied_at    INTEGER,
  discord_id    TEXT,             -- the player's Discord account, when they were signed in (for a DM)
  inbox_message TEXT              -- its message in the staff inbox channel
);
CREATE INDEX IF NOT EXISTS bug_reports_created ON bug_reports (created_at);

CREATE TABLE IF NOT EXISTS report_files (
  report_id   TEXT NOT NULL,      -- reports.id
  n           INTEGER NOT NULL,   -- 0-3
  type        TEXT NOT NULL,      -- image/png | image/jpeg | image/webp | image/gif
  bytes       INTEGER NOT NULL,
  created_at  INTEGER NOT NULL,
  PRIMARY KEY (report_id, n)
);

-- The release list the app and launcher read (one row), pushed by the release
-- workflows. GitHub rate-limits Cloudflare's addresses, so it's kept here.
CREATE TABLE IF NOT EXISTS release_cache (
  id      INTEGER PRIMARY KEY CHECK (id = 1),
  at      INTEGER NOT NULL,   -- unix seconds
  pushed  INTEGER NOT NULL,   -- 1: pushed by a workflow, 0: fetched from GitHub
  body    TEXT NOT NULL       -- JSON list of releases (trimmed to the fields used)
);

-- Every version's own patch notes, kept for good: GD Quiet shows the notes of every
-- version someone skipped from here, so release pages only carry their own notes.
CREATE TABLE IF NOT EXISTS release_notes (
  tag          TEXT PRIMARY KEY,   -- "v7.7.0"
  prerelease   INTEGER NOT NULL DEFAULT 0,
  published_at TEXT,
  notes        TEXT NOT NULL
);

-- Opt-in lag stats ("Share lag stats" in Settings, off by default): a summary
-- every few minutes, so lag can be measured across PCs and versions.
CREATE TABLE IF NOT EXISTS lag_stats (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at   INTEGER NOT NULL,
  install      TEXT NOT NULL,   -- random ID made by the app (not linked to anything else)
  app_version  TEXT NOT NULL,
  windows      TEXT NOT NULL,
  cpu_cores    INTEGER,
  mode         TEXT NOT NULL,   -- where the % came from: screen | memory | off
  minutes      REAL NOT NULL,   -- how long this summary covers
  in_level     REAL,            -- share of that time in a level (0-1)
  cpu_pct      REAL,            -- GD Quiet's own CPU use (% of one core)
  scan_ms_avg  REAL,            -- screen/memory read time
  scan_ms_p95  REAL,
  reads_per_s  REAL,
  fps_avg      REAL,            -- Geometry Dash's FPS in levels (with game memory on)
  fps_low      REAL,
  country      TEXT NOT NULL,
  sender       TEXT NOT NULL    -- salted IP hash, only to limit how often stats come in
);
CREATE INDEX IF NOT EXISTS lag_stats_created ON lag_stats (created_at);
CREATE INDEX IF NOT EXISTS lag_stats_install ON lag_stats (install, created_at);
CREATE INDEX IF NOT EXISTS lag_stats_sender ON lag_stats (sender, created_at);

-- Heart rate (beta) "Save online": a player's summary (per level: attempts, average
-- and peak BPM, BPM at deaths, BPM by %), only when they click Save online. Anyone
-- with the link can view it; the app keeps the key that updates or deletes it.
CREATE TABLE IF NOT EXISTS heart_saves (
  id          TEXT PRIMARY KEY,   -- in the link
  key_hash    TEXT NOT NULL,      -- SHA-256 of the key the app keeps
  created_at  INTEGER NOT NULL,
  updated_at  INTEGER NOT NULL,
  body        TEXT NOT NULL,
  sender      TEXT NOT NULL       -- salted IP hash, only to limit saves
);

-- Status switches the developer sets on /admin when something is broken (a bug
-- the server can't see itself). /health/<component> answers 503 while one is
-- set, so the status page (Instatus) shows it; /v1/status lists them.
CREATE TABLE IF NOT EXISTS status_flags (
  component   TEXT PRIMARY KEY,
  status      TEXT NOT NULL,      -- working | problems | down
  message     TEXT NOT NULL,
  updated_at  INTEGER NOT NULL
);

-- A version with a major bug held back, and the one players may go back to (src/go_back.js): one row, or none.
CREATE TABLE IF NOT EXISTS go_back (
  id          INTEGER PRIMARY KEY CHECK (id = 1),
  good        TEXT NOT NULL,      -- the version to go back to (v8.9.3)
  bad         TEXT NOT NULL,      -- the newest there was then: it and what's between them isn't offered
  message     TEXT NOT NULL,      -- what's wrong, for players
  at          INTEGER NOT NULL    -- unix seconds
);

-- Crash spikes (index.js crashSpike): who sent which crash on which version (7 days), and
-- the crashes already posted to the status page (once each per version).
CREATE TABLE IF NOT EXISTS crash_seen (signature TEXT NOT NULL, app_version TEXT NOT NULL, sender TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS crash_seen_by ON crash_seen (signature, app_version, created_at);
CREATE TABLE IF NOT EXISTS crash_alerts (signature TEXT NOT NULL, app_version TEXT NOT NULL, created_at INTEGER NOT NULL, incident_id TEXT, PRIMARY KEY (signature, app_version));

-- Staff confidence in beta add-ons (the Add-ons tab's "Staff confidence" step): one row per
-- add-on and staff member. The owner's counts as 3 (weight), a staff member's as 1.
CREATE TABLE IF NOT EXISTS addon_confidence (
  addon       TEXT NOT NULL,      -- the add-on's id
  staff       TEXT NOT NULL,      -- "owner", or "discord:<id>" for a staff member (src/staff.js)
  weight      INTEGER NOT NULL,   -- how many staff it counts as
  version     TEXT NOT NULL,      -- the add-on's version it was given for
  updated_at  INTEGER NOT NULL,   -- unix seconds
  PRIMARY KEY (addon, staff)
);

-- The Discord bot (src/bot.js). Where it posts in each server, set with /setup: the status
-- channel (with the status message it keeps editing), the releases channel, and the roles it pings.
-- (addons_channel, applications_channel, status_role and addon_role came later: on the live database they were added with ALTER TABLE.)
CREATE TABLE IF NOT EXISTS bot_guilds (
  guild_id         TEXT PRIMARY KEY,
  status_channel   TEXT,
  releases_channel TEXT,
  addons_channel   TEXT,   -- new add-on versions (none: in the releases channel)
  applications_channel TEXT,   -- Staff and Beta Tester applications go here (src/applications.js)
  ping_role        TEXT,   -- pinged for every new GD Quiet version (none: the role of its kind, bot_update_roles)
  status_role      TEXT,   -- pinged for each new incident (problems and outages)
  addon_role       TEXT,   -- pinged for new add-on versions
  live_message     TEXT,   -- the status message's id (edited in place)
  live_hash        TEXT,   -- what it shows, so it's only edited when that changes
  updated_at       INTEGER NOT NULL
);
-- Each incident it posted in a server: one message, edited as it changes (a reply per new status).
CREATE TABLE IF NOT EXISTS bot_incidents (
  guild_id    TEXT NOT NULL,
  incident_id TEXT NOT NULL,
  message_id  TEXT NOT NULL,
  status      TEXT NOT NULL,
  updated_at  INTEGER NOT NULL,
  PRIMARY KEY (guild_id, incident_id)
);
-- The update replies under each incident's message: deleted with it once the incident is resolved,
-- so the status message is the only thing that stays in the status channel.
CREATE TABLE IF NOT EXISTS bot_incident_msgs (
  guild_id    TEXT NOT NULL,
  incident_id TEXT NOT NULL,
  message_id  TEXT NOT NULL,
  PRIMARY KEY (guild_id, message_id)
);
-- The status alert roles by severity (Instatus's impact), made by the bot in each server:
-- an incident pings the one for how bad it is (src/bot.js SEVERITY_ROLES).
CREATE TABLE IF NOT EXISTS bot_status_roles (
  guild_id TEXT NOT NULL,
  impact   TEXT NOT NULL,
  role_id  TEXT NOT NULL,
  PRIMARY KEY (guild_id, impact)
);
-- The roles for each kind of new GD Quiet version (major, medium, small: which number changed), made
-- by the bot in each server without one role for every version (src/update_roles.js UPDATE_KINDS).
CREATE TABLE IF NOT EXISTS bot_update_roles (
  guild_id TEXT NOT NULL,
  kind     TEXT NOT NULL,
  role_id  TEXT NOT NULL,
  PRIMARY KEY (guild_id, kind)
);
-- The worst severity an open incident has pinged for, so an update that makes it worse pings once more.
CREATE TABLE IF NOT EXISTS bot_incident_pings (
  guild_id    TEXT NOT NULL,
  incident_id TEXT NOT NULL,
  impact      TEXT NOT NULL,
  PRIMARY KEY (guild_id, incident_id)
);
-- Releases already announced (each GD Quiet and add-on version is posted once).
CREATE TABLE IF NOT EXISTS bot_announced (
  tag          TEXT PRIMARY KEY,
  announced_at INTEGER NOT NULL
);

-- Staff and Beta Tester applications (src/applications.js): one row each, from the form to the decision.
CREATE TABLE IF NOT EXISTS bot_applications (
  id          TEXT PRIMARY KEY,
  guild_id    TEXT NOT NULL,
  user_id     TEXT NOT NULL,
  kind        TEXT NOT NULL,      -- staff | beta
  status      TEXT NOT NULL,      -- pending | approved | denied
  answers     TEXT NOT NULL,      -- JSON: the form's answers
  message_id  TEXT NOT NULL,      -- its message in the applications channel
  apply_channel TEXT,            -- where the form was opened (a private thread there if DMs are closed)
  created_at  INTEGER NOT NULL,
  decided_by  TEXT,
  decided_at  INTEGER
);
CREATE INDEX IF NOT EXISTS bot_applications_user ON bot_applications (guild_id, user_id, kind, created_at);

-- Beta Testers' results (src/community.js): one row per add-on and tester, the latest answer.
CREATE TABLE IF NOT EXISTS addon_tests (
  addon      TEXT NOT NULL,
  tester     TEXT NOT NULL,      -- Discord id
  version    TEXT NOT NULL,
  works      INTEGER NOT NULL,   -- 1 works on their PC, 0 doesn't
  note       TEXT NOT NULL,
  pc         TEXT NOT NULL,      -- JSON: windows, app (GD Quiet's version)
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (addon, tester)
);
-- Completions shared in #completions (src/community.js): once a level a day, SHARES_PER_DAY at most.
CREATE TABLE IF NOT EXISTS bot_shares (
  discord_id TEXT NOT NULL,
  level      TEXT NOT NULL,      -- the level's id, or its name
  at         INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS bot_shares_who ON bot_shares (discord_id, at);

-- Friend races (src/races.js, the Friend race add-on): who's in which, and how far each one is.
-- Removed three days after a race ends (when the next race starts).
CREATE TABLE IF NOT EXISTS races (
  code       TEXT PRIMARY KEY,   -- what friends join with
  level      TEXT NOT NULL,
  level_id   TEXT NOT NULL,      -- "" when it isn't known
  created_at INTEGER NOT NULL,
  ends_at    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS races_ends ON races (ends_at);
CREATE TABLE IF NOT EXISTS race_members (
  code        TEXT NOT NULL,
  discord_id  TEXT NOT NULL,
  name        TEXT NOT NULL,     -- shown to the others in the race
  joined_at   INTEGER NOT NULL,
  best        REAL NOT NULL DEFAULT 0,      -- from 0%, since joining
  attempts    INTEGER NOT NULL DEFAULT 0,
  finished_at INTEGER,
  PRIMARY KEY (code, discord_id)
);
CREATE INDEX IF NOT EXISTS race_members_who ON race_members (discord_id);

-- The app and the GD Quiet Discord, linked (src/link.js): what each signed-in player chose.
CREATE TABLE IF NOT EXISTS discord_links (
  discord_id  TEXT PRIMARY KEY,
  demon_role  TEXT NOT NULL DEFAULT '',   -- the demon flair role GD Quiet gave ("" none, or turned off)
  dm_addons   INTEGER NOT NULL DEFAULT 0, -- DM me when an add-on I have gets a new version
  dm_races    INTEGER NOT NULL DEFAULT 0, -- DM me the results when a race I'm in ends
  addons      TEXT NOT NULL DEFAULT '[]', -- the add-ons installed (JSON ids), for those DMs
  updated_at  INTEGER NOT NULL
);
-- Help questions asked from the app (a thread in the #help forum each).
CREATE TABLE IF NOT EXISTS help_threads (
  thread_id   TEXT PRIMARY KEY,
  discord_id  TEXT NOT NULL,
  title       TEXT NOT NULL,
  created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS help_threads_who ON help_threads (discord_id, created_at);
-- How often each player posted something from the app (help, suggestions), for the limits.
CREATE TABLE IF NOT EXISTS bot_posts (
  discord_id  TEXT NOT NULL,
  kind        TEXT NOT NULL,
  at          INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS bot_posts_who ON bot_posts (discord_id, kind, at);
-- A Friend race started with /race: its message, edited as the race goes (src/races.js). Every
-- race gets a row when it ends (finished = 1), so its results go out once.
CREATE TABLE IF NOT EXISTS race_posts (
  code        TEXT PRIMARY KEY,
  channel_id  TEXT NOT NULL DEFAULT '',
  message_id  TEXT NOT NULL DEFAULT '',
  edited_at   INTEGER NOT NULL DEFAULT 0,
  finished    INTEGER NOT NULL DEFAULT 0
);
-- The weekly challenge (src/challenge.js): a level the staff picked, and each player's best on
-- it since it started (players who turned it on in GD Quiet).
CREATE TABLE IF NOT EXISTS challenges (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  level       TEXT NOT NULL,
  level_id    TEXT NOT NULL,
  starts_at   INTEGER NOT NULL,
  ends_at     INTEGER NOT NULL,
  channel_id  TEXT NOT NULL DEFAULT '',
  message_id  TEXT NOT NULL DEFAULT '',
  edited_at   INTEGER NOT NULL DEFAULT 0,
  finished    INTEGER NOT NULL DEFAULT 0,
  created_by  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS challenges_ends ON challenges (ends_at);
CREATE TABLE IF NOT EXISTS challenge_entries (
  challenge_id INTEGER NOT NULL,
  discord_id   TEXT NOT NULL,
  name         TEXT NOT NULL,
  best         REAL NOT NULL DEFAULT 0,
  attempts     INTEGER NOT NULL DEFAULT 0,
  updated_at   INTEGER NOT NULL,
  PRIMARY KEY (challenge_id, discord_id)
);
-- Online copies of Geometry Dash save files (the Save backup add-on, src/saves.js): a perk for
-- boosting the GD Quiet Discord. The files are in R2 (saves/<discord id>/<id>.zip).
CREATE TABLE IF NOT EXISTS save_backups (
  id          TEXT PRIMARY KEY,
  discord_id  TEXT NOT NULL,
  at          INTEGER NOT NULL,
  size        INTEGER NOT NULL,
  sha256      TEXT NOT NULL,
  progress    INTEGER NOT NULL DEFAULT 0   -- the save's attempts in all (an emptier one isn't sent by itself)
);
CREATE INDEX IF NOT EXISTS save_backups_who ON save_backups (discord_id, at);
-- Help questions the player marked answered from the app ("This answered it": Solved tag, closed).
CREATE TABLE IF NOT EXISTS help_solved (
  thread_id   TEXT PRIMARY KEY,
  at          INTEGER NOT NULL
);
-- Weekly challenges waiting their turn (/challenge queue): the next starts when one ends.
CREATE TABLE IF NOT EXISTS challenge_queue (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  level       TEXT NOT NULL,
  level_id    TEXT NOT NULL,
  days        INTEGER NOT NULL,
  channel_id  TEXT NOT NULL,
  created_by  TEXT NOT NULL DEFAULT '',
  created_at  INTEGER NOT NULL
);
-- A bug report's conversation (src/community.js): the staff's answers and the player's, in order.
CREATE TABLE IF NOT EXISTS bug_messages (
  report_id   TEXT NOT NULL,
  at          INTEGER NOT NULL,
  who         TEXT NOT NULL,      -- staff | player
  status      TEXT NOT NULL DEFAULT '',   -- a staff answer's: fixed | info | norepro
  text        TEXT NOT NULL,
  by          TEXT NOT NULL DEFAULT ''    -- the staff member's Discord ID
);
CREATE INDEX IF NOT EXISTS bug_messages_report ON bug_messages (report_id, at);
-- Each bug report's posts in Discord (src/community.js): deleted once it's resolved.
CREATE TABLE IF NOT EXISTS bug_posts (
  message_id  TEXT PRIMARY KEY,
  report_id   TEXT NOT NULL,
  place       TEXT NOT NULL       -- inbox (the bot's, in the staff channel) | webhook (the developer's copy)
);
CREATE INDEX IF NOT EXISTS bug_posts_report ON bug_posts (report_id);
-- Booster perks given without boosting (src/staff.js): by the developer, through /v1/admin/perks.
CREATE TABLE IF NOT EXISTS perk_grants (
  discord_id  TEXT PRIMARY KEY,
  granted_at  INTEGER NOT NULL
);
-- Booster history (src/history.js): snapshots of a player's levels and settings, the files in R2
-- (history/<discord id>/<kind>/<id>.json).
CREATE TABLE IF NOT EXISTS history_snapshots (
  id          TEXT PRIMARY KEY,
  discord_id  TEXT NOT NULL,
  kind        TEXT NOT NULL,      -- levels | settings
  at          INTEGER NOT NULL,
  size        INTEGER NOT NULL,
  sha256      TEXT NOT NULL,
  app_version TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS history_snapshots_who ON history_snapshots (discord_id, kind, at);
-- The colour a supporter picked for their /profile card (src/link.js).
CREATE TABLE IF NOT EXISTS profile_prefs (
  discord_id  TEXT PRIMARY KEY,
  color       TEXT NOT NULL DEFAULT ''
);
-- More DMs a player asked for in GD Quiet (src/notify.js): an answer to their help question, the
-- weekly challenge's end, new GD Quiet versions, news from #announcements.
CREATE TABLE IF NOT EXISTS dm_more (
  discord_id  TEXT PRIMARY KEY,
  help        INTEGER NOT NULL DEFAULT 0,
  challenge   INTEGER NOT NULL DEFAULT 0,
  updates     INTEGER NOT NULL DEFAULT 0,
  news        INTEGER NOT NULL DEFAULT 0,
  updated_at  INTEGER NOT NULL
);
-- The newest message each help thread had at the last look (src/notify.js), for "someone answered" DMs.
CREATE TABLE IF NOT EXISTS help_seen (
  thread_id    TEXT PRIMARY KEY,
  last_message TEXT NOT NULL
);
-- Small things the bot remembers between runs (the newest #announcements post DMed, ...).
CREATE TABLE IF NOT EXISTS bot_state (
  key    TEXT PRIMARY KEY,
  value  TEXT NOT NULL
);
-- Friends (src/friends.js), one row for each two players (a is the lower ID).
CREATE TABLE IF NOT EXISTS friends (
  a         TEXT NOT NULL,
  b         TEXT NOT NULL,
  name_a    TEXT NOT NULL,
  name_b    TEXT NOT NULL,
  status    TEXT NOT NULL,        -- asked | friends | no (declined) | back (the one who asked took it back)
  asked_by  TEXT NOT NULL,
  at        INTEGER NOT NULL,     -- when that was
  PRIMARY KEY (a, b)
);
CREATE INDEX IF NOT EXISTS friends_b ON friends (b);
CREATE TABLE IF NOT EXISTS friend_blocks (
  who       TEXT NOT NULL,
  blocked   TEXT NOT NULL,
  name      TEXT NOT NULL,
  at        INTEGER NOT NULL,
  PRIMARY KEY (who, blocked)
);
-- What a player's GD Quiet picks up: friends' messages, /goal and /remind (src/friends.js, src/pocket.js).
CREATE TABLE IF NOT EXISTS app_inbox (
  id          TEXT PRIMARY KEY,
  discord_id  TEXT NOT NULL,      -- whose
  kind        TEXT NOT NULL,      -- message | goal | remind
  from_id     TEXT NOT NULL DEFAULT '',
  body        TEXT NOT NULL,      -- JSON
  at          INTEGER NOT NULL,
  done_at     INTEGER,            -- when it arrived (a message sent as a DM: right away)
  told        INTEGER NOT NULL DEFAULT 0,  -- a goal: the DM that it's reached went out; a message: it was reported
  popped      INTEGER NOT NULL DEFAULT 0   -- a message: the Watcher showed it (GD Quiet still gets it, for Last messages)
);
CREATE INDEX IF NOT EXISTS app_inbox_who ON app_inbox (discord_id, done_at);
-- When a player's GD Quiet last asked for its inbox (noted once an hour), and whether it shows messages.
CREATE TABLE IF NOT EXISTS inbox_seen (
  discord_id  TEXT PRIMARY KEY,
  at          INTEGER NOT NULL,
  popups      INTEGER NOT NULL
);
-- GD Quiet Watcher's keys, one a PC: they can only read messages and reminders. Only their hash is kept.
CREATE TABLE IF NOT EXISTS inbox_keys (
  key_hash    TEXT PRIMARY KEY,
  discord_id  TEXT NOT NULL,
  at          INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS inbox_keys_who ON inbox_keys (discord_id);
