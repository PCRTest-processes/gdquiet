"""The Save backup add-on: copies in the player's own Google Drive (free for everyone: the space is
theirs, and nothing is kept on GD Quiet's server).

Signed in with Google for one thing only: "the files GD Quiet makes" (the drive.file permission).
GD Quiet can't see, open or change anything else in the Drive. The copies go in a folder called
"GD Quiet save backups"; the newest KEEP stay. Like the online copies, the Geometry Dash login is
taken out of the save first.

The sign-in is Google's flow for installed apps (as Tracker's, sheets_sync.py): the browser opens
Google's page, which sends the answer back to a one-time listener on 127.0.0.1, with PKCE. It uses
the Google client GD Quiet's release build has (sheets_sync.client_settings)."""

from __future__ import annotations

import base64
import calendar
import hashlib
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

SCOPE = "https://www.googleapis.com/auth/drive.file"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
FILES = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER = "GD Quiet save backups"
FOLDER_TYPE = "application/vnd.google-apps.folder"
KEEP = 10
TIMEOUT_S = 60.0
SIGN_IN_WAIT_S = 300.0


class DriveError(RuntimeError):
    pass


def client_settings() -> tuple[str, str]:
    """The Google client the release build has (Tracker's), or the developer's own for testing."""
    try:
        import sheets_sync

        return sheets_sync.client_settings()
    except Exception:
        return (os.environ.get("GDQUIET_GOOGLE_CLIENT_ID", "").strip(), os.environ.get("GDQUIET_GOOGLE_CLIENT_SECRET", "").strip())


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _form_post(url: str, fields: dict[str, str]) -> dict[str, Any]:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode("ascii"), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        raise DriveError("Google said no: sign in to Google Drive again.") from exc


def sign_in(open_browser: Callable[[str], Any], cancel: threading.Event) -> str:
    """Google's sign-in in the browser, for the drive.file permission only: the refresh token."""
    cid, secret = client_settings()
    if not cid:
        raise DriveError("Google isn't set up in this copy of GD Quiet.")
    verifier = _b64url(secrets.token_bytes(48))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    state = secrets.token_urlsafe(24)
    result: dict[str, str] = {}
    done = threading.Event()

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (http.server API)
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if (q.get("state") or [""])[0] != state:
                self.send_response(400)
                self.end_headers()
                return
            if "code" in q and SCOPE in (q.get("scope") or [""])[0].split():
                result["code"] = q["code"][0]
                text = "Google Drive is connected. You can close this tab and go back to GD Quiet."
            elif "code" in q:
                result["error"] = "Tick \"See, edit, create and delete only the specific Google Drive files you use with this app\" on Google's page."
                text = "GD Quiet didn't get to use Google Drive. Go back to GD Quiet and try again."
            else:
                result["error"] = "Google Drive wasn't connected."
                text = "Google Drive wasn't connected. You can close this tab."
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(f"<!doctype html><meta charset=utf-8><title>GD Quiet</title><p style='font:16px sans-serif;margin:40px'>{text}</p>".encode("utf-8"))
            done.set()

        def log_message(self, format: str, *args: Any) -> None:   # (no request logging)
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Callback)
    redirect = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True, name="GDQuiet-DriveSignIn").start()
    try:
        open_browser(AUTH_URL + "?" + urllib.parse.urlencode({
            "client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": SCOPE,
            "code_challenge": challenge, "code_challenge_method": "S256", "state": state,
            "access_type": "offline", "prompt": "consent"}))
        deadline = time.monotonic() + SIGN_IN_WAIT_S
        while not done.wait(0.25):
            if cancel.is_set() or time.monotonic() > deadline:
                raise DriveError("Connecting Google Drive was stopped." if cancel.is_set() else "Connecting Google Drive took too long: try again.")
    finally:
        server.shutdown()
        server.server_close()
    if "error" in result:
        raise DriveError(result["error"])
    tokens = _form_post(TOKEN_URL, {"client_id": cid, "client_secret": secret, "code": result["code"], "code_verifier": verifier,
                                    "grant_type": "authorization_code", "redirect_uri": redirect})
    if SCOPE not in str(tokens.get("scope", "")).split() or not tokens.get("refresh_token"):
        raise DriveError("Google didn't give GD Quiet the Drive permission: try again.")
    return str(tokens["refresh_token"])


def revoke(refresh_token: str) -> None:
    try:
        _form_post(REVOKE_URL, {"token": refresh_token})
    except Exception:
        pass   # (already gone: fine)


def _refused(exc: urllib.error.HTTPError) -> str:
    """What a "no" from Google Drive (403 or 429) means, from the reason in its answer: the Drive full,
    too many requests for now, or GD Quiet no longer allowed in."""
    reason = ""
    try:
        err = json.loads(exc.read().decode("utf-8") or "{}").get("error") or {}
        reason = str(((err.get("errors") or [{}])[0] or {}).get("reason") or err.get("status") or "")
    except Exception:
        pass
    if reason in ("storageQuotaExceeded", "quotaExceeded"):
        return "Your Google Drive is full: there's no room for the copy."
    if exc.code == 429 or "ratelimit" in reason.lower() or reason == "RESOURCE_EXHAUSTED":
        return "Google Drive is busy right now: the next backup is copied there as usual."
    return "Google Drive refused the copy: disconnect it and connect it again."


class Drive:
    """The player's Drive, through the files GD Quiet made there."""

    def __init__(self, refresh_token: str) -> None:
        self.refresh_token = refresh_token
        self._token = ""
        self._token_until = 0.0
        self._folder = ""

    def token(self) -> str:
        if self._token and time.monotonic() < self._token_until:
            return self._token
        cid, secret = client_settings()
        data = _form_post(TOKEN_URL, {"client_id": cid, "client_secret": secret, "refresh_token": self.refresh_token,
                                      "grant_type": "refresh_token"})
        self._token = str(data.get("access_token") or "")
        if not self._token:
            raise DriveError("Google signed GD Quiet out of Google Drive: connect it again.")
        self._token_until = time.monotonic() + max(60, int(data.get("expires_in") or 3600) - 120)
        return self._token

    def call(self, method: str, url: str, data: bytes | None = None, headers: dict[str, str] | None = None,
             raw: bool = False) -> Any:
        h = {"Authorization": f"Bearer {self.token()}", **(headers or {})}
        req = urllib.request.Request(url, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
                body = resp.read()
                if raw:
                    return resp.headers, body   # (read before the answer is closed)
                return json.loads(body.decode("utf-8")) if body else {}
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                self._token = ""
            if exc.code in (403, 429):
                raise DriveError(_refused(exc)) from exc
            raise DriveError(f"Google Drive said {exc.code}.") from exc

    def folder(self) -> str:
        """The "GD Quiet save backups" folder (made the first time)."""
        if self._folder:
            return self._folder
        q = f"mimeType='{FOLDER_TYPE}' and name='{FOLDER}' and trashed=false"
        found = self.call("GET", FILES + "?" + urllib.parse.urlencode({"q": q, "fields": "files(id)", "spaces": "drive"}))
        files = found.get("files") or []
        if files:
            self._folder = str(files[0]["id"])
        else:
            made = self.call("POST", FILES, json.dumps({"name": FOLDER, "mimeType": FOLDER_TYPE}).encode("utf-8"),
                             {"Content-Type": "application/json"})
            self._folder = str(made["id"])
        return self._folder

    def copies(self) -> list[dict[str, Any]]:
        """The copies in the folder, newest first: [{id, name, size, at}]."""
        q = f"'{self.folder()}' in parents and trashed=false"
        found = self.call("GET", FILES + "?" + urllib.parse.urlencode({
            "q": q, "fields": "files(id,name,size,createdTime)", "orderBy": "createdTime desc", "pageSize": "50", "spaces": "drive"}))
        out = []
        for f in found.get("files") or []:
            try:
                at = float(calendar.timegm(time.strptime(str(f.get("createdTime") or "")[:19], "%Y-%m-%dT%H:%M:%S")))
            except ValueError:
                at = 0.0
            out.append({"id": str(f.get("id") or ""), "name": str(f.get("name") or ""), "size": int(f.get("size") or 0), "at": at})
        return out

    def upload(self, name: str, data: bytes) -> str:
        """One copy (a resumable upload: fine for big saves), then only the newest KEEP stay."""
        meta = json.dumps({"name": name, "parents": [self.folder()], "mimeType": "application/zip"}).encode("utf-8")
        headers, _ = self.call("POST", UPLOAD + "?uploadType=resumable", meta, {
            "Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "application/zip",
            "X-Upload-Content-Length": str(len(data))}, raw=True)
        where = headers.get("Location") or ""
        if not where.startswith("https://www.googleapis.com/"):
            raise DriveError("Google Drive didn't take the copy.")
        done = self.call("PUT", where, data, {"Content-Type": "application/zip", "Content-Length": str(len(data))})
        for old in self.copies()[KEEP:]:
            self.call("DELETE", f"{FILES}/{old['id']}")
        return str(done.get("id") or "")

    def download(self, file_id: str) -> bytes:
        return self.call("GET", f"{FILES}/{urllib.parse.quote(file_id)}?alt=media", raw=True)[1]
