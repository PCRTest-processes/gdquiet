"""The Google client that GD Quiet's add-ons sign in with: Save backup's Google Drive and the
Tracker's Google Sheets (each has its own sign-in).

The client ID and secret are filled in by the release workflow (google_config.py): for an
installed app Google doesn't treat the secret as secret (PKCE protects the sign-in).

The whole Tracker was here up to 8.7.3 (it's addons/tracker now). The file keeps its name: the
Save backup versions already out import it.
"""

from __future__ import annotations

import os

try:
    import google_config
except Exception:   # pragma: no cover
    google_config = None   # type: ignore[assignment]


def client_settings() -> tuple[str, str]:
    cid = os.environ.get("GDQUIET_GOOGLE_CLIENT_ID") or getattr(google_config, "GOOGLE_CLIENT_ID", "") or ""
    secret = os.environ.get("GDQUIET_GOOGLE_CLIENT_SECRET") or getattr(google_config, "GOOGLE_CLIENT_SECRET", "") or ""
    return cid.strip(), secret.strip()
