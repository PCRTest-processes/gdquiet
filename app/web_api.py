"""GD Quiet: what the page can call (window.pywebview.api). Each method hands the call
to the app (web_ui.GDQuietWebApp and its app_*.py parts), checking what the page sends."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any


if TYPE_CHECKING:
    from web_ui import GDQuietWebApp


def _text(value: Any) -> str:
    """A key or name from the page as text: anything else (a list, a number) is ""
    instead of crashing the call (a list as a level key was "unhashable")."""
    return value if isinstance(value, str) else ""


class WebApi:
    """Thin pywebview JS API wrapper exposing methods of GDQuietWebApp."""

    def __init__(self, app: GDQuietWebApp) -> None:
        self._app = app

    def get_state(self, want_preview: bool = True, slim: bool = False, levels_sig: str = "") -> dict[str, Any]:
        return self._app.get_state(want_preview, slim, str(levels_sig or ""))

    def window_minimize(self) -> None:
        self._app.window_minimize()

    def window_toggle_maximize(self) -> None:
        self._app.window_toggle_maximize()

    def window_close(self) -> None:
        self._app.window_close()

    def cloud_backup_now(self) -> dict[str, Any]:
        return self._app.cloud_backup_now()

    def cloud_restore(self) -> dict[str, Any]:
        return self._app.cloud_restore()

    def cloud_restore_cancel(self) -> dict[str, Any]:
        return self._app.cloud_restore_cancel()

    def cloud_check(self) -> dict[str, Any]:
        return self._app.cloud_check()

    def get_notifications(self) -> dict[str, Any]:
        return self._app.get_notifications()

    def clear_notifications(self) -> dict[str, Any]:
        return self._app.clear_notifications()

    def new_remote_link(self) -> dict[str, Any]:
        return self._app.new_remote_link()

    def get_remote_qr(self, link: Any = "") -> dict[str, Any]:
        return self._app.get_remote_qr(link)

    def get_mute_log(self) -> dict[str, Any]:
        return self._app.get_mute_log()

    # ---- add-ons (addons.py) ----

    def get_addons(self) -> dict[str, Any]:
        return self._app.get_addons()

    def get_addon_store(self) -> dict[str, Any]:
        return self._app.get_addon_store()

    def addon_install(self, addon_id: Any = "") -> dict[str, Any]:
        return self._app.addon_install(addon_id)

    def addon_remove(self, addon_id: Any = "") -> dict[str, Any]:
        return self._app.addon_remove(addon_id)

    def addon_beta(self, on: Any = False, agreed: Any = False) -> dict[str, Any]:
        return self._app.addon_beta(on, agreed)

    def addon_confidence(self, addon_id: Any = "", confident: Any = True) -> dict[str, Any]:
        return self._app.addon_confidence(addon_id, confident)

    def addon_restart(self) -> dict[str, Any]:
        return self._app.addon_restart()

    def addon_call(self, addon_id: Any = "", method: Any = "", args: Any = None) -> Any:
        return self._app.addon_call(addon_id, method, args)

    def save_feature_choices(self, choices: Any = None) -> dict[str, Any]:
        return self._app.save_feature_choices(choices)

    def get_snapshots(self) -> dict[str, Any]:
        return self._app.get_snapshots()

    def restore_snapshot(self, name: Any = "") -> dict[str, Any]:
        return self._app.restore_snapshot(_text(name))

    def open_snapshot_folder(self) -> bool:
        return self._app.open_snapshot_folder()

    def choose_custom_sound(self, kind: Any = "") -> dict[str, Any]:
        return self._app.choose_custom_sound(_text(kind))

    def clear_custom_sound(self, kind: Any = "") -> dict[str, Any]:
        return self._app.clear_custom_sound(_text(kind))

    def test_sound(self, kind: Any = "") -> bool:
        return self._app.test_sound(_text(kind))

    # ---- Settings > Creator tools (the developer's account only) ----
    def get_owner_info(self, refresh: Any = False) -> dict[str, Any]:
        return self._app.get_owner_info(bool(refresh))

    def owner_go_back(self, tag: Any = "", broken: Any = "", message: Any = "") -> dict[str, Any]:
        return self._app.owner_go_back(_text(tag), _text(broken), _text(message))

    def owner_go_back_off(self) -> dict[str, Any]:
        return self._app.owner_go_back_off()

    def owner_install(self, tag: Any = "") -> dict[str, Any]:
        return self._app.owner_install(_text(tag))

    def owner_open(self, what: Any = "") -> bool:
        return self._app.owner_open(_text(what))

    def get_staff_console(self) -> dict[str, Any]:
        return self._app.get_staff_console()

    def staff_console(self, line: Any = "") -> dict[str, Any]:
        return self._app.staff_console(line if isinstance(line, str) else "")

    def staff_console_more(self, number: Any = 0, at: Any = 0) -> dict[str, Any]:
        return self._app.staff_console_more(number, at)

    def staff_console_type(self, number: Any = 0, text: Any = "") -> bool:
        return self._app.staff_console_type(number, text)

    def staff_console_stop(self, number: Any = 0) -> bool:
        return self._app.staff_console_stop(number)

    def staff_console_complete(self, text: Any = "") -> list[str]:
        return self._app.staff_console_complete(text)

    # ---- Settings > Console (every player's, once it's turned on) ----
    def get_console(self) -> dict[str, Any]:
        return self._app.get_console()

    def console_run(self, line: Any = "") -> dict[str, Any]:
        return self._app.console_run(line if isinstance(line, str) else "")

    def save_setup_profile(self, name: Any = "") -> dict[str, Any]:
        return self._app.save_setup_profile(name)

    def update_setup_profile(self, profile_id: Any = "") -> dict[str, Any]:
        return self._app.update_setup_profile(_text(profile_id))

    def rename_setup_profile(self, profile_id: Any = "", name: Any = "") -> dict[str, Any]:
        return self._app.rename_setup_profile(_text(profile_id), name)

    def delete_setup_profile(self, profile_id: Any = "") -> dict[str, Any]:
        return self._app.delete_setup_profile(_text(profile_id))

    def use_setup_profile(self, profile_id: Any = "") -> dict[str, Any]:
        return self._app.use_setup_profile(_text(profile_id))

    def read_save_file_now(self) -> dict[str, Any]:
        return self._app.read_save_file_now()

    def add_levels_from_save_file(self) -> dict[str, Any]:
        return self._app.add_levels_from_save_file()

    def get_language_pack(self, code: Any = "") -> dict[str, Any]:
        return self._app.get_language_pack(code)

    def retry_language_download(self) -> dict[str, Any]:
        return self._app.retry_language_download()

    def get_page_prefs(self) -> dict[str, str]:
        return self._app.get_page_prefs()

    def set_page_pref(self, key: Any, value: Any = None) -> bool:
        return self._app.set_page_pref(key, value)

    def set_threshold(self, pct: Any) -> dict[str, Any]:
        return self._app.set_threshold(pct)

    def set_setting(self, key: str, value: Any) -> dict[str, Any]:
        return self._app.set_setting(key, value)

    def toggle_watching(self) -> dict[str, Any]:
        return self._app.toggle_watching()

    def force_restore_all(self) -> dict[str, Any]:
        return self._app.force_restore_all()

    def run_recording_test(self) -> dict[str, Any]:
        return self._app.run_recording_test()

    def name_recording_output(self, device_id: str) -> dict[str, Any]:
        return self._app.name_recording_output(device_id)

    def set_listening_output(self, device_id: str) -> dict[str, Any]:
        return self._app.set_listening_output(device_id)

    def accept_memory_reading(self) -> dict[str, Any]:
        return self._app.accept_memory_reading()

    def get_live(self) -> dict[str, Any]:
        return self._app.get_live()

    def withdraw_memory_reading(self) -> dict[str, Any]:
        return self._app.withdraw_memory_reading()

    def restore_recording_output_name(self) -> dict[str, Any]:
        return self._app.restore_recording_output_name()

    def check_or_install_update(self) -> dict[str, Any]:
        return self._app.check_or_install_update()

    def check_update_again(self) -> dict[str, Any]:
        return self._app.check_update_again()

    def install_pending_update(self) -> dict[str, Any]:
        return self._app.install_pending_update()

    def dismiss_update_banner(self) -> dict[str, Any]:
        return self._app.dismiss_update_banner()

    def addon_test(self, addon_id: str, works: bool, note: str = "") -> dict[str, Any]:
        return self._app.addon_test(addon_id, works, note)

    def dismiss_staff_banner(self) -> dict[str, Any]:
        return self._app.dismiss_staff_banner()

    def go_back_version(self) -> dict[str, Any]:
        return self._app.go_back_version()

    def dismiss_go_back(self) -> dict[str, Any]:
        return self._app.dismiss_go_back()

    def dismiss_downgrade_banner(self) -> dict[str, Any]:
        return self._app.dismiss_downgrade_banner()

    def dismiss_known_problems(self) -> dict[str, Any]:
        return self._app.dismiss_known_problems()

    def get_practice(self, level_key: str = "") -> dict[str, Any]:
        return self._app.get_practice(level_key)

    def add_practice_section(self, level_key: str, start: Any, end: Any, with_full: Any = False) -> dict[str, Any]:
        return self._app.add_practice_section(level_key, start, end, with_full)

    def remove_practice_section(self, section_id: str) -> dict[str, Any]:
        return self._app.remove_practice_section(section_id)

    def get_start_positions(self, level: str = "") -> dict[str, Any]:
        return self._app.get_start_positions(_text(level))

    def forget_start_positions(self, level: str) -> dict[str, Any]:
        return self._app.forget_start_positions(_text(level))

    def set_startpos_done(self, level: str, index: Any, done: Any) -> dict[str, Any]:
        return self._app.set_startpos_done(_text(level), index, done)

    def set_startpos_all_done(self, level: str, which: str) -> dict[str, Any]:
        return self._app.set_startpos_all_done(_text(level), _text(which))

    def save_replay_picture(self, picture: Any = "") -> dict[str, Any]:
        return self._app.save_replay_picture(picture)

    def get_replay(self) -> dict[str, Any]:
        return self._app.get_replay()

    def get_play_time(self) -> dict[str, Any]:
        return self._app.get_play_time()

    def get_background(self) -> dict[str, Any]:
        return self._app.get_background()

    def accept_background(self, terms: Any = None) -> dict[str, Any]:
        return self._app.accept_background(terms if isinstance(terms, int) and not isinstance(terms, bool) else None)

    def get_terms(self) -> dict[str, Any]:
        return self._app.get_terms()

    def accept_terms(self, ids: Any = None) -> dict[str, Any]:
        return self._app.accept_terms(ids)

    def turn_off_background(self) -> dict[str, Any]:
        return self._app.turn_off_background()

    def pause_background(self, how_long: Any = "") -> dict[str, Any]:
        return self._app.pause_background(how_long)

    def set_background_autostart(self, on: Any = False) -> dict[str, Any]:
        return self._app.set_background_autostart(on is True)

    def seen_background_summary(self) -> dict[str, Any]:
        return self._app.seen_background_summary()

    def get_background_details(self) -> dict[str, Any]:
        return self._app.get_background_details()

    def get_goals(self) -> dict[str, Any]:
        return self._app.get_goals()

    def add_goal(self, raw: Any) -> dict[str, Any]:
        return self._app.add_goal(raw)

    def remove_goal(self, goal_id: str) -> dict[str, Any]:
        return self._app.remove_goal(goal_id)

    def clear_done_goals(self) -> dict[str, Any]:
        return self._app.clear_done_goals()

    def export_backup(self) -> dict[str, Any]:
        return self._app.export_backup()

    def pick_backup_to_import(self) -> dict[str, Any]:
        return self._app.pick_backup_to_import()

    def confirm_backup_import(self) -> dict[str, Any]:
        return self._app.confirm_backup_import()

    def cancel_backup_import(self) -> dict[str, Any]:
        return self._app.cancel_backup_import()

    def get_backup_state(self) -> dict[str, Any]:
        return self._app.get_backup_state()

    def open_status_page(self) -> None:
        self._app.open_status_page()

    def downgrade_to_stable(self) -> dict[str, Any]:
        return self._app.downgrade_to_stable()

    def set_watch_hotkey(self, spec: dict[str, Any]) -> dict[str, Any]:
        return self._app.set_watch_hotkey(spec)

    def clear_watch_hotkey(self) -> dict[str, Any]:
        return self._app.clear_watch_hotkey()

    def undo_last(self, undo_id: Any) -> dict[str, Any]:
        return self._app.undo_last(undo_id)

    def set_mute_here_hotkey(self, spec: dict[str, Any]) -> dict[str, Any]:
        return self._app.set_mute_here_hotkey(spec)

    def clear_mute_here_hotkey(self) -> dict[str, Any]:
        return self._app.clear_mute_here_hotkey()

    def set_deafen_hotkey(self, spec: dict[str, Any]) -> dict[str, Any]:
        return self._app.set_deafen_hotkey(spec)

    def clear_deafen_hotkey(self) -> dict[str, Any]:
        return self._app.clear_deafen_hotkey()

    def test_deafen_hotkey(self) -> dict[str, Any]:
        return self._app.test_deafen_hotkey()

    def toggle_app(self, proc_name: str) -> dict[str, Any]:
        return self._app.toggle_app(proc_name)

    def refresh_windows(self) -> dict[str, Any]:
        return self._app.refresh_windows()

    def clear_selected_apps(self) -> dict[str, Any]:
        return self._app.clear_selected_apps()

    def set_app_mute_volume(self, app: str, value: Any, level_key: str = "") -> dict[str, Any]:
        return self._app.set_app_mute_volume(_text(app), value, _text(level_key))

    def set_default_mute_volume(self, value: Any) -> dict[str, Any]:
        return self._app.set_default_mute_volume(value)

    def reset_app_mute_volumes(self, level_key: str = "") -> dict[str, Any]:
        return self._app.reset_app_mute_volumes(_text(level_key))

    def preview_mixer(self, level_key: str = "") -> dict[str, Any]:
        return self._app.preview_mixer(_text(level_key))

    def stop_mixer_preview(self) -> dict[str, Any]:
        return self._app.stop_mixer_preview()

    def get_mixer_meters(self) -> dict[str, Any]:
        return self._app.get_mixer_meters()

    def set_mute_stages(self, stages: Any) -> dict[str, Any]:
        return self._app.set_mute_stages(stages)

    def set_app_pause(self, app: str, on: bool) -> dict[str, Any]:
        return self._app.set_app_pause(app, on)

    def set_overlay_style(self, style: Any) -> dict[str, Any]:
        return self._app.set_overlay_style(style)

    def set_obs_password(self, password: str) -> dict[str, Any]:
        return self._app.set_obs_password(password)

    def test_obs_clips(self) -> dict[str, Any]:
        return self._app.test_obs_clips()

    def toggle_screen_test(self) -> dict[str, Any]:
        return self._app.toggle_screen_test()

    def set_target_process(self, proc: str) -> dict[str, Any]:
        return self._app.set_target_process(_text(proc))

    def refresh_target_windows(self) -> dict[str, Any]:
        return self._app.refresh_target_windows()

    def set_region_preset(self, preset: str) -> dict[str, Any]:
        return self._app.set_region_preset(_text(preset))

    def pick_region_now(self, target: str = "percent") -> dict[str, Any]:
        return self._app.pick_region_now(target)

    def reset_level_region(self) -> dict[str, Any]:
        return self._app.reset_level_region()

    def find_label_box(self) -> dict[str, Any]:
        return self._app.find_label_box()

    def clean_up_duplicate_levels(self) -> dict[str, Any]:
        return self._app.clean_up_duplicate_levels()

    def save_setup(self) -> dict[str, Any]:
        return self._app.save_setup()

    def add_level(self, name: str, threshold: Any = None, level_id: Any = None) -> dict[str, Any]:
        return self._app.add_level(name, threshold, level_id)

    def set_level_enabled(self, key: str, enabled: bool) -> dict[str, Any]:
        return self._app.set_level_enabled(_text(key), enabled)

    def set_level_threshold(self, key: str, threshold: Any) -> dict[str, Any]:
        return self._app.set_level_threshold(_text(key), threshold)

    def set_level_mute_until(self, key: str, value: Any) -> dict[str, Any]:
        return self._app.set_level_mute_until(_text(key), value)

    def set_level_apps(self, key: str, apps: Any) -> dict[str, Any]:
        return self._app.set_level_apps(_text(key), apps)

    def set_difficulty_start_pct(self, difficulty: str, value: Any) -> dict[str, Any]:
        return self._app.set_difficulty_start_pct(difficulty, value)

    def get_difficulty_icons(self) -> dict[str, str]:
        return self._app.get_difficulty_icons()

    def get_performance(self) -> dict[str, Any]:
        return self._app.get_performance()

    def reset_performance(self) -> dict[str, Any]:
        return self._app.reset_performance()

    def delete_level(self, key: str) -> dict[str, Any]:
        return self._app.delete_level(_text(key))

    def reset_level_stats(self, key: str) -> dict[str, Any]:
        return self._app.reset_level_stats(_text(key))

    def add_level_category(self, name: str) -> dict[str, Any]:
        return self._app.add_level_category(_text(name))

    def rename_level_category(self, old: str, new: str) -> dict[str, Any]:
        return self._app.rename_level_category(_text(old), _text(new))

    def move_level_category(self, name: str, step: Any) -> dict[str, Any]:
        return self._app.move_level_category(_text(name), step)

    def remove_level_category(self, name: str) -> dict[str, Any]:
        return self._app.remove_level_category(_text(name))

    def set_level_category(self, keys: Any, name: str) -> dict[str, Any]:
        keys = _text(keys) if isinstance(keys, str) else [_text(k) for k in keys or [] if isinstance(k, str)][:2000]
        return self._app.set_level_category(keys, _text(name))

    def set_level_category_threshold(self, name: str, pct: Any) -> dict[str, Any]:
        return self._app.set_level_category_settings(_text(name), pct=_text(pct) if pct is not None else "", which="pct")

    def set_level_category_apps(self, name: str, apps: Any) -> dict[str, Any]:
        apps = [_text(a) for a in apps if isinstance(a, str)][:200] if isinstance(apps, list) else None
        return self._app.set_level_category_settings(_text(name), apps=apps, which="apps")

    def set_level_favorite(self, key: str, favorite: bool) -> dict[str, Any]:
        return self._app.set_level_favorite(_text(key), favorite)

    def set_level_parent(self, key: str, parent: str) -> dict[str, Any]:
        return self._app.set_level_parent(_text(key), _text(parent))

    def get_deaths(self, key: str = "") -> dict[str, Any]:
        return self._app.get_deaths(_text(key))

    def rescan_memory(self) -> dict[str, Any]:
        return self._app.rescan_memory()

    def release_stuck_apps(self) -> dict[str, Any]:
        return self._app.release_stuck_apps()

    def get_memory_report(self) -> str:
        return self._app.get_memory_report()

    def reset_deaths(self, key: str) -> dict[str, Any]:
        return self._app.reset_deaths(_text(key))

    def reset_runs(self, key: str) -> dict[str, Any]:
        return self._app.reset_runs(_text(key))

    def test_level_detection(self) -> dict[str, Any]:
        return self._app.test_level_detection()

    def sync_levels_now(self) -> dict[str, Any]:
        return self._app.sync_levels_now()

    def get_diagnostics(self) -> str:
        return self._app.get_diagnostics()

    def test_notification(self) -> dict[str, Any]:
        return self._app.test_notification()

    def popup_test(self) -> dict[str, Any]:
        return self._app.popup_test()

    def get_popup_place(self) -> dict[str, Any]:
        return self._app.get_popup_place()

    def set_popup_place(self, screen: Any, at: Any, size: Any) -> dict[str, Any]:
        return self._app.set_popup_place(screen, at, size)

    def ui_ready(self) -> None:
        self._app.ui_ready()

    def draw_unseen(self) -> bool:
        return self._app.draw_unseen()

    def preload_account(self) -> bool:
        return self._app.preload_account()

    def preload_progress(self, step: Any = "", done: Any = 0, total: Any = 0, label: Any = "") -> None:
        self._app.preload_progress(_text(step), done, total, _text(label))

    def get_heart(self, level_key: str = "") -> dict[str, Any]:
        return self._app.get_heart(_text(level_key))

    def get_heart_history(self, level_key: str = "", span: str = "24h") -> dict[str, Any]:
        return self._app.get_heart_history(_text(level_key), _text(span))

    def get_heart_run(self, level_key: str, by: str = "pct", run_id: Any = None, value: Any = None,
                      step: Any = 0) -> dict[str, Any]:
        return self._app.get_heart_run(_text(level_key), _text(by), run_id, value, step)

    def heart_accept(self, accepted: bool) -> dict[str, Any]:
        return self._app.heart_accept(accepted)

    def heart_set_enabled(self, enabled: bool) -> dict[str, Any]:
        return self._app.heart_set_enabled(enabled)

    def heart_set_token(self, token: str) -> dict[str, Any]:
        return self._app.heart_set_token(token)

    def heart_connect(self) -> dict[str, Any]:
        return self._app.heart_connect()

    def heart_disconnect(self) -> dict[str, Any]:
        return self._app.heart_disconnect()

    def heart_delete_local(self) -> dict[str, Any]:
        return self._app.heart_delete_local()

    def heart_save_online(self) -> dict[str, Any]:
        return self._app.heart_save_online()

    def heart_delete_online(self) -> dict[str, Any]:
        return self._app.heart_delete_online()

    def heart_scan(self) -> dict[str, Any]:
        return self._app.heart_scan()

    def heart_use_device(self, address: str, name: str = "") -> dict[str, Any]:
        return self._app.heart_use_device(address, name)

    def heart_forget_device(self) -> dict[str, Any]:
        return self._app.heart_forget_device()

    def heart_set_widget(self, url: str) -> dict[str, Any]:
        return self._app.heart_set_widget(url)

    def heart_forget_widget(self) -> dict[str, Any]:
        return self._app.heart_forget_widget()

    def heart_set_source(self, source: str) -> dict[str, Any]:
        return self._app.heart_set_source(_text(source))

    def open_url(self, url: str) -> bool:
        return self._app.open_url(url)

    def send_report(self, kind: str, note: str) -> dict[str, Any]:
        return self._app.send_report(kind, note)

    def send_bug_report(self, form: Any) -> dict[str, Any]:
        return self._app.send_bug_report(form)

    # The Staff tab: bug reports (app_staff.py).
    def staff_bugs(self, show_all: bool = False) -> dict[str, Any]:
        return self._app.staff_bugs(show_all)

    def staff_bug_answer(self, bug_id: str, status: str, text: str = "") -> dict[str, Any]:
        return self._app.staff_bug_answer(bug_id, status, text)

    def staff_applications(self, show_all: bool = False) -> dict[str, Any]:
        return self._app.staff_applications(show_all)

    def staff_decide(self, app_id: str, approve: bool) -> dict[str, Any]:
        return self._app.staff_decide(app_id, approve)

    def staff_tests(self) -> dict[str, Any]:
        return self._app.staff_tests()

    def staff_status(self) -> dict[str, Any]:
        return self._app.staff_status()

    def staff_incident(self, form: dict[str, Any]) -> dict[str, Any]:
        return self._app.staff_incident(form)

    def staff_flag(self, component: str, status: str, message: str = "") -> dict[str, Any]:
        return self._app.staff_flag(component, status, message)

    def bug_reports(self) -> dict[str, Any]:
        return self._app.bug_reports()

    def bug_answer_back(self, ref: str, text: str) -> dict[str, Any]:
        return self._app.bug_answer_back(ref, text)

    def history_list(self) -> dict[str, Any]:
        return self._app.history_list()

    def history_restore(self, kind: str, snap_id: str) -> dict[str, Any]:
        return self._app.history_restore(kind, snap_id)

    def dismiss_gift_banner(self) -> dict[str, Any]:
        return self._app.dismiss_gift_banner()

    def help_solved(self, thread_id: str) -> dict[str, Any]:
        return self._app.help_solved(thread_id)

    # The GD Quiet Discord's #help and #suggestions (app_discord_link.py).
    def help_ask(self, title: str, text: str, with_info: bool = True) -> dict[str, Any]:
        return self._app.help_ask(title, text, with_info)

    def help_answer(self, thread_id: str, text: str) -> dict[str, Any]:
        return self._app.help_answer(thread_id, text)

    def help_refresh(self) -> dict[str, Any]:
        return self._app.help_refresh()

    def suggest_tags(self) -> list[dict[str, str]]:
        return self._app.suggest_tags()

    def get_friends(self) -> dict[str, Any]:
        return self._app.get_friends()

    def friend_act(self, act: str, friend_id: str) -> dict[str, Any]:
        return self._app.friend_act(act, friend_id)

    def clear_friend_messages(self) -> dict[str, Any]:
        return self._app.clear_friend_messages()

    def get_inbox(self, read: bool = False) -> dict[str, Any]:
        return self._app.get_inbox(read)

    def clear_inbox(self) -> dict[str, Any]:
        return self._app.clear_inbox()

    def suggest_send(self, title: str, text: str, tag: str = "") -> dict[str, Any]:
        return self._app.suggest_send(title, text, tag)

    def bug_report_diagnostics(self) -> str:
        return self._app.bug_report_diagnostics()

    def discord_sign_in(self) -> dict[str, Any]:
        return self._app.discord_sign_in()

    def discord_cancel_sign_in(self) -> dict[str, Any]:
        return self._app.discord_cancel_sign_in()

    def discord_sign_out(self) -> dict[str, Any]:
        return self._app.discord_sign_out()

    def toggle_obs_overlay(self) -> dict[str, Any]:
        return self._app.toggle_obs_overlay()

    def copy_obs_url(self) -> dict[str, Any]:
        return self._app.copy_obs_url()

    def copy_text(self, text: str) -> bool:
        return self._app.copy_text(text)

    def preview_obs_overlay(self) -> dict[str, Any]:
        return self._app.preview_obs_overlay()

    def open_config_folder(self) -> None:
        self._app.open_config_folder()

    # ---- Sidebar level card ----

    def get_side_card(self, key: str, kind: str) -> dict[str, Any]:
        return self._app.get_side_card(_text(key), _text(kind))

    def nudge_level_pct(self, key: str, step: Any) -> dict[str, Any]:
        return self._app.nudge_level_pct(_text(key), step)

    def mute_from_here(self) -> dict[str, Any]:
        self._app.mute_from_here()
        return self._app.get_state()

    # ---- Discord deafen > Discord app ----

    def set_discord_deafen_mode(self, mode: str) -> dict[str, Any]:
        return self._app.set_discord_deafen_mode(_text(mode))

    def save_discord_app(self, client_id: str, secret: str) -> dict[str, Any]:
        return self._app.save_discord_app(_text(client_id), _text(secret))

    def connect_discord_app(self) -> dict[str, Any]:
        return self._app.connect_discord_app()

    def test_discord_app(self) -> dict[str, Any]:
        return self._app.test_discord_app()

    def forget_discord_app(self) -> dict[str, Any]:
        return self._app.forget_discord_app()

    def discord_app_clipboard(self) -> dict[str, str]:
        return self._app.discord_app_clipboard()

    # ---- Developer tab ----

    def get_dev_info(self) -> dict[str, Any]:
        return self._app.get_dev_info()

    def open_log_file(self) -> dict[str, Any]:
        return self._app.open_log_file()

    def reset_defaults(self) -> dict[str, Any]:
        return self._app.reset_defaults()

    # ---- Rules tab ----

    def get_rules(self) -> dict[str, Any]:
        return self._app.get_rules()

    def save_rule(self, rule: Any) -> dict[str, Any]:
        return self._app.save_rule(rule)

    def delete_rule(self, rule_id: str) -> dict[str, Any]:
        return self._app.delete_rule(_text(rule_id))

    def set_rule_enabled(self, rule_id: str, enabled: bool) -> dict[str, Any]:
        return self._app.set_rule_enabled(_text(rule_id), bool(enabled))

    def parse_rule_code(self, text: str) -> dict[str, Any]:
        return self._app.parse_rule_code(_text(text))

    def rule_to_code(self, rule: Any) -> dict[str, Any]:
        return self._app.rule_to_code(rule)

    def run_rule_now(self, rule_id: str) -> dict[str, Any]:
        return self._app.run_rule_now(_text(rule_id))

    def set_deck_enabled(self, enabled: Any) -> dict[str, Any]:
        return self._app.set_deck_enabled(enabled)

    def new_deck_token(self) -> dict[str, Any]:
        return self._app.new_deck_token()

    def copy_deck_link(self, path: str) -> dict[str, Any]:
        return self._app.copy_deck_link(_text(path))

    def test_rule(self, rule: Any) -> dict[str, Any]:
        return self._app.test_rule(rule)

    def set_rules_webhook(self, url: str) -> dict[str, Any]:
        return self._app.set_rules_webhook(_text(url))

    def test_rules_webhook(self) -> dict[str, Any]:
        return self._app.test_rules_webhook()
