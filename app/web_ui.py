from __future__ import annotations

import atexit
from contextlib import contextmanager
import hashlib
from copy import deepcopy
import ctypes
from ctypes import wintypes
import math
import os
import platform
import re
import sys
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Iterator
import webbrowser

import psutil
import webview

from auth import DiscordAuth
from diagnostics import (build_report, had_hard_crash, install_crash_logging, log, mark_clean_exit, scrub_paths,
                         setup_logging, take_pending_crashes)
from difficulty_icons import DifficultyIcons
from dnd import DndSwitch
from settings_cloud import SettingsCloud
from hype import HypePlayer
from nerves import Nerves
from heart_rate import CLIENT_ID as PULSOID_CLIENT_ID, KEYS_PAGE as PULSOID_KEYS_PAGE
from heart_rate import DeviceLogin, HeartRateMonitor, HeartRateStore, NotReady, PulsoidError, check_widget_url, scan_heart_monitors, validate_token
from level_lookup import LevelLookup
from perf_monitor import PerformanceMonitor
import memory_reader
from run_stats import RunStats
from start_positions import StartPosStore
from run_tracker import DeathStats, RunTracker
import autostart
import online_api
import opening
import popup
import single_instance
import taskbar
from level_sync import LevelSync
from config import (
    DEFAULT_CONFIG, app_data_dir, checked_setting, clean_app_list, clean_app_volumes, clean_overlay_style, clean_stages, config_path,
    load_config, save_config,
)
from discord_hotkey import DiscordDeafenController, GlobalHotkeyWatcher
from memory_reader import DIFFICULTIES, DIFFICULTY_NAMES, GD_VERSIONS, is_demon_difficulty
from media_control import MediaPauser
from obs_clips import COMPLETE_DELAY_S, CLIP_DELAY_S, ObsClipper
from obs_overlay import OverlayServer
from profiles import (
    MATCH_CUTOFF,
    apply_level_profile,
    build_level_profile,
    merge_duplicate_levels,
    new_auto_added_profile,
    profile_enabled,
    profile_mute_until,
    profile_mutes_to_end,
    profile_threshold,
    NOT_GROUPED,
    startpos_base,
    startpos_parents,
)
from screen_reader import (
    ScreenPercentWatcher,
    ScreenReading,
    ScreenTestSession,
    find_level_label_box,
    level_name_similarity,
)
from updater import (
    APP_VERSION,
    UpdateError,
    UpdateInfo,
    check_for_update,
    check_latest_stable_release,
    cleanup_stale_update_files,
    current_executable_path,
    download_update,
    is_packaged_executable,
    is_prerelease_version,
    launch_update_swap_and_restart,
    launcher_path,
    restart_through_launcher,
    startup_executable_path,
    update_installed_launcher,
)
from window_audio import (
    AudioController,
    MuteTarget,
    _friendly_name,
    app_peak_levels,
    list_mute_targets,
    list_open_window_processes,
    get_output_label,
    list_output_devices,
    rename_output_device,
    set_default_output,
    run_route_self_test,
)

from common import PERCENT_PRESETS, _resource_path, format_ocr_diagnostics

from app_helpers import (  # noqa: F401 (also used by tests as web_ui.X)
    GD_GAME_KEYS,
    MEMORY_READ_KEYS,
    RESET_KEEPS_KEYS,
    _NUMERIC_BOUNDS,
    _finite_pct,
    _memory_level_on,
    app_mute_level,
    default_mute_level,
    fade_levels,
    fit_report,
    fit_report_for_json,
    hotkey_problem,
    mixer_volumes,
    mute_levels,
    pre_mute_levels,
    set_clipboard_text,
    stage_volume_for,
)
import exe_icons
from app_heart import HeartMixin, _WidgetPage  # noqa: F401
from app_telemetry import TelemetryMixin
from app_obs import ObsMixin
from app_updates import UpdatesMixin
from app_levels import LevelsMixin
from app_audio import AudioMixin
from app_memory import MemoryMixin
from app_rules import RulesMixin
from app_deck import DeckMixin
from app_backup import BackupMixin
from app_practice import PracticeMixin
from app_goals import GoalsMixin
from app_mute_here import MuteHereMixin
from app_undo import UndoMixin
from app_dev import DevMixin, dev_inspect_on
from app_discord_app import DiscordAppMixin
from app_sidecard import SIDE_CARD_KINDS, SideCardMixin
from app_startpos import StartPosMixin
from app_notify import NotifyMixin
from app_friends import FriendsMixin
from app_popup import PopupMixin
from app_betas import BetasMixin
from app_window import WindowMixin
from app_languages import LanguagesMixin
from app_savefile import STATS_SOURCES, SaveFileMixin
from app_setups import SetupsMixin
from app_clip_post import ClipPostMixin
from app_owner import OwnerMixin
from app_sounds import SoundsMixin
from app_snapshots import SnapshotsMixin
from app_presence import PresenceMixin
from app_remote import RemoteMixin
from app_mute_log import MuteLogMixin
from app_lists import ListsMixin
from app_platformer import PLATFORMER_MODES, PlatformerMixin, clock_text
from app_features import FeaturesMixin
from app_addons import AddonsMixin
from app_community import CommunityMixin, DISCORD_INVITE
from app_play_time import PlayTimeMixin
from app_replay import ReplayMixin
from app_background import BackgroundMixin
from app_terms import TERMS_PAGE, TermsMixin
from app_discord_link import DiscordLinkMixin
from app_staff import StaffMixin
from app_history import HistoryMixin
from app_console import PRELOAD, ConsoleMixin
from app_staff_console import StaffConsoleMixin
import addons
import languages
from web_api import WebApi  # noqa: F401 (web_ui.WebApi: tests and run_web_app)
from app_controls import ControlsMixin
from app_screen import ScreenMixin
from app_runs import RunsMixin
from app_worker import WorkerMixin
from app_categories import LevelCategoriesMixin, categories_of, category_settings, effective_profile, level_category


UI_LANGUAGES = ("", *languages.LANGUAGES)   # (only English comes with GD Quiet: languages.py)
LONG_TEXTS = ("short", "full")
UI_TABS = ("default", "ultimate")
THEMES = ("dark", "light", "system", "booster")   # (booster: shown as Dark for anyone not boosting)
TEXT_SIZES = ("100", "110", "125", "150")
SNOW = ("winter", "always", "off")
SNOW_PILE = ("none", "little", "normal", "lots")   # (app-snow.js has how high each is)
_WINDOWS_LANGUAGE: list[str] = []


WINDOW_SIZE = (1240, 810)   # GD Quiet's window when it opens (it was 1160 x 760)
WINDOW_MIN = (920, 620)


def window_size(work_area: tuple[int, int] | None = None) -> tuple[int, int]:
    """The window's size when it opens: WINDOW_SIZE, made smaller on a screen it doesn't
    fit (a 1366 x 768 laptop), never below WINDOW_MIN."""
    if work_area is None:
        try:
            rect = wintypes.RECT()
            ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)   # SPI_GETWORKAREA
            work_area = (rect.right - rect.left, rect.bottom - rect.top)
        except Exception:
            work_area = None
    width, height = WINDOW_SIZE
    if work_area and work_area[0] > 0 and work_area[1] > 0:
        width = min(width, int(work_area[0] * 0.95))
        height = min(height, int(work_area[1] * 0.95))
    return max(width, WINDOW_MIN[0]), max(height, WINDOW_MIN[1])


def windows_language() -> str:
    """Windows' display language as one of the page's languages ("en", "es", "pt"), or ""."""
    if not _WINDOWS_LANGUAGE:
        code = ""
        try:
            primary = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
            code = {0x09: "en", 0x0A: "es", 0x16: "pt"}.get(primary, "")
        except Exception:
            pass
        _WINDOWS_LANGUAGE.append(code)
    return _WINDOWS_LANGUAGE[0]


class GDQuietWebApp(
    WindowMixin,
    ControlsMixin,
    ScreenMixin,
    RunsMixin,
    WorkerMixin,
    HeartMixin, TelemetryMixin, ObsMixin, UpdatesMixin, LevelsMixin, AudioMixin, MemoryMixin, RulesMixin,
    DeckMixin, BackupMixin, PracticeMixin, GoalsMixin, LevelCategoriesMixin, MuteHereMixin, UndoMixin,
    DevMixin, DiscordAppMixin, SideCardMixin, StartPosMixin, NotifyMixin, PopupMixin, FriendsMixin, BetasMixin,
    LanguagesMixin, SaveFileMixin, SetupsMixin, ClipPostMixin, OwnerMixin, SoundsMixin, SnapshotsMixin, PresenceMixin, RemoteMixin,
    MuteLogMixin, ListsMixin, PlatformerMixin, FeaturesMixin, AddonsMixin, ConsoleMixin, StaffConsoleMixin, CommunityMixin,
    DiscordLinkMixin, StaffMixin, HistoryMixin, ReplayMixin, PlayTimeMixin, BackgroundMixin, TermsMixin,
):
    """Backend controller powering the WebView2 HTML/CSS/JS desktop UI."""

    # How often an idle audio worker retries moving apps back from the recording output.
    PENDING_UNROUTE_RETRY_S = 5.0
    # How often it checks for apps Windows still has on a recording output.
    STUCK_CHECK_S = 30.0

    def __init__(self) -> None:
        self.window: webview.Window | None = None
        self._gui_up = threading.Event()     # the main window is up: other windows can open
        self._maximized = False

        opening.report("settings", 0, 5, "Settings")   # (the launcher's loading window)
        setup_logging(app_data_dir())
        install_crash_logging(None if os.environ.get("GDQUIET_NO_LOG_FILE") else app_data_dir())
        log().info("GD Quiet %s starting", APP_VERSION)
        self.cfg_lock = threading.RLock()
        self._save_lock = threading.Lock()   # one settings write at a time (see _save_cfg)
        self._save_seq = 0     # settings copies taken to save, and the newest one written
        self._saved_seq = 0
        addons.prepare()   # (a beta add-on's settings join the defaults before the settings load)
        self.cfg = load_config()
        self._preload_choice = str(self.cfg.get("preload") or "all")   # (see _preload_pace)
        self._active_level_name = ""
        self._active_level_key = ""
        # Difficulty of the level being played (a memory_reader.DIFFICULTIES key), if known.
        self._active_level_difficulty: str | None = None
        self._tray_audio_override: bool | None = None
        self.tray_icon: Any | None = None

        opening.report("settings", 1, 5, "Sound")
        self.audio_ctrl = AudioController(
            marker_path=app_data_dir() / "device_mute.json",
            route_marker_path=app_data_dir() / "route_mute.json",
            apps_marker_path=app_data_dir() / "app_mute.json",
            fallback_marker_path=app_data_dir() / "route_fallback_mute.json",
            game_marker_path=app_data_dir() / "game_audio_moved.json",
        )
        # Held for every change to what the audio worker applies (it's taken by
        # _apply_recording_mode below, so it has to exist first).
        self.apply_lock = threading.Lock()
        try:
            game = self.audio_ctrl.game
            still_wanted = bool(self.cfg.get("hide_game_audio", False)) and bool(self.cfg.get("recording_output_id"))
            if still_wanted and game.marker_target() == str(self.cfg.get("recording_output_id")):
                # Still on, same output: carry on (moving it back first would blip it into the headphones).
                game.adopt_marker()
            elif game.restore_from_marker():
                log().info("Moved Geometry Dash's sound back to your headphones (GD Quiet closed while it was moved)")
        except Exception:
            pass
        try:
            if self.audio_ctrl.device.restore_from_marker():
                log().info("Unmuted your output device (GD Quiet closed while it was muted)")
        except Exception:
            pass
        # Apps muted or turned down when GD Quiet last closed (Windows remembers it).
        for controller in (self.audio_ctrl.apps, self.audio_ctrl.route.fallback):
            try:
                fixed = controller.restore_from_marker()
                if fixed:
                    log().info("Unmuted %s (GD Quiet closed while they were muted)", ", ".join(fixed))
            except Exception:
                pass
        try:
            if self.audio_ctrl.route.restore_from_marker():
                log().info("Moved apps back to your headphones (GD Quiet closed while they were moved)")
        except Exception:
            pass
        self._apply_recording_mode()
        self._recording_test: dict[str, Any] | None = None
        self._outputs: list[tuple[str, str, bool]] = []
        self._outputs_at = 0.0
        self._outputs_refreshing = False
        self.discord_ctrl = DiscordDeafenController(
            toggle_cooldown_s=float(self.cfg.get("discord_cooldown_ms", 180)) / 1000.0,
            marker_path=app_data_dir() / "discord_deafened.json",
        )
        # GD Quiet closed unexpectedly while it had you deafened: say so (see left_deafened).
        # Settings > Windows notifications > Do not disturb while muted (and a crash that
        # left it on: turned off now).
        self.dnd = DndSwitch(app_data_dir() / "dnd_on.json")
        self.dnd.recover()
        self._setup_discord_app()   # (Discord deafen > Discord app: exact deafening)
        self._deafen_left_on = self.discord_ctrl.left_deafened()
        if self._deafen_left_on:
            log().info("GD Quiet closed while it had Discord deafened: told the player")
        self._stuck_checked_at = 0.0   # 0: checked on the first idle tick after starting
        self._game_audio_checked_at = 0.0
        self._game_audio_quick_at = 0.0
        self._idle_work_at = 0.0
        self._clip_recording_checked_at = 0.0
        self._apply_cond = threading.Condition()
        self._pending_mute: bool | None = None
        self._pending_fade_volume: float | None = None
        self._pending_stage: float | None = None
        self._force_reapply = False
        self._apply_stop = False
        # Pauses music for apps set to "Pause" on the Audio mixer (and plays it again after).
        self.media = MediaPauser()
        self._media_paused_for: frozenset[str] = frozenset()
        # True while the Audio mixer's "Preview" is playing the mute levels.
        self._previewing = False
        self._preview_id = 0
        self._preview_level_key = ""
        self._apply_thread = threading.Thread(target=self._apply_worker, daemon=True)
        self._apply_thread.start()

        self.reading_lock = threading.Lock()
        self.test_lock = threading.RLock()
        self.test_session = ScreenTestSession(duration_s=float(self.cfg.get("test_duration_s", 30.0)))

        self.current_want_mute = False
        self._current_fade_volume: float | None = None
        # Volume of the mute stage reached before the threshold (Audio mixer), or None.
        self._current_stage: float | None = None
        self.global_hotkey = GlobalHotkeyWatcher(on_trigger=self._on_global_watch_toggle)
        self._watch_hotkey_status = "Inactive"

        self._pending_update: UpdateInfo | None = None
        self._latest_stable: UpdateInfo | None = None
        self._is_beta_build = is_prerelease_version(APP_VERSION)
        self._dismissed_update_version = ""
        self._dismissed_downgrade = False
        # Known problems from GD Quiet's server (status flags and open incidents).
        self._known_problems: dict[str, Any] = {"items": [], "page": "", "sig": ""}
        # When GD Quiet started (the clock runs are saved with): "this session" on the Practice tab.
        self._started_wall = time.time()
        self._update_btn_text = "Check for updates"
        self._footer_message = (
            "GD Quiet closed unexpectedly while it had you deafened on Discord. "
            "If you still are, undeafen in Discord (or press your deafen hotkey)."
            if getattr(self, "_deafen_left_on", False) else ""
        )
        self._updating = False
        # Beta packs (app_betas.py): one found by the update check, a download running, the
        # last problem, and the release list Settings > Beta updates shows.
        self._notify_log_lock = threading.Lock()   # (Recent notifications: app_notify.py)
        self._pending_patch: dict[str, Any] | None = None   # (a stable update pack: app_betas.py)
        self._pack_lock = threading.Lock()
        self._pack_busy = ""
        self._pack_error = ""
        self._beta_releases: list[Any] | None = None
        self._beta_releases_at = 0.0
        self._beta_loading = False
        self._checking_updates = False
        self._update_check_lock = threading.Lock()

        self._last_level_label_raw = ""
        self._level_detection_error = ""
        self._level_scan_status = "idle"
        self._last_level_scan_at = 0.0
        # True while watching is on only because a switched-on level turned it on.
        # Leaving that level pauses watching again; any manual change clears it.
        self._watch_auto_on = False
        self._level_test: dict[str, Any] | None = None
        # Set once a "{levelName} ({levelID})" label has been read this session.
        self._seen_id_labels = False
        self._last_ignored_text = ""
        # The memory label (and level key) GD's own stats are being applied to.
        self._active_memory_label: str | None = None
        self._active_memory_key = ""
        self._gd_stats_saved_at = 0.0
        self._stats_run_start: float | None = None
        self._label_find: dict[str, Any] | None = None
        # Personal bests / attempts for the level being played (see _track_stats).
        self._stats_key = ""
        self._stats_peak = 0.0
        self._stats_low = 0
        self._stats_prev: float | None = None
        self._stats_prev2: float | None = None
        self._stats_best = 0.0
        self._stats_pending: dict[str, dict[str, float]] = {}
        self._stats_last_flush = 0.0

        opening.report("settings", 2, 5, "Your levels")
        self.difficulty_icons = DifficultyIcons(app_data_dir())
        # Difficulty and stars by level ID, for levels not read from game memory.
        self.level_lookup = LevelLookup(app_data_dir())
        self.auth = DiscordAuth(app_data_dir() / "session.bin")
        self.auth.load()
        self._merge_duplicate_levels(reason="startup")
        self.level_sync = LevelSync(
            self.auth, app_data_dir(), self._get_level_profiles, self._replace_level_profiles,
            get_profiles_ref=self._level_profiles_ref,
        )
        # Settings > Backup > Online backup (settings_cloud.py): the settings, saved online.
        self.settings_cloud = SettingsCloud(self.auth, app_data_dir(), self._snapshot_cfg, APP_VERSION)

        # "Share lag stats" (off until turned on, see _stats_loop): before the screen
        # watcher starts, since every reading is noted for it.
        self._stats_lock = threading.Lock()
        self._stats_reset(time.monotonic())
        # Heart rate tab: reads Pulsoid only once its terms are accepted, it's
        # switched on and connected. Everything stays in heart_rate.db on this PC.
        # (Before the watcher and the OBS overlay: both use it from their first reading.)
        self.heart_store = HeartRateStore(app_data_dir() / "heart_rate.db")
        self.heart = HeartRateMonitor(
            self.heart_store, self._heart_source, self._heart_on, self._heart_context, log=log().info,
            open_page=self._open_widget_page,
        )
        self.heart_login: DeviceLogin | None = None
        self.nerves = Nerves()
        self.hype = HypePlayer()   # (before the watcher too)
        self.heart.start()

        # Runs, deaths and alerts: set up before the OBS overlay server and the screen
        # watcher start below, whose threads use them from their first reading (5.4.0
        # restarted the watcher with "no attribute '_last_menu_at'" when it was after).
        opening.report("settings", 3, 5, "Runs and deaths")
        self.runs = RunTracker()
        self._play_init()
        self._rules_init()
        self._addons_init()
        self.deaths = DeathStats(app_data_dir() / "deaths.json")
        self._deaths_saved_at = 0.0
        # Runs by % range (Levels tab): every run with a known start, from 0 or a start position.
        self.run_stats = RunStats(app_data_dir() / "runs.json")
        # Start positions of each level read from game memory (Start positions tab, beta).
        self.startpos_store = StartPosStore(app_data_dir() / "start_positions.json")
        self._sp_seen: Any = None
        self._sp_cache: dict[str, list[float]] = {}
        self._runs_saved_at = 0.0
        self._last_menu_at = 0.0
        self._run_best_before = 0.0
        # Bests seen this session, per level: the saved profile only catches up every
        # few seconds, and a run right after a new best has to beat that new best.
        self._session_bests: dict[str, float] = {}
        self._alert: dict[str, Any] = {"id": 0, "text": ""}
        # Messages while you play (app_popup.py): the ones waiting, and the thread showing them.
        self._popup_lock = threading.Lock()
        self._popup_waiting: list[dict[str, Any]] = []
        self._popup_thread: threading.Thread | None = None
        self._popup_up: tuple[dict[str, Any], float] = ({}, 0.0)
        self._popup_looked = 0.0

        self.obs_clipper = ObsClipper(
            self._obs_clip_settings, log=log().info, get_options=self._obs_clip_options,
            marker_path=app_data_dir() / "obs-recording.json",
            on_saved=self._clip_saved,   # (OBS tab > Post clips in Discord)
        )
        # GD Quiet closed unexpectedly while its own recording ran: stop that recording now.
        if (app_data_dir() / "obs-recording.json").exists():
            threading.Thread(target=self._recover_obs_recording, daemon=True).start()
        self._clip_in_level = False   # what the clipper was last told: in a level or not
        self._clip_out_since: float | None = None   # when the game first read as out of the level
        self.obs_overlay_server = OverlayServer(
            get_status=self._get_obs_overlay_status,
            on_control=self._queue_obs_overlay_control,
            serve_overlay=self._overlay_on,
            on_deck=self._deck_request,
        )

        self._closing = False
        self._force_exit = False
        self._last_audio_enforce_at = 0.0
        self._all_targets: list[MuteTarget] = []
        self._open_processes: list[dict[str, str]] = []
        self._icon_cache: dict[str, str | None] = {}
        self._icons_kept = exe_icons.Kept(app_data_dir() / "app_icons.json")
        self._icons_looked: set[str] = set()   # (your apps that were closed: looked for once)
        self._latest_reading: ScreenReading | None = None
        self._cached_preview_reading_id: int | None = None
        self._cached_preview_url: str | None = None
        self._region_picking = False

        if self.cfg.get("obs_overlay_enabled", False):
            self._start_obs_overlay(persist=False)
        elif self.cfg.get("deck_enabled", False) and self.cfg.get("deck_token"):
            self._sync_local_server()   # Stream Deck links on their own

        opening.report("settings", 4, 5, "Your apps")
        self._apply_watch_toggle_hotkey()
        self._apply_mute_here_hotkey()
        self._refresh_windows()
        self._refresh_target_windows()

        self.watcher = ScreenPercentWatcher(
            get_settings=self._watcher_settings,
            on_reading=self._on_screen_reading,
            on_level_result=self._on_level_result,
        )
        self.watcher.start()
        self.level_sync.start()
        self.settings_cloud.start()
        self.perf = PerformanceMonitor(app_data_dir() / "performance.json", self._perf_context)
        self.perf.start()
        threading.Thread(target=self._stats_loop, daemon=True, name="GDQuiet-LagStats").start()
        threading.Thread(target=self._crash_loop, daemon=True, name="GDQuiet-CrashReports").start()
        threading.Thread(target=self._rules_loop, daemon=True, name="GDQuiet-Rules").start()
        # Settings > Best % and attempts > Save file: read when Geometry Dash saves it.
        threading.Thread(target=self._savefile_loop, daemon=True, name="GDQuiet-SaveFile").start()
        # Settings > Backup > Daily snapshots (only does anything while it's on).
        threading.Thread(target=self._snapshot_loop, daemon=True, name="GDQuiet-Snapshots").start()
        # Discord Rich Presence (only does anything while it's on).
        threading.Thread(target=self._presence_loop, daemon=True, name="GDQuiet-Presence").start()
        # News from the GD Quiet Discord and answers to bug reports (app_community.py).
        threading.Thread(target=self._community_loop, daemon=True, name="GDQuiet-Community").start()
        threading.Thread(target=self._inbox_loop, daemon=True, name="GDQuiet-Friends").start()
        if self.cfg.get("remote_enabled", False):
            threading.Thread(target=self._start_remote, daemon=True).start()   # (Settings > Phone remote)
        if self._stats_source() == "save_file":
            self._stats_source_changed("save_file")
        elif self._coins_wanted():
            self._coins_changed()

        self._background_begin()   # (what you played while GD Quiet was closed: app_background.py)
        self._start_tray_icon()
        atexit.register(self._cleanup_sync)

        if is_packaged_executable():
            cleanup_stale_update_files(current_executable_path())
            self._sync_autostart("at start")
            threading.Thread(target=self._autostart_loop, daemon=True, name="GDQuiet-Autostart").start()
            threading.Thread(target=self._keep_launcher_current, daemon=True).start()

        # The language picked in Settings: downloaded if it isn't on this PC (or is for an older version).
        self._want_language(str(self.cfg.get("language") or ""))

        self._update_thread = threading.Thread(target=self._update_scheduler_loop, daemon=True)
        self._update_thread.start()

    # The window is titled STARTING_TITLE until the page has loaded, then WINDOW_TITLE.
    # The launcher keeps its progress bar up until a window titled "GD Quiet" exists;
    # the window used to exist (blank) seconds before the page in it was ready, so the
    # bar finished and closed and GD Quiet showed up ~5 s later.
    WINDOW_TITLE = "GD Quiet"
    STARTING_TITLE = "GD Quiet (starting)"
    UI_READY_FALLBACK_S = 20.0
    UI_READY_EVERY_TAB_S = 45.0   # (Settings > Preloading on every tab and sub-tab: app-preload.js)

    def attach_window(self, window: webview.Window) -> None:
        self.window = window
        window.events.closing += self._on_window_closing
        # Follow maximizing done outside the button too (Win+Up, snapping): the flag
        # went stale, and the button then took two clicks.
        try:
            window.events.maximized += self._on_window_maximized
            window.events.restored += self._on_window_restored
        except Exception:
            pass
        self._ui_ready = False

        def fallback() -> None:
            # Never stay "starting" (the page failed to load or call in): title it anyway.
            time.sleep(self.UI_READY_EVERY_TAB_S if self.cfg.get("preload") == "full" else self.UI_READY_FALLBACK_S)
            self.ui_ready()

        threading.Thread(target=fallback, daemon=True).start()
        threading.Thread(target=self._ui_watchdog, daemon=True, name="window watchdog").start()

    def preload_progress(self, step: Any = "", done: Any = 0, total: Any = 0, label: Any = "") -> None:
        """The page getting every tab, then every add-on, ready (app-preload.js): shown in the
        launcher's loading window (opening.py)."""
        if step not in ("tabs", "addons") or getattr(self, "_ui_ready", False):
            return
        try:
            opening.report(step, max(0, int(done)), max(0, int(total)), str(label or "")[:80])
        except (TypeError, ValueError):
            pass

    def _preload_pace(self) -> None:
        """Settings > Preloading was changed (or reset): how fast the loading window's bar goes the
        next time (opening.py)."""
        with self.cfg_lock:
            before, self._preload_choice = self._preload_choice, str(self.cfg.get("preload") or "all")
        opening.preload_changed(before, self._preload_choice, len(addons.loaded))

    def draw_unseen(self) -> bool:
        """Have the page drawn while its window is still hidden, so all of it is there the moment
        the window shows (it was drawn only then: you saw it fill in). The page's engine draws
        nothing until its own "visible" is on, which otherwise follows the window's. The page
        asks for it once it's filled in, and then waits for its first pictures (app-preload.js)."""
        if getattr(self, "_ui_ready", False) or self.window is None:
            return False
        try:
            from System import Func, Type
            from System.Reflection import BindingFlags
            from webview.platforms.winforms import BrowserView

            form = BrowserView.instances[self.window.uid]
            view = form.browser.webview

            def on() -> None:
                field = view.GetType().GetField("_coreWebView2Controller", BindingFlags.NonPublic | BindingFlags.Instance)
                field.GetValue(view).IsVisible = True

            form.Invoke(Func[Type](on))
            return True
        except Exception as exc:
            log().info("The page is drawn once the window shows: %s", exc)
            return False

    ACCOUNT_WAIT_S = 2.5

    def preload_account(self) -> bool:
        """Signed in: your role in the GD Quiet Discord known before the window shows (it was asked
        once it was open: the Staff tab and the tags by your name popped in). True if it is."""
        account = self.auth.user_id() or ""
        if not account:
            return False
        end = time.monotonic() + self.ACCOUNT_WAIT_S
        while not self._closing:
            self._discord_status()   # (asks, if it hasn't been)
            known = self._addon_staff
            if known is not None and known[0] == account:
                return bool(known[1])
            if not self._addon_staff_busy or time.monotonic() >= end:
                return False   # (offline, or it takes too long: it shows once it's known, as before)
            time.sleep(0.03)
        return False

    def ui_ready(self) -> None:
        """The page has loaded and shown its first state: take the real title."""
        if getattr(self, "_ui_ready", False) or self.window is None:
            return
        self._ui_ready = True
        self._gui_up.set()
        opened_at = getattr(self, "_window_opening_at", None)
        # The title is set by the window itself: how long that takes is how long the window
        # was busy (white, "Not responding") while its page was already up.
        asked = time.monotonic()
        try:
            self.window.set_title(self.WINDOW_TITLE)
        except Exception:
            pass
        # Before it's shown: "GD Quiet" on the taskbar, and for a pin of it (not the exe's "GDQuietApp").
        taskbar.name_window(self._own_window(), startup_executable_path() if is_packaged_executable() else None)
        if getattr(self, "_show_on_ready", False):
            self._show_on_ready = False
            try:
                if getattr(self, "_minimize_on_ready", False):
                    self.window.show()   # (made hidden: see run_web_app)
                    self.window.minimize()
                elif not self.cfg.get("front_on_open", True) and not self._stays_on_top() and self._show_behind():
                    pass   # (the console's `front off`: it opens behind the other windows)
                elif self._game_running() and self._show_behind():
                    # Geometry Dash is open: behind it until it's known you aren't past your mute %.
                    threading.Thread(target=self._front_unless_past, daemon=True, name="window to the front").start()
                else:
                    self.window.show()
                    self._bring_to_front()
            except Exception:
                pass
        busy = time.monotonic() - asked
        memory_reader.SEARCH_ALLOWED.set()   # (the heavy first search of the game can start now)
        try:
            import beta_overlay

            ok = getattr(beta_overlay, "started_ok", None)   # (8.3.4+: packs that stop the start are set aside)
            if ok:
                ok()
        except Exception:
            pass
        if opened_at is not None:
            took = time.monotonic() - opened_at
            if took >= 8.0 or busy >= 2.0:
                log().warning("The window took %.1f s to open (it didn't respond for %.1f s of that)", took, busy)
            else:
                log().info("Window ready in %.1f s", took)

    # ---- in front as it opens, unless you're past your mute % ----

    FRONT_S = 0.8              # held above every window this long (as the launcher's), then like any window
    FRONT_WAIT_S = 8.0         # with Geometry Dash open, it's behind the game at most this long without a % to go by
    FRONT_LOOK_S = 1.5         # ...and this long once it can be looked for (the game may be minimized, or covered)
    FRONT_LOOKS = 3            # its screen read this many times in a row with no % on it: you're in the menus
    FRONT_BLIP_S = 2.0         # a % gone for less than this is only hard to read for a moment
    FRONT_LEVEL_WAIT_S = 4.0   # how long the level's name gets (it may have its own %)

    def _place_window(self, hwnd: int, after: int) -> bool:
        """SetWindowPos without moving, resizing or giving it the focus. `after`: -1 above
        every window and kept there, -2 no longer kept there, 1 behind them all."""
        return bool(ctypes.windll.user32.SetWindowPos(wintypes.HWND(hwnd), ctypes.c_void_p(after), 0, 0, 0, 0, 0x13))

    def _bring_to_front(self) -> bool:
        """Put GD Quiet's window above all the others for a moment; after that it's like any
        window (unless "Always on top" is on). Never one that's minimized. True if it moved."""
        hwnd = self._own_window()
        if not hwnd:
            return False
        try:
            user32 = ctypes.windll.user32
            if user32.IsIconic(hwnd):
                return False
            self._place_window(hwnd, -1)
            user32.SetForegroundWindow(hwnd)
        except Exception:
            return False
        timer = threading.Timer(self.FRONT_S, self._let_go_of_front, args=(hwnd,))
        timer.daemon = True
        timer.start()
        return True

    def _let_go_of_front(self, hwnd: int) -> None:
        if self._stays_on_top() or self._closing:
            return
        try:
            self._place_window(hwnd, -2)
        except Exception:
            pass

    def _show_behind(self) -> bool:
        """Show the window behind the others, without taking the focus from the game."""
        hwnd = self._own_window()
        if not hwnd:
            return False
        opening.report("window", behind=True)   # (the launcher then doesn't put it in front either)
        try:
            self._place_window(hwnd, 1)
            # (Not SetWindowPos' own "show": the page isn't told about that one, and stays blank.)
            ctypes.windll.user32.ShowWindow(hwnd, 8)   # SW_SHOWNA: where it is, without the focus
            return True
        except Exception:
            return False

    def _game_running(self) -> bool:
        with self.cfg_lock:
            name = str(self.cfg.get("target_process") or "geometrydash.exe")
        return memory_reader.find_game_pid(name) is not None

    def _where_you_are(self) -> tuple[bool, float | None]:
        """(is it known?, the % you're at in a level: None when you aren't in one)."""
        with self.cfg_lock:
            watching = bool(self.cfg.get("watch_enabled", True))
        with self.reading_lock:
            reading = self._latest_reading
        try:
            in_level = self.watcher.in_level   # (from the game's memory: None when that isn't read)
        except Exception:
            in_level = None
        if not watching or in_level is False:
            return True, None
        if reading is not None and reading.percent is not None:
            return True, reading.percent
        if not self._game_running():
            return True, None
        seen_at = getattr(self, "_last_percent_seen_at", None)
        if seen_at is not None and time.monotonic() - seen_at < self.FRONT_BLIP_S:
            return True, self._last_percent_value
        if reading is not None and reading.consecutive_missed_reads >= self.FRONT_LOOKS and not self._memory_not_read_yet():
            return True, None
        return False, None

    def _memory_not_read_yet(self) -> bool:
        """The % is read from Geometry Dash's memory, and the first look through that (held back
        until this window is up) isn't done."""
        try:
            status = self.watcher.memory_status
        except Exception:
            return False
        return status is not None and (status[0] == "idle" or status[1] == memory_reader.WAITING_FOR_WINDOW)

    def _lowest_mute_percent(self, cfg: dict[str, Any]) -> float:
        """The lowest % anything is muted at, whichever level it is."""
        levels = (effective_profile(cfg, p) for p in (cfg.get("level_profiles") or {}).values())
        found = [profile_threshold(p) for p in levels if isinstance(p, dict) and profile_enabled(p)]
        if not self._own_level_pct_only(cfg):
            found.append(float(cfg.get("mute_at_percent", 50.0)))
        return min((pct for pct in found if pct is not None), default=100.0)

    def _past_mute_percent(self, any_level: bool = False) -> bool | None:
        """Past the set % in a level right now (the level's own %, if it has one)? None: can't
        tell yet, as there's nothing to go by, or it depends on which level it is (`any_level`:
        then by the % it would mute at as things are). A finished level (100%) isn't "past":
        there's no run to disturb."""
        known, percent = self._where_you_are()
        if not known:
            return None
        if percent is None or percent >= 100.0:
            return False
        cfg = self._snapshot_cfg()
        if cfg.get("level_label_enabled", False) and not self._active_level_key and not any_level:
            return False if percent < self._lowest_mute_percent(cfg) else None
        zone = self._mute_zone_state(cfg)
        return zone is not None and zone["from"] <= percent

    def _front_unless_past(self) -> None:
        """Geometry Dash is open: bring the window forward once it's known you aren't past
        your mute %. If you are, it stays where it is, behind the game."""
        opened = looking_since = time.monotonic()
        level_end = None
        past = None
        while not self._closing:
            now = time.monotonic()
            past = self._past_mute_percent()
            if past is not None:
                break
            if self._where_you_are()[0]:   # in a level, and it matters which one
                level_end = now + self.FRONT_LEVEL_WAIT_S if level_end is None else level_end
                if now >= level_end:
                    past = self._past_mute_percent(any_level=True)
                    break
            else:
                if self._memory_not_read_yet():
                    looking_since = now
                if now - looking_since >= self.FRONT_LOOK_S or now - opened >= self.FRONT_WAIT_S:
                    break
            time.sleep(0.05)
        if self._closing:
            return
        if not past:
            self._bring_to_front()
            return
        log().info("The window stays behind Geometry Dash: you're past your mute %")
        # "Always on top" was let go of to stay behind: back on once the run is over.
        while self._stays_on_top() and self._past_mute_percent(any_level=True) is not False:
            time.sleep(0.5)
        hwnd = self._own_window() if self._stays_on_top() else 0
        if hwnd:
            try:
                self._place_window(hwnd, -1)
            except Exception:
                pass

    def _stays_on_top(self) -> bool:
        with self.cfg_lock:
            return bool(self.cfg.get("always_on_top", False)) and not self._closing

    # ---- if the window ever stops responding, say what GD Quiet was doing ----

    UI_WATCH_S = 2.0
    UI_HUNG_MS = 1500
    UI_REPORT_GAP_S = 600.0

    def _own_window(self) -> int:
        """GD Quiet's main window (its handle), or 0."""
        user32 = ctypes.windll.user32
        own = os.getpid()
        found: list[int] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd: int, _l: int) -> bool:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == own:
                buf = ctypes.create_unicode_buffer(64)
                user32.InternalGetWindowText(hwnd, buf, 64)   # (doesn't ask the window: safe if it's stuck)
                kind = ctypes.create_unicode_buffer(16)
                user32.GetClassNameW(hwnd, kind, 16)
                # Exactly its title: the heart rate widget's, the mini window's and the dimmer's start
                # the same. (And not opening.py's dot, a plain "Static" there for a second with this one.)
                if buf.value in (self.WINDOW_TITLE, self.STARTING_TITLE) and kind.value.lower() != "static":
                    found.append(hwnd)
                    return False
            return True

        try:
            user32.EnumWindows(each, 0)
        except Exception:
            return 0
        return found[0] if found else 0

    def _ui_watchdog(self) -> None:
        """Every few seconds: does the window still answer? If it stops for more than
        UI_HUNG_MS, write every thread's stack to the log (at most every 10 minutes), so a
        white "Not responding" window can be traced from a bug report."""
        user32 = ctypes.windll.user32
        last_report = -1e9
        while not self._closing:
            time.sleep(self.UI_WATCH_S)
            hwnd = self._own_window()
            if not hwnd:
                continue
            result = ctypes.c_size_t()
            answered = user32.SendMessageTimeoutW(hwnd, 0, 0, 0, 0x0002, self.UI_HUNG_MS, ctypes.byref(result))
            if answered or self._closing or time.monotonic() - last_report < self.UI_REPORT_GAP_S:
                continue
            last_report = time.monotonic()
            log().warning("The window stopped responding. What GD Quiet was doing:\n%s", thread_stacks())

    def _on_window_closing(self) -> bool:
        if self._force_exit:
            self._hide_while_closing()
            self._shutdown_and_save()
            return True
        with self.cfg_lock:
            close_to_tray = bool(self.cfg.get("close_to_tray", False))
        if close_to_tray and self.tray_icon is not None and self.window is not None:
            try:
                self.window.hide()
            except Exception:
                pass
            return False
        self._hide_while_closing()
        self._shutdown_and_save()
        return True

    def _hide_while_closing(self) -> None:
        """pywebview runs this close handler on the window's own thread, so the window
        froze ("Not responding") for the whole cleanup: seconds, more with clips to
        finish. Hidden first, it just goes away while the cleanup runs."""
        single_instance.say_closing()   # (opened again meanwhile, the launcher waits for it)
        if self.window is None:
            return
        try:
            self.window.hide()
        except Exception:
            pass
        taskbar.forget_window(self._own_window())

    def _shutdown_and_save(self) -> None:
        self._console_close()
        self._cleanup_sync()
        self._save_cfg()

    def _snapshot_cfg(self) -> dict[str, Any]:
        with self.cfg_lock:
            return dict(self.cfg)

    def _watcher_settings(self) -> dict[str, Any]:
        """Settings for the screen watcher, plus where the mute zone ends right now."""
        cfg = self._snapshot_cfg()
        if self._rule_threshold_override is not None:
            cfg["mute_at_percent"] = self._rule_threshold_override   # a rule's "mute at" (this attempt)
        cfg["mute_zone_end"] = self._mute_zone_end(cfg)
        return cfg

    def _mute_zone_end(self, cfg: dict[str, Any]) -> float | None:
        """The % where audio comes back mid-run, or None (muted to the end).

        The level you're playing uses its own "unmute at" when it has one (and is
        switched on with its own %); otherwise the overall setting. Only an end
        above the mute % and below 100 makes a zone.
        """
        end: float | None = None
        key = self._active_level_key
        profile = effective_profile(cfg, (cfg.get("level_profiles") or {}).get(key) if key else None)
        if isinstance(profile, dict) and profile_enabled(profile) and profile_threshold(profile) is not None:
            if profile_mutes_to_end(profile):
                return None   # this level: muted to the end
            end = profile_mute_until(profile)
        if end is None:
            try:
                overall = float(cfg.get("mute_until_percent") or 0.0)
            except (TypeError, ValueError):
                overall = 0.0
            end = overall if overall > 0 else None
        try:
            threshold = float(cfg.get("mute_at_percent", 50.0))
        except (TypeError, ValueError):
            threshold = 50.0
        return end if end is not None and threshold < end < 100.0 else None

    def _mute_zone_state(self, cfg: dict[str, Any]) -> dict[str, Any] | None:
        """Overview's "Now" panel: where muting starts and (if it does) ends right now,
        or None when nothing mutes (each level's own %, and this one has none)."""
        cfg = dict(cfg)
        if self._rule_threshold_override is not None:
            cfg["mute_at_percent"] = self._rule_threshold_override
        elif self._own_level_pct_only(cfg) and self._active_level_pct(cfg) is None:
            return None
        try:
            start = float(cfg.get("mute_at_percent", 50.0))
        except (TypeError, ValueError):
            return None
        return {"from": start, "to": self._mute_zone_end(cfg)}

    def _save_cfg(self) -> bool:
        """Save the config: True once it's on disk. A failed write is logged, never raised: it's called
        from the watcher and sync threads too, and the settings stay in memory
        (the next save writes them).

        Only a shallow copy is taken under the settings lock; the JSON is written
        after releasing it. Writing under it held the lock 23 ms with 1,000 levels
        (66 ms with 3,000), and the % watcher waits on that lock every frame.
        Values are replaced, never edited in place, so the copy can't change while
        it's written. The settings lock is let go before _save_lock is taken (never
        the other way round, so a caller holding the settings lock can't deadlock),
        and each copy is numbered so an older one never overwrites a newer one."""
        with self.cfg_lock:
            self._save_seq += 1
            seq = self._save_seq
            snapshot = dict(self.cfg)
        with self._save_lock:
            if seq < self._saved_seq:
                return True   # a newer copy is already on disk
            try:
                save_config(snapshot)
                self._saved_seq = seq
                return True
            except Exception as exc:
                log().error("Couldn't save settings: %s", exc)
                self._footer_message = f"Couldn't save settings: {exc}"
                return False

    # ---- Window actions ----

    # ---- Tray ----

    # ---- State Snapshot for UI ----

    TEST_CHART_POINTS = 400

    # Settings the page never reads, left out of its 4-times-a-second refresh: all the
    # level profiles were sent twice (here and as "levels"), 230 KB with 440 levels.
    PAGE_SKIPS_CFG = ("level_profiles", "goals", "practice_sections", "recording_output_history", "routed_apps_history", "obs_ws_password_enc",
                      "pulsoid_token_enc", "heart_online_key_enc", "heart_widget_url_enc", "google_refresh_enc",
                      "tracker_memory", "rules", "rules_webhook_enc", "deck_token",
                      "discord_app_secret_enc", "discord_app_tokens_enc", "setup_profiles", "remote_token",
                      "background_last", "background_added", "background_messages_key_enc", "friend_inbox", "inbox_had")   # (the Rules tab asks for its rules itself)
    # (google_refresh_enc and tracker_memory are the Tracker add-on's: left out while it isn't there too.)

    def get_state(self, want_preview: bool = True, slim: bool = False, levels_sig: str = "") -> dict[str, Any]:
        """Everything the page shows. `want_preview`: the Screen capture page (the only
        place the capture preview shows) is open; otherwise the preview isn't encoded.
        `slim` (the page's own refresh): settings it never reads are left out.
        `levels_sig`: the `levels_sig` of the levels the page has. When they're still the
        same, "levels" is left out ("levels_same": true): with hundreds of levels they're
        most of the state, and the page asks for it several times a second."""
        with self.cfg_lock:
            cfg_copy = dict(self.cfg)
        overlay_running = self.obs_overlay_server.running and bool(cfg_copy.get("obs_overlay_enabled", False))

        deafened = self.discord_ctrl.deafened_by_us
        apps_muted = self.audio_ctrl.is_muted
        apps_ducked = self.audio_ctrl.is_ducking

        with self.test_lock:
            active_test = self.test_session.active
            completed_test = self.test_session.completed
            remaining = self.test_session.remaining_seconds()
            elapsed = self.test_session.elapsed_seconds()
            duration = self.test_session.duration_s
            valid_reads = self.test_session.valid_reads
            peak = self.test_session.peak_percent
            last_pct = self.test_session.last_percent
            milestones = list(self.test_session.milestones)
            samples = list(self.test_session.samples)
            if len(samples) > self.TEST_CHART_POINTS:
                # Fast memory reading records up to 250 readings a second: the chart only
                # needs a few hundred, and sending them all 4 times a second lagged the window.
                step = len(samples) / self.TEST_CHART_POINTS
                samples = [samples[int(i * step)] for i in range(self.TEST_CHART_POINTS - 1)] + [samples[-1]]
            if active_test and remaining <= 0.0:
                self.test_session.stop()
                active_test = False
                completed_test = True
                self._end_screen_test()
            passed, headline, detail = self.test_session.summary() if completed_test else (False, "", "")

        if active_test:
            st_code, st_head = "testing", f"TESTING ({int(round(duration))}S)"
        elif not cfg_copy.get("watch_enabled", True):
            st_code, st_head = "paused", "WATCHER PAUSED"
        elif apps_muted or deafened:
            st_code, st_head = "muted", "MUTED"
        elif apps_ducked:
            st_code, st_head = "ducking", "DUCKING"
        elif self._game_open() is False:
            st_code, st_head = "closed", "GAME CLOSED"
        else:
            st_code, st_head = "watching", "WATCHING"

        if deafened and apps_muted:
            st_sub = "Apps & Discord: Muted"
        elif deafened:
            st_sub = "Discord: Deafened" + (" · Apps Ducked" if apps_ducked else "")
        elif apps_muted:
            st_sub = "Apps: Muted"
        elif apps_ducked:
            st_sub = "Apps: Ducked"
        elif not cfg_copy.get("watch_enabled", True):
            st_sub = "Waiting for a run"
        elif st_code == "closed":
            st_sub = "Open Geometry Dash to start"
        else:
            st_sub = "Audio & Discord: Clear"

        with self.reading_lock:
            reading = self._latest_reading

        if reading is not None:
            diag, _ = format_ocr_diagnostics(reading)
            reading_dict = {
                "percent": reading.percent,
                "raw_text": reading.raw_text,
                "should_mute": reading.should_mute,
                "is_playing": reading.is_playing,
                "status_text": reading.status_text,
                "scan_ms": reading.scan_ms,
                "diagnostic": diag,
                "preview_data_url": self._get_preview_data_url(reading) if want_preview else None,
            }
        else:
            self._cached_preview_url = None
            self._cached_preview_reading_id = None
            reading_dict = {
                "percent": None,
                "raw_text": "",
                "should_mute": False,
                "is_playing": False,
                "status_text": "Waiting for Geometry Dash..." if cfg_copy.get("watch_enabled", True) else "Screen watcher paused",
                "scan_ms": 0.0,
                "diagnostic": "Raw OCR: (waiting)",
                "preview_data_url": None,
            }

        reg = cfg_copy.get("custom_region")
        if cfg_copy.get("watch_mode") == "custom_region" and isinstance(reg, dict):
            capture_short = str(reg.get("preset")) if reg.get("preset") else "Custom"
        else:
            capture_short = "Auto"

        if active_test:
            test_status_text = f"{remaining:4.1f}s left"
            verdict = "Test running — switch to Geometry Dash and play a level!"
        elif completed_test:
            test_status_text = f"Done ({int(round(duration))}s)"
            verdict = f"{headline} — {detail}"
        else:
            test_status_text = "Ready to test"
            verdict = (
                'Start a level in Geometry Dash with "Show Percentage" enabled, '
                f"then select Start {int(round(duration))}s test."
            )

        pending_upd = None
        show_banner = False
        if self._pending_update is not None and self._pending_update.update_available:
            pending_upd = {
                "latest_version": self._pending_update.latest_version,
                "tag_name": self._pending_update.tag_name,
                "release_notes": self._pending_update.release_notes or "",
            }
            show_banner = self._pending_update.latest_version != self._dismissed_update_version

        profile_count = len(cfg_copy.get("level_profiles") or {})
        if not cfg_copy.get("level_label_enabled", False):
            level_det_status = "Level label reading is off"
        elif self._level_detection_error:
            level_det_status = f"Level label error: {self._level_detection_error[:80]}"
        elif _memory_level_on(cfg_copy):
            level_det_status = f"Reading the level from game memory · {profile_count} saved profiles"
        else:
            level_det_status = f"Reading Eclipse level label · {profile_count} saved profiles"
        active_profile = (
            f"Level profile: {self._active_level_name}"
            if self._active_level_name
            else "No level detected yet"
        )
        level_region = cfg_copy.get("level_label_region")
        if isinstance(level_region, dict) and level_region.get("kind"):
            level_region_desc = "Custom box (also checks above and below it)"
        else:
            level_region_desc = "Default · left 30% of the game window"

        latest_stable_dict = (
            {
                "version": self._latest_stable.latest_version,
                "tag_name": self._latest_stable.tag_name,
                "is_downgrade": self._latest_stable.is_downgrade,
                "release_notes": self._latest_stable.release_notes or "",
            }
            if self._latest_stable is not None
            else None
        )
        show_downgrade_banner = bool(
            self._is_beta_build
            and not cfg_copy.get("beta_updates", False)
            and not self._dismissed_downgrade
            and self._latest_stable is not None
            and self._latest_stable.is_downgrade
        )

        levels = self._levels_state(cfg_copy)
        # (The list is the same object until a level changes: its signature is only worked out again
        # then. Hashing all of it 4 times a second took most of get_state's time with a few hundred levels.)
        memo = getattr(self, "_levels_sig_memo", None)
        if memo is not None and memo[0] is levels:
            lsig = memo[1]
        else:
            lsig = hashlib.blake2b(json.dumps(levels, sort_keys=True, default=str).encode("utf-8"), digest_size=8).hexdigest()
            self._levels_sig_memo = (levels, lsig)
        state = {
            "app_version": APP_VERSION,
            "is_beta_build": self._is_beta_build,
            "dnd_available": self.dnd.available,
            "latest_stable": latest_stable_dict,
            "show_downgrade_banner": show_downgrade_banner,
            "go_back": self._go_back_state(),
            "coins_total": self._coins_total,
            "config_path": str(config_path()),
            "cfg": {k: v for k, v in cfg_copy.items() if k not in self.PAGE_SKIPS_CFG} if slim else cfg_copy,
            "status": {
                "code": st_code,
                "headline": st_head,
                "sub": st_sub,
                "game_open": self._game_open(),
                "deafened_by_us": deafened,
                # (The Overview's dial: "muted" is apps or Discord; these say which.)
                "apps_muted": bool(apps_muted),
                "apps_ducked": bool(apps_ducked),
            },
            "reading": reading_dict,
            "targets": [
                {
                    "process_name": t.process_name,
                    "display_name": t.display_name,
                    "window_titles": list(t.window_titles),
                    "has_audio": t.has_audio,
                    "currently_muted": t.currently_muted,
                    "icon_data_url": self._icon_cache.get(t.process_name.lower()),
                }
                for t in self._all_targets
            ],
            "open_processes": list(self._open_processes),
            "capture_short": capture_short,
            "region_description": self._describe_region_mode(),
            "watch_hotkey_status": self._watch_hotkey_status,
            "mute_here_hotkey_status": self._mute_here_status,
            "undo": self._undo_state(),
            # Hotkeys saved before GD's keys were refused: shown as warnings.
            "hotkey_warnings": {
                "deafen": hotkey_problem(cfg_copy.get("deafen_hotkey"), "deafen"),
                "watch": hotkey_problem(cfg_copy.get("watch_toggle_hotkey"), "watch"),
            },
            "active_level_profile": active_profile,
            "mute_zone": self._mute_zone_state(cfg_copy),
            "discord_app": self._discord_app_state(cfg_copy),
            "level_detection_status": level_det_status,
            "level_label": {
                "region_description": level_region_desc,
                "last_raw": self._last_level_label_raw,
                "active_level": self._active_level_name,
                "scan_status": self._level_scan_status_text(cfg_copy),
                "mute_gate": self._level_mute_gate_text(cfg_copy),
                # The Overview slider with each level's own %: the level it sets.
                "own_pct_only": self._own_level_pct_only(cfg_copy),
                "level_pct": self._active_level_pct(cfg_copy),
                "test": self._level_test,
                "find": self._label_find,
            },
            "account": self.auth.to_state(),
            "level_sync": self.level_sync.to_state(),
            "levels": levels,
            "levels_sig": lsig,
            "replay_year": self._replay_year(),   # (GD Replay's tab and banner: in its weeks only)
            "background": self._background_summary(cfg_copy),   # (Overview: while GD Quiet was closed)
            "staff_banner": self._staff_banner(),
            "terms_new": [t["title"] for t in self._terms_to_agree()],
            "inbox": self._inbox_state(),               # (the envelope at the top)
            "discord_member": self._discord_member(),   # (in the GD Quiet Discord; None: not known)
            "discord_rank": self._discord_rank(),       # (the sidebar's badge by your name)
            "discord_invite": DISCORD_INVITE,
            "discord_roles": self._discord_roles(),     # (your roles there, for the account card)
            "discord_booster": bool(self._discord_status().get("booster")),   # (boosting it: the badge, the theme)
            "discord_gifted": bool(self._discord_status().get("gifted")),     # (the perks without boosting: the theme)
            "gift_banner": self._gift_banner(),
            "discord_perks": list(self._discord_status().get("perks") or []),
            "staff": self._staff_state(),               # (the Staff tab: which parts show)
            "help": self._help_state(),                 # (your questions in its #help forum)
            "challenge": self._challenge_state(),       # (the weekly challenge, for the Overview)
            "autostart_note": self._autostart_note,
            "demon_lists": self._lists_state(cfg_copy),
            "platformer": self._platformer_state(cfg_copy),
            "features": self._features_state(cfg_copy),
            "level_categories": categories_of(cfg_copy),
            "level_category_settings": {c: category_settings(cfg_copy, c) for c in categories_of(cfg_copy)},
            "difficulties": [
                {
                    "id": d,
                    "name": DIFFICULTY_NAMES[d],
                    "start_pct": (cfg_copy.get("level_difficulty_start_pct") or {}).get(d)
                    if isinstance(cfg_copy.get("level_difficulty_start_pct"), dict) else None,
                }
                for d in DIFFICULTIES
            ],
            "memory_reading": self._memory_reading_state(cfg_copy),
            "known_problems": self._known_problems_state(cfg_copy),
            "windows_language": windows_language(),
            "language_pack": self._language_state(cfg_copy),
            "save_file": self._save_file_state(cfg_copy),
            "setups": self._setups_state(cfg_copy),
            "clip_post": self._clip_post_state(cfg_copy),
            "sounds": self._sounds_state(cfg_copy),
            "snapshots": self._snapshots_state(cfg_copy),
            "presence": self._presence_state(cfg_copy),
            "remote": self._remote_state(cfg_copy),
            "owner": self._is_owner(),   # (Settings > Creator tools shows)
            "backup": self._backup_state(),
            "pending_update": pending_upd,
            "show_update_banner": show_banner,
            "update_btn_text": self._update_btn_text,
            "updating": self._updating,
            "checking_updates": self._checking_updates,
            "footer_message": self._footer_message,
            "refusals": self._refusals,
            "recording_test": self._recording_test,
            "recording": self._recording_state(),
            "mixer": self._mixer_state(cfg_copy),
            "obs_clips": self._obs_clip_state(cfg_copy),
            "overlay_style": clean_overlay_style(cfg_copy.get("overlay_style")),
            "obs": {
                "running": overlay_running,
                "url": self.obs_overlay_server.url,
                "status_text": f"Running locally on {self.obs_overlay_server.url}" if overlay_running else "Stopped",
            },
            "deck": self._deck_state(),
            "test": {
                "active": active_test,
                "completed": completed_test,
                "passed": passed,
                "ratio": max(0.0, min(1.0, elapsed / duration if duration > 0 else 1.0)) if (active_test or completed_test) else 0.0,
                "duration_s": duration,
                "status_text": test_status_text,
                "last_percent": last_pct,
                "peak_percent": peak,
                "valid_reads": valid_reads,
                "milestones": milestones,
                "samples": samples,
                "verdict": verdict,
            },
        }
        if levels_sig and levels_sig == lsig:
            del state["levels"]
            state["levels_same"] = True
        return state

    # ---- Settings & Controls ----

    # Messages for a value that couldn't be used. Each input handler clears the last
    # one first: it stayed on screen after a correct value, as if that was refused.
    INPUT_ERRORS = ("That needs to be a number.", "Unmute at needs to be above the mute %",
                    "Unmute again at only works above", "Muting at 100% does nothing while")

    _refusals = 0
    _footer_text = ""
    _hearing = threading.local()

    # What the bottom of the window says. Any thread writes it (an update's download, a rule, a button).
    @property
    def _footer_message(self) -> str:
        return self._footer_text

    @_footer_message.setter
    def _footer_message(self, message: str) -> None:
        self._footer_text = message
        said = getattr(self._hearing, "said", None)
        if said is not None:
            said.append(message)

    @contextmanager
    def _what_it_says(self) -> Iterator[list[str]]:
        """What this thread puts at the bottom of the window meanwhile (the Staff console: what the method it
        ran said). The window's own text isn't touched, and what other threads say isn't in it."""
        said: list[str] = []
        self._hearing.said = said
        try:
            yield said
        finally:
            self._hearing.said = None

    def _refused(self, message: str) -> dict[str, Any]:
        """Nothing was changed, and why. The page reads the count, so it doesn't say "Saved"."""
        self._footer_message = message
        self._refusals += 1
        return self.get_state()

    def _clear_input_error(self) -> None:
        if self._footer_message.startswith(self.INPUT_ERRORS):
            self._footer_message = ""

    # The page's own small choices (folded and hidden level categories, open sidebar
    # groups, open start position groups...). WebView2 runs in private mode, so its
    # localStorage is gone at every start: the page keeps a copy here instead.
    PAGE_PREF_KEYS = 60
    PAGE_PREF_SIZE = 20000

    def get_page_prefs(self) -> dict[str, str]:
        with self.cfg_lock:
            prefs = self.cfg.get("page_prefs")
            return dict(prefs) if isinstance(prefs, dict) else {}

    def set_page_pref(self, key: Any, value: Any) -> bool:
        if not (isinstance(key, str) and key.startswith("gdq-") and len(key) <= 64
                and re.fullmatch(r"[a-z0-9-]+", key)):
            return False
        if value is not None and not (isinstance(value, str) and len(value) <= self.PAGE_PREF_SIZE):
            return False
        with self.cfg_lock:
            old = self.cfg.get("page_prefs")
            prefs = dict(old) if isinstance(old, dict) else {}
            if value is None:
                if key not in prefs:
                    return True
                prefs.pop(key, None)
            else:
                if prefs.get(key) == value:
                    return True
                if key not in prefs and len(prefs) >= self.PAGE_PREF_KEYS:
                    return False
                prefs[key] = value
            self.cfg["page_prefs"] = prefs
        self._save_cfg()
        return True

    def set_threshold(self, pct: Any) -> dict[str, Any]:
        self._clear_input_error()
        clamped = _finite_pct(pct)
        if clamped is None:
            return self._refused("That needs to be a number.")
        with self.cfg_lock:
            if self._own_level_pct_only():
                # Each level has its own %: this is the % of the level being played.
                problem = self._set_active_level_pct(clamped)
                if problem:
                    return self._refused(problem)
            else:
                self.cfg["mute_at_percent"] = clamped
                self._sync_active_level_threshold(clamped)
            unmute_100 = bool(self.cfg.get("unmute_at_100", True))
        self._save_cfg()
        if clamped >= 99.95 and unmute_100:
            # Muting at 100% and unmuting at 100% cancel out: it never muted, silently.
            self._footer_message = "Muting at 100% does nothing while \"Unmute at 100%\" is on. Turn that off to mute the ending."
        return self.get_state()

    # Kept by GD Quiet itself (levels, histories, IDs, devices): the page changes
    # them through their own actions, never as a plain setting.
    PAGE_NEVER_SETS = ("level_profiles", "rules", "recording_output_history", "routed_apps_history", "stats_install_id",
                       "heart_ble_address", "heart_ble_name", "heart_widget_host", "google_refresh_enc",
                       "tracker_sheet_id", "tracker_sheet_title", "tracker_tab", "tracker_memory", "tracker_last_sync",
                       "rules_webhook_enc", "deck_token", "level_categories", "mute_here_hotkey",
                       "level_category_settings", "discord_app_id", "discord_app_secret_enc", "discord_app_tokens_enc",
                       "discord_deafen_mode", "startpos_done", "page_prefs",
                       "setup_profiles", "setup_profile_active", "custom_sounds", "remote_token",
                       "beta_updates", "addons_wanted", "addons_moved", "addons_beta", "leaderboard_to_save",
                       "background_messages_key_enc", "friend_inbox", "inbox_had")

    def set_setting(self, key: str, value: Any) -> dict[str, Any]:
        self._clear_input_error()
        if key not in DEFAULT_CONFIG:
            log().warning("Ignored unknown setting %r", key)
            return self.get_state()
        if key in self.PAGE_NEVER_SETS or key in addons.page_never_sets:
            log().warning("Ignored setting %r: only GD Quiet itself changes it", key)
            return self.get_state()
        if key not in _NUMERIC_BOUNDS:
            ok, fixed = checked_setting(key, value)
            if not ok:
                # The wrong kind of value (text for an on/off switch: "false" counted as on;
                # a list for the GD version crashed this; text for the levels broke the page).
                log().warning("Ignored setting %r: wrong kind of value (%s)", key, type(value).__name__)
                return self.get_state()
            value = fixed
        if key == "hidden_tabs":
            # Tab names only; Overview and Settings can't be hidden (or you couldn't get back).
            value = sorted({str(v) for v in value if isinstance(v, str) and v.isalnum() and len(v) <= 20}
                           - {"overview", "settings"})
        if key in _NUMERIC_BOUNDS:
            try:
                parsed = float(value)
            except (TypeError, ValueError):
                return self._refused("That needs to be a number.")
            if parsed != parsed or parsed in (float("inf"), float("-inf")):
                return self._refused("That needs to be a number.")
        if key == "memory_gd_version" and value not in GD_VERSIONS:
            return self.get_state()
        if key == "language" and value not in UI_LANGUAGES:
            return self.get_state()
        if key == "long_texts" and value not in LONG_TEXTS:
            return self.get_state()
        if key == "ui_tabs" and value not in UI_TABS:
            return self.get_state()
        if key == "preload" and value not in PRELOAD:
            return self.get_state()
        if key == "theme" and value not in THEMES:
            return self.get_state()
        if key in ("accent_color", "profile_color"):
            # A colour as #rrggbb, or "" for the usual one (supporters' extras: the page shows them).
            text = str(value or "").strip().lower()
            if text and not (len(text) == 7 and text[0] == "#" and all(c in "0123456789abcdef" for c in text[1:])):
                return self.get_state()
            value = text
        if key in addons.choices and value not in addons.choices[key]:   # (a beta add-on's settings)
            return self.get_state()
        if key == "platformer_mode" and value not in PLATFORMER_MODES:
            return self.get_state()
        if key == "text_size" and value not in TEXT_SIZES:
            return self.get_state()
        if key == "snow" and value not in SNOW or key == "snow_pile" and value not in SNOW_PILE or key == "popup_sound" and value not in popup.SOUNDS:
            return self.get_state()
        if key == "side_card_extra" and value not in SIDE_CARD_KINDS:
            return self.get_state()
        if key == "audio_mode" and value not in ("mute", "duck"):
            return self.get_state()
        if key == "level_stats_source" and value not in STATS_SOURCES:
            return self.get_state()
        if key == "fade_in_mode" and value not in ("off", "slow", "fast"):
            return self.get_state()
        if key == "app_mute_volumes":
            value = clean_app_volumes(value)
        if key == "mute_stages":
            value = clean_stages(value)
        if key == "pause_apps":
            value = clean_app_list(value)
        if key == "overlay_style":
            value = clean_overlay_style(value)
        if key == "obs_ws_password_enc":
            return self.get_state()   # only set_obs_password() stores it (encrypted)
        if key == "background_messages":
            return self.set_background_messages(value)   # (gets the Watcher's key, or takes it back)
        if key == "deck_enabled":
            return self.set_deck_enabled(value)
        if key == "remote_enabled":
            return self.set_remote_enabled(value)   # (makes the link's key, starts the server)   # (makes the links' key, starts the local server)
        if key in ("pulsoid_token_enc", "heart_online_id", "heart_online_key_enc", "heart_rate_accepted",
                   "heart_widget_url_enc", "heart_widget_host"):
            return self.get_state()   # only the Heart rate tab's own actions set these
        if key in ("memory_read_speed", "memory_level_speed") and value not in ("fast", "normal", "saver"):
            return self.get_state()
        if key == "levels_sort" and value not in ("name", "recent", "best", "attempts", "difficulty", "threshold"):
            return self.get_state()
        if key == "levels_filter" and value not in ("all", "favorites", "demons", "on", "off", "zone") and not (
            isinstance(value, str) and value.startswith("cat:") and 4 < len(value) <= 44
        ):
            return self.get_state()
        if key in ("background_on", "background_terms", "background_agreed_at", "background_autostart", "background_paused_until", "background_last", "background_added"):
            return self.get_state()   # only GD Quiet Watcher's own actions set these (its terms are agreed to there)
        if key == "terms_agreed":
            return self.get_state()   # only accept_terms() does, for terms that were on screen
        if key == "memory_reading_accepted":
            if value:
                # Only accept_memory_reading() turns this on (after the warning is read).
                return self.get_state()
            return self.withdraw_memory_reading()
        if key in MEMORY_READ_KEYS and value:
            with self.cfg_lock:
                accepted = bool(self.cfg.get("memory_reading_accepted", False))
            if not accepted:
                return self._refused("Read the warning on the Game memory page and accept it first.")
        if key in _NUMERIC_BOUNDS:
            min_v, max_v, is_int = _NUMERIC_BOUNDS[key]
            parsed = float(value)
            clamped = max(min_v, min(max_v, parsed))
            value = int(round(clamped)) if is_int else round(clamped, 3)
        if key == "mute_at_percent":
            return self.set_threshold(value)   # with each level's own %, it's the level's
        if key not in ("deafen_hotkey", "watch_toggle_hotkey", "mute_here_hotkey"):
            log().info("Setting changed: %s = %r", key, value)

        with self.cfg_lock:
            self.cfg[key] = value
            if key == "keep_audio_in_recordings":
                self.cfg["keep_audio_in_recordings_chosen"] = True
            # Best % and attempts: GD's own numbers (memory or the save file) or GD Quiet's count.
            if key == "level_stats_source":
                self.cfg["memory_read_stats"] = value != "screen"
            if key == "memory_read_stats":
                self.cfg["level_stats_source"] = "memory" if value else "screen"
            if key == "recording_output_id" and value:
                self._remember_recording_output(str(value))
            turn_on_levels = (
                key in ("memory_read_level_id", "memory_read_level_name") and bool(value)
                and not self.cfg.get("level_label_enabled", False)
            )
            if turn_on_levels:
                # Reading the level needs level detection on; memory replaces the Eclipse label.
                self.cfg["level_label_enabled"] = True
        self._save_cfg()
        if turn_on_levels:
            log().info("Setting changed: level_label_enabled = True (for memory level reading)")

        if key == "preload":
            self._preload_pace()
        if key in ("obs_clip_enabled", "obs_clip_long_attempts", "obs_clip_on_best", "obs_clip_on_complete"):
            self._refresh_clip_recording()
        if key == "dnd_while_muted":
            # Switched on while muted: on now. Switched off: what GD Quiet turned on goes off.
            self.dnd.want(bool(value) and bool(self.current_want_mute))
        if key == "hide_game_audio":
            with self.apply_lock:
                self._apply_game_audio()
            log().info("Geometry Dash's sound %s", "moved to the recording output" if value else "back on your headphones")
        if key in ("audio_mode", "keep_audio_in_recordings", "recording_output_id"):
            self._apply_recording_mode()
            # Under apply_lock, like the audio worker's own restores: without it, this
            # could undo a mute the worker was putting on at the same moment.
            with self.apply_lock:
                if self.audio_ctrl.has_active_effect:
                    self.audio_ctrl.restore()
            with self._apply_cond:
                self._force_reapply = True
                self._apply_cond.notify_all()
        elif key in ("ducking_volume", "app_mute_volumes", "mute_stages"):
            self._reapply_if_active()
        elif key == "discord_cooldown_ms":
            self.discord_ctrl.set_cooldown_ms(float(value))
        elif key == "test_duration_s":
            with self.test_lock:
                self.test_session.duration_s = float(value)
        elif key == "show_background_audio":
            self._refresh_windows()
        elif key == "rules_enabled" and not value:
            self._rules_clear_attempt()   # a rule's mute for this attempt ends with the switch
        elif key == "remote_port" and self.cfg.get("remote_enabled", False):
            self._stop_remote()   # (on the new port: also when it couldn't start on the old one)
            self._start_remote()
        elif key == "auto_snapshots" and value:
            self.snapshot_now()   # today's straight away
        elif key == "read_coins":
            self._coins_changed()
        elif key == "background_coins":
            self._coins_note()   # (on: from the coins you have now; off: they aren't kept)
        elif key in ("level_stats_source", "memory_read_stats"):
            self._stats_source_changed(str(self.cfg.get("level_stats_source") or ""))
        elif key == "language":
            self._want_language(str(value), force=True)
        elif key == "watch_enabled":
            self._watch_auto_on = False
            self._tray_audio_override = None
            if not value:
                self._apply_mute_state(False)
        elif key == "always_on_top":
            self._apply_window_preferences()
        elif key == "start_with_windows":
            self._apply_start_with_windows(bool(value))
        elif key == "leaderboard_public":
            self._apply_leaderboard_setting(bool(value))
        elif key in ("discord_demon_role", "discord_dm_addons", "discord_dm_races", "discord_dm_help", "discord_dm_challenge",
                     "discord_dm_updates", "discord_dm_news", "profile_color"):
            self._apply_link_setting()
        elif key == "challenge_join":
            self._apply_challenge_setting(bool(value))
        elif key == "mute_until_percent" and value:
            with self.cfg_lock:
                threshold = float(self.cfg.get("mute_at_percent", 50.0))
            if float(value) <= threshold or float(value) >= 100:
                self._footer_message = (
                    f"Unmute again at only works above the mute % ({threshold:g}%) and below 100%."
                )
        elif key == "auto_deafen" and not value:
            if self.discord_ctrl.deafened_by_us:
                with self.cfg_lock:
                    hk = self.cfg.get("deafen_hotkey")
                self.discord_ctrl.set_deafened(False, hk, False)
        elif key == "level_label_enabled":
            if not value:
                self._active_level_name = ""
                self._active_level_key = ""
                self._active_level_difficulty = None
                self._last_level_label_raw = ""
                self._level_detection_error = ""
                self._level_scan_status = "idle"
                self._last_level_scan_at = 0.0
                self._level_test = None

        return self.get_state()

    def _pre_active(self) -> bool:
        """Apps are being turned down before the threshold (a fade or a mute stage)."""
        return self._current_fade_volume is not None or self._current_stage is not None

    def _mixer_profile(self, cfg: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """The switched-on level being played, whose own mixer levels are used (else None)."""
        cfg = self.cfg if cfg is None else cfg
        if not cfg.get("level_label_enabled", False) or not self._active_level_key:
            return None
        profile = (cfg.get("level_profiles") or {}).get(self._active_level_key)
        return profile if isinstance(profile, dict) and profile_enabled(profile) else None

    def _pause_targets(self) -> frozenset[str]:
        """Selected apps set to "Pause" on the Audio mixer (cfg_lock held)."""
        selected = {str(a).lower() for a in self.cfg.get("selected_apps") or []}
        return frozenset(selected & {str(a).lower() for a in self.cfg.get("pause_apps") or []})

    def _sync_media_pause(self, wanted: frozenset[str]) -> None:
        """Pause the music of `wanted` apps once per mute (not on every re-apply,
        so pressing play yourself mid-run sticks), and play it again after."""
        try:
            dropped = self._media_paused_for - wanted
            if wanted and dropped:
                # Apps taken off the list (or set back to mute) mid-run: their music plays again now.
                resumed = self.media.resume(dropped)
                if resumed:
                    log().info("Played music again: %s", ", ".join(resumed))
                self._media_paused_for = self._media_paused_for & wanted
            if wanted and wanted != self._media_paused_for:
                self.media.pause(wanted - self._media_paused_for)
                self._media_paused_for = wanted
            elif not wanted and self._media_paused_for:
                self._media_paused_for = frozenset()
                resumed = self.media.resume()
                if resumed:
                    log().info("Played music again: %s", ", ".join(resumed))
        except Exception as exc:
            log().warning("Couldn't pause or play music: %s", exc)

    def _reapply_if_active(self) -> None:
        """Use changed levels right away if GD Quiet is muting, fading or previewing now."""
        if self._previewing:
            self._apply_preview_levels()
        elif self.current_want_mute or self._pre_active():
            with self._apply_cond:
                self._force_reapply = True
                self._apply_cond.notify_all()

    # ---- Apps ----

    def _refresh_windows(self) -> None:
        with self.cfg_lock:
            include_bg = bool(self.cfg.get("show_background_audio", False))
        targets = list_mute_targets(include_background_audio=include_bg)
        missing = {t.process_name.lower() for t in targets if t.process_name.lower() not in self._icon_cache}
        if missing:
            exe_by_proc: dict[str, str] = {}
            try:
                for proc in psutil.process_iter(["name", "exe"]):
                    pname = str(proc.info.get("name") or "").lower()
                    if pname in missing and pname not in exe_by_proc:
                        exe_path = proc.info.get("exe")
                        if exe_path:
                            exe_by_proc[pname] = str(exe_path)
            except Exception:
                pass
            for pname in missing:
                # (One that Windows doesn't say the program of, like one run as administrator, is looked for.)
                self._icon_cache[pname] = exe_icons.from_exe(exe_by_proc.get(pname) or exe_icons.find_exe(pname))
        self._all_targets = targets
        with self.cfg_lock:
            yours = {str(a).lower() for a in self.cfg.get("selected_apps") or []} - self._icons_looked
        if yours:
            self._icons_looked |= yours
            threading.Thread(target=self._icons_of_yours, args=(yours,), daemon=True, name="GDQuiet-Icons").start()

    def _icons_of_yours(self, apps: set[str]) -> None:
        """The icons of apps on your list that aren't open, so they're not a letter or a drawing: where they're
        installed, or remembered from when they were open."""
        for app in sorted(apps):
            if not self._icon_cache.get(app):
                icon = exe_icons.from_exe(exe_icons.find_exe(app)) or self._icons_kept.get(app)
                if icon:
                    self._icon_cache[app] = icon
        self._icons_kept.keep({a: icon for a in sorted(apps) if (icon := self._icon_cache.get(a))})

    # ---- Capture & Region ----

    def _refresh_target_windows(self) -> None:
        raw = list_open_window_processes()
        normalized: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in raw:
            if isinstance(item, (tuple, list)) and len(item) >= 2:
                val = str(item[0]).strip().lower()
                lbl = str(item[1]).strip() or val
            else:
                val = str(item).strip().lower()
                lbl = val
            if val and val not in seen:
                seen.add(val)
                normalized.append({"value": val, "label": lbl})
        with self.cfg_lock:
            cur = str(self.cfg.get("target_process") or "geometrydash.exe").lower()
        if cur and cur not in seen:
            normalized.insert(0, {"value": cur, "label": cur})
        self._open_processes = normalized

    # ---- Processing tab ----

    def _perf_context(self) -> dict[str, Any]:
        """What the performance monitor needs each sample (called from its thread)."""
        with self.cfg_lock:
            enabled = bool(self.cfg.get("memory_reading_accepted", False) and self.cfg.get("perf_enabled", True))
            ping = bool(self.cfg.get("perf_ping_enabled", False))
            process = str(self.cfg.get("target_process") or "geometrydash.exe")
            version = str(self.cfg.get("memory_gd_version") or "auto")
        watcher = getattr(self, "watcher", None)
        try:
            in_level = watcher.in_level if watcher is not None else None
        except Exception:
            in_level = None
        return {
            "enabled": enabled,
            "ping": ping,
            "process": process,
            "version": version,
            "level_key": self._active_level_key,
            "level_name": self._active_level_name,
            "in_level": in_level is True,
        }

    def get_performance(self) -> dict[str, Any]:
        """Everything the Processing tab shows (polled while it's open)."""
        with self.cfg_lock:
            accepted = bool(self.cfg.get("memory_reading_accepted", False))
            enabled = bool(self.cfg.get("perf_enabled", True))
            ping = bool(self.cfg.get("perf_ping_enabled", False))
        data = self.perf.snapshot(ping_on=ping)
        data.update({"accepted": accepted, "enabled": enabled})
        return data

    def reset_performance(self) -> dict[str, Any]:
        self.perf.reset()
        log().info("Processing stats reset")
        return self.get_performance()

    def get_difficulty_icons(self) -> dict[str, str]:
        """Difficulty faces from the player's own Geometry Dash (empty until it's been found)."""
        with self.cfg_lock:
            target = str(self.cfg.get("target_process") or "geometrydash.exe")
        try:
            return self.difficulty_icons.get(target)
        except Exception:
            return {}

    # ---- 30s Screen Test ----

    # ---- Screen Reading & Audio Pipeline ----

    # ---- Personal bests ----

    # ---- Runs, deaths and alerts ----

    # ---- Start with Windows ----

    AUTOSTART_CHECK_S = 300.0     # how often the Windows startup entry is checked while GD Quiet runs
    _autostart_note = ""          # Settings > Start with Windows: a problem with it, for the page

    def _sync_autostart(self, when: str = "") -> None:
        """Keep the Windows startup entry matching the setting (and this exe's path).
        Checked at start, every few minutes and at close: an entry gone missing while the
        setting was on (another program's clean-up, or anything else) is put back, and said
        in the log, so Start with Windows doesn't quietly stop working."""
        with self.cfg_lock:
            wanted = bool(self.cfg.get("start_with_windows", False))
        exe = startup_executable_path()
        have = autostart.current_command()
        at = f" ({when})" if when else ""
        if wanted and have != autostart.command_for(exe):
            if not autostart.set_autostart(True, exe):
                log().warning("Start with Windows: Windows didn't allow adding the startup entry%s", at)
            elif have is None:
                log().info("Start with Windows: the startup entry was missing, added it again%s", at)
            else:
                log().info("Start with Windows: the startup entry now opens this install%s", at)
        elif not wanted and have is not None:
            autostart.set_autostart(False, None)
        problem = ""
        if wanted and autostart.current_command() is None:
            problem = "Windows didn't allow adding GD Quiet to its startup list. Turn this off and on again to try again."
        elif wanted and autostart.disabled_in_windows():
            problem = "GD Quiet is switched off in Windows' own startup list, so Windows skips it. Turn it on in Task Manager > Startup apps."
        self._autostart_note = problem

    def _autostart_loop(self) -> None:
        while not self._closing:
            for _ in range(int(self.AUTOSTART_CHECK_S)):
                if self._closing:
                    return
                time.sleep(1.0)
            try:
                self._sync_autostart("checked while running")
            except Exception:
                log().exception("Couldn't check the Windows startup entry")

    def _apply_start_with_windows(self, enabled: bool) -> None:
        if not is_packaged_executable():
            self._footer_message = "Start with Windows only works in the installed GD Quiet."
            ok = False
        elif autostart.set_autostart(enabled, startup_executable_path()):
            self._footer_message = (
                "GD Quiet will start minimized when you sign in to Windows." if enabled
                else "GD Quiet won't start with Windows."
            )
            ok = True
            self._autostart_note = (
                "GD Quiet is switched off in Windows' own startup list, so Windows skips it. Turn it on in Task Manager > Startup apps."
                if enabled and autostart.disabled_in_windows() else "")
        else:
            self._footer_message = "Windows didn't allow changing the startup setting."
            ok = False
        if not ok and enabled:
            # The switch stayed on although nothing was set up to start.
            with self.cfg_lock:
                self.cfg["start_with_windows"] = False
            self._save_cfg()

    GAME_AUDIO_CHECK_S = 3.0
    # Geometry Dash can land back on your headphones (it happens as a level starts):
    # a quick look (a few ms) this often catches it, instead of after up to 5 s.
    GAME_AUDIO_QUICK_S = 0.5
    CLIP_RECORDING_CHECK_S = 5.0

    LIVE_HOLD_S = 0.6

    def _game_open(self) -> bool | None:
        """Geometry Dash (the app GD Quiet watches) is running: True, False, or None when not
        checked yet. Checked every few seconds with the rules (app_rules.py: game.open)."""
        edges = getattr(self, "_rule_edges", None)
        value = edges.get("game") if isinstance(edges, dict) else None
        return value if isinstance(value, bool) else None

    def get_live(self) -> dict[str, Any]:
        """Just the live %, for the UI's fast refresh (the full state is ~17 KB).
        A gap shorter than LIVE_HOLD_S keeps showing the last value instead of "--"."""
        with self.reading_lock:
            reading = self._latest_reading
        pct = reading.percent if reading is not None else None
        if pct is None and time.monotonic() - getattr(self, "_last_percent_seen_at", 0.0) < self.LIVE_HOLD_S:
            pct = getattr(self, "_last_percent_value", None)
        if self._game_open() is False:
            pct = None   # (closed: not the last % it read before it closed)
        # A platformer level (Platformer tab on): no %, so the time in the level instead.
        run = self._plat_run
        plat = clock_text(time.monotonic() - run[1]) if run is not None and pct is None else None
        return {"percent": pct, "hidden": self._window_hidden(), "platformer": plat}

    WINDOW_CHECK_S = 0.5

    # Links the page may open in the browser (Pulsoid's pages, the online copy).
    OPEN_URL_PREFIXES = ("https://pulsoid.net/", f"{online_api.API_BASE}/heart/", "https://discord.com/developers/applications",
                         "https://plugtopower.com/gdquiet/help", TERMS_PAGE, "https://discord.gg/",
                         # (a question's thread in the GD Quiet Discord's #help forum: app_discord_link.py)
                         "https://discord.com/channels/1585122650479665274/")

    def copy_obs_url(self) -> dict[str, Any]:
        if set_clipboard_text(self.obs_overlay_server.url):
            self._footer_message = f"Copied {self.obs_overlay_server.url}"
        else:
            self._footer_message = "Couldn't copy the URL: select it and press Ctrl+C."
        return self.get_state()

    def copy_text(self, text: str) -> bool:
        """The Copy buttons (diagnostics, memory report): Windows' clipboard. True if it worked."""
        try:
            return set_clipboard_text(str(text or ""))
        except Exception:
            return False

    # ---- Config & Reset ----

    def reset_defaults(self) -> dict[str, Any]:
        """Settings back to the defaults. Your levels, rules, goals, practice parts,
        categories and sign-ins are kept. A copy of the settings is saved first
        (config.before-reset.json) and Undo puts them back for UNDO_S seconds."""
        with self.cfg_lock:
            before = deepcopy(self.cfg)
            # A level being played has its % and apps standing in for the overall ones:
            # these are the overall ones, put back with Undo too.
            overall_before = deepcopy(self._overall_settings)
            watch_auto_before = self._watch_auto_on
        try:
            (app_data_dir() / "config.before-reset.json").write_text(
                json.dumps(before, indent=1, default=str), encoding="utf-8")
        except Exception:
            log().exception("Couldn't save a copy of the settings before resetting")
        self._tray_audio_override = None
        self._rules_clear_attempt()
        if self.current_want_mute or self.discord_ctrl.deafened_by_us or self.audio_ctrl.is_muted:
            self.force_restore_all()

        # Undo any routing before the recording output setting is reset below.
        with self.apply_lock:
            self.audio_ctrl.restore()

        keeps = (*RESET_KEEPS_KEYS, *addons.reset_keeps)
        with self.cfg_lock:
            # Levels are kept: they aren't settings, and with sync on, clearing
            # them here would delete them from the cloud and every other PC.
            # The renamed-output record is kept so the rename can still be undone.
            kept = {k: deepcopy(self.cfg.get(k)) for k in keeps if self.cfg.get(k) is not None}
            self.cfg.clear()
            self.cfg.update(deepcopy(DEFAULT_CONFIG))
            self.cfg.update(kept)
        self._active_level_name = ""
        self._active_level_key = ""
        self._active_level_difficulty = None
        self._last_level_label_raw = ""
        self._level_detection_error = ""
        self._watch_auto_on = False
        self._overall_settings = None   # the defaults are the overall settings now
        self._save_cfg()
        self._apply_after_settings_change()

        def put_back() -> bool:
            # (Runs with cfg_lock held: the settings now, then everything they change, after it's let go.)
            # What the reset kept (levels, rules, goals, progress...) stays as it is now: a level
            # added or a goal reached since the reset isn't lost (or deleted from level sync).
            kept_now = {k: deepcopy(self.cfg[k]) for k in keeps if k in self.cfg}
            self.cfg.clear()
            self.cfg.update(before)
            for key in keeps:
                if key in kept_now:
                    self.cfg[key] = kept_now[key]
                else:
                    self.cfg.pop(key, None)
            self._overall_settings = deepcopy(overall_before)
            self._watch_auto_on = watch_auto_before
            threading.Thread(target=self._apply_after_settings_change, daemon=True, name="undo reset").start()
            return True

        self._remember_undo("Reset all settings", put_back)
        self._footer_message = "All settings reset to defaults. Your levels, rules, goals and accounts were kept."
        return self.get_state()

    def _apply_after_settings_change(self) -> None:
        """Make everything follow the settings after many changed at once (a reset, or undoing it)."""
        self._apply_recording_mode()
        self._preload_pace()
        if is_packaged_executable():
            # "Start with Windows" as the settings now say (a reset turns it off).
            try:
                self._sync_autostart()
            except Exception:
                log().exception("Couldn't update the Windows startup entry after reset")
        try:
            self._background_follow_settings()   # (GD Quiet Watcher: a reset turns it off, undoing it on again)
        except Exception:
            log().exception("Couldn't start or stop GD Quiet Watcher after reset")

        with self.cfg_lock:
            cooldown = float(self.cfg.get("discord_cooldown_ms", DEFAULT_CONFIG["discord_cooldown_ms"]))
            test_s = float(self.cfg.get("test_duration_s", DEFAULT_CONFIG["test_duration_s"]))
            overlay = bool(self.cfg.get("obs_overlay_enabled", False))
        self.discord_ctrl.set_cooldown_ms(cooldown)
        with self.test_lock:
            self.test_session.duration_s = test_s
        if overlay:
            self._start_obs_overlay(persist=False)
        else:
            self._stop_obs_overlay(persist=False)
        self._apply_window_preferences()
        self._apply_watch_toggle_hotkey()
        self._apply_mute_here_hotkey()
        with self.cfg_lock:
            remote_on = bool(self.cfg.get("remote_enabled", False)) and bool(self.cfg.get("remote_token"))
        if remote_on:
            self._start_remote()
        else:
            self._stop_remote()   # (a reset turned it off: stop listening on the network)
        self._refresh_windows()
        self._refresh_target_windows()

    # ---- Cleanup ----

    def _cleanup_sync(self) -> None:
        if self._closing:
            return
        self._closing = True
        single_instance.say_closing()
        self._rule_stop.set()   # a rule waiting ("wait") stops now
        self._addons_close()
        self.hype.stop()
        # Without this line a normal close and a crash looked the same in the log.
        log().info("GD Quiet closing")
        try:
            self._flush_stats(force=True)
        except Exception:
            pass
        if is_packaged_executable():
            try:
                self._sync_autostart("at close")   # (so it's there for the next sign-in)
            except Exception:
                pass
        try:
            self.heart.stop()
            self.heart_store.close()
        except Exception:
            pass
        try:
            self.level_sync.stop()
            self.settings_cloud.stop()
        except Exception:
            pass
        try:
            self.perf.stop()
        except Exception:
            pass
        try:
            self.dnd.stop()   # Do not disturb that GD Quiet turned on goes off again
        except Exception:
            pass
        try:
            self.deaths.save()
        except Exception:
            pass
        try:
            self.run_stats.save()
        except Exception:
            pass
        try:
            self.play_time.save()
        except Exception:
            pass
        try:
            self.watcher.stop()
        except Exception:
            pass
        try:
            self.global_hotkey.stop()
        except Exception:
            pass
        self._stop_mute_here_hotkey()
        try:
            self.obs_overlay_server.stop()
        except Exception:
            pass
        try:
            with self._apply_cond:
                self._apply_stop = True
                self._apply_cond.notify_all()
        except Exception:
            pass
        # Let a mute the worker is in the middle of finish first, or it could
        # land after the restore below and leave apps muted once we've exited.
        if self._apply_thread is not threading.current_thread():
            self._apply_thread.join(timeout=3.0)
        got_lock = self.apply_lock.acquire(timeout=3.0)
        try:
            # After the worker has stopped, so nothing can move it back afterwards.
            self.audio_ctrl.show_game()   # Geometry Dash back on your headphones
        except Exception:
            pass
        try:
            self.audio_ctrl.restore()
        except Exception:
            pass
        try:
            self._sync_media_pause(frozenset())
        except Exception:
            pass
        finally:
            if got_lock:
                self.apply_lock.release()
        try:
            with self.cfg_lock:
                hk = self.cfg.get("deafen_hotkey")
                auto_deaf = bool(self.cfg.get("auto_deafen", False))
            self.discord_ctrl.set_deafened(False, hk, auto_deaf)
        except Exception:
            pass
        # Last: finishing clips and stopping GD Quiet's OBS recording can take
        # seconds. Your sound and Discord are already back by now (this used to
        # run first, so muted apps waited on it, or stayed muted if GD Quiet was
        # ended during the wait).
        try:
            self.obs_clipper.shutdown()   # cut waiting clips, stop GD Quiet's own recording
        except Exception:
            pass
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        try:
            self._background_at_close()
        except Exception:
            pass
        mark_clean_exit()   # closed normally: next start doesn't report a crash


WEBVIEW_HANDOVER_MAX_S = 10.0


def wait_for_old_webview(storage: str, timeout_s: float = WEBVIEW_HANDOVER_MAX_S,
                         processes: Any = None, sleep: Any = time.sleep, clock: Any = time.monotonic) -> float:
    """Wait (up to `timeout_s`) until no page engine (msedgewebview2.exe) still uses GD Quiet's
    page data folder, and return how long that took.

    After an update, or closing and opening GD Quiet quickly, the last GD Quiet's page engine
    can keep that folder for a few seconds after GD Quiet itself has closed. A window opened
    meanwhile stayed white, with "Not responding" in its title, until it let go. This runs
    before the window opens, while the launcher still shows "Opening GD Quiet"."""
    want = os.path.normcase(os.path.abspath(storage))
    started = clock()
    while True:
        busy = False
        try:
            for proc in (processes() if processes is not None else psutil.process_iter(["name", "cmdline"])):
                info = getattr(proc, "info", None) or {}
                if str(info.get("name") or "").lower() != "msedgewebview2.exe":
                    continue
                if want in os.path.normcase(" ".join(info.get("cmdline") or [])):
                    busy = True
                    break
        except Exception:
            return clock() - started   # can't tell: don't hold the window back
        waited = clock() - started
        if not busy or waited >= timeout_s:
            return waited
        sleep(0.25)


PAGE_FLAGS_ENV = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
# A hidden page (the heart-rate widget link) has its timers slowed to once a second by WebView2,
# so a widget's number reached GD Quiet up to a second late (and the page was only read that
# often). Off for GD Quiet's pages: its own window already slows its loops while hidden (see
# pageHidden in app/ui/app.js).
PAGE_FLAGS = ("--disable-background-timer-throttling", "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows")
KEEP_STILL_FLAG = "--force-prefers-reduced-motion"   # (the console's `motion off`: as Windows' own setting for it)


def page_flags(existing: str, motion: bool) -> str:
    """What the window's browser is started with. `existing`: what was set for it already, which
    after a restart has the last GD Quiet's own flags in it."""
    others = [flag for flag in existing.split() if flag not in (*PAGE_FLAGS, KEEP_STILL_FLAG)]
    return " ".join([*others, *PAGE_FLAGS, *(() if motion else (KEEP_STILL_FLAG,))])


def thread_stacks() -> str:
    """Every thread's Python stack (for the log when the window stops responding)."""
    import sys
    import traceback

    names = {t.ident: t.name for t in threading.enumerate()}
    out = []
    for ident, frame in sys._current_frames().items():
        out.append(f"--- {names.get(ident, ident)}")
        out.extend(line.rstrip() for line in traceback.format_stack(frame)[-12:])
    return "\n".join(out)


def run_web_app() -> None:
    # The first search of Geometry Dash's memory waits until the window is up (ui_ready),
    # or 20 s at most.
    memory_reader.SEARCH_ALLOWED.clear()
    gate = threading.Timer(20.0, memory_reader.SEARCH_ALLOWED.set)
    gate.daemon = True   # (never keeps GD Quiet running after it closes)
    gate.start()
    app = GDQuietWebApp()
    api = WebApi(app)
    ui_index = _resource_path("ui/index.html")
    ico_path = _resource_path("assets/gdquiet.ico")

    width, height = window_size()
    starts_minimized = bool(app.cfg.get("open_minimized", False)) or autostart.AUTOSTART_FLAG in sys.argv
    # Made hidden, and shown once its page has drawn (ui_ready): it used to show up blank and
    # white first. Made minimized ("Start minimized"), its page wasn't drawn at all until you
    # opened it from the taskbar, which then stayed white for a long time. Now it's shown once
    # drawn and only then minimized, so opening it later is instant.
    app._show_on_ready = True
    app._minimize_on_ready = starts_minimized
    window = webview.create_window(
        GDQuietWebApp.STARTING_TITLE,   # "GD Quiet" once the page is ready (see attach_window)
        url=str(ui_index),
        js_api=api,
        width=width,
        height=height,
        min_size=WINDOW_MIN,
        resizable=True,
        frameless=True,
        easy_drag=False,
        shadow=True,
        hidden=True,
        on_top=bool(app.cfg.get("always_on_top", False)),
        background_color="#1a1b1e",
    )
    if window is not None:
        app.attach_window(window)
    os.environ[PAGE_FLAGS_ENV] = page_flags(os.environ.get(PAGE_FLAGS_ENV, ""), bool(app.cfg.get("page_motion", True)))

    opening.report("window")
    storage = str(app_data_dir() / "webview")
    waited = wait_for_old_webview(storage)
    if waited >= 0.5:
        log().info("Waited %.1f s for the last GD Quiet's page engine to close before opening the window", waited)
    app._window_opening_at = time.monotonic()
    # Developer tab > Inspect: right-click > Inspect on the page, without the DevTools
    # window opening by itself at every start.
    inspect = dev_inspect_on(app.cfg, app.auth.user_id() or "")
    app._dev_inspect_at_start = inspect
    webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False
    try:
        webview.start(
            gui="edgechromium",
            debug=inspect,
            storage_path=storage,
            icon=str(ico_path) if ico_path.is_file() else None,
        )
    finally:
        app._shutdown_and_save()
