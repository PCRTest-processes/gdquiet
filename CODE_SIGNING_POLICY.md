# Code signing policy

**GD Quiet releases are not code-signed yet.** Windows may show a SmartScreen
warning ("Windows protected your PC") the first time you run the installer;
click **More info**, then **Run anyway**. Each new installer is submitted to
Microsoft for review so the warning goes away sooner.

## What would be signed

If signing is set up later, the installer, `GDQuiet-Setup.exe`, will be signed.
Since 6.0.0 it is a permanent installer that only changes when the launcher
does; app updates are downloaded by the launcher. It is built from this repository's source by the
[Build and Release](.github/workflows/release.yml) GitHub Actions workflow when
a version tag is pushed. Nothing built outside that workflow would be signed.

## Team roles

GD Quiet is maintained by a single developer, who holds every role:

| Role | Members |
|---|---|
| Committers and reviewers | GD Quiet's developer (this repository's owner) |
| Approvers | GD Quiet's developer (this repository's owner) |

If signing is set up, every signing request will be approved manually before
the release is published. All team members use multi-factor authentication for
GitHub.

## Privacy policy

GD Quiet does not collect analytics, and nothing is sent in the background about
how you use it unless you turn on "Share lag stats" or "Send crash reports" (below; both off by default). Gameplay video, screenshots, OCR text and
audio never leave your PC (OBS clips are saved and cut on your PC too), unless you turn on
"Post clips in Discord" (below; off by default). The
program only contacts other networked systems in these cases:

- **Update checks:** when you open GD Quiet, its launcher asks GD Quiet's
  update server whether a newer version exists and, if so, downloads it before
  starting. The update server is a small service run by GD Quiet's developer on
  Cloudflare (`gdquiet-api.plugtopower.com`): it serves copies of
  this project's GitHub release information and files from Cloudflare R2. If it
  can't answer, GD Quiet asks the GitHub Releases API instead. Every download
  is checked against the SHA-256 that GitHub published for the file. These
  requests contain only the GD Quiet version; like any website, Cloudflare and
  GitHub see your IP address. GD Quiet's update server doesn't store anything
  about these requests. Automatic checks can be turned off in Settings; updates
  then only install when you choose to.
- **Known problems:** every 5 minutes while it's open, GD Quiet asks the same
  Cloudflare service whether anything in GD Quiet is broken for everyone right
  now (the parts flagged by the developer, and the open incidents on GD Quiet's
  status page, which the service reads for it), to show a note at the top. The
  request contains only the GD Quiet version. It can be turned off in Settings
  ("Show known problems").
- **Report a bug (Settings, only when you click "Send bug report"):** sends
  what you type (what went wrong, what happened, how to make it happen, how
  often, and, only if you fill it in, how to reach you), any screenshots you
  add, and, unless you turn "Attach diagnostics" off, the same text as "Copy
  diagnostics" (GD Quiet's settings, your saved levels, Windows version and
  recent events, with folder paths, your Discord name, email addresses and
  device names removed; "See what's sent" shows it first) to GD Quiet's
  developer through the same Cloudflare service. Screenshots are sent as they
  are, and kept in Cloudflare R2. It's stored with the kind of problem, the GD
  Quiet version, your country (from Cloudflare) and a salted hash of your IP
  address, which is only used to stop more than 5 reports an hour; the address
  itself isn't kept. The developer is sent a copy in a private Discord channel
  of their own so they see it quickly. Only the developer can read reports. To
  have yours deleted, open an issue on GitHub with the report ID the app
  showed you.
- **Share lag stats (off until you turn it on, Settings):** every 5 minutes,
  anonymous numbers go to GD Quiet's developer through the same Cloudflare
  service: how long reading the screen or game memory took, GD Quiet's own CPU
  use, Geometry Dash's FPS (only with game memory on), how much of the time you
  were in a level, the GD Quiet version, your Windows version and CPU core count,
  and a random ID made for this PC when you turned it on (not linked to anything
  else). Your country (from Cloudflare) and a salted hash of your IP address (only
  to limit how often stats can be sent) are stored with them. Nothing about you,
  your levels or your screen. Summaries are deleted after 90 days. Turn it off to
  stop sending.
- **Send crash reports (off until you turn it on, Settings):** when GD Quiet
  crashes, or hits an error nothing in it caught, it sends what crashed and where
  in GD Quiet's code (the traceback, with folder paths, names and email addresses
  taken out) and the GD Quiet, Windows and Python versions to GD Quiet's developer
  through the same Cloudflare service. They're stored like a bug report
  (kind "crash", with your country and a salted hash of your IP address),
  at most 5 each time GD Quiet runs. No settings, levels, log or screen. Turn it
  off to stop sending.
- **Tracker (Google Sheets, off until you connect it in the Tracker tab):** when
  you click Connect Google, GD Quiet asks Google for permission to see and edit
  your Google Sheets spreadsheets (the `spreadsheets` scope). It uses that only to
  make the sheet you ask for (from the GD Quiet template) or open the one you link,
  read its rows, and write your levels' names, best %, start-position best,
  attempts and difficulty into it. GD Quiet talks to Google directly from your PC:
  nothing from your Google account or your sheets is sent to GD Quiet's developer
  or anyone else, used for ads, or used to train AI models. Google's sign-in is
  kept on your PC, encrypted to your Windows account. Disconnecting (in the
  Tracker tab) deletes it from your PC and asks Google to revoke it; you can also
  remove GD Quiet's access at myaccount.google.com/permissions. GD Quiet's use of
  information received from Google APIs adheres to the
  [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy),
  including the Limited Use requirements.
- **Heart rate (off until you accept its terms in the Heart rate tab):**
  while it's switched on, GD Quiet reads your heart rate about once a second,
  either straight from the heart-rate monitor you pick over Bluetooth (on this
  PC; nothing is sent anywhere), from the heart-rate widget link you paste
  (the kind added to OBS as a browser source: GD Quiet opens it in a hidden
  window on this PC and reads the number it shows; the link is kept encrypted
  to your Windows account, and the widget's own service and its terms apply),
  or from Pulsoid (`dev.pulsoid.net`) with your
  Pulsoid token (kept encrypted to your Windows account on this PC; Pulsoid only
  allows this on its BRO plan). Readings are stored on this PC only
  (`heart_rate.db` in GD Quiet's app data folder), with the level and % you
  were at, for 60 days; "Delete all heart-rate data on this PC" removes them.
  Nothing goes to GD Quiet's server unless you click **Save online**: that
  uploads a summary (per level: attempts, average and peak BPM, BPM at deaths,
  BPM by %, no individual readings) that anyone with its link can view, until
  you delete it from the app. A salted hash of your IP address is kept with it
  only to limit how often it can be saved. Heart rate is health data: GD Quiet
  isn't a medical device, and Pulsoid's own terms and privacy policy apply to
  your Pulsoid account.
- **Look up difficulty online (on by default, Settings):** when a level's
  difficulty isn't read from game memory, GD Quiet sends its level ID to
  Geometry Dash's own server (`www.boomlings.com`), the same request the game
  makes when you search for a level, to get its difficulty and stars. Each
  level is looked up once and kept on your PC. Nothing else is sent.
- **Discord sign-in (optional):** only if you choose "Sign in with Discord",
  it signs you in through Supabase and syncs your saved levels (names, level
  IDs, thresholds, app selections and capture settings) to your own account so
  they can be shared between your PCs. Only you can access them. Sign out to
  stop syncing.
- **OBS overlay, auto-clips and Stream Deck links (optional):** the overlay
  runs a web server on your own PC only (`127.0.0.1`), and auto-clips and the
  Rules tab's OBS actions talk to OBS on your PC only; other computers cannot
  reach either. Stream Deck links use the same server and only work with the
  random key shown on the OBS tab.
- **Discord posts from rules (optional):** only if you save a Discord webhook
  link on the Rules tab and one of your rules uses "Post in a Discord channel",
  that rule's message is sent to Discord, to the webhook's channel. Posts can't
  ping anyone. Nothing else is sent.
- **Clips in Discord (optional):** only if you turn on "Post clips in Discord" on the
  OBS tab and save a Discord webhook link on the Rules tab, each clip GD Quiet saves is
  posted to that webhook's channel (a clip over Discord's 10 MB limit is posted as a
  line saying so instead). Posts can't ping anyone, and the untouched raw footage is
  never posted. Nothing else is sent.
- **Languages (only when you pick one):** English comes with GD Quiet. Picking another
  language in Settings downloads that language's text from this project's GitHub
  repository (`raw.githubusercontent.com`), once per GD Quiet version, and keeps it on
  your PC. The request contains only the language and the GD Quiet version.
- **Server ping (optional):** only if you turn on "Ping Geometry Dash's server"
  on the Processing tab, it times a connection to `www.boomlings.com` (Geometry
  Dash's server) every 30 seconds. Nothing is sent.

The full details are in the [license and terms](installer/TERMS.txt) shown by the installer.

## License

GD Quiet is open source under the [MIT License](LICENSE).
