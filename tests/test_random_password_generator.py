"""Tests for the random password generator."""

from __future__ import annotations

import json
import math
import os
import string
import sys
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import random_password_generator as generator


class GeneratePasswordTests(unittest.TestCase):
    def test_length_and_alphabet(self) -> None:
        character_list = "abcABC123!?"
        password = generator.generate_password(12, character_list)
        self.assertEqual(len(password), 12)
        self.assertTrue(set(password) <= set(character_list))

    def test_duplicate_characters_are_not_weighted(self) -> None:
        self.assertEqual(generator.unique_characters("aaab"), "ab")

    def test_includes_every_selected_group_when_length_allows(self) -> None:
        character_list = string.digits + string.ascii_letters + string.punctuation
        for _ in range(25):
            password = generator.generate_password(12, character_list)
            self.assertTrue(any(char.isdigit() for char in password))
            self.assertTrue(any(char.islower() for char in password))
            self.assertTrue(any(char.isupper() for char in password))
            self.assertTrue(any(char in string.punctuation for char in password))
            self.assertTrue(generator.is_strong_password(password))

    def test_short_password_stays_inside_the_pool(self) -> None:
        password = generator.generate_password(3, "abcXYZ")
        self.assertEqual(len(password), 3)
        self.assertTrue(set(password) <= set("abcXYZ"))

    def test_rejects_empty_pool_and_bad_lengths(self) -> None:
        with self.assertRaises(ValueError):
            generator.generate_password(8, "")
        with self.assertRaises(ValueError):
            generator.generate_password(0, string.ascii_letters)
        with self.assertRaises(ValueError):
            generator.generate_password(generator.MAX_PASSWORD_LENGTH + 1, string.digits)
        with self.assertRaises(ValueError):
            generator.generate_password(True, string.digits)  # type: ignore[arg-type]

    def test_passwords_differ(self) -> None:
        character_list = string.ascii_letters + string.digits
        passwords = {generator.generate_password(24, character_list) for _ in range(5)}
        self.assertGreater(len(passwords), 1)


class StrengthTests(unittest.TestCase):
    def test_short_mixed_password_is_below_the_strong_line(self) -> None:
        self.assertFalse(generator.is_strong_password("Abcdef1!"))
        self.assertEqual(generator.strength_tier(generator.password_strength_bits("Abcdef1!")), "Fair")
        self.assertEqual(len("Abcdefghijk1!"), 13)
        self.assertTrue(generator.is_strong_password("Abcdefghijk1!"))
        self.assertEqual(generator.strength_tier(generator.password_strength_bits("Abcdefghijk1!")), "Strong")

    def test_can_be_strong_follows_entropy(self) -> None:
        pool = string.ascii_letters + string.digits + string.punctuation
        self.assertFalse(generator.can_be_strong(8, pool))
        self.assertTrue(generator.can_be_strong(13, pool))
        self.assertFalse(generator.can_be_strong(12, string.digits))


class CommandLineTests(unittest.TestCase):
    def test_noninteractive_password_is_strong(self) -> None:
        stdout = StringIO()
        stderr = StringIO()
        with patch("sys.stdout", stdout), patch("sys.stderr", stderr):
            generator.main(["--length", "16", "--digits", "--letters", "--special"])
        password = stdout.getvalue().strip()
        self.assertEqual(len(password), 16)
        self.assertTrue(generator.is_strong_password(password))
        self.assertIn("Strong password", stderr.getvalue())

    def test_quiet_prints_only_the_password(self) -> None:
        stdout = StringIO()
        stderr = StringIO()
        with patch("sys.stdout", stdout), patch("sys.stderr", stderr):
            generator.main(["-l", "10", "-q"])
        password = stdout.getvalue().strip()
        self.assertEqual(len(password), 10)
        self.assertEqual(stderr.getvalue(), "")

    def test_invalid_length_exits(self) -> None:
        with patch("sys.stderr", StringIO()):
            with self.assertRaises(SystemExit) as caught:
                generator.main(["--length", "0", "--digits"])
        self.assertEqual(caught.exception.code, 2)

    def test_there_is_no_file_output_option(self) -> None:
        stderr = StringIO()
        with patch("sys.stderr", stderr):
            with self.assertRaises(SystemExit) as caught:
                generator.main(["--length", "12", "--output", "saved"])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("unrecognized arguments", stderr.getvalue())

    def test_generation_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            previous = os.getcwd()
            os.chdir(directory)
            try:
                with patch("sys.stdout", StringIO()), patch("sys.stderr", StringIO()):
                    generator.main(["--length", "16", "--quiet"])
                self.assertEqual(list(Path(directory).iterdir()), [])
            finally:
                os.chdir(previous)

    def test_copy_flag(self) -> None:
        with patch.object(generator, "copy_with_windows", return_value=False), patch.object(
            generator, "_copy_with_pyperclip", return_value=True
        ) as copy, patch("sys.stdout", StringIO()), patch("sys.stderr", StringIO()):
            generator.main(["--length", "12", "--copy"])
        copy.assert_called_once()
        self.assertEqual(len(copy.call_args.args[0]), 12)

    def test_interactive_flow_can_decline_saving(self) -> None:
        answers = iter(["no", "16", "1", "2", "3", "4", "no", "no"])
        stdout = StringIO()
        with patch("builtins.input", side_effect=lambda _prompt: next(answers)), patch("sys.stdout", stdout):
            generator.main([])
        text = stdout.getvalue()
        self.assertIn("Welcome to the Password Generator", text)
        self.assertIn("Generated Password:", text)
        self.assertIn("Password was not copied.", text)
        self.assertIn("Strong password", text)

    def test_interactive_exit_without_character_types(self) -> None:
        answers = iter(["no", "12", "4"])
        stdout = StringIO()
        with patch("builtins.input", side_effect=lambda _prompt: next(answers)), patch("sys.stdout", stdout):
            generator.main([])
        self.assertIn("You have chosen to exit.", stdout.getvalue())
        self.assertNotIn("Generated Password:", stdout.getvalue())

    def test_count_prints_one_password_per_line(self) -> None:
        stdout = StringIO()
        stderr = StringIO()
        with patch("sys.stdout", stdout), patch("sys.stderr", stderr):
            generator.main(["--length", "12", "--count", "3", "--quiet"])
        passwords = stdout.getvalue().splitlines()
        self.assertEqual(len(passwords), 3)
        self.assertEqual(len(set(passwords)), 3)
        self.assertTrue(all(len(password) == 12 for password in passwords))
        self.assertEqual(stderr.getvalue(), "")

    def test_count_reports_entropy_once(self) -> None:
        stderr = StringIO()
        with patch("sys.stdout", StringIO()), patch("sys.stderr", stderr):
            generator.main(["--length", "16", "--count", "4"])
        text = stderr.getvalue()
        self.assertIn("About ", text)
        self.assertIn("bits of entropy each.", text)
        self.assertIn("4 strong passwords.", text)

    def test_invalid_count_exits(self) -> None:
        with patch("sys.stderr", StringIO()):
            with self.assertRaises(SystemExit) as caught:
                generator.main(["--length", "12", "--count", "0"])
        self.assertEqual(caught.exception.code, 2)

    def test_no_ambiguous_leaves_out_confusable_characters(self) -> None:
        stdout = StringIO()
        with patch("sys.stdout", stdout), patch("sys.stderr", StringIO()):
            generator.main(["--length", "40", "--no-ambiguous", "--quiet"])
        password = stdout.getvalue().strip()
        self.assertEqual(len(password), 40)
        self.assertTrue(set(password).isdisjoint(generator.AMBIGUOUS_CHARACTERS))
        self.assertTrue(generator.is_strong_password(password))

    def test_interactive_repeats_an_unclear_answer(self) -> None:
        answers = iter(["no", "12", "1", "2", "3", "4", "maybe", "no", "no"])
        stdout = StringIO()
        with patch("builtins.input", side_effect=lambda _prompt: next(answers)), patch("sys.stdout", stdout):
            generator.main([])
        text = stdout.getvalue()
        self.assertIn("Please answer yes or no.", text)
        self.assertIn("Password was not copied.", text)

    def test_interactive_can_skip_ambiguous_characters(self) -> None:
        answers = iter(["no", "20", "1", "2", "3", "4", "yes", "no"])
        stdout = StringIO()
        with patch("builtins.input", side_effect=lambda _prompt: next(answers)), patch("sys.stdout", stdout):
            generator.main([])
        text = stdout.getvalue()
        password = text.split("Generated Password:", 1)[1].splitlines()[0].strip()
        self.assertTrue(set(password).isdisjoint(generator.AMBIGUOUS_CHARACTERS))
        self.assertIn("bits", text)


class PoolAndEntropyTests(unittest.TestCase):
    def test_ambiguous_filter_and_empty_pool(self) -> None:
        self.assertEqual(generator.without_ambiguous("a0O1l"), "a")
        with self.assertRaises(ValueError):
            generator.prepare_character_list("0Ool1I|", exclude_ambiguous=True)

    def test_exclude_extra_characters(self) -> None:
        self.assertEqual(generator.clean_exclude_characters("aab$!"), "ab$!")
        pool = generator.prepare_character_list(
            string.ascii_letters + string.digits + "$!@",
            exclude="$!@",
        )
        self.assertTrue(set(pool).isdisjoint(set("$!@")))
        with self.assertRaises(ValueError):
            generator.prepare_character_list("abc", exclude="abc")
        stdout = StringIO()
        stderr = StringIO()
        with patch("sys.stdout", stdout), patch("sys.stderr", stderr):
            generator.main(["--length", "24", "--digits", "--letters", "--exclude", "0O"])
        password = stdout.getvalue().strip()
        self.assertTrue(set(password).isdisjoint(set("0O")))
        self.assertIn("Extra characters left out", stderr.getvalue())

    def test_default_symbols_leave_out_shell_metacharacters(self) -> None:
        self.assertEqual(generator.special_characters(), "%+,-./:=@^_")
        full = generator.special_characters(all_special=True)
        self.assertIn("'", full)
        self.assertIn("\\", full)
        self.assertIn("`", full)
        stdout = StringIO()
        with patch("sys.stdout", stdout), patch("sys.stderr", StringIO()):
            generator.main(["--length", "48", "--quiet"])
        password = stdout.getvalue().strip()
        self.assertTrue(set(password).isdisjoint(generator.SHELL_SENSITIVE_CHARACTERS))

    def test_passphrase_uses_six_words_from_the_eff_list(self) -> None:
        wordlist = generator.load_wordlist()
        self.assertEqual(len(wordlist), 7776)
        self.assertEqual(len(set(wordlist)), 7776)
        stdout = StringIO()
        stderr = StringIO()
        with patch("sys.stdout", stdout), patch("sys.stderr", stderr):
            generator.main(["--passphrase"])
        words = stdout.getvalue().strip().split()
        self.assertEqual(len(words), 6)
        self.assertTrue(set(words) <= set(wordlist))
        self.assertIn("Strong password", stderr.getvalue())
        self.assertIn("bits", stderr.getvalue())

    def test_five_word_passphrase_is_under_the_strong_line(self) -> None:
        stderr = StringIO()
        with patch("sys.stdout", StringIO()), patch("sys.stderr", stderr):
            generator.main(["--words", "5"])
        self.assertIn("Fair password", stderr.getvalue())

    def test_passphrase_rejects_a_character_length(self) -> None:
        with patch("sys.stderr", StringIO()):
            with self.assertRaises(SystemExit) as caught:
                generator.main(["--passphrase", "--length", "16"])
        self.assertEqual(caught.exception.code, 2)

    def test_interactive_passphrase(self) -> None:
        answers = iter(["yes", "6", "no"])
        stdout = StringIO()
        with patch("builtins.input", side_effect=lambda _prompt: next(answers)), patch("sys.stdout", stdout):
            generator.main([])
        text = stdout.getvalue()
        phrase = text.split("Generated Passphrase:", 1)[1].splitlines()[0].strip()
        self.assertEqual(len(phrase.split()), 6)
        self.assertIn("Strong password", text)
        self.assertIn("Password was not copied.", text)

    def test_entropy_matches_pool_size(self) -> None:
        self.assertAlmostEqual(generator.password_entropy_bits(10, 2), 10.0)
        self.assertIn("about 10 bits", generator.describe_passwords(["a" * 10], 2))

    def test_copy_message_says_copied(self) -> None:
        stderr = StringIO()
        with patch.object(generator, "copy_with_windows", return_value=False), patch.object(
            generator, "_copy_with_pyperclip", return_value=True
        ), patch("sys.stdout", StringIO()), patch("sys.stderr", stderr):
            generator.main(["--length", "12", "--copy"])
        self.assertIn("Password copied.", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()


class _FakeFunction:
    def __init__(self, name: str, calls: list, result) -> None:
        self.name = name
        self.calls = calls
        self.result = result
        self.restype = None
        self.argtypes = None

    def __call__(self, *args):
        self.calls.append((self.name, args))
        return self.result(*args) if callable(self.result) else self.result


class _FakeLibrary:
    def __init__(self, calls: list, results: dict) -> None:
        for name, result in results.items():
            setattr(self, name, _FakeFunction(name, calls, result))


def _fake_windows(*, formats=True, set_data=True):
    import ctypes
    from types import SimpleNamespace

    calls: list = []
    memory: dict[int, bytes] = {}
    handles = iter(range(0x7FF0_0000_1000, 0x7FF0_0000_9000, 0x100))
    format_ids = {name: 0xC000 + index for index, name in enumerate(generator.WINDOWS_CLIPBOARD_EXCLUSION_FORMATS)}
    user32 = _FakeLibrary(calls, {
        "OpenClipboard": 1,
        "CloseClipboard": 1,
        "EmptyClipboard": 1,
        "SetClipboardData": (lambda _fmt, handle: handle) if set_data else 0,
        "GetClipboardData": 0,
        "RegisterClipboardFormatW": (lambda name: format_ids[name]) if formats else 0,
    })
    kernel32 = _FakeLibrary(calls, {
        "GlobalAlloc": lambda _flags, _size: next(handles),
        "GlobalLock": lambda handle: handle,
        "GlobalUnlock": 1,
        "GlobalFree": 0,
    })

    def memmove(address, data, size):
        memory[address] = bytes(data[:size])

    fake_ctypes = SimpleNamespace(
        c_void_p=ctypes.c_void_p,
        c_int=ctypes.c_int,
        c_uint=ctypes.c_uint,
        c_size_t=ctypes.c_size_t,
        c_wchar_p=ctypes.c_wchar_p,
        memmove=memmove,
        wstring_at=lambda address: memory[address].decode("utf-16-le").rstrip("\0"),
    )
    return fake_ctypes, user32, kernel32, calls, memory, format_ids


@unittest.skipUnless(os.name == "nt", "needs the real Windows clipboard")
class RealWindowsClipboardTests(unittest.TestCase):
    def tearDown(self) -> None:
        generator.clear_windows_clipboard()

    def test_copy_reads_back_and_is_kept_out_of_history_and_cloud(self) -> None:
        import ctypes
        from ctypes import wintypes

        secret = "Synthetic-Clipboard-42!"
        self.assertTrue(generator.copy_with_windows(secret))
        self.assertEqual(generator.read_windows_clipboard_text(), secret)

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
        user32.RegisterClipboardFormatW.restype = wintypes.UINT
        user32.OpenClipboard.argtypes = [wintypes.HWND]
        user32.OpenClipboard.restype = wintypes.BOOL
        user32.CloseClipboard.restype = wintypes.BOOL
        user32.GetClipboardData.argtypes = [wintypes.UINT]
        user32.GetClipboardData.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = wintypes.BOOL
        self.assertTrue(user32.OpenClipboard(None))
        try:
            for name in generator.WINDOWS_CLIPBOARD_EXCLUSION_FORMATS:
                with self.subTest(name=name):
                    handle = user32.GetClipboardData(user32.RegisterClipboardFormatW(name))
                    self.assertTrue(handle, f"{name} is missing from the clipboard")
                    pointer = kernel32.GlobalLock(handle)
                    try:
                        self.assertEqual(ctypes.c_uint32.from_address(pointer).value, 0)
                    finally:
                        kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()


class WindowsClipboardTests(unittest.TestCase):
    def test_handles_and_pointers_are_declared_pointer_sized(self) -> None:
        import ctypes

        fake_ctypes, user32, kernel32, *_ = _fake_windows()
        generator.configure_windows_clipboard_api(fake_ctypes, user32, kernel32)
        for function in (
            kernel32.GlobalAlloc,
            kernel32.GlobalLock,
            kernel32.GlobalFree,
            user32.SetClipboardData,
            user32.GetClipboardData,
        ):
            self.assertIs(function.restype, ctypes.c_void_p, function.name)
        self.assertEqual(kernel32.GlobalAlloc.argtypes, [ctypes.c_uint, ctypes.c_size_t])
        self.assertEqual(user32.SetClipboardData.argtypes, [ctypes.c_uint, ctypes.c_void_p])
        self.assertEqual(kernel32.GlobalLock.argtypes, [ctypes.c_void_p])
        self.assertEqual(kernel32.GlobalUnlock.argtypes, [ctypes.c_void_p])
        self.assertEqual(user32.OpenClipboard.argtypes, [ctypes.c_void_p])
        self.assertIs(user32.RegisterClipboardFormatW.restype, ctypes.c_uint)

    def test_copy_sets_text_and_opts_out_of_history_and_cloud_sync(self) -> None:
        fake_ctypes, user32, kernel32, calls, memory, format_ids = _fake_windows()
        self.assertTrue(generator.copy_with_windows_api("Synthetic-only-7!", fake_ctypes, user32, kernel32))
        placed = {args[0]: memory[args[1]] for name, args in calls if name == "SetClipboardData"}
        self.assertEqual(
            placed[generator.WINDOWS_CF_UNICODETEXT],
            "Synthetic-only-7!".encode("utf-16-le") + b"\0\0",
        )
        for name in generator.WINDOWS_CLIPBOARD_EXCLUSION_FORMATS:
            self.assertEqual(placed[format_ids[name]], b"\0\0\0\0", name)
        handles = [args[1] for name, args in calls if name == "SetClipboardData"]
        self.assertTrue(all(handle > 0xFFFF_FFFF for handle in handles))
        names = [name for name, _args in calls]
        self.assertEqual(names[0], "OpenClipboard")
        self.assertEqual(names[1], "EmptyClipboard")
        self.assertEqual(names[-1], "CloseClipboard")
        self.assertNotIn("GlobalFree", names)

    def test_copy_still_succeeds_when_exclusion_formats_are_unavailable(self) -> None:
        fake_ctypes, user32, kernel32, calls, _memory, _ids = _fake_windows(formats=False)
        self.assertTrue(generator.copy_with_windows_api("secret", fake_ctypes, user32, kernel32))
        set_calls = [args for name, args in calls if name == "SetClipboardData"]
        self.assertEqual([args[0] for args in set_calls], [generator.WINDOWS_CF_UNICODETEXT])

    def test_rejected_clipboard_data_is_freed_and_reported(self) -> None:
        fake_ctypes, user32, kernel32, calls, _memory, _ids = _fake_windows(set_data=False)
        self.assertFalse(generator.copy_with_windows_api("secret", fake_ctypes, user32, kernel32))
        names = [name for name, _args in calls]
        self.assertIn("GlobalFree", names)
        self.assertEqual(names[-1], "CloseClipboard")

    def test_read_back_uses_the_declared_pointer(self) -> None:
        fake_ctypes, user32, kernel32, _calls, memory, _ids = _fake_windows()
        address = 0x7FF0_0000_F000
        memory[address] = "round-trip".encode("utf-16-le") + b"\0\0"
        user32.GetClipboardData.result = address
        self.assertEqual(
            generator.read_windows_clipboard_text_api(fake_ctypes, user32, kernel32), "round-trip"
        )

    def test_command_line_copy_prefers_the_windows_path(self) -> None:
        order: list[str] = []
        with patch.object(generator, "copy_with_windows", side_effect=lambda _p: order.append("windows") or True), patch.object(
            generator, "_copy_with_pyperclip", side_effect=lambda _p: order.append("pyperclip") or True
        ), patch("sys.stderr", StringIO()):
            self.assertTrue(generator.copy_to_clipboard("secret"))
        self.assertEqual(order, ["windows"])


VECTORS_PATH = Path(__file__).resolve().parents[1] / "android" / "vault" / "src" / "test" / "resources" / "passphrase_policy_vectors.json"


class PassphrasePolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.vectors = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
        cls.words = generator.wordlist_vocabulary()

    def test_eff_words_are_available_to_the_estimate(self) -> None:
        self.assertEqual(len(self.words), 7776)

    def test_common_and_patterned_passphrases_are_rejected(self) -> None:
        for weak in (
            "password",
            "Password1",
            "p4ssw0rd",
            "P@ssw0rd2024!",
            "letmein!",
            "iloveyou2024",
            "qwertyuiop123",
            "abcdefghijkl",
            "aaaaaaaaaaaaaaaaaaaa",
            "Summer2026!Summer2026!",
            "monkeymonkeymonkey",
            "correct-battery-staple",
            "Christopher1985",
            "California2023",
            "Jonathan&Rebecca",
            "Manchester2024!",
            "Butterfly2023",
            "TomAna1985!",
            "purple tiger orange summer",
        ):
            with self.subTest(weak=weak):
                self.assertIsNotNone(generator.passphrase_problem(weak, self.words))

    def test_random_words_and_random_characters_are_accepted(self) -> None:
        for strong in (
            "deputize sake walrus quarry",
            "zebra-quartz-mango-violin-cactus",
            "xK9#mQ2$vL",
            generator.generate_passphrase(4, wordlist=generator.load_wordlist()),
            generator.generate_password(12, string.digits + string.ascii_letters + generator.special_characters()),
        ):
            with self.subTest(strong=strong):
                self.assertIsNone(generator.passphrase_problem(strong, self.words))

    def test_common_words_cost_their_place_in_the_list(self) -> None:
        lines = generator.common_word_lines()
        text = generator.COMMON_WORDS_PATH.read_text(encoding="ascii")
        words = text.splitlines()
        self.assertEqual(len(lines), len(words))
        self.assertGreater(len(words), 40_000)
        for line, word in enumerate(words, start=1):
            if not (3 <= len(word) <= generator.MAX_WORD_LENGTH and word.isalnum() and word == word.lower()):
                self.fail(f"line {line}: {word}")
        self.assertAlmostEqual(generator.estimate_guess_bits(words[-1], self.words), math.log2(len(words)), places=9)
        # The most common ones cost what a common password does.
        self.assertAlmostEqual(
            generator.estimate_guess_bits("christopher", self.words), math.log2(len(generator.COMMON_PASSWORDS)), places=9
        )

    def test_accents_do_not_hide_a_word(self) -> None:
        plain = generator.estimate_guess_bits("sebastian2023", self.words)
        composed = generator.estimate_guess_bits("sebasti\u00e1n2023", self.words)
        self.assertAlmostEqual(composed, plain + 1, places=9)
        self.assertEqual(generator.estimate_guess_bits("sebastia\u0301n2023", self.words), composed)

    def test_without_the_word_file_the_estimate_still_works(self) -> None:
        with patch.object(generator, "_COMMON_WORD_LINES", None), patch.object(
            generator, "COMMON_WORDS_PATH", Path("no-such-file.txt")
        ):
            self.assertEqual(generator.common_word_lines(), {})
            self.assertIsNotNone(generator.passphrase_problem("Password1", self.words))

    def test_messages_explain_what_to_do(self) -> None:
        self.assertIn("at least 8", generator.passphrase_problem("short", self.words))
        self.assertIn("common passwords", generator.passphrase_problem("password", self.words))
        message = generator.passphrase_problem("correct-battery-staple", self.words)
        self.assertIn("50 needed", message)
        self.assertIn("random words", message)

    def test_old_estimate_overrated_patterns_that_the_new_one_catches(self) -> None:
        for patterned in ("P@ssw0rd2024!", "aaaaaaaaaaaaaaaaaaaa", "Summer2026!Summer2026!"):
            with self.subTest(patterned=patterned):
                self.assertGreaterEqual(generator.password_strength_bits(patterned), 75)
                self.assertLess(generator.estimate_guess_bits(patterned, self.words), 35)

    def test_estimate_is_bounded_for_very_long_input(self) -> None:
        import time

        started = time.perf_counter()
        bits = generator.estimate_guess_bits("x" * 5000 + "word " * 2000, self.words)
        self.assertLess(time.perf_counter() - started, 2.0)
        self.assertGreater(bits, 0)

    def test_live_label_tracks_the_gate(self) -> None:
        self.assertEqual(generator.passphrase_strength_label(""), "")
        self.assertTrue(generator.passphrase_strength_label("password", self.words).startswith("Too weak"))
        self.assertTrue(
            generator.passphrase_strength_label("deputize sake walrus quarry unflawed overact", self.words).startswith(
                "Very strong"
            )
        )

    def test_back_to_back_repeats_cost_one_copy_at_any_length(self) -> None:
        for repeated in (" ".join(["chariot"] * 20), "word " * 60, "password " * 8, "ab" * 128):
            with self.subTest(repeated=repeated[:24]):
                self.assertLess(generator.estimate_guess_bits(repeated, self.words), 30)
                self.assertIsNotNone(generator.passphrase_problem(repeated, self.words))
        once = generator.estimate_guess_bits("correct horse battery staple ", self.words)
        thrice = generator.estimate_guess_bits("correct horse battery staple " * 3, self.words)
        self.assertAlmostEqual(thrice, once + math.log2(3), places=9)

    def test_adversarial_repeats_stay_fast(self) -> None:
        import time

        for text in ("ab" * 128, "abc" * 86, "a" * 256):
            started = time.perf_counter()
            generator.estimate_guess_bits(text, self.words)
            self.assertLess(time.perf_counter() - started, 1.0)

    def test_vectors_file_is_what_the_script_writes_today(self) -> None:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        import make_passphrase_vectors

        self.assertEqual(VECTORS_PATH.read_text(encoding="utf-8"), make_passphrase_vectors.render(make_passphrase_vectors.build()))
        corpus = make_passphrase_vectors.CORPUS.read_text(encoding="utf-8")
        refreshed = make_passphrase_vectors.refreshed_corpus(json.loads(corpus))
        self.assertEqual(corpus, make_passphrase_vectors.render(refreshed))

    def test_shared_vectors_match_this_implementation(self) -> None:
        vectors = self.vectors
        self.assertEqual(vectors["min_length"], generator.PASSPHRASE_MIN_LENGTH)
        self.assertEqual(vectors["min_bits"], generator.PASSPHRASE_MIN_BITS)
        self.assertEqual(vectors["max_pattern_length"], generator.MAX_PATTERN_LENGTH)
        self.assertEqual(vectors["max_estimate_length"], generator.MAX_ESTIMATE_LENGTH)
        self.assertEqual(vectors["max_word_length"], generator.MAX_WORD_LENGTH)
        self.assertEqual(vectors["accented_letters"], generator.ACCENTED_LETTERS)
        self.assertEqual(vectors["plain_letters"], generator.PLAIN_LETTERS)
        self.assertEqual(vectors["common_words"], len(generator.common_word_lines()))
        self.assertEqual(vectors["keyboard_rows"], list(generator.KEYBOARD_ROWS))
        self.assertEqual(set(vectors["common_passwords"]), set(generator.COMMON_PASSWORDS))
        for case in vectors["cases"]:
            with self.subTest(passphrase=case["passphrase"][:40]):
                self.assertAlmostEqual(
                    generator.estimate_guess_bits(case["passphrase"], self.words), case["bits"], places=9
                )
                self.assertEqual(
                    generator.passphrase_problem(case["passphrase"], self.words) is None, case["accepted"]
                )


class GeneratePassphraseTests(unittest.TestCase):
    words = generator.load_wordlist()

    def scripted(self, *draws: str):
        return patch.object(generator.secrets, "choice", side_effect=list(draws))

    def test_a_word_is_never_used_twice(self) -> None:
        with self.scripted("deputize", "sake", "sake", "walrus", "deputize", "quarry"):
            passphrase = generator.generate_passphrase(4, wordlist=self.words)
        self.assertEqual(passphrase, "deputize sake walrus quarry")

    def test_a_draw_the_vault_would_reject_is_drawn_again(self) -> None:
        rejected = "frequent spring king theater"
        self.assertIsNotNone(generator.passphrase_problem(rejected))
        with self.scripted(*rejected.split(), "deputize", "sake", "walrus", "quarry"):
            passphrase = generator.generate_passphrase(4, wordlist=self.words)
        self.assertEqual(passphrase, "deputize sake walrus quarry")

    def test_the_check_sees_the_separator_and_capitals(self) -> None:
        with self.scripted("deputize", "sake", "walrus", "quarry"), patch.object(
            generator, "passphrase_problem", wraps=generator.passphrase_problem
        ) as check:
            passphrase = generator.generate_passphrase(4, wordlist=self.words, separator="-", capitalize=True)
        self.assertEqual(passphrase, "Deputize-Sake-Walrus-Quarry")
        check.assert_called_once_with("Deputize-Sake-Walrus-Quarry")

    def test_too_few_words_to_pass_are_not_redrawn(self) -> None:
        with self.scripted("deputize", "sake", "walrus"), patch.object(generator, "passphrase_problem") as check:
            passphrase = generator.generate_passphrase(3, wordlist=self.words)
        self.assertEqual(passphrase, "deputize sake walrus")
        check.assert_not_called()

    def test_six_words_are_checked_and_seven_are_not(self) -> None:
        with patch.object(generator, "passphrase_problem", return_value=None) as check:
            generator.generate_passphrase(6, wordlist=self.words)
            self.assertEqual(check.call_count, 1)
            generator.generate_passphrase(7, wordlist=self.words)
            self.assertEqual(check.call_count, 1)

    def test_redrawing_is_bounded(self) -> None:
        with patch.object(generator, "passphrase_problem", return_value="no") as check:
            passphrase = generator.generate_passphrase(4, wordlist=self.words)
        self.assertEqual(len(set(passphrase.split(" "))), 4)
        self.assertEqual(check.call_count, generator.PASSPHRASE_DRAW_ATTEMPTS)

    def test_a_list_shorter_than_the_word_count_still_fills_every_word(self) -> None:
        self.assertEqual(generator.generate_passphrase(5, wordlist=("solo",)), "solo solo solo solo solo")
        self.assertEqual(sorted(generator.generate_passphrase(2, wordlist=("a", "a", "b")).split(" ")), ["a", "b"])

    def test_four_word_suggestions_always_pass_the_vault_check(self) -> None:
        for _ in range(300):
            passphrase = generator.generate_passphrase(4, wordlist=self.words)
            parts = passphrase.split(" ")
            self.assertEqual(len(set(parts)), 4, passphrase)
            self.assertIsNone(generator.passphrase_problem(passphrase), passphrase)
