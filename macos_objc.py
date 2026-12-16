"""Call a few macOS Objective-C APIs from Python, with ctypes only.

The Mac app bundles no Objective-C bridge (PyObjC), and needs only a handful of calls:
the app group folder from NSFileManager (browser_bridge) and the list of logins macOS
offers in Safari (system_logins). Each message is sent through objc_msgSend cast to its
exact C function type: on arm64, calling it as a variadic function passes the arguments
in the wrong registers.
"""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

_LIBOBJC = "/usr/lib/libobjc.A.dylib"
_FRAMEWORKS = "/System/Library/Frameworks"

pointer = ctypes.c_void_p


class ObjC:
    """The Objective-C runtime and the frameworks the caller named, loaded once."""

    def __init__(self, frameworks: Sequence[str] = ()) -> None:
        self._objc = ctypes.CDLL(_LIBOBJC)
        for name in ("Foundation", *frameworks):
            ctypes.CDLL(f"{_FRAMEWORKS}/{name}.framework/{name}")
        self._objc.objc_getClass.restype = pointer
        self._objc.objc_getClass.argtypes = [ctypes.c_char_p]
        self._objc.sel_registerName.restype = pointer
        self._objc.sel_registerName.argtypes = [ctypes.c_char_p]
        self._objc.objc_autoreleasePoolPush.restype = pointer
        self._objc.objc_autoreleasePoolPop.argtypes = [pointer]
        self._send: int = ctypes.cast(self._objc.objc_msgSend, pointer).value or 0
        self._functions: dict[tuple[Any, ...], Any] = {}

    def cls(self, name: str) -> int | None:
        """The class named [name], or None when this macOS has no such class."""
        return self._objc.objc_getClass(name.encode("ascii")) or None

    def send(self, receiver: int | None, selector: str, *args: Any, restype: Any = pointer,
             argtypes: Sequence[Any] = ()) -> Any:
        """Send [selector] to [receiver] with [args] of the C types [argtypes]."""
        if not receiver:
            return None
        key = (restype, *argtypes)
        function = self._functions.get(key)
        if function is None:
            function = ctypes.CFUNCTYPE(restype, pointer, pointer, *argtypes)(self._send)
            self._functions[key] = function
        return function(receiver, self._objc.sel_registerName(selector.encode("ascii")), *args)

    @contextmanager
    def pool(self) -> Iterator[None]:
        """Objects the calls return autoreleased are freed when this block ends."""
        handle = self._objc.objc_autoreleasePoolPush()
        try:
            yield
        finally:
            self._objc.objc_autoreleasePoolPop(handle)

    # Small Foundation values. All are autoreleased: use them inside pool().

    def string(self, text: str) -> int | None:
        return self.send(self.cls("NSString"), "stringWithUTF8String:", text.encode("utf-8"),
                         argtypes=[ctypes.c_char_p])

    def data(self, raw: bytes) -> int | None:
        return self.send(self.cls("NSData"), "dataWithBytes:length:", raw, len(raw),
                         argtypes=[ctypes.c_char_p, ctypes.c_size_t])

    def array(self, objects: Sequence[int]) -> int | None:
        items = (pointer * len(objects))(*objects)
        return self.send(self.cls("NSArray"), "arrayWithObjects:count:", items, len(objects),
                         argtypes=[ctypes.POINTER(pointer), ctypes.c_size_t])

    def text(self, value: int | None) -> str | None:
        """An NSString's text, or None."""
        raw = self.send(value, "UTF8String", restype=ctypes.c_char_p)
        return os.fsdecode(raw) if raw is not None else None

    def count(self, value: int | None) -> int:
        """An NSArray's length."""
        return int(self.send(value, "count", restype=ctypes.c_size_t) or 0)

    def release(self, value: int | None) -> None:
        """Release an object this code made with alloc/init (the others are autoreleased)."""
        self.send(value, "release", restype=None)


_loaded: dict[tuple[str, ...], ObjC | None] = {}


def load(*frameworks: str) -> ObjC | None:
    """The runtime with [frameworks] loaded, or None off macOS or when they cannot be loaded."""
    if sys.platform != "darwin":
        return None
    key = tuple(frameworks)
    if key not in _loaded:
        try:
            _loaded[key] = ObjC(frameworks)
        except OSError:
            _loaded[key] = None
    return _loaded[key]
