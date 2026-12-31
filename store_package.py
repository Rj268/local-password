"""Whether this copy runs as the Microsoft Store (MSIX) package, and what that changes.

The Store copy differs from the ZIP in two ways the app has to know about:

- The Microsoft Store installs its updates, so the app does not ask GitHub.
- Windows installs the package in a folder whose name changes with every
  version. Browsers start the browser fill helper through its app execution
  alias instead, which stays at the same path (packaging/windows/msix).

The vault and the browser fill registration stay where the ZIP keeps them: the
package manifest exempts those folders and registry keys from MSIX
virtualization, so uninstalling the Store copy leaves them in place.
"""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

# GetCurrentPackageFullName returns this for a process that has no package identity.
APPMODEL_ERROR_NO_PACKAGE = 15700
BROWSER_HOST_ALIAS = "LocalPasswordBrowser.exe"


@lru_cache(maxsize=1)
def running_from_store() -> bool:
    """True inside the MSIX package (the Microsoft Store copy), False everywhere else."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        length = ctypes.c_uint32(0)
        result = ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(length), None)  # type: ignore[attr-defined,unused-ignore]
    except (AttributeError, OSError):
        return False
    return int(result) != APPMODEL_ERROR_NO_PACKAGE


def package_name() -> str:
    """The Identity Name in this package's manifest, or "" outside an MSIX package."""
    if not running_from_store():
        return ""
    import ctypes

    # A full name such as RJSamuel.LocalPassword_1.40.1.0_x64__achy66dt66k64: never longer than 127.
    length = ctypes.c_uint32(128)
    name = ctypes.create_unicode_buffer(length.value)
    result = ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(length), name)  # type: ignore[attr-defined,unused-ignore]
    return name.value.split("_")[0] if int(result) == 0 else ""


def browser_host_alias() -> Path:
    """Where Windows puts the browser fill helper's app execution alias for this user."""
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "Microsoft" / "WindowsApps" / BROWSER_HOST_ALIAS
