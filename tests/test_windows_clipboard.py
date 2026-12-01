"""Windows clipboard copies use pointer-sized types and stay out of clipboard history."""

from __future__ import annotations

import ctypes
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import random_password_generator as generator


class FakeClipboard:
    """Stands in for user32, kernel32 and ctypes.memmove with in-memory blocks."""

    def __init__(self, fail_text: bool = False) -> None:
        self.blocks: dict[int, bytearray] = {}
        self.freed: list[int] = []
        self.formats: dict[str, int] = {}
        self.placed: dict[int, bytes] = {}
        self.opened = 0
        self.closed = 0
        self.fail_text = fail_text
        self._next = 0x1000
        self.user32 = SimpleNamespace(
            OpenClipboard=self._open,
            CloseClipboard=self._close,
            EmptyClipboard=lambda: 1,
            RegisterClipboardFormatW=self._register,
            SetClipboardData=self._set,
            GetClipboardData=lambda fmt: None,
        )
        self.kernel32 = SimpleNamespace(
            GlobalAlloc=self._alloc,
            GlobalLock=lambda handle: handle,
            GlobalUnlock=lambda handle: 1,
            GlobalFree=self._free,
        )
        self.ctypes = SimpleNamespace(memmove=self._memmove)

    def api(self):
        return self.ctypes, self.user32, self.kernel32

    def _open(self, _owner) -> int:
        self.opened += 1
        return 1

    def _close(self) -> int:
        self.closed += 1
        return 1

    def _register(self, name: str) -> int:
        return self.formats.setdefault(name, 0xC000 + len(self.formats))

    def _alloc(self, _flags: int, size: int) -> int:
        self._next += 0x10
        self.blocks[self._next] = bytearray(size)
        return self._next

    def _free(self, handle: int) -> None:
        self.freed.append(handle)

    def _memmove(self, destination: int, source: bytes, size: int) -> None:
        self.blocks[destination][:size] = source[:size]

    def _set(self, clip_format: int, handle: int):
        if self.fail_text and clip_format == 13:
            return None
        self.placed[clip_format] = bytes(self.blocks[handle])
        return handle


class WindowsClipboardTests(unittest.TestCase):
    def test_copy_marks_the_clipboard_private_and_places_text(self) -> None:
        fake = FakeClipboard()
        with patch.object(generator.sys, "platform", "win32"), patch.object(
            generator, "_windows_api", fake.api
        ):
            self.assertTrue(generator.copy_with_windows("pa55-word"))
        self.assertEqual(set(fake.formats), set(generator.WINDOWS_PRIVATE_CLIPBOARD_FORMATS))
        for clip_format in fake.formats.values():
            self.assertEqual(fake.placed[clip_format], b"\0\0\0\0")
        self.assertEqual(fake.placed[13], "pa55-word".encode("utf-16-le") + b"\0\0")
        self.assertEqual((fake.opened, fake.closed), (1, 1))
        self.assertEqual(fake.freed, [])

    def test_a_failed_text_handoff_frees_the_block_and_reports_failure(self) -> None:
        fake = FakeClipboard(fail_text=True)
        with patch.object(generator.sys, "platform", "win32"), patch.object(
            generator, "_windows_api", fake.api
        ):
            self.assertFalse(generator.copy_with_windows("pa55-word"))
        self.assertEqual(len(fake.freed), 1)
        self.assertEqual(fake.closed, 1)

    def test_api_declares_pointer_sized_handles(self) -> None:
        class FakeDll:
            def __init__(self, *_args, **_kwargs) -> None:
                self._functions: dict[str, SimpleNamespace] = {}

            def __getattr__(self, name: str) -> SimpleNamespace:
                return self._functions.setdefault(name, SimpleNamespace())

        with patch.object(ctypes, "WinDLL", FakeDll, create=True):
            _ctypes, user32, kernel32 = generator._windows_api()
        from ctypes import wintypes

        self.assertIs(kernel32.GlobalAlloc.restype, wintypes.HGLOBAL)
        self.assertIs(kernel32.GlobalLock.restype, wintypes.LPVOID)
        self.assertIs(user32.SetClipboardData.restype, wintypes.HANDLE)
        self.assertIs(user32.GetClipboardData.restype, wintypes.HANDLE)
        self.assertEqual(ctypes.sizeof(wintypes.HGLOBAL), ctypes.sizeof(ctypes.c_void_p))

    @unittest.skipUnless(
        sys.platform == "win32" and os.environ.get("LOCAL_PASSWORD_REAL_CLIPBOARD_TEST") == "1",
        "touches the real Windows clipboard; CI opts in",
    )
    def test_real_clipboard_round_trip(self) -> None:
        # With 32-bit default return types, 64-bit handles were truncated here.
        synthetic = "Synthetic-only-clipboard-check-123!"
        for _ in range(20):
            self.assertTrue(generator.copy_with_windows(synthetic))
            self.assertEqual(generator.read_windows_clipboard_text(), synthetic)
        self.assertTrue(generator.clear_windows_clipboard())
        self.assertIsNone(generator.read_windows_clipboard_text())

    def test_other_platforms_do_not_use_the_windows_path(self) -> None:
        with patch.object(generator.sys, "platform", "linux"):
            self.assertFalse(generator.copy_with_windows("x"))
            self.assertIsNone(generator.read_windows_clipboard_text())
            self.assertFalse(generator.clear_windows_clipboard())


if __name__ == "__main__":
    unittest.main()
