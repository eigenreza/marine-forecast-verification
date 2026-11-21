"""Read secrets from the environment, never printing them.

On Windows a variable saved in the user environment after a program started
is not in that program's environment yet; it is then read from the registry.
"""

from __future__ import annotations

import os
import sys


def get(name: str) -> str | None:
    value = os.environ.get(name)
    if value:
        return value.strip()
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                return str(winreg.QueryValueEx(key, name)[0]).strip() or None
        except OSError:
            return None
    return None


def require(name: str) -> str:
    value = get(name)
    if not value:
        raise RuntimeError(f"environment variable {name} is not set")
    return value
