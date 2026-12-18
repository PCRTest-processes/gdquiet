"""Headphones (beta): the Bluetooth side. Lists paired headphones and keeps one RFCOMM
connection to them, on its own thread (Windows' own Bluetooth API, through winrt).

Windows lets apps open RFCOMM connections (the kind Sony, Galaxy Buds and Soundcore use
for their controls) but not L2CAP ones (the kind Apple uses, so AirPods and Beats can't
be controlled from a PC app). Nothing here knows any headphones' messages: see
hp_protocols.py.
"""

from __future__ import annotations

import asyncio
import threading
import uuid as uuidlib
from typing import Any, Callable

from diagnostics import log

CONNECT_TIMEOUT_S = 12.0


class LinkError(Exception):
    pass


def _winrt() -> Any:
    """The Windows Bluetooth modules (imported only when the Headphones tab is used)."""
    from winrt.windows.devices.bluetooth import BluetoothCacheMode, BluetoothConnectionStatus, BluetoothDevice
    from winrt.windows.devices.bluetooth.rfcomm import RfcommServiceId
    from winrt.windows.devices.enumeration import DeviceInformation
    from winrt.windows.networking.sockets import SocketProtectionLevel, StreamSocket
    from winrt.windows.storage.streams import DataReader, DataWriter, InputStreamOptions

    return {"BluetoothCacheMode": BluetoothCacheMode, "BluetoothConnectionStatus": BluetoothConnectionStatus,
            "BluetoothDevice": BluetoothDevice, "RfcommServiceId": RfcommServiceId, "DeviceInformation": DeviceInformation,
            "SocketProtectionLevel": SocketProtectionLevel, "StreamSocket": StreamSocket, "DataReader": DataReader,
            "DataWriter": DataWriter, "InputStreamOptions": InputStreamOptions}


def _run(coro: Any, timeout: float = 15.0) -> Any:
    """Run a coroutine on a throwaway loop in its own thread (callers may be on any thread)."""
    box: dict[str, Any] = {}

    def go() -> None:
        try:
            box["value"] = asyncio.run(asyncio.wait_for(coro, timeout))
        except Exception as exc:   # (handed back to the caller)
            box["error"] = exc

    t = threading.Thread(target=go, daemon=True, name="headphones list")
    t.start()
    t.join(timeout + 2)
    if "error" in box:
        raise box["error"]
    return box.get("value")


async def _paired() -> list[dict[str, Any]]:
    w = _winrt()
    selector = w["BluetoothDevice"].get_device_selector_from_pairing_state(True)
    found = await w["DeviceInformation"].find_all_async_aqs_filter(selector)
    out = []
    for info in found:
        row = {"id": str(info.id), "name": str(info.name or ""), "connected": False, "uuids": []}
        try:
            dev = await w["BluetoothDevice"].from_id_async(info.id)
            if dev is not None:
                row["connected"] = dev.connection_status == w["BluetoothConnectionStatus"].CONNECTED
                result = await dev.get_rfcomm_services_with_cache_mode_async(w["BluetoothCacheMode"].CACHED)
                row["uuids"] = [str(s.service_id.uuid).lower() for s in result.services]
                dev.close()
        except Exception:
            pass
        out.append(row)
    return out


def paired_devices() -> list[dict[str, Any]]:
    """Paired Bluetooth devices: id, name, connected, and the RFCOMM services Windows knows of."""
    try:
        return list(_run(_paired()) or [])
    except Exception as exc:
        log().info("Headphones: couldn't list Bluetooth devices: %s", exc)
        return []


class RfcommLink:
    """One RFCOMM connection to a paired device, read on its own thread.

    `on_data(bytes)` and `on_closed(reason)` are called from that thread."""

    def __init__(self, device_id: str, uuids: list[str], on_data: Callable[[bytes], None],
                 on_closed: Callable[[str], None], on_open: Callable[[str], None] | None = None) -> None:
        self.device_id = device_id
        self.uuids = [u.lower() for u in uuids]
        self.on_data, self.on_closed, self.on_open = on_data, on_closed, on_open
        self.loop: asyncio.AbstractEventLoop | None = None
        self.thread: threading.Thread | None = None
        self.socket: Any = None
        self.writer: Any = None
        self.closing = False
        self.service = ""

    def start(self) -> None:
        self.thread = threading.Thread(target=self._thread, daemon=True, name="headphones link")
        self.thread.start()

    def _thread(self) -> None:
        self.loop = asyncio.new_event_loop()
        reason = "closed"
        try:
            self.loop.run_until_complete(self._main())
        except Exception as exc:
            reason = str(exc) or exc.__class__.__name__
        finally:
            try:
                self.loop.close()
            except Exception:
                pass
            self._dispose()
            if not self.closing:
                self.on_closed(reason)

    async def _service(self, w: dict[str, Any], dev: Any) -> Any:
        """The device's RFCOMM service to use: the first of `uuids` it offers (a Soundcore's
        own service varies in its last digits, so that one is matched by its start)."""
        result = await dev.get_rfcomm_services_with_cache_mode_async(w["BluetoothCacheMode"].UNCACHED)
        services = list(result.services)
        for want in self.uuids:
            for s in services:
                have = str(s.service_id.uuid).lower()
                if have == want or (want.endswith("00000") and have[:31] == want[:31]):
                    return s
        raise LinkError("These headphones don't offer the control service GD Quiet needs (is it switched on and connected?)")

    async def _main(self) -> None:
        w = _winrt()
        dev = await asyncio.wait_for(w["BluetoothDevice"].from_id_async(self.device_id), CONNECT_TIMEOUT_S)
        if dev is None:
            raise LinkError("Windows couldn't find these headphones (are they still paired?)")
        service = await asyncio.wait_for(self._service(w, dev), CONNECT_TIMEOUT_S)
        self.service = str(service.service_id.uuid).lower()
        sock = w["StreamSocket"]()
        await asyncio.wait_for(sock.connect_with_protection_level_async(
            service.connection_host_name, service.connection_service_name,
            w["SocketProtectionLevel"].BLUETOOTH_ENCRYPTION_ALLOW_NULL_AUTHENTICATION), CONNECT_TIMEOUT_S)
        self.socket = sock
        self.writer = w["DataWriter"](sock.output_stream)
        reader = w["DataReader"](sock.input_stream)
        reader.input_stream_options = w["InputStreamOptions"].PARTIAL
        if self.on_open:
            self.on_open(self.service)
        while not self.closing:
            n = await reader.load_async(1024)
            if not n:
                raise LinkError("The headphones closed the connection")
            data = bytes(reader.read_buffer(n))
            if data:
                self.on_data(data)

    async def _write(self, data: bytes) -> None:
        if self.writer is None:
            return
        self.writer.write_bytes(list(data))
        await self.writer.store_async()

    def send(self, data: bytes) -> bool:
        """Send bytes (from any thread). False if not connected."""
        if not data or self.loop is None or self.writer is None or self.closing:
            return False
        try:
            asyncio.run_coroutine_threadsafe(self._write(bytes(data)), self.loop)
            return True
        except Exception:
            return False

    def _dispose(self) -> None:
        for obj in (self.writer, self.socket):
            try:
                if obj is not None:
                    obj.close()
            except Exception:
                pass
        self.writer = self.socket = None

    def close(self) -> None:
        self.closing = True
        if self.loop is not None:
            try:
                self.loop.call_soon_threadsafe(self._dispose)
            except Exception:
                pass


def is_uuid(text: str) -> bool:
    try:
        uuidlib.UUID(str(text))
        return True
    except ValueError:
        return False
