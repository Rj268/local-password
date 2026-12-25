"""A website's set-up link for two-factor sign-in (otpauth://…), opened with this app.

Browsers and systems open such links with an app that asked for them ("Set Up Codes In" on a
Mac). The Windows installer, the Store package, the Linux packages and the Mac app register this
one. The link reaches the app as its one argument, or on a Mac as an event. When the app is open
already, the new copy hands the link to it over the private channel in browser_bridge and ends.

The app only ever asks the user what to do with a link (page_codes.py); nothing is saved by itself.
"""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import browser_bridge
from website_codes import EXPORT_PREFIX, LINK_PREFIX, MAX_SCAN_LENGTH

_TERMINATE_NOW = 1
# What macOS calls later must not be freed.
_kept: list[Any] = []


def is_setup_link(text: str) -> bool:
    return len(text) <= MAX_SCAN_LENGTH and text.lower().startswith((LINK_PREFIX, EXPORT_PREFIX))


def from_arguments(arguments: list[str]) -> str | None:
    """The link this copy of the app was started to open, or None."""
    return arguments[0] if len(arguments) == 1 and is_setup_link(arguments[0]) else None


def hand_over(link: str, folder: Path) -> bool:
    """Give [link] to the copy of the app that is open for this vault folder."""
    if sys.platform == "win32":
        try:
            # The click that started this copy may bring the open window forward.
            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # type: ignore[attr-defined,unused-ignore]
        except (AttributeError, OSError):
            pass
    answer = browser_bridge.request_app(folder, browser_bridge.SetupLink(link), wait_seconds=10)
    return bool(answer and answer.get("ok"))


def listen_on_mac(opened: Callable[[str], None], quitting: Callable[[], None]) -> bool:
    """Have macOS hand over the links opened with this app.

    Used where app_transfer's library, which does the same, is not there (before macOS 26). AppKit
    gives links to the application's delegate, after finishLaunching, which GTK leaves out. From
    then on macOS can also end the app (Quit in the Dock), so [quitting] runs before it does.
    """
    if sys.platform != "darwin" or _kept:
        return False
    import macos_objc

    pointer = macos_objc.pointer
    objc = macos_objc.load("AppKit")
    if objc is None:
        return False
    runtime = objc.runtime
    with objc.pool():
        app = objc.send(objc.cls("NSApplication"), "sharedApplication")
        if not app or objc.send(app, "delegate"):
            return False

        def open_urls(_self: int, _command: int, _app: int, urls: int) -> None:
            try:
                with objc.pool():
                    for index in range(objc.count(urls)):
                        url = objc.send(urls, "objectAtIndex:", index, argtypes=[ctypes.c_ulong])
                        text = objc.text(objc.send(url, "absoluteString"))
                        if text and is_setup_link(text):
                            opened(text)
            except Exception:  # noqa: BLE001 - nothing may be raised into AppKit.
                pass

        def should_terminate(_self: int, _command: int, _app: int) -> int:
            try:
                quitting()
            except Exception:  # noqa: BLE001
                pass
            return _TERMINATE_NOW

        opener = ctypes.CFUNCTYPE(None, pointer, pointer, pointer, pointer)(open_urls)
        ender = ctypes.CFUNCTYPE(ctypes.c_ulong, pointer, pointer, pointer)(should_terminate)
        runtime.objc_allocateClassPair.restype = pointer
        runtime.objc_allocateClassPair.argtypes = [pointer, ctypes.c_char_p, ctypes.c_size_t]
        runtime.objc_registerClassPair.argtypes = [pointer]
        runtime.class_addMethod.restype = ctypes.c_bool
        runtime.class_addMethod.argtypes = [pointer, pointer, pointer, ctypes.c_char_p]
        kind = runtime.objc_allocateClassPair(objc.cls("NSObject"), b"LocalPasswordLinkDelegate", 0)
        if not kind:
            return False
        for name, function, encoding in (
            (b"application:openURLs:", opener, b"v@:@@"),
            (b"applicationShouldTerminate:", ender, b"Q@:@"),
        ):
            selector = runtime.sel_registerName(name)
            if not runtime.class_addMethod(kind, selector, ctypes.cast(function, pointer), encoding):
                return False
        runtime.objc_registerClassPair(kind)
        delegate = objc.send(objc.send(kind, "alloc"), "init")
        # NSApplication does not keep its delegate; this reference from alloc is never given up.
        _kept.extend((objc, opener, ender, delegate))
        objc.send(app, "setDelegate:", delegate, restype=None, argtypes=[pointer])
        objc.send(app, "finishLaunching", restype=None)
    return True
