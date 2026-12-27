"""What Windows shows for GD Quiet's programs: the name in Task Manager and in the list of
startup apps, and the exe's Details (used by app.spec and launcher.spec)."""

from __future__ import annotations

import re
from typing import Any


def numbers(version: str) -> tuple[int, int, int, int]:
    """8.8.0 -> (8, 8, 0, 0): the file version is four numbers (a "-beta.1" part is left off)."""
    found = [int(n) for n in re.findall(r"\d+", version.split("-")[0])][:4]
    return (*found, *[0] * (4 - len(found)))  # type: ignore[return-value]


def about(description: str, filename: str, version: str) -> Any:
    """`description` is the name Windows shows."""
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
    )

    four = numbers(version)
    texts = {
        "CompanyName": "GD Quiet",
        "FileDescription": description,
        "FileVersion": version,
        "InternalName": filename.rsplit(".", 1)[0],
        "OriginalFilename": filename,
        "ProductName": "GD Quiet",
        "ProductVersion": version,
    }
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=four, prodvers=four, mask=0x3F, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
        kids=[StringFileInfo([StringTable("040904B0", [StringStruct(k, v) for k, v in texts.items()])]),
              VarFileInfo([VarStruct("Translation", [1033, 1200])])],
    )
