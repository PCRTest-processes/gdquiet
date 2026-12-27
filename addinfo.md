# Additional information

What can be under "Additional information", at the bottom of a new version's post in Discord and of its page on
GitHub. Every new version is compared with the stable version before it, and the options below that fit are added.
If none fits, it says None.

- **Change what one says:** change its *Says* line.
- **Take one out:** delete it, from its heading to the next one.
- **Add one:** copy one, give it another name and a check (they're all at the bottom of this file).
- **Another order:** move them. They're in the post in the order they have here.
- **See what the next version would say:** `python scripts/addinfo.py`

For one version only, write in `MORE_INFO` in `app/updater.py`, one thing on each line:

- `Known problem: what it is` uses that option with your own words. This works with every option that has words to fill in.
- `Not: New tab, New theme` leaves those out.
- Anything else is added the way you wrote it, above the others.

## Added by themselves

### New installer
- When: the Setup was built again, because its launcher, its terms or its icons changed
- Check: new installer
- Says: **New installer:** there's a new `GDQuiet-Setup.exe`. If you already have GD Quiet you don't need it: it updates itself.

### New launcher
- When: the small program that updates and opens GD Quiet changed
- Check: value app/launcher.py LAUNCHER_VERSION
- Says: **New launcher:** the small window that updates and opens GD Quiet is new too. It's replaced by itself.

### Updated terms
- When: something was added to the terms on the website since the last version
- Check: new terms
- Says: **Updated terms:** {names}. GD Quiet shows you what's new and asks you to agree. It's on [the terms page](https://plugtopower.com/gdquiet/terms) too.

### Updated Setup terms
- When: the terms in the Setup changed
- Check: file installer/TERMS.txt
- Says: **Updated Setup terms:** the terms you agree to while installing GD Quiet changed. [Read them here](https://github.com/PCRTest-processes/gdquiet/blob/main/installer/TERMS.txt).

### New Watcher terms
- When: what GD Quiet Watcher does changed, so everyone who uses it is asked again
- Check: value app/background.py TERMS_VERSION
- Says: **New GD Quiet Watcher terms:** if you use it, it's off after this update until you turn it on again in Settings and agree to them.

### Updated privacy page
- When: the "Last updated" day on the website's privacy page changed since the last version
- Check: privacy page
- Says: **Updated privacy page:** what GD Quiet sends and keeps online is listed [here](https://plugtopower.com/gdquiet/privacy).

### New tab
- When: there's a new tab in the sidebar
- Check: new tab
- Says: **New tab:** {names}.

### Added sub-tab
- When: there's a new sub-tab in the sidebar
- Check: new sub-tab
- Says: **Added sub-tab:** {names}.

### Removed tab
- When: a tab or sub-tab isn't in the sidebar any more
- Check: tab gone
- Says: **Removed tab:** {names}.

### New add-on
- When: an add-on came out for the first time since the last version, or comes out with this one
- Check: new add-on
- Says: **New add-on:** {names}. Get it on the Add-ons tab.

### Out of beta
- When: an add-on isn't a beta any more
- Check: add-on out of beta
- Says: **Out of beta:** {names}.

### Add-ons need new versions
- When: what add-ons plug into changed, so the ones for the last version don't work on this one
- Check: value app/addons.py HOOKS
- Says: **Your add-ons need new versions:** GD Quiet gets them by itself. One that's missing after this update is back the next time you open GD Quiet.

### New language
- When: GD Quiet is in one more language
- Check: list app/languages.py LANGUAGES
- Says: **New language:** {names}. Pick it in Settings, under Look.

### New theme
- When: there's a new theme
- Check: choices app/ui/index.html set-theme
- Says: **New theme:** {names}. Pick it in Settings, under Look.

### New mixer look
- When: there's a new look for the audio mixer
- Check: choices app/ui/index.html mix-look
- Says: **New look for the audio mixer:** {names}.

### New for rules
- When: rules can start on, do or use something new
- Check: list app/rules.py TRIGGERS ACTIONS VARIABLES
- Says: **New for your rules:** {names}.

### New in the Console
- When: the Console has a new command or setting
- Check: list app/app_console.py COMMANDS SETTINGS
- Says: **New in the Console:** `{names}`.

### New Discord command
- When: the bot has a new command (not one for staff only)
- Check: new bot command
- Says: **New Discord command:** `{names}`.

### More Geometry Dash versions
- When: GD Quiet can read one more version of the game
- Check: list app/memory_reader.py GD_VERSIONS
- Says: **Works with more Geometry Dash versions:** {names}.

## Only when you write them

### Known problem
- When: something is broken in this version and players should know
- Check: by hand
- Says: **Known problem:** {text}

### To do after updating
- When: players have to do something themselves
- Check: by hand
- Says: **To do after updating:** {text}

### Restart your PC
- When: this version only works right after a restart (a line with just the name is enough)
- Check: by hand
- Says: **Restart your PC** once after this update.

### Changed setting
- When: a setting works in another way now, or what it's set to changed
- Check: by hand
- Says: **Changed setting:** {text}

### Moved
- When: something is in another place now
- Check: by hand
- Says: **Moved:** {text}

### Only for a while
- When: something is only there until a certain day
- Check: by hand
- Says: **Only for a while:** {text}

### Coming next
- When: you want to say what's next
- Check: by hand
- Says: **Coming next:** {text}

## The checks

What can be after *Check*. Where a check finds names, `{names}` in the *Says* line becomes those names.

| Check | It fits when | Finds names |
| --- | --- | --- |
| `by hand` | you write it in `MORE_INFO` (`{text}` becomes your words) | |
| `new installer` | the release builds a new Setup | |
| `new terms` | the website's `gdquiet/terms.txt` has something new | yes |
| `privacy page` | the website's privacy page has another "Last updated" day | |
| `new tab`, `new sub-tab`, `tab gone` | the sidebar changed (staff tabs are never named) | yes |
| `new add-on`, `add-on out of beta` | that's so in what players can download | yes |
| `new bot command` | the bot has a new command | yes |
| `file <file>` | that file changed | |
| `value <file> <name>` | that value in a Python file changed | |
| `list <file> <name> ...` | something was added to that list in a Python file (or to one of several) | yes |
| `choices <page> <id>` | a drop-down on GD Quiet's page has a new choice | yes |
