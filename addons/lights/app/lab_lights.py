"""The Lights add-on: lights that react to your run: Philips Hue, Govee, Nanoleaf and OpenRGB, all
over this PC's home network or the PC itself (no accounts, nothing online).

  muted      the lights take the "while muted" color, and go back after the run
  new best   a flash of the "new best" color
  died       a short red flash (if that's on)
  beat it    a longer flash of the "new best" color

How each one is reached (their documented local APIs):
  Hue       the bridge: GET/PUT http://<bridge>/api/<user>/groups/<room or 0>(/action), and each lamp's lights/<id>/state; pairing is
            POST /api {"devicetype"} right after pressing the bridge's button
  Govee     LAN control (on in the Govee app): JSON over UDP, scan on 239.255.255.250:4001,
            answers on :4002, commands to <light>:4003
  Nanoleaf  http://<panels>:16021/api/v1/<token>/...; pairing is POST /api/v1/new after
            holding the power button 5-7 seconds
  OpenRGB   its SDK server on this PC (127.0.0.1:6742): loads the profiles you make in
            OpenRGB called "GD Quiet muted", "GD Quiet best", "GD Quiet died" and
            "GD Quiet normal" (any you don't make are skipped)
"""

from __future__ import annotations

import colorsys
import json
import socket
import struct
import threading
import time
import urllib.request
from typing import Any

from diagnostics import log
from addon_kit import Worker, cfg, hex_rgb

KINDS = ("hue", "govee", "nanoleaf", "openrgb")
FLASH_S = {"best": 0.9, "died": 0.35, "complete": 2.0}
HTTP_TIMEOUT_S = 3.0
GOVEE_SCAN = ("239.255.255.250", 4001)
GOVEE_LISTEN = 4002
GOVEE_CMD = 4003
OPENRGB = ("127.0.0.1", 6742)
OPENRGB_PROFILES = {"muted": "GD Quiet muted", "best": "GD Quiet best", "died": "GD Quiet died", "normal": "GD Quiet normal"}


# ---- each kind's messages (kept apart from the network, for the tests) ----

def hue_color(rgb: tuple[int, int, int], brightness: int) -> dict[str, Any]:
    h, s, _v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
    return {"on": True, "hue": int(h * 65535), "sat": int(s * 254), "bri": max(1, min(254, int(brightness * 254 / 100)))}


def govee_message(cmd: str, data: dict[str, Any]) -> bytes:
    return json.dumps({"msg": {"cmd": cmd, "data": data}}).encode("utf-8")


def govee_color(rgb: tuple[int, int, int]) -> bytes:
    return govee_message("colorwc", {"color": {"r": rgb[0], "g": rgb[1], "b": rgb[2]}, "colorTemInKelvin": 0})


def nanoleaf_color(rgb: tuple[int, int, int], brightness: int) -> dict[str, Any]:
    h, s, _v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
    return {"on": {"value": True}, "hue": {"value": int(h * 360)}, "sat": {"value": int(s * 100)},
            "brightness": {"value": max(1, min(100, int(brightness)))}}


def openrgb_packet(packet_id: int, data: bytes = b"", device: int = 0) -> bytes:
    return b"ORGB" + struct.pack("<III", device, packet_id, len(data)) + data


OPENRGB_SET_CLIENT_NAME = 50
OPENRGB_LOAD_PROFILE = 151


def hue_restore(saved: dict[str, Any]) -> dict[str, Any]:
    """What puts a Hue group back: on and brightness, and only the values of the color mode it
    was in (sending them all made the bridge use the white temperature: colors came back white)."""
    out = {k: saved[k] for k in ("on", "bri") if k in saved}
    mode = saved.get("colormode")
    if mode == "xy" and "xy" in saved:
        out["xy"] = saved["xy"]
    elif mode == "ct" and "ct" in saved:
        out["ct"] = saved["ct"]
    elif "hue" in saved and "sat" in saved:
        out["hue"], out["sat"] = saved["hue"], saved["sat"]
    return out


def hue_back(saved: dict[str, Any]) -> dict[str, Any]:
    """One lamp's own state again. One that was off is only switched off (the bridge refuses
    a color together with that)."""
    return {"on": False} if saved.get("on") is False else hue_restore(saved) | {"transitiontime": 4}


def nanoleaf_restore(saved: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """[(what to PUT, body)] that put Nanoleaf panels back: the effect it was on (a named one:
    "*Solid*" and the like can't be picked again), else its color; and off again if it was off."""
    out: list[tuple[str, dict[str, Any]]] = []
    effect = str(saved.get("effect") or "")
    state = saved.get("state") if isinstance(saved.get("state"), dict) else {}
    if effect and not effect.startswith("*"):
        out.append(("effects", {"select": effect}))
    else:
        body: dict[str, Any] = {}
        if state.get("colorMode") == "ct" and "ct" in state:
            body["ct"] = {"value": state["ct"]}
        else:
            for key in ("hue", "sat"):
                if key in state:
                    body[key] = {"value": state[key]}
        if body:
            out.append(("state", body))
    if "brightness" in state:
        out.append(("state", {"brightness": {"value": state["brightness"]}}))
    if state.get("on") is False:
        out.append(("state", {"on": {"value": False}}))
    return out


def _http(method: str, url: str, body: Any = None) -> Any:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", "User-Agent": "GDQuiet"})
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as resp:
        raw = resp.read()
    return json.loads(raw.decode("utf-8")) if raw else None


# ---- finding and pairing ----

def find_hue_bridges() -> list[dict[str, Any]]:
    """Hue bridges on this network (Philips' discovery page lists the ones that checked in
    from this network's address)."""
    try:
        found = _http("GET", "https://discovery.meethue.com/")
    except Exception:
        return []
    return [{"kind": "hue", "host": str(b.get("internalipaddress")), "name": "Philips Hue bridge"}
            for b in found if isinstance(b, dict) and b.get("internalipaddress")] if isinstance(found, list) else []


def find_govee(wait_s: float = 2.0) -> list[dict[str, Any]]:
    """Govee lights with LAN control on: they answer a scan on the network."""
    out: list[dict[str, Any]] = []
    listen = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        listen.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listen.bind(("", GOVEE_LISTEN))
        listen.settimeout(0.3)
        send = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        send.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        send.sendto(govee_message("scan", {"account_topic": "reserve"}), GOVEE_SCAN)
        send.close()
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            try:
                raw, (ip, _port) = listen.recvfrom(4096)
            except socket.timeout:
                continue
            try:
                data = json.loads(raw.decode("utf-8")).get("msg", {}).get("data", {})
            except (ValueError, AttributeError):
                continue
            if data.get("ip") and not any(d["host"] == data["ip"] for d in out):
                out.append({"kind": "govee", "host": str(data["ip"]), "name": f"Govee {data.get('sku') or 'light'}"})
    except OSError as exc:
        log().info("Lights: couldn't look for Govee lights: %s", exc)
    finally:
        listen.close()
    return out


def govee_restore(state: dict[str, Any]) -> list[bytes]:
    """What puts a Govee light back, from its own answer to devStatus. Without one (it didn't
    answer): warm white, on."""
    if not state:
        return [govee_message("colorwc", {"color": {"r": 0, "g": 0, "b": 0}, "colorTemInKelvin": 4000})]
    kelvin = int(state.get("colorTemInKelvin") or 0)
    color = state.get("color") if isinstance(state.get("color"), dict) else {}
    out = [govee_message("colorwc", {"color": {"r": 0, "g": 0, "b": 0}, "colorTemInKelvin": kelvin}) if kelvin else
           govee_color((int(color.get("r") or 0), int(color.get("g") or 0), int(color.get("b") or 0)))]
    if state.get("brightness"):
        out.append(govee_message("brightness", {"value": max(1, min(100, int(state["brightness"])))}))
    if state.get("onOff") == 0:
        out.append(govee_message("turn", {"value": 0}))
    return out


def govee_state(host: str, wait_s: float = 0.6) -> dict[str, Any]:
    """How a Govee light is now (on, brightness, color), or {} if it doesn't say."""
    listen = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        listen.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listen.bind(("", GOVEE_LISTEN))
        listen.settimeout(0.2)
        listen.sendto(govee_message("devStatus", {}), (host, GOVEE_CMD))
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            try:
                raw, (ip, _port) = listen.recvfrom(4096)
                msg = json.loads(raw.decode("utf-8")).get("msg", {})
            except (socket.timeout, ValueError, AttributeError):
                continue
            data = msg.get("data") if isinstance(msg, dict) and msg.get("cmd") == "devStatus" else None
            if ip == host and isinstance(data, dict):
                return {k: data[k] for k in ("onOff", "brightness", "color", "colorTemInKelvin") if k in data}
    except OSError as exc:
        log().info("Lights: %s didn't say how it is: %s", host, exc)
    finally:
        listen.close()
    return {}


def hue_rooms(host: str, key: str) -> list[dict[str, str]]:
    """The bridge's rooms and zones: [{"id", "name"}]."""
    groups = _http("GET", f"http://{host}/api/{key}/groups")
    rows = [{"id": str(k), "name": str(g.get("name") or k)[:60]} for k, g in groups.items()
            if isinstance(g, dict) and str(k).isdigit() and g.get("type") in ("Room", "Zone")] if isinstance(groups, dict) else []
    return sorted(rows, key=lambda r: r["name"].casefold())


def openrgb_running() -> bool:
    try:
        with socket.create_connection(OPENRGB, timeout=0.5):
            return True
    except OSError:
        return False


def pair_hue(host: str) -> tuple[str, str]:
    """(user key, "") once the bridge's button was pressed, else ("", why)."""
    try:
        answer = _http("POST", f"http://{host}/api", {"devicetype": "gdquiet#pc"})
    except Exception as exc:
        return "", f"Couldn't reach the bridge: {exc}"
    item = answer[0] if isinstance(answer, list) and answer else {}
    if "success" in item:
        return str(item["success"].get("username") or ""), ""
    if (item.get("error") or {}).get("type") == 101:
        return "", "Press the button on the Hue bridge, then try again within 30 seconds."
    return "", str((item.get("error") or {}).get("description") or "The bridge said no.")


def pair_nanoleaf(host: str) -> tuple[str, str]:
    try:
        answer = _http("POST", f"http://{host}:16021/api/v1/new")
    except Exception:
        return "", "Hold the Nanoleaf's power button for 5-7 seconds (the lights flash), then try again within 30 seconds."
    token = str((answer or {}).get("auth_token") or "")
    return (token, "") if token else ("", "Nanoleaf didn't give a key.")


# ---- the lights part ----

class Lights:
    PAGE_METHODS = ("state", "lights_scan", "lights_pair", "lights_remove", "lights_test", "lights_rooms", "lights_room")
    OFFLINE_S = 30.0      # a light that didn't answer is left out for this long (each try takes seconds)
    CLOSE_WAIT_S = 4.0    # closing GD Quiet waits this long for the lights to go back

    def __init__(self, app: Any, worker: Worker) -> None:
        self.app = app
        self.worker = worker
        self.found: list[dict[str, Any]] = []
        self.message = ""
        self._saved: dict[str, Any] = {}     # each light's state before GD Quiet changed it
        self._muted = False
        self._offline: dict[str, float] = {}      # lights that didn't answer: when to try them again
        self._flashes: set[str] = set()           # flashes waiting for their turn (one of each)
        self._rooms: dict[str, list[dict[str, str]]] = {}   # each bridge's rooms

    def _devices(self) -> list[dict[str, Any]]:
        raw = cfg(self.app, "lab_lights_devices")["lab_lights_devices"]
        return [d for d in raw if isinstance(d, dict) and d.get("kind") in KINDS] if isinstance(raw, list) else []

    def _on(self) -> bool:
        return bool(cfg(self.app, "lab_lights_on")["lab_lights_on"])

    # ---- the page ----

    def state(self) -> dict[str, Any]:
        return {"devices": [{k: d.get(k) for k in ("kind", "host", "name")}
                            | ({"room": str(d.get("room") or ""), "rooms": self._rooms.get(d["host"])} if d["kind"] == "hue" else {})
                            for d in self._devices()],
                "found": self.found, "message": self.message}

    def lights_scan(self) -> dict[str, Any]:
        found = find_hue_bridges() + find_govee()
        if openrgb_running():
            found.append({"kind": "openrgb", "host": "127.0.0.1", "name": "OpenRGB on this PC"})
        have = {(d["kind"], d["host"]) for d in self._devices()}
        self.found = [f for f in found if (f["kind"], f["host"]) not in have]
        self.message = "" if found else "No lights found. Nanoleaf: type its address below."
        return self.state()

    def lights_pair(self, kind: Any, host: Any, name: Any = "") -> dict[str, Any]:
        kind, host = str(kind or ""), str(host or "").strip()
        if kind not in KINDS or not host or len(host) > 64 or any(c in host for c in "/\\ @"):
            self.message = "That isn't a light GD Quiet can add."
            return self.state()
        key = ""
        if kind == "hue":
            key, why = pair_hue(host)
        elif kind == "nanoleaf":
            key, why = pair_nanoleaf(host)
        else:
            why = ""
        if why:
            self.message = why
            return self.state()
        devices = [d for d in self._devices() if (d["kind"], d["host"]) != (kind, host)]
        devices.append({"kind": kind, "host": host, "name": str(name or kind.title())[:60], "key": key})
        with self.app.cfg_lock:
            self.app.cfg["lab_lights_devices"] = devices
        self.app._save_cfg()
        self.found = [f for f in self.found if (f["kind"], f["host"]) != (kind, host)]
        self.message = f"Added {name or kind}."
        return self.state()

    def lights_remove(self, host: Any) -> dict[str, Any]:
        with self.app.cfg_lock:
            self.app.cfg["lab_lights_devices"] = [d for d in self._devices() if d.get("host") != host]
        self.app._save_cfg()
        return self.state()

    def lights_rooms(self) -> dict[str, Any]:
        """The page opened: which rooms each Hue bridge has (to pick one)."""
        for d in self._devices():
            if d["kind"] == "hue" and d["host"] not in self._rooms:
                try:
                    self._rooms[d["host"]] = hue_rooms(d["host"], str(d.get("key") or ""))
                except Exception as exc:
                    log().info("Lights: couldn't read the rooms: %s", exc)
        return self.state()

    def lights_room(self, host: Any, room: Any) -> dict[str, Any]:
        """Only this room's lights ("" is every light on the bridge)."""
        room = str(room or "")
        if room and not room.isdigit():
            return self.state()

        def change() -> None:
            was = self._muted
            if was:
                self._restore()   # (the lights of the room picked before)
            with self.app.cfg_lock:
                self.app.cfg["lab_lights_devices"] = [
                    {**d, "room": room} if d["kind"] == "hue" and d["host"] == host else d for d in self._devices()]
            self.app._save_cfg()
            if was:
                self._all("muted")

        self.worker.put(change)
        return self.state()

    def lights_test(self, what: Any = "best") -> dict[str, Any]:
        what = str(what or "best")
        if what == "muted":
            self.worker.put(lambda: (self._all("muted"), time.sleep(2.0), self._restore()))
        else:
            self._put_flash(what if what in FLASH_S else "best")
        return self.state()

    # ---- with GD Quiet ----

    def on_mute(self, muted: bool) -> None:
        # (Turned off while muted: the lights still go back.)
        muted = bool(muted) and self._on()
        if muted == self._muted:
            return
        self._muted = muted
        self.worker.put(self._follow)

    def _follow(self) -> None:
        """The muted color, or back: as it should be now, not as it was when this was asked
        for (behind a light that's offline, that can be several runs ago)."""
        if self._muted:
            self._all("muted")
        else:
            self._restore()

    def tick(self) -> None:
        if self._muted and not self._on():
            self.on_mute(False)
        elif not self._muted and any(self._offline.get(k, 1e18) <= time.monotonic() for k in list(self._saved)):
            self.worker.put(self._follow)   # (one that didn't answer when it should have gone back)

    def close(self) -> None:
        """GD Quiet is closing: the lights go back first (for a few seconds at most)."""
        if self._muted or self._saved:
            self._muted = False
            back = threading.Thread(target=self._restore, daemon=True, name="GDQuiet-LightsBack")
            back.start()
            back.join(self.CLOSE_WAIT_S)
        self.worker.stop()

    def _put_flash(self, what: str) -> None:
        """One flash of each kind waits at most: 20 quick deaths flashed for a minute after."""
        if what in self._flashes:
            return
        self._flashes.add(what)

        def go() -> None:
            self._flashes.discard(what)
            self._flash(what)

        self.worker.put(go)

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        if not self._on():
            return
        if event == "new_best":
            self._put_flash("best")
        elif event == "level_complete":
            self._put_flash("complete")
        elif event == "died" and cfg(self.app, "lab_lights_deaths")["lab_lights_deaths"]:
            self._put_flash("died")

    # ---- doing it (on the worker) ----

    def _color(self, what: str) -> tuple[int, int, int]:
        c = cfg(self.app, "lab_lights_mute_color", "lab_lights_best_color")
        if what == "muted":
            return hex_rgb(c["lab_lights_mute_color"], (224, 48, 43))
        if what == "died":
            return (230, 30, 30)
        return hex_rgb(c["lab_lights_best_color"], (255, 196, 0))

    def _flash(self, what: str) -> None:
        self._all(what)
        time.sleep(FLASH_S.get(what, 0.8))
        if self._muted:
            self._all("muted")
        else:
            self._restore()

    def _all(self, what: str) -> None:
        bright = int(cfg(self.app, "lab_lights_brightness")["lab_lights_brightness"] or 80)
        rgb = self._color(what)
        for d in self._devices():
            key = f"{d['kind']}:{d['host']}"
            if time.monotonic() < self._offline.get(key, 0.0):
                continue
            try:
                self._remember(d)
                self._set(d, what, rgb, bright)
                self._offline.pop(key, None)
            except Exception as exc:
                self._offline[key] = time.monotonic() + self.OFFLINE_S
                self.message = f"{d.get('name')}: {exc}"
                log().info("Lights: %s didn't change: %s", d.get("name"), exc)

    def _remember(self, d: dict[str, Any]) -> None:
        """Each light's state before GD Quiet's first change (to put back after)."""
        key = f"{d['kind']}:{d['host']}"
        if key in self._saved:
            return
        if d["kind"] == "hue":
            # Each lamp on its own (a group only knows what it was last set to, so every lamp
            # came back the same).
            base = f"http://{d['host']}/api/{d['key']}"
            lamps = _http("GET", f"{base}/lights") or {}
            room = str(d.get("room") or "")
            only = set((_http("GET", f"{base}/groups/{room}") or {}).get("lights") or []) if room else None
            saved = {}
            for lamp, info in (lamps.items() if isinstance(lamps, dict) else []):
                state = info.get("state") if isinstance(info, dict) else None
                if isinstance(state, dict) and (only is None or lamp in only) and state.get("reachable") is not False:
                    saved[lamp] = {k: state[k] for k in ("on", "bri", "hue", "sat", "ct", "xy", "colormode") if k in state}
            self._saved[key] = saved
        elif d["kind"] == "govee":
            self._saved[key] = govee_state(d["host"])
        elif d["kind"] == "nanoleaf":
            base = f"http://{d['host']}:16021/api/v1/{d['key']}"
            raw = _http("GET", f"{base}/state") or {}
            state = {k: (v.get("value") if isinstance(v, dict) else v) for k, v in raw.items() if k in ("on", "brightness", "hue", "sat", "ct")}
            state["colorMode"] = raw.get("colorMode")
            self._saved[key] = {"effect": (_http("GET", f"{base}/effects/select") or ""), "state": state}
        else:
            self._saved[key] = {}

    def _set(self, d: dict[str, Any], what: str, rgb: tuple[int, int, int], bright: int) -> None:
        if d["kind"] == "hue":
            _http("PUT", f"http://{d['host']}/api/{d['key']}/groups/{d.get('room') or 0}/action",
                  hue_color(rgb, bright) | {"transitiontime": 1})
        elif d["kind"] == "govee":
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.sendto(govee_message("turn", {"value": 1}), (d["host"], GOVEE_CMD))
                s.sendto(govee_color(rgb), (d["host"], GOVEE_CMD))
                s.sendto(govee_message("brightness", {"value": max(1, min(100, bright))}), (d["host"], GOVEE_CMD))
        elif d["kind"] == "nanoleaf":
            _http("PUT", f"http://{d['host']}:16021/api/v1/{d['key']}/state", nanoleaf_color(rgb, bright))
        elif d["kind"] == "openrgb":
            self._openrgb(OPENRGB_PROFILES.get(what if what in OPENRGB_PROFILES else "best", ""))

    def _restore(self) -> None:
        for d in self._devices():
            key = f"{d['kind']}:{d['host']}"
            if key not in self._saved:
                continue   # (not changed)
            if time.monotonic() < self._offline.get(key, 0.0):
                continue   # (tried again from tick)
            saved = self._saved[key]
            try:
                if d["kind"] == "hue":
                    for lamp, state in saved.items():
                        _http("PUT", f"http://{d['host']}/api/{d['key']}/lights/{lamp}/state", hue_back(state))
                elif d["kind"] == "nanoleaf" and saved:
                    for what, body in nanoleaf_restore(saved):
                        _http("PUT", f"http://{d['host']}:16021/api/v1/{d['key']}/{what}", body)
                elif d["kind"] == "openrgb":
                    self._openrgb(OPENRGB_PROFILES["normal"])
                elif d["kind"] == "govee":
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                        for message in govee_restore(saved):
                            s.sendto(message, (d["host"], GOVEE_CMD))
                self._saved.pop(key, None)   # (kept if it didn't answer: tried again from tick)
            except Exception as exc:
                self._offline[key] = time.monotonic() + self.OFFLINE_S
                log().info("Lights: %s didn't go back: %s", d.get("name"), exc)

    @staticmethod
    def _openrgb(profile: str) -> None:
        if not profile:
            return
        with socket.create_connection(OPENRGB, timeout=1.0) as s:
            s.sendall(openrgb_packet(OPENRGB_SET_CLIENT_NAME, b"GD Quiet\x00"))
            s.sendall(openrgb_packet(OPENRGB_LOAD_PROFILE, profile.encode("utf-8") + b"\x00"))


# ---- what it adds to GD Quiet (the app's addons.py) ----

DEFAULTS: dict[str, Any] = {
    "lab_lights_on": False,
    "lab_lights_devices": [],          # [{"kind", "host", "name", "key"}] (key: the pairing key Hue or Nanoleaf gave)
    "lab_lights_mute_color": "#e0302b",
    "lab_lights_best_color": "#ffc400",
    "lab_lights_deaths": True,
    "lab_lights_brightness": 80,
}
PROFILE_KEYS = ("lab_lights_on",)
PAGE_NEVER_SETS = ("lab_lights_devices",)
THIS_PC_KEYS = ("lab_lights_devices",)   # (the pairing keys stay on this PC)


def make(app: Any) -> Lights:
    return Lights(app, Worker("GDQuiet-Lights"))
