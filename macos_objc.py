"""Call a few macOS Objective-C APIs from Python, with ctypes only.

The Mac app bundles no Objective-C bridge (PyObjC), and needs only a handful of calls:
the app group folder from NSFileManager (browser_bridge) and the list of logins macOS
offers in Safari and its AutoFill switch (system_logins). Each message is sent through objc_msgSend cast to its
exact C function type: on arm64, calling it as a variadic function passes the arguments
in the wrong registers.
"""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any

_LIBOBJC = "/usr/lib/libobjc.A.dylib"
_FRAMEWORKS = "/System/Library/Frameworks"

pointer = ctypes.c_void_p


_BLOCK_IS_GLOBAL = 1 << 28
_BLOCK_HAS_SIGNATURE = 1 << 30


class _BlockDescriptor(ctypes.Structure):
    _fields_ = [("reserved", ctypes.c_ulong), ("size", ctypes.c_ulong),
                ("signature", ctypes.c_char_p), ("layout", ctypes.c_void_p)]


class _Block(ctypes.Structure):
    """A block with nothing captured, as the compiler lays out a global one (Block ABI)."""

    _fields_ = [("isa", ctypes.c_void_p), ("flags", ctypes.c_int), ("reserved", ctypes.c_int),
                ("invoke", ctypes.c_void_p), ("descriptor", ctypes.POINTER(_BlockDescriptor))]


# macOS may call a block at any later time, so each one made is kept until the app quits.
_kept_blocks: list[tuple[Any, ...]] = []


def make_block(isa: int | None, call: Callable[[Any], None], argtype: Any, encoding: bytes) -> int:
    """The address of a block taking one argument of C type [argtype], Objective-C type [encoding].

    macOS runs it on a thread of its choosing. Nothing [call] raises can reach macOS.
    """

    def invoke(_block: int | None, value: Any) -> None:
        try:
            call(value)
        except Exception:  # noqa: BLE001 - ctypes would only print it to a console nobody sees.
            pass

    function = ctypes.CFUNCTYPE(None, pointer, argtype)(invoke)
    descriptor = _BlockDescriptor(0, ctypes.sizeof(_Block), b"v@?" + encoding, None)
    block = _Block(isa, _BLOCK_IS_GLOBAL | _BLOCK_HAS_SIGNATURE, 0,
                   ctypes.cast(function, pointer), ctypes.pointer(descriptor))
    _kept_blocks.append((block, descriptor, function))
    return ctypes.addressof(block)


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

    @property
    def runtime(self) -> Any:
        """The Objective-C runtime library, for making a class (setup_links)."""
        return self._objc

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

    def responds(self, receiver: int | None, selector: str) -> bool:
        """Whether [receiver], an object or a class, has [selector] on this macOS."""
        return bool(self.send(receiver, "respondsToSelector:",
                              self._objc.sel_registerName(selector.encode("ascii")),
                              restype=ctypes.c_bool, argtypes=[pointer]))

    def block(self, call: Callable[[Any], None], argtype: Any, encoding: bytes) -> int:
        """A completion handler that runs [call] with its one argument."""
        isa = ctypes.addressof(ctypes.c_char.in_dll(ctypes.CDLL(None), "_NSConcreteGlobalBlock"))
        return make_block(isa, call, argtype, encoding)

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
