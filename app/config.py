from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import time
from typing import Any


def app_data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    path = Path(base) / "GDQuiet"
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_path() -> Path:
    return app_data_dir() / "config.json"


DEFAULT_CONFIG: dict[str, Any] = {
    "selected_apps": [],
    "auto_deafen": False,
    "deafen_hotkey": None,
    # Discord deafen: "hotkey" (press Discord's deafen key) or "app" (your own Discord app
    # through Discord's local RPC: exact on/off). The app's Client ID, and its secret and
    # sign-in encrypted to this Windows account (see app_discord_app.py).
    "discord_deafen_mode": "hotkey",
    "discord_app_id": "",
    "discord_app_secret_enc": "",
    "discord_app_tokens_enc": "",
    "watch_toggle_hotkey": None,
    # Overview > "Mute from here": pressed while playing, the level mutes from that %.
    "mute_here_hotkey": None,
    "mute_at_percent": 50.0,
    # Mute zone: audio comes back once the % reaches this (0 = stay muted to the end).
    "mute_until_percent": 0.0,
    "show_background_audio": False,
    "watch_enabled": True,
    "watch_mode": "auto_window",
    "target_process": "geometrydash.exe",
    "custom_region": None,
    "unmute_at_100": True,
    # Restore audio the moment you die (the % stops moving), not at the respawn.
    "unmute_on_death": True,
    # Restore audio when you pause: the % stays frozen longer than a respawn takes.
    "unmute_on_pause": True,
    "missing_timeout_s": 1.0,
    "remute_interval_s": 0.40,
    # How often the screen is read for the %. 15 / 45 ms (before 6.6.3) kept a
    # CPU core busy and lagged the game on many PCs.
    "scan_interval_playing_ms": 30,
    "scan_interval_idle_ms": 200,
    "preview_interval_ms": 250,
    "discord_cooldown_ms": 180,
    "sound_feedback": False,
    "always_on_top": False,
    # "Start minimized". It was start_minimized up to 8.8.0, but the launcher (up to version 11)
    # shows no loading window at all while that's on, also when you open GD Quiet yourself. So
    # what's picked is kept here, and start_minimized stays off for the launcher to see.
    "open_minimized": False,
    "start_minimized": False,
    "auto_check_updates": True,
    "beta_updates": False,   # (from before add-ons: moved to addons_wanted once, app_addons.py)
    # The add-ons picked in the Add-ons tab (ids): installed, and kept up to date.
    "addons_wanted": [],
    # The Add-ons tab's "Beta add-ons" switch (shows add-ons still being tried; turned on only
    # after agreeing to its warning: app_addons.addon_beta).
    "addons_beta": False,
    "addons_moved": False,
    "level_label_enabled": True,
    "level_label_region": None,
    "level_auto_add": True,
    # Ask Geometry Dash's level server for a level's difficulty and stars by its ID,
    # when game memory isn't reading them (level_lookup.py).
    "online_level_lookup": True,
    # "Share lag stats" (Settings, off until turned on): every few minutes an anonymous
    # summary (read times, GD Quiet's CPU use, FPS) goes to GD Quiet's Cloudflare
    # helper, so lag can be measured across PCs. stats_install_id is a random ID
    # made when it's first turned on (not linked to anything else).
    "share_lag_stats": False,
    "stats_install_id": "",
    # "Send crash reports" (Settings, off until turned on): when GD Quiet crashes or
    # hits an error nothing caught, what crashed and where (the traceback, with folder
    # paths taken out) goes to GD Quiet's Cloudflare helper. Nothing else is sent.
    "send_crash_reports": False,
    # Heart rate tab: Pulsoid. Nothing happens until its terms are accepted.
    # Readings stay on this PC (heart_rate.db) unless "Save online" is clicked.
    "heart_rate_accepted": False,
    "heart_rate_enabled": False,
    "pulsoid_token_enc": "",        # the Pulsoid token, encrypted to this Windows account (DPAPI)
    "heart_overlay": True,          # show BPM on the OBS overlay
    "heart_nerves": False,          # Nerves mode (nerves.py): it jumps near your best, your apps fade instead of cutting out
    "heart_source": "bluetooth",    # "bluetooth" (free, straight from the monitor) or "pulsoid" (BRO)
    "heart_ble_address": "",        # the Bluetooth monitor picked in the Heart rate tab
    "heart_ble_name": "",
    "heart_widget_url_enc": "",     # a heart-rate widget link (OBS browser-source kind), DPAPI
    "heart_widget_host": "",
    # Tabs hidden from the sidebar (Settings > Sidebar). Overview and Settings always show.
    "hidden_tabs": [],
    # 8.8.0: the Tracker tab became an add-on (see load_config). Its settings are the add-on's
    # own now, under the names they had (tracker_..., google_refresh_enc).
    "tracker_moved": False,
    "tracker_note": False,   # say so once, to who had it connected (until "Got it", or the add-on's in use)
    # Rules tab: "when / if / do" rules the player makes (see rules.py). Off switch for all of them.
    "rules": [],
    "rules_enabled": True,
    # The Discord channel webhook link the "Post in Discord" action uses, DPAPI (Rules tab).
    "rules_webhook_enc": "",
    # Stream Deck and chat-bot links (OBS tab, off until turned on): local links with a
    # random key in them that pause watching, save a clip, run a rule or read your stats.
    "deck_enabled": False,
    "deck_token": "",
    "heart_online_id": "",          # "Save online": the copy's ID...
    "heart_online_key_enc": "",     # ...and the key to update or delete it (DPAPI)
    # Levels tab: list startpos copies under the level they're a copy of (off until turned on).
    "level_group_startpos": False,
    # Start positions tab (beta): read each level's start positions from game memory
    # (needs game memory reading of the level). Off until turned on.
    "startpos_read": False,
    # Start positions you've checked off as done, per level key: their x positions in
    # the level (they stay put when the level is read again). Set by the tab, not set_setting.
    "startpos_done": {},
    # Windows notifications while GD Quiet is out of sight (Settings > Windows notifications).
    "notify_enabled": True,
    "notify_update": True,
    "notify_best": True,
    "notify_goal": True,
    "notify_problem": True,
    "notify_news": True,      # posts in the GD Quiet Discord's #announcements (app_community.py)
    "notify_bug": True,       # the staff answered a bug report you sent
    "news_seen": "",          # the newest #announcements post already seen (its id)
    # The additional terms agreed to (plugtopower.com/gdquiet/terms): {"2027-01-05 A title": when}. Only
    # app_terms.py sets it, never set_setting. Each PC's own (backup.THIS_PC_KEYS).
    "terms_agreed": {},
    # Settings > Discord & levels: post levels beaten in the GD Quiet Discord's #completions, and
    # show up on its /leaderboard (both off until turned on; app_community.py).
    "share_completions": False,
    "leaderboard_public": False,
    "leaderboard_to_save": False,   # changed on this PC and not saved with the account yet
    # ... and the GD Quiet Discord linked further (app_discord_link.py), each off until turned on:
    # the demon flair role from your levels, DMs from the bot, the weekly challenge's standings.
    "discord_demon_role": False,
    "discord_dm_addons": False,
    "discord_dm_races": False,
    # More DMs from the bot, for news even with GD Quiet closed (cloudflare/src/notify.js).
    "discord_dm_help": False,
    "discord_dm_challenge": False,
    "discord_dm_updates": False,
    "discord_dm_news": False,
    "challenge_join": False,
    "help_seen": {},          # your questions in the #help forum (thread id: answers already told)
    "notify_help": True,      # someone answered a question you asked from GD Quiet
    "addons_beta_auto_for": "",   # the account Beta Tester (GD Quiet Discord) turned beta add-ons on for, once
    # Settings > Look: "dark", "light" or "system" (follow Windows), and the text size in %.
    "theme": "dark",
    "text_size": "100",
    # Settings > Winter limited. Snow in the window: "winter" (December to February), "always" or "off", and how
    # much of it piles up. GD Replay, in its weeks: its tab, its banner on the Overview, and the snow in it.
    "snow": "winter",
    "snow_pile": "normal",
    "replay_tab": True,
    "replay_banner": True,
    "replay_snow": True,
    # Levels tab > "Use the overall % on every level". Off: with level detection on, only
    # levels switched on with their own % mute, and the Overview slider sets the % of the
    # level being played. On: every level mutes at the overall % unless it has its own.
    # Replaced "level_only_mute" (the opposite) in 7.6.0; saved settings keep what they did.
    "level_overall_mute": False,
    # Levels tab order: name, recent, best, attempts, difficulty or threshold
    # (favorites are always first).
    "levels_sort": "name",
    "levels_filter": "all",   # or "cat:<category>"
    # Levels tab categories (like "Straight fly challenges"), in order. Each level's own
    # is saved on it ("category"); see app_categories.py.
    "level_categories": [],
    # A category's own % and apps, used by its levels that have none of their own:
    # {category: {"mute_at_percent": 0-100, "selected_apps": [...]}}.
    "level_category_settings": {},
    # Difficulty options (need level reading on the Game memory tab).
    # Only mute on demons: levels known not to be demons never mute.
    "level_demons_only": False,
    # Give auto-added levels a starting % by difficulty (and switch them on).
    "level_difficulty_start": False,
    # Starting % per difficulty (memory_reader.DIFFICULTIES); missing or None: no %.
    "level_difficulty_start_pct": {
        "easy_demon": 60.0,
        "medium_demon": 55.0,
        "hard_demon": 50.0,
        "insane_demon": 40.0,
        "extreme_demon": 30.0,
    },
    # Game memory tab. Nothing is read until the warning is accepted.
    "memory_reading_accepted": False,
    "memory_read_percent": False,
    "memory_read_level_id": False,
    "memory_read_level_name": False,
    # Which Geometry Dash build to read: "auto", "2.206+" (64-bit),
    # "2.200-2.205" or "2.113" (both 32-bit). See memory_reader.GD_VERSIONS.
    "memory_gd_version": "auto",
    # Game memory options (Game memory tab).
    "memory_read_difficulty": True,     # stars and difficulty for the Levels tab
    "read_coins": True,                 # each level's coins, from GD's save file (kept on this PC)
    "memory_read_stats": True,          # GD's own best % and attempts (memory or the save file)
    # Settings > Best % and attempts: "memory" (GD's own, from game memory), "save_file" (GD's
    # own, from its save file: gd_save.py) or "screen" (counted by GD Quiet). memory_read_stats
    # follows it (on for either of GD's own).
    "level_stats_source": "memory",
    "memory_instant_unmute": True,      # unmute the moment you leave a level
    "memory_screen_fallback": True,     # read the screen when memory can't be read
    "memory_read_speed": "normal",      # % reads: "fast" (every 10 ms), "normal" (20 ms), "saver" (50 ms)
    "memory_level_speed": "normal",     # level checks: "fast" (4/s), "normal" (2/s), "saver" (1/s)
    "memory_auto_add_local": True,      # auto-add your own and editor levels (no level ID)
    "overlay_level_info": True,         # OBS overlay shows the level's difficulty and attempts
    # Processing tab: FPS and lag per level (needs game memory reading accepted).
    "perf_enabled": True,
    # Ping Geometry Dash's server (www.boomlings.com) every 30 s. Off until turned on.
    "perf_ping_enabled": False,
    "level_profiles": {},
    "audio_mode": "mute",
    "ducking_volume": 20.0,
    # Audio mixer tab: how loud each app is while GD Quiet is muting, {app.exe: 0-100}.
    # 0 mutes it, 100 leaves it alone; apps not listed follow the Audio action above.
    "app_mute_volumes": {},
    # Steps before the mute %: [{"at": %, "volume": 0-100}], e.g. at 40% turn apps down to 50%.
    "mute_stages": [],
    # OBS auto-clips (off until turned on): save OBS's Replay Buffer through
    # OBS's WebSocket server on a new best and/or when a level is completed.
    "obs_clip_enabled": False,
    "obs_clip_on_best": True,
    "obs_clip_on_complete": True,
    "obs_ws_port": 4455,
    # The OBS WebSocket password, encrypted to this Windows account (DPAPI), base64.
    "obs_ws_password_enc": "",
    # Rename saved clips after the run ("Bloodbath 87% new best ...mkv"),
    # and optionally put them in a folder per level.
    "obs_clip_rename": True,
    "obs_clip_folders": False,
    # Cut each clip to the attempt (from just before it started to just after
    # the new best or completion), and clip attempts longer than the Replay
    # Buffer from OBS's recording (GD Quiet records while you're in a level).
    "obs_clip_trim": True,
    "obs_clip_long_attempts": False,   # beta: needs OBS recording set up, and disk space
    # Post each clip in the Discord channel of the Rules tab's webhook link (app_clip_post.py).
    # Off until turned on.
    "obs_clip_discord": False,
    # Audio mixer: apps whose music is paused (not just muted) past the %.
    "pause_apps": [],
    # OBS overlay look (OBS tab). See clean_overlay_style for the keys.
    "overlay_style": {},
    # Mute/duck your output device instead of apps, so recordings keep the audio.
    "keep_audio_in_recordings": True,
    # True once the user has switched the setting above themselves.
    "keep_audio_in_recordings_chosen": False,
    # Output device that muted apps are moved to (and OBS records) when
    # "Keep audio in recordings" is on. Geometry Dash always stays put.
    "recording_output_id": None,
    # Original name of the output GD Quiet renamed to "GD Quiet", to undo it.
    "recording_output_renamed": None,
    # Every recording output used before, and every app GD Quiet moved to one,
    # so apps left behind (after a crash, say) can still be moved back.
    "recording_output_history": [],
    "routed_apps_history": [],
    # Beta, off by default: Geometry Dash plays on the recording output (muted
    # there) instead of your headphones, so OBS still records its sound but you
    # don't hear it. Needs "Keep audio in recordings" set up.
    "hide_game_audio": False,
    "fade_in_mode": "off",
    "close_to_tray": False,
    # Start GD Quiet (minimized) when you sign in to Windows.
    "start_with_windows": False,
    # GD Quiet Watcher (background.py): keeps track of what you play while GD Quiet is closed.
    # Off until its terms are agreed to: background_terms is the version of them agreed to (0: none),
    # background_agreed_at when. Only app_background.py sets these, never set_setting. Each PC's own
    # (backup.THIS_PC_KEYS). background_last: what it kept track of last time, for the page;
    # background_added: which of its files are in the levels already (their ids).
    # background_popup: what it noted is shown as GD Quiet opens (off: a card on the Overview has it).
    # The five after it: what it notes (background.KEEPS), and the new coins GD Quiet looks for itself.
    "background_on": False,
    "background_terms": 0,
    "background_agreed_at": 0,
    "background_autostart": True,
    "background_popup": True,
    "background_paused_until": 0,   # (seconds since 1970; background.paused_until)
    "background_runs": True,
    "background_numbers": True,
    "background_time": True,
    "background_open": True,
    "background_coins": True,
    # Messages while GD Quiet is closed (friend_watch.py; off): friends' messages and reminders, asked
    # for with a key that can read nothing else (encrypted for this Windows account).
    "background_messages": False,
    "background_messages_key_enc": "",
    # Friends in the GD Quiet Discord (app_friends.py): shown while you play; the last messages, and
    # what was picked up from Discord already.
    "friend_messages": True,
    "friend_inbox": [],
    "inbox_had": [],
    "background_last": {},
    "background_added": [],
    # The "You're staff" banner (Staff role in the GD Quiet Discord): the account it was hidden for ("Got it").
    "staff_banner_hidden": "",
    # Don't mute on runs that start part-way into a level (practice checkpoints,
    # start positions); only runs from the beginning mute.
    "mute_only_full_runs": True,
    # Run alerts: a sound on a new best, and pop-ups on the OBS overlay.
    # The sound starts off (7.2.1): turn it on in Settings > "Sound on a new best".
    "alert_new_best_sound": False,
    "new_best_sound_off_once": False,   # the 7.2.1 switch-off was applied to this config
    "alert_overlay": True,
    # Messages while you play, in GD Quiet's own small window (app_popup.py): on Geometry Dash's
    # screen, and also over the level right after you die. Where they come up (popup.Where): the screen
    # ("": Geometry Dash's), how far right and down on it ([]: the usual corner), and the size in %.
    "popup_on": True,
    "popup_over_game": False,
    "popup_screen": "",
    "popup_at": [],
    "popup_size": 100,
    # Which ones come with a short sound (popup.SOUNDS): friends' messages and reminders, "all", or "off".
    "popup_sound": "friends",
    "obs_overlay_enabled": False,
    "test_duration_s": 30.0,
    # Known problems: a note at the top when something in GD Quiet is broken for
    # everyone (from GD Quiet's server, every 5 minutes). Hiding it lasts until the
    # problems change.
    # The page's language (Settings > Language): "" (not picked: English, with a one-time
    # offer when Windows is in a language GD Quiet has), "en", "es" or "pt".
    "language": "",
    # Settings > Language > Long texts: a text that's longer than its button in that language
    # shows a shorter version of it ("short") or all of it, on two lines ("full").
    "long_texts": "short",
    # Settings > Console (app_console.py): off until turned on there. Settings it changes:
    # what's made ready while GD Quiet opens ("full": every tab and sub-tab opened once, "all": every
    # tab's data and the add-ons', "tabs": its own tabs, "off": nothing; also Settings > Preloading), and
    # only there, whether its window comes in front of the others as it opens and whether things that
    # move on their own do (all three read as GD Quiet opens).
    "console_on": False,
    "preload": "all",
    "front_on_open": True,
    "page_motion": True,
    # Settings > Sidebar > UI tabs: "default" (the usual tabs) or "ultimate" (adds the
    # Practice and Goals tabs).
    "ui_tabs": "default",
    # Settings > Sidebar > Level card shows: what the sidebar's level card adds when
    # there's room ("runs", "session", "controls", "days", "goal", "deaths" or "none").
    "side_card_extra": "runs",
    # Right-click Settings in the sidebar > Developer settings: adds the Developer tab
    # under Settings (live readout, GD Quiet's log, the settings file).
    "gift_banner_hidden": "",
    # Supporters' extras (boosting the GD Quiet Discord, or given the perks): the app's own accent
    # colour, the /profile card's colour ("" the usual ones), and what history has been sent.
    "accent_color": "",
    "profile_color": "",
    "history_sent": {},   # the account the "you've got the booster perks" banner was hidden for
    "dev_role_for": "",   # the account the Developer role was last seen on (Inspect, read as GD Quiet opens)
    # Developer tab: right-click > Inspect on GD Quiet's own page (WebView2's DevTools).
    # Read when GD Quiet opens; only with dev_settings on.
    "dev_inspect": False,
    # 7.8.0: a one-time note in the sidebar that some tabs moved under others (sub-tabs).
    # Only for settings saved before 7.8.0 (see load_config); off once closed.
    "subtabs_note": False,
    # Practice tab: parts of levels you practice [{id, level, from, to, with_full, created}].
    "practice_sections": [],
    # Goals tab: see goals.py.
    "goals": [],
    "known_problems_banner": True,
    "known_problems_hidden": "",
    # The page's own small choices, kept here because the page's storage is cleared at
    # every start (folded and hidden level categories, open sidebar groups...): key ->
    # text. Set by the page through set_page_pref only.
    "page_prefs": {},
    # Settings > Windows notifications: Windows' Do not disturb while GD Quiet mutes
    # (every app's notifications wait in the notification center). See dnd.py.
    "dnd_while_muted": False,
    # Settings > Backup > Online backup: the settings saved to the Discord-signed-in
    # account (settings_cloud.py). Only does anything while signed in.
    "cloud_settings_backup": True,
    # The setup guide (app/ui/app-guide.js): shown on a new install's first start until it's
    # finished or closed. Settings saved before it existed count as done (see load_config):
    # someone updating already has GD Quiet set up.
    "first_guide_done": False,
    # Settings > Setup profiles (off until turned on there): named sets of settings switched
    # in one click (setup_profiles.py). The profiles, and the one switched to last.
    "setup_profiles_enabled": False,
    "setup_profiles": [],
    "setup_profile_active": "",
    # Settings > Sounds: the player's own .wav for "best", "mute" and "unmute" (app_sounds.py):
    # kind -> the original file's name (the copy is in GD Quiet's sounds folder). This PC only.
    "custom_sounds": {},
    # The hype song (hype.py), when a level is beaten: "hype" in custom_sounds is the player's own.
    # How loud it is for an extreme demon; easier levels get less.
    "hype_song": False,
    "hype_volume": 70,
    # Settings > Backup > Daily snapshots (app_snapshots.py): a backup a day, the newest 14
    # kept, on this PC. Off until turned on.
    "auto_snapshots": False,
    # Settings > Discord & levels > Show what I'm playing on Discord (Rich Presence,
    # app_presence.py). Off until turned on.
    "discord_presence": False,
    # Settings > Phone remote (remote.py, off until turned on): a page for your phone on the
    # same Wi-Fi. Its link's random key, and the port it listens on. This PC only.
    "remote_enabled": False,
    "demon_lists_enabled": False,   # Levels tab: Pointercrate and AREDL positions (downloads both lists daily)
    # Levels > Platformer (off until turned on there): what platformer levels do.
    "platformer_enabled": False,
    "platformer_mode": "never",     # "never" | "time" (after platformer_seconds) | "checkpoints" (experimental)
    "platformer_seconds": 60,
    "platformer_checkpoints": 1,
    # The "Make GD Quiet yours" window (app-features.js): shown until it's answered, on
    # this PC or (signed in with Discord) on another one: then saved with the account too.
    "features_picked": False,
    "feature_layout": "",           # "simple" | "custom" | "everything"
    "feature_sections": [],         # with "custom": the sections picked (FEATURE_SECTIONS in app_features.py)
    "remote_token": "",
    "remote_port": 8766,
}


def load_config() -> dict[str, Any]:
    data = dict(DEFAULT_CONFIG)
    loaded: Any = None
    path = config_path()
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            loaded = None
            problem = str(exc)
        else:
            problem = "" if isinstance(loaded, dict) else "not a settings object"
        if isinstance(loaded, dict):
            data.update(loaded)
            fix_setting_types(data)
        else:
            # The next save would overwrite it with defaults (and lose every
            # level), so keep a copy the user can recover from first.
            _back_up_unreadable_config(path, problem)
    # Removed in 4.4.4: the pause-screen level guessing beta was replaced by
    # reading the Eclipse level-name label.
    for legacy_key in _LEGACY_KEYS:
        data.pop(legacy_key, None)
    # 7.6.0: "Only use each level's %" became "Use the overall % on every level" (its
    # opposite, off for new installs). Settings saved before keep muting as they did.
    if "level_only_mute" in data:
        if isinstance(loaded, dict) and "level_overall_mute" not in loaded:
            data["level_overall_mute"] = not bool(data.get("level_only_mute"))
        data.pop("level_only_mute", None)
    # 8.4.0: Best % and attempts can come from the save file too: saved settings keep
    # what they had (GD's own numbers from memory, or counted by GD Quiet).
    if isinstance(loaded, dict) and "level_stats_source" not in loaded:
        data["level_stats_source"] = "memory" if data.get("memory_read_stats", True) else "screen"
    # 8.4.0: the setup guide is for new installs only. Settings from before it (an update,
    # or a backup or online copy brought in) mean GD Quiet is already set up.
    if isinstance(loaded, dict) and "first_guide_done" not in loaded:
        data["first_guide_done"] = True
    # 7.8.0: tabs moved under others. Someone updating is told once; a new install isn't.
    if isinstance(loaded, dict) and "subtabs_note" not in loaded:
        data["subtabs_note"] = True
    # The default for "Keep audio in recordings" changed between releases
    # (on in 4.8.0, off in 4.8.1, on again from 4.8.2). Only a choice made in
    # the app sticks; everyone else follows the current default.
    if not data.get("keep_audio_in_recordings_chosen"):
        data["keep_audio_in_recordings"] = DEFAULT_CONFIG["keep_audio_in_recordings"]
    # Scan speeds still at the old defaults move to the new, lighter ones (6.6.3).
    # A speed someone typed in themselves is kept.
    for key, old in _OLD_SCAN_DEFAULTS.items():
        if data.get(key) == old:
            data[key] = DEFAULT_CONFIG[key]
    # 8.8.0: the Tracker tab is an add-on. Whoever had connected it gets the add-on (their sheet,
    # sign-in and settings are the ones it uses) and is told once. "Hidden" was about the old tab:
    # the add-on's own would be hidden with it. Settings from 7.1.0 to 8.7.3 all have
    # tracker_tab_hidden_once, so ones brought in later (a backup, the online copy) are moved too.
    if data.pop("tracker_tab_hidden_once", None) is not None or not data.get("tracker_moved"):
        data["hidden_tabs"] = [t for t in data.get("hidden_tabs") or [] if isinstance(t, str) and t != "tracker"]
        if data.get("tracker_sheet_id") or data.get("google_refresh_enc"):
            data["addons_wanted"] = sorted({*(a for a in data.get("addons_wanted") or [] if isinstance(a, str)), "tracker"})
            data["tracker_note"] = True
        data["tracker_moved"] = True
    # 8.8.1: "Start minimized" has a new name (see open_minimized above). Settings from before it,
    # also ones brought in later (a backup, the online copy), are moved.
    renamed = bool(data.get("start_minimized"))
    if renamed:
        data["open_minimized"], data["start_minimized"] = True, False
    # 7.2.1: the new-best sound is off by default. Saved settings still had it on
    # (every setting is saved), so it's switched off once; turning it on sticks.
    if not data.get("new_best_sound_off_once"):
        data["alert_new_best_sound"] = False
        data["new_best_sound_off_once"] = True
    if renamed:   # (written right away: the launcher reads the file, and it can be long before anything else is saved)
        try:
            save_config(data)
        except OSError:
            pass   # (the next save writes it)
    return data


_OLD_SCAN_DEFAULTS = {"scan_interval_playing_ms": 15, "scan_interval_idle_ms": 45}


_LEGACY_KEYS = ("level_detection_beta", "level_name_corrections", "ui_style")   # (ui_style: 7.9.1 only)


def _finite_json(value: Any, depth: int = 0) -> bool:
    """No NaN or infinity anywhere inside: one of them made the page's state unsendable."""
    if isinstance(value, float):
        return value == value and value not in (float("inf"), float("-inf"))
    if depth > 4:
        return False
    if isinstance(value, dict):
        return all(isinstance(k, str) and _finite_json(v, depth + 1) for k, v in value.items())
    if isinstance(value, list):
        return all(_finite_json(v, depth + 1) for v in value)
    return value is None or isinstance(value, (str, int, bool))


def _fixed_value(value: Any, default: Any) -> tuple[bool, Any]:
    """(ok, value): `value` as the type of `default`, or not ok."""
    if default is None:
        # No fixed type (unset hotkeys, regions...): empty, or a mapping (or an
        # ID's text) without NaN in it. A list or a number here broke reading.
        if value is None or (isinstance(value, (dict, str)) and _finite_json(value)):
            return True, value
        return False, None
    if isinstance(default, bool):
        if isinstance(value, bool):
            return True, value
        if isinstance(value, int) and value in (0, 1):
            return True, bool(value)
        return False, default
    if isinstance(default, (int, float)):
        if isinstance(value, bool) or value is None:
            return False, default
        try:
            number = float(value)
        except (TypeError, ValueError):
            return False, default
        if number != number or number in (float("inf"), float("-inf")):
            return False, default
        return True, int(number) if isinstance(default, int) and number.is_integer() else number
    if isinstance(default, (str, list, dict)):
        return (True, value) if isinstance(value, type(default)) else (False, default)
    return True, value


# The range each number setting can take, and whether it's a whole number. The
# settings page clamps to these; loading config.json does too, so a hand-edited
# or old file can't set a mute % of 500 (never mutes) or a scan interval of 0
# (a CPU core busy all the time).
NUMERIC_BOUNDS: dict[str, tuple[float, float, bool]] = {
    "remote_port": (1024.0, 65535.0, True),
    "platformer_seconds": (5.0, 3600.0, True),
    "platformer_checkpoints": (1.0, 50.0, True),
    "mute_at_percent": (0.0, 100.0, False),
    "mute_until_percent": (0.0, 100.0, False),
    "ducking_volume": (0.0, 100.0, False),
    "hype_volume": (5.0, 100.0, True),
    "missing_timeout_s": (0.05, 5.0, False),
    "remute_interval_s": (0.1, 5.0, False),
    "scan_interval_playing_ms": (5.0, 500.0, True),
    "scan_interval_idle_ms": (10.0, 1000.0, True),
    "preview_interval_ms": (50.0, 2000.0, True),
    "test_duration_s": (5.0, 120.0, True),
    "discord_cooldown_ms": (0.0, 2000.0, True),
    "obs_ws_port": (1.0, 65535.0, True),
}


def clamp_setting(key: str, value: Any) -> Any:
    """`value` kept inside NUMERIC_BOUNDS for `key` (unchanged for other keys)."""
    bounds = NUMERIC_BOUNDS.get(key)
    if bounds is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    low, high, whole = bounds
    clamped = max(low, min(high, float(value)))
    return int(round(clamped)) if whole else clamped


def checked_setting(key: str, value: Any) -> tuple[bool, Any]:
    """(ok, value) for setting `key`: the same type checks as loading the config file
    (an on/off switch takes True/False, a list stays a list...)."""
    return _fixed_value(value, DEFAULT_CONFIG[key])


# Number fields of a saved level. A value that isn't a real number is dropped
# (as if it was never set), so the level itself is kept.
_LEVEL_INTS = ("attempts", "last_played", "stats_epoch", "gd_attempts", "stars")
_LEVEL_FLOATS = ("mute_at_percent", "mute_until_percent", "best_percent", "gd_best", "gd_practice_best")


def _fix_level(profile: dict[str, Any]) -> dict[str, Any]:
    fixed = dict(profile)
    for key in _LEVEL_INTS + _LEVEL_FLOATS:
        if key not in fixed or fixed[key] is None:
            continue
        ok, value = _fixed_value(fixed[key], 0.0)
        if not ok:
            del fixed[key]
        elif key in _LEVEL_INTS:
            fixed[key] = int(value)
        else:
            fixed[key] = float(value)
    if "app_mute_volumes" in fixed:
        if isinstance(fixed["app_mute_volumes"], dict):
            fixed["app_mute_volumes"] = clean_app_volumes(fixed["app_mute_volumes"])
        else:
            del fixed["app_mute_volumes"]
    if "selected_apps" in fixed:
        apps = fixed["selected_apps"]
        if isinstance(apps, list):
            fixed["selected_apps"] = [a for a in apps if isinstance(a, str) and a.strip()]
        else:
            del fixed["selected_apps"]
    for key in ("name", "level_id", "difficulty"):
        if key in fixed and fixed[key] is not None and not isinstance(fixed[key], (str, int)):
            del fixed[key]
    if "category" in fixed and not isinstance(fixed["category"], str):
        del fixed["category"]
    return fixed


def clean_app_volumes(raw: Any) -> dict[str, int]:
    """The Audio mixer's {app.exe: 0-100} levels, with anything unusable dropped."""
    out: dict[str, int] = {}
    if not isinstance(raw, dict):
        return out
    for name, value in raw.items():
        app = str(name or "").strip().lower()
        if not app or isinstance(value, bool):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if number != number or number in (float("inf"), float("-inf")):
            continue
        out[app] = int(round(max(0.0, min(100.0, number))))
    return out


MAX_STAGES = 4

OVERLAY_STYLE_DEFAULTS: dict[str, Any] = {
    "size": "full",            # "full" or "compact"
    "skin": "standard",        # standard, or a supporter's glass, neon or minimal
    "accent": "#82d1e0",
    "background": 100,         # panel opacity, 0-100
    "show_percent": True,
    "show_bar": True,
    "show_level": True,
    "show_best": True,
    "show_attempts": True,
    "show_difficulty": True,
    "show_state": True,
    "show_threshold": True,
    "show_controls": True,
}


OVERLAY_SKINS = ("standard", "glass", "neon", "minimal")


def clean_overlay_style(raw: Any) -> dict[str, Any]:
    """The OBS overlay's look with every key present and sensible."""
    style = dict(OVERLAY_STYLE_DEFAULTS)
    if not isinstance(raw, dict):
        return style
    for key, default in OVERLAY_STYLE_DEFAULTS.items():
        value = raw.get(key)
        if isinstance(default, bool):
            if isinstance(value, bool):
                style[key] = value
        elif key == "size":
            if value in ("full", "compact"):
                style[key] = value
        elif key == "skin":
            if value in OVERLAY_SKINS:
                style[key] = value
        elif key == "accent":
            text = str(value or "").strip()
            if len(text) == 7 and text.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in text[1:]):
                style[key] = text.lower()
        elif key == "background":
            if not isinstance(value, (int, float, str)) or isinstance(value, bool):
                continue
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            if number == number:
                style[key] = int(round(max(0.0, min(100.0, number))))
    return style


def clean_app_list(raw: Any) -> list[str]:
    """A sorted list of exe names (lowercase), anything else dropped."""
    if not isinstance(raw, list):
        return []
    return sorted({str(a).strip().lower() for a in raw if isinstance(a, str) and a.strip()})


def clean_stages(raw: Any) -> list[dict[str, float | int]]:
    """Mute stages as [{"at": %, "volume": 0-100}] sorted by "at", with anything unusable dropped."""
    out: list[dict[str, float | int]] = []
    if not isinstance(raw, list):
        return out
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            at, volume = float(item["at"]), float(item["volume"])
        except (KeyError, TypeError, ValueError):
            continue
        if at != at or volume != volume or at in (float("inf"), float("-inf")) or volume in (float("inf"), float("-inf")):
            continue
        out.append({"at": round(max(0.0, min(100.0, at)), 2), "volume": int(round(max(0.0, min(100.0, volume))))})
    out.sort(key=lambda st: st["at"])
    return out[:MAX_STAGES]


def fix_setting_types(data: dict[str, Any]) -> list[str]:
    """Put back the default for any setting whose saved value is the wrong type
    (a hand-edited or damaged config.json), so one bad value can't stop GD Quiet
    from opening. Everything else, including your levels, is kept. Returns the
    keys that were reset."""
    reset = []
    for key, default in DEFAULT_CONFIG.items():
        if key not in data:
            continue
        ok, value = _fixed_value(data[key], default)
        data[key] = clamp_setting(key, value)
        if not ok:
            reset.append(key)
    if isinstance(data.get("selected_apps"), list):
        data["selected_apps"] = [a for a in data["selected_apps"] if isinstance(a, str) and a.strip()]
    if isinstance(data.get("app_mute_volumes"), dict):
        data["app_mute_volumes"] = clean_app_volumes(data["app_mute_volumes"])
    if isinstance(data.get("mute_stages"), list):
        data["mute_stages"] = clean_stages(data["mute_stages"])
    if isinstance(data.get("pause_apps"), list):
        data["pause_apps"] = clean_app_list(data["pause_apps"])
    if isinstance(data.get("overlay_style"), dict):
        data["overlay_style"] = clean_overlay_style(data["overlay_style"])
    if isinstance(data.get("rules"), list):
        from rules import clean_rules   # (rules.py needs nothing from here)

        data["rules"] = clean_rules(data["rules"])
    if isinstance(data.get("level_profiles"), dict):
        data["level_profiles"] = {
            str(k): _fix_level(v) for k, v in data["level_profiles"].items() if isinstance(v, dict)
        }
    if reset:
        try:
            from diagnostics import log

            log().warning("Settings with a wrong value were reset to their defaults: %s", ", ".join(reset))
        except Exception:
            pass
    return reset


def _back_up_unreadable_config(path: Path, problem: str) -> None:
    backup = path.with_name(f"config.unreadable-{time.strftime('%Y%m%d-%H%M%S')}.json")
    try:
        shutil.copy2(path, backup)
        saved = f"; a copy was saved as {backup.name}"
    except Exception:
        saved = ""
    try:
        from diagnostics import log

        log().error("config.json couldn't be read (%s), so defaults were loaded%s", problem, saved)
    except Exception:
        pass


def save_config(cfg: dict[str, Any]) -> None:
    path = config_path()
    tmp = path.with_suffix(".tmp")
    text = json.dumps(cfg, indent=2)
    # Antivirus or backup tools can hold config.json open for a moment, and
    # Windows then refuses the replace; retry briefly before giving up.
    for attempt in range(5):
        try:
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05 * (attempt + 1))
