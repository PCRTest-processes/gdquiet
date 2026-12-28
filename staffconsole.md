# The Staff console

Staff > Staff console in GD Quiet. It works like a Windows Command Prompt that also knows GD Quiet.
Type a line, press Enter. `help` lists GD Quiet's own commands, `help cfg` explains one.

## The keys

| Key | What it does |
| --- | --- |
| Enter | runs the line |
| Tab | finishes a command, or goes through the files that fit (again: the next one, Shift+Tab: back) |
| Up, Down | what you typed before |
| Ctrl+C | stops what's running (with text selected it copies) |
| Ctrl+L, `clear` or `cls` | empties the console |
| Shift+Enter | another line in the same box (for `py`) |
| `exit` | starts over, back in the first folder |

While something runs, what you type goes to it. `^Z` and Enter tells it that's all.

## Who can do what

- **You, on your own PC** (the admin key file is there): no limits. All of the below, and anything a Command Prompt runs.
- **Anyone else with the Developer role**: GD Quiet's commands without `py`, `js`, `api` and `restart`. It asks y/n before
  the ones that change something. From Windows only looking: `dir`, `cd`, `type` in GD Quiet's own folders (logs and text files),
  `ipconfig`, `tasklist`, `systeminfo`, `hostname`, `whoami`, `ping`, `tracert`, `nslookup`. No files written, no other programs.

## Windows

Everything works as in a Command Prompt, and it remembers the folder and the variables:

```
cd Documents\GitHub\gdquiet
git status
dir /s *.log > list.txt
powershell -c "Get-Date"
ping google.com
notepad list.txt
```

What doesn't: programs that draw the whole window themselves (vim, full-screen menus). `start cmd` opens a real window for those.
For Python or Node line by line it's `python -i` and `node -i` (the -i makes them answer each line).

GD Quiet's commands and Windows' go together, GD Quiet's first:

```
log 500 | findstr ERROR
errors 100 > errors.txt
diag | clip
cfg theme && echo done
```

Two have the same name as something of Windows': `ping` alone or with a number asks GD Quiet's server (with an address it's Windows' own),
and `py` is Python inside GD Quiet (`python` or `py.exe` is the one on your PC).

## GD Quiet, right now

| Type | You get |
| --- | --- |
| `status` | the short version: watching, muted, the %, the level |
| `reading`, `level`, `mutes` | the last reading; the level; why it muted |
| `perf`, `uptime`, `version`, `gc`, `threads` | how it's running; memory freed |
| `levels`, `levels blood` | your levels, or only those with that text |
| `goals`, `heart`, `obs`, `discord`, `remote`, `audio`, `apps`, `memory` | each of those parts |
| `watch on`, `watch off`, `mute`, `unmute`, `pct 60` | does it |
| `rules`, `rules run My rule`, `profiles`, `profiles use Stream` | lists them, or uses one |

## Settings and files

| Type | You get |
| --- | --- |
| `cfg` | every setting (secrets hidden) |
| `cfg theme` | one of them (a secret too, when you ask for it by its name on your PC) |
| `cfg theme = light` | sets it, checked like the page does |
| `search obs` | settings with that text in their name or value |
| `state`, `state cfg.theme`, `state remote` | what the page knows, or one part of it |
| `theme dark`, `lang es` | the look, the language |
| `paths`, `open log`, `open data` | where things are; opens them |
| `snapshot`, `snapshots` | saves a daily snapshot now; the ones there are |

## When something's wrong

| Type | You get |
| --- | --- |
| `errors`, `errors 100` | the warnings and errors in the log |
| `log 200`, `log 200 heart` | the end of the log, or only the lines with that text |
| `diag` | the diagnostic info |
| `notifications` | the last ones, and why some were held back |
| `alert Hello`, `notify`, `sound best` | shows or plays one |
| `timeit state` | runs a command and says how long it took |
| `addons`, `packs`, `check` | the add-ons and update packs; looks for updates |
| `addon tracker get_tracker` | calls one of an add-on's own methods |
| `reload`, `restart` | the page again; GD Quiet again |

## Testing one feature: `test`

The tests before a release run everything once. This takes one thing and goes at it for longer:

```
test                what there is to test
test heart          the Heart rate tab and everything about it, 3 rounds
test levels 10      10 rounds: longer, and it finds more of what only fails sometimes
test tracker        an add-on
test bot            the Discord bot (its tests only: it isn't in the app)
```

It does four things, and says what it found:

1. opens the tab again and again: how long that takes, texts that say "undefined", things sticking out, buttons without a name, errors in the page
2. asks for everything the page asks about it, many times: errors, and how long it takes
3. looks at what that left behind: warnings in the log, memory, threads
4. runs that feature's own tests from the code on your PC, each round in another order

You see tabs opening while it does the first part. It never changes a setting, and it won't run while you're in a level. A small bar at the bottom says which part it's at, with a Stop button: that or Ctrl+C stops it.
A line that says `SOMETIMES: 1 of 5 times` is a test that isn't reliable; the seed it gives runs the same order again.

The last part works without GD Quiet open too, from any prompt in the code's folder:

```
python scripts/test_feature.py heart --rounds 5
python scripts/test_feature.py heart --files          only says which tests it would run
python scripts/test_feature.py heart --seed 1234 --rounds 1
```

It finds the code where GitHub Desktop puts it. Somewhere else: `cd` to it first, or `set GDQUIET_REPO=C:\where\it\is`.

## The server: `server`

| Type | You get |
| --- | --- |
| `server`, `ping` | is it up, how fast |
| `server list` | everything it takes, from the server itself |
| `server admin/status` | asks for something (`admin/status` is `/v1/admin/status`) |
| `server admin/status {"component": "website", "status": "working"}` | with something in { } after it, it's sent |
| `server admin/go-back` | the version players can go back to, if one is approved (easier: Creator tools > Going back a version) |
| `server delete some/path` | another method: get, post, put or delete first |
| `server run status` | brings the #status channel up to date now |
| `server run cron` | what it does every 5 minutes, now |
| `server run new-members` | takes "New to GD Quiet" off members who joined long enough ago |
| `server run tables` | how many rows each table of the database has |

Careful: `server` is the real one. An incident you post is on the status page and in Discord for everyone.

The database itself, with SQL, in the code's folder (Cloudflare's own tool, signed in as you):

```
cd cloudflare
npx wrangler d1 execute DB --remote --command "SELECT COUNT(*) FROM bug_reports"
npx wrangler tail
```

Your own sign-in: `staff`, `perks`, `account`, `sync`, `challenge`, `history`.

## Anything else: `py`, `js`, `api` (only on your PC)

```
py app.current_want_mute              any Python, inside GD Quiet: app, cfg, config, log, json, time are there
py x = 5                              it's remembered for the next one
js document.title                     JavaScript in the page
js showPage("heart")
api get_goals                         one of the page's methods
get_goals                             its name alone does the same
test_notification                     one that does something says what it did (or that it said nothing)
get_goals | findstr name
```

## Adding a command

One function in `app/staff_commands.py`, and that's all: `help`, the list beside the console, what it offers as you type and the limits
come from it.

```python
@command("Debugging", ("hello [name]",), "says hello")
def _hello(app: Any, rest: str) -> str:
    return f"Hello {rest or 'you'}"
```

`full=True`: only on your PC. `asks=...`: what others are asked first. `raw=True`: the rest of the line is all its own, `|` and `>` too.
A job for `server run`: one line in `JOBS` in `cloudflare/src/console.js` (it's there once that's pushed). A test checks that this file
has every command in it.
