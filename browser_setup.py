"""Register the browser fill helper (the native messaging host) with the browsers on this computer.

Registration writes one small JSON manifest per browser in the current user's
profile (and, on Windows, one registry value pointing at it). It names the host
program and the extensions allowed to start it. It never reads the vault.
Settings → Browser fill and extensions/register_host.py both use this module.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path

import store_package

NAME = "app.localpassword.browser"
FIREFOX_ID = "browser@localpassword.app"
# The development build's ID, fixed by the public key extensions/build.py puts in its manifest.
# Only an app that runs from source allows it.
CHROMIUM_DEVELOPMENT_ID = "cnkniohdnbolmkjadoefbbbpdbbajdip"
# IDs the Chrome Web Store and Edge Add-ons assign. Chrome, Brave and Edge users who
# install from the Chrome Web Store get the first. Add an Edge Add-ons ID if one is made.
CHROMIUM_STORE_IDS: tuple[str, ...] = ("dmadlnapjlnlelfkemhlpomgnifffjkl",)

HOST_NAMES = {"win32": "LocalPasswordBrowser.exe"}
DEFAULT_HOST_NAME = "LocalPasswordBrowser"
LINUX_HOST = Path("/usr/lib/local-password/local-password-browser-host")
LINUX_APP = "/usr/share/local-password"


@dataclass(frozen=True)
class Browser:
    key: str
    label: str
    firefox: bool
    # Per platform: the browser's own profile folder (it exists once the browser has run), with / between parts.
    linux: str
    macos: str
    windows: str
    # Windows: HKEY_CURRENT_USER key under which NativeMessagingHosts lives.
    registry: str


BROWSERS = (
    Browser("chrome", "Google Chrome", False, "google-chrome", "Google/Chrome", "Google/Chrome/User Data", r"Google\Chrome"),
    Browser("chromium", "Chromium", False, "chromium", "Chromium", "Chromium/User Data", r"Chromium"),
    Browser(
        "brave",
        "Brave",
        False,
        "BraveSoftware/Brave-Browser",
        "BraveSoftware/Brave-Browser",
        "BraveSoftware/Brave-Browser/User Data",
        r"BraveSoftware\Brave-Browser",
    ),
    Browser("edge", "Microsoft Edge", False, "microsoft-edge", "Microsoft Edge", "Microsoft/Edge/User Data", r"Microsoft\Edge"),
    Browser("firefox", "Firefox", True, ".mozilla", "Mozilla", "Mozilla/Firefox", "Mozilla"),
)
BY_KEY = {browser.key: browser for browser in BROWSERS}


@dataclass(frozen=True)
class Places:
    """Where this user's browser folders are; tests point these at a temporary folder."""

    platform: str
    home: Path
    config: Path
    local_app_data: Path
    app_data: Path

    @classmethod
    def current(cls) -> Places:
        home = Path.home()
        return cls(
            platform=sys.platform,
            home=home,
            config=Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config"),
            local_app_data=Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local"),
            app_data=Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming"),
        )


def runs_from_source() -> bool:
    """False for every packaged copy of the app: a PyInstaller build or the Linux package."""
    return not getattr(sys, "frozen", False) and not str(Path(__file__).resolve().parent).startswith(LINUX_APP)


def extension_ids(browser: Browser) -> list[str]:
    if browser.firefox:
        return [FIREFOX_ID]
    return [*CHROMIUM_STORE_IDS, *([CHROMIUM_DEVELOPMENT_ID] if runs_from_source() else [])]


def valid_chromium_id(value: str) -> bool:
    return re.fullmatch("[a-p]{32}", value) is not None


def written_path(path: Path, platform: str) -> str:
    """[path] as browsers read it. MSYS2's Python joins Windows paths with / when MSYSTEM is set, and Firefox refuses those."""
    return str(path).replace("/", "\\") if platform == "win32" else str(path)


def manifest(browser: Browser, host: Path, ids: list[str] | None = None) -> dict:
    ids = ids or extension_ids(browser)
    result: dict = {"name": NAME, "description": "Local Password browser fill", "path": written_path(host, sys.platform), "type": "stdio"}
    if browser.firefox:
        result["allowed_extensions"] = ids
    else:
        result["allowed_origins"] = [f"chrome-extension://{value}/" for value in ids]
    return result


def profile_folder(browser: Browser, places: Places) -> Path:
    if places.platform == "win32":
        root = places.app_data if browser.firefox else places.local_app_data
        return root / browser.windows
    if places.platform == "darwin":
        return places.home / "Library" / "Application Support" / browser.macos
    return (places.home if browser.firefox else places.config) / browser.linux


def manifest_path(browser: Browser, places: Places) -> Path:
    if places.platform == "win32":
        return places.local_app_data / "LocalPasswordBrowser" / browser.key / f"{NAME}.json"
    if places.platform == "darwin":
        return profile_folder(browser, places) / "NativeMessagingHosts" / f"{NAME}.json"
    folder = "native-messaging-hosts" if browser.firefox else "NativeMessagingHosts"
    return profile_folder(browser, places) / folder / f"{NAME}.json"


def registry_key(browser: Browser) -> str:
    return "Software\\" + browser.registry + "\\NativeMessagingHosts\\" + NAME


def installed(places: Places | None = None) -> list[Browser]:
    """Browsers that have run for this user, so they have a profile folder."""
    places = places or Places.current()
    return [browser for browser in BROWSERS if profile_folder(browser, places).is_dir()]


def registered(places: Places | None = None) -> list[Browser]:
    places = places or Places.current()
    return [browser for browser in BROWSERS if manifest_path(browser, places).is_file()]


def registered_host(browser: Browser, places: Places | None = None) -> Path | None:
    try:
        data = json.loads(manifest_path(browser, places or Places.current()).read_text(encoding="utf-8"))
        return Path(data["path"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def appimage_host(appimage: str, data_home: Path | None = None) -> Path:
    """A launcher at a fixed place that starts this AppImage as the browser fill helper.

    An AppImage is mounted at a new temporary folder each time it runs, so the
    browsers are pointed at this script instead. It is rewritten whenever the
    AppImage file has moved, and only the user can change it.
    """
    data_home = data_home or Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    path = data_home / "local-password" / "local-password-browser-host"
    script = (
        "#!/bin/sh\n"
        "# Written by Local Password (Settings → Browser fill): starts its AppImage as the browser fill helper.\n"
        f'exec {shlex.quote(appimage)} --browser-host "$@"\n'
    )
    try:
        current = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        current = ""
    if current != script or (path.stat().st_mode & 0o777) != 0o700:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(script, encoding="utf-8")
        os.chmod(temporary, 0o700)
        os.replace(temporary, path)
    return path


def bundled_host(*, frozen: bool | None = None, executable: str | None = None) -> Path | None:
    """The helper that ships with this copy of the app, or None when running from source without one."""
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    executable = executable or sys.executable
    name = HOST_NAMES.get(sys.platform, DEFAULT_HOST_NAME)
    candidates = []
    appimage = os.environ.get("APPIMAGE", "")
    if frozen and sys.platform.startswith("linux") and appimage and Path(appimage).is_file():
        # The Linux AppImage is its own helper, started with --browser-host.
        return appimage_host(appimage)
    if frozen and sys.platform == "win32" and store_package.running_from_store():
        # The Store copy's folder changes with every update; its alias does not.
        return store_package.browser_host_alias()
    if frozen:
        # Windows and macOS builds put it next to the app's own executable.
        candidates.append(Path(executable).resolve().parent / name)
    else:
        here = Path(__file__).resolve().parent
        if str(here).startswith(LINUX_APP):
            candidates.append(LINUX_HOST)
        # A host built from source with python3 extensions/build_native_host.py.
        candidates.append(here / "dist" / "browser-host" / "LocalPasswordBrowser" / name)
    for path in candidates:
        if path.is_file() and (sys.platform == "win32" or os.access(path, os.X_OK)):
            return path
    return None


def register(browser: Browser, host: Path, *, ids: list[str] | None = None, places: Places | None = None) -> Path:
    places = places or Places.current()
    path = manifest_path(browser, places)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(manifest(browser, host, ids), indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    if places.platform == "win32":
        import winreg  # type: ignore[import-not-found,unused-ignore]

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, registry_key(browser)) as key:  # type: ignore[attr-defined,unused-ignore]
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, written_path(path, "win32"))  # type: ignore[attr-defined,unused-ignore]
    return path


def unregister(browser: Browser, *, places: Places | None = None) -> None:
    places = places or Places.current()
    if places.platform == "win32":
        import winreg  # type: ignore[import-not-found,unused-ignore]

        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, registry_key(browser))  # type: ignore[attr-defined,unused-ignore]
        except FileNotFoundError:
            pass
    path = manifest_path(browser, places)
    path.unlink(missing_ok=True)
    if places.platform == "win32":
        # These folders are Local Password's own: leave nothing behind once the last one is empty.
        for folder in (path.parent, path.parent.parent):
            try:
                folder.rmdir()
            except OSError:
                break
