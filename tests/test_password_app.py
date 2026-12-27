"""Tests for the local password window's generator and clipboard helper."""

from __future__ import annotations

import json
import os
import shutil
import stat
import string
import subprocess
import tempfile
import threading
import time
import unicodedata
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import password_app
from tools.legacy_vault import legacy_key, write_legacy
from browser_bridge import BrowserSession
from vault_entries import edit_entry
from vault_store import VaultKey


class GenerateTests(unittest.TestCase):
    def test_symbols_include_quotes_and_backslashes(self) -> None:
        pool = password_app.character_pool(digits=False, letters=False, symbols=True)
        self.assertIn("'", pool)
        self.assertIn("\\", pool)
        self.assertIn("`", pool)
        self.assertTrue(set(string.punctuation) <= set(pool))

    def test_empty_selection_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            password_app.generate(
                mode="characters",
                length=16,
                words=6,
                count=1,
                digits=False,
                uppercase=False,
                lowercase=False,
                symbols=False,
            )

    def test_sixteen_characters_are_strong_and_unwritten(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            previous = os.getcwd()
            os.chdir(directory)
            try:
                result = password_app.generate(
                    mode="characters",
                    length=16,
                    words=6,
                    count=1,
                    digits=True,
                    uppercase=True,
                    lowercase=True,
                    symbols=True,
                )
                self.assertEqual(list(Path(directory).iterdir()), [])
            finally:
                os.chdir(previous)
        self.assertEqual(result.label, "Very strong")
        self.assertEqual(len(result.text), 16)
        self.assertIn("bits", result.bits_label)
        self.assertEqual(result.note, "")

    def test_five_words_are_fair(self) -> None:
        result = password_app.generate(
            mode="passphrase",
            length=16,
            words=5,
            count=1,
        )
        self.assertEqual(len(result.text.split()), 5)
        self.assertEqual(result.label, "Fair")
        self.assertIn("75", result.note)

    def test_six_words_are_strong(self) -> None:
        result = password_app.generate(
            mode="passphrase",
            length=16,
            words=6,
            count=2,
        )
        lines = result.text.splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(len(line.split()) == 6 for line in lines))
        self.assertEqual(result.label, "Strong")
        self.assertIn("each", result.bits_label)

    def test_exclude_ambiguous_drops_confusable_characters(self) -> None:
        pool = password_app.character_pool(
            digits=True,
            uppercase=True,
            lowercase=True,
            symbols=False,
            exclude_ambiguous=True,
        )
        for char in "0Ool1I|":
            self.assertNotIn(char, pool)
        result = password_app.generate(
            mode="characters",
            length=24,
            words=6,
            count=1,
            digits=True,
            uppercase=True,
            lowercase=True,
            symbols=False,
            exclude_ambiguous=True,
        )
        for char in "0Ool1I|":
            self.assertNotIn(char, result.text)

    def test_exclude_specific_characters_from_pool(self) -> None:
        pool = password_app.character_pool(
            digits=True,
            uppercase=True,
            lowercase=True,
            symbols=True,
            exclude="$!@",
        )
        for char in "$!@":
            self.assertNotIn(char, pool)
        result = password_app.generate(
            mode="characters",
            length=32,
            words=6,
            count=1,
            digits=True,
            uppercase=True,
            lowercase=True,
            symbols=True,
            exclude="$!@",
        )
        for char in "$!@":
            self.assertNotIn(char, result.text)
        self.assertIn("extra characters", result.note)
        with self.assertRaises(ValueError):
            password_app.character_pool(digits=True, exclude="0123456789")

    def test_uppercase_only_pool(self) -> None:
        pool = password_app.character_pool(uppercase=True)
        self.assertTrue(set(pool) <= set(string.ascii_uppercase))

    def test_hyphen_passphrase_and_capitalize(self) -> None:
        # The EFF list has four hyphenated words (drop-down, felt-tip, t-shirt, yo-yo),
        # so leave them out here or about 1 run in 500 splits into an extra part.
        import random_password_generator as generator

        plain = [word for word in generator.load_wordlist() if "-" not in word]
        with patch.object(generator, "load_wordlist", return_value=plain):
            result = password_app.generate(
                mode="passphrase",
                length=16,
                words=4,
                count=1,
                separator="-",
                capitalize=True,
            )
        parts = result.text.split("-")
        self.assertEqual(len(parts), 4)
        self.assertTrue(all(part[:1].isupper() for part in parts))
        self.assertTrue(all(part.lower() in plain for part in parts))

    def test_chip_label_states_on_and_off(self) -> None:
        self.assertIn("On", password_app.chip_label("Digits", True))
        self.assertIn("Off", password_app.chip_label("Letters", False))


def write_legacy_plaintext(items: list[password_app.SavedPassword], path: Path) -> None:
    """Write the pre-vault saved.txt format; the app only reads and migrates it now."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps({"name": item.name, "password": item.password}, ensure_ascii=False) for item in items]
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")


class SavedPasswordTests(unittest.TestCase):
    def test_legacy_named_file_loads_for_migration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "local-password" / "saved.txt"
            saved = [
                password_app.SavedPassword("Email", "first-secret"),
                password_app.SavedPassword("Bank", 'say "hi"\\'),
            ]
            write_legacy_plaintext(saved, path)
            self.assertEqual(password_app.load_saved_passwords(path), saved)

    def test_no_plaintext_writer_ships(self) -> None:
        self.assertFalse(hasattr(password_app, "store_saved_passwords"))

    def test_duplicate_save_preserves_original(self):
        original = password_app.SavedPassword("Email", "old", username="me", archived=True)
        for name in ("Email", "  Email  ", "email"):
            with self.assertRaises(ValueError):
                password_app.remember_named([original], name, ["new"])
        self.assertEqual(original.password, "old")

    def test_batch_collision_is_atomic_and_keeps_base_name(self):
        original = password_app.SavedPassword("Router 2", "old")
        with self.assertRaises(ValueError):
            password_app.remember_named([original], "Router", ["one", "two"])
        base = password_app.SavedPassword("Router", "old")
        self.assertIn(base, password_app.remember_named([base], "Router", ["one", "two"]))

    def test_manual_add_and_edit_cannot_replace_another_entry(self):
        entries = [password_app.SavedPassword("Email", "old"), password_app.SavedPassword("Bank", "bank")]
        with self.assertRaises(ValueError):
            password_app.upsert_entry(entries, password_app.SavedPassword("Email", "new"))
        with self.assertRaises(ValueError):
            password_app.upsert_entry(entries, password_app.SavedPassword("Bank", "new"), previous_name="Email")

    def test_confirmed_save_preserves_details_and_history(self):
        old = password_app.SavedPassword("Email", "old", username="user", url="https://example.com", notes="notes", archived=True)
        new = password_app.remember_named([old], "email", ["new"], replace_existing=True)[0]
        self.assertEqual((new.name, new.password, new.username, new.url, new.notes, new.archived),
                         ("Email", "new", "user", "https://example.com", "notes", True))
        self.assertEqual(new.history[0].password, "old")
        self.assertEqual(old.password, "old")

    def test_several_passwords_share_a_numbered_name(self) -> None:
        saved = password_app.remember_named([], "Router", ["one", "two"])
        self.assertEqual([(item.name, item.password) for item in saved], [("Router 1", "one"), ("Router 2", "two")])

    def test_a_blank_name_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            password_app.remember_named([], "   ", ["secret"])

    def test_older_unnamed_file_loads_as_untitled(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.txt"
            path.write_text("first-secret\nsecond-secret\n", encoding="utf-8")
            self.assertEqual(
                password_app.load_saved_passwords(path),
                [
                    password_app.SavedPassword("Untitled", "first-secret"),
                    password_app.SavedPassword("Untitled 2", "second-secret"),
                ],
            )

    def test_symlink_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "real.txt"
            target.write_text("keep\n", encoding="utf-8")
            link = Path(directory) / "saved.txt"
            try:
                link.symlink_to(target)
            except OSError as exc:
                if getattr(exc, "winerror", None) == 1314:
                    self.skipTest("Windows symlink privilege is unavailable")
                raise
            with self.assertRaises(ValueError):
                password_app.load_saved_passwords(link)
            with self.assertRaises(ValueError):
                password_app.erase_saved_file(link)
            self.assertEqual(target.read_text(encoding="utf-8"), "keep\n")

    def test_missing_file_means_nothing_is_saved(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.txt"
            self.assertEqual(password_app.load_saved_passwords(path), [])


class VaultTests(unittest.TestCase):
    def _items(self) -> list[password_app.SavedPassword]:
        return [password_app.SavedPassword("Email", 'p@ss "word"\\')]

    def test_vault_round_trip_hides_the_password(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            material = password_app.new_vault_key("a-long-secret", password_app.new_recovery_key(), n=2**14)
            password_app.write_vault(material, self._items(), path)
            blob = path.read_bytes()
            self.assertNotIn(b"Email", blob)
            self.assertNotIn(b"word", blob)
            self.assertNotIn(b"a-long-secret", blob)
            opened, items = password_app.open_vault("a-long-secret", path)
            self.assertEqual(items, self._items())
            self.assertEqual(opened.n, 2**14)
            self.assertGreaterEqual(password_app.SCRYPT_N, 2**15)
            mode = stat.S_IMODE(path.stat().st_mode)
            if os.name != "nt":
                self.assertEqual(mode & 0o077, 0)

    def test_wrong_passphrase_does_not_unlock(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            material = password_app.new_vault_key("a-long-secret", password_app.new_recovery_key(), n=2**14)
            password_app.write_vault(material, self._items(), path)
            with self.assertRaises(ValueError) as caught:
                password_app.open_vault("another-secret", path)
            self.assertIn("did not unlock", str(caught.exception))
            tweaked = bytearray(path.read_bytes())
            tweaked[-1] ^= 0x01
            path.write_bytes(bytes(tweaked))
            with self.assertRaises(ValueError):
                password_app.open_vault("a-long-secret", path)

    def test_plaintext_file_can_be_erased(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            plain = Path(directory) / "saved.txt"
            write_legacy_plaintext(self._items(), plain)
            vault = Path(directory) / "saved.vault"
            material = password_app.new_vault_key("a-long-secret", password_app.new_recovery_key(), n=2**14)
            password_app.write_vault(material, password_app.load_saved_passwords(plain), vault)
            password_app.erase_saved_file(plain)
            self.assertFalse(plain.exists())
            _key, items = password_app.open_vault("a-long-secret", vault)
            self.assertEqual(items, self._items())

    def test_short_passphrase_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            password_app.new_vault_key("short", password_app.new_recovery_key())

    def test_composed_and_decomposed_passphrases_open_the_same_vault(self) -> None:
        composed = unicodedata.normalize("NFC", "contraseña-café")
        decomposed = unicodedata.normalize("NFD", composed)
        self.assertNotEqual(composed, decomposed)
        with tempfile.TemporaryDirectory() as directory:
            for typed_at_creation in (composed, decomposed):
                path = Path(directory) / "saved.vault"
                material = password_app.new_vault_key(typed_at_creation, password_app.new_recovery_key(), n=2**14)
                password_app.write_vault(material, self._items(), path, auto_backup=False)
                for typed_at_unlock in (composed, decomposed):
                    _key, items = password_app.open_vault(typed_at_unlock, path)
                    self.assertEqual(items, self._items())
                blob = path.read_bytes()
                header = blob[:48]
                kek = password_app._derive_key(composed, material.salt, 2**14, 8, 1)
                wrap = blob[48 : 48 + password_app.WRAP_LEN]
                self.assertEqual(password_app._unwrap_dek(kek, wrap, header), material.key)

    def test_vault_sealed_from_a_decomposed_passphrase_still_opens(self) -> None:
        fixture = Path(__file__).resolve().parents[1] / "android" / "vault" / "src" / "test" / "resources" / "decomposed-passphrase.vault"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            path.write_bytes(fixture.read_bytes())
            for form in ("NFC", "NFD"):
                _key, items = password_app.open_vault(unicodedata.normalize(form, "contraseña-café"), path)
                self.assertEqual([item.name for item in items], ["Café"])
            _key, items = password_app.open_vault("alpha bravo charlie delta echo foxtrot golf hotel", path)
            self.assertEqual([item.name for item in items], ["Café"])
            with self.assertRaises(ValueError):
                password_app.open_vault("contrasena-cafe", path)

    def test_ascii_passphrases_derive_once(self) -> None:
        self.assertEqual(password_app.passphrase_forms("plain-ascii-passphrase"), ["plain-ascii-passphrase"])
        self.assertEqual(len(password_app.passphrase_forms(unicodedata.normalize("NFD", "café-crème"))), 2)

    def test_recovery_key_opens_the_vault_without_being_stored(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            recovery = password_app.new_recovery_key()
            self.assertEqual(len(recovery.split()), password_app.RECOVERY_WORD_COUNT)
            material = password_app.new_vault_key("a-long-secret", recovery, n=2**14)
            password_app.write_vault(material, self._items(), path)
            blob = path.read_bytes()
            self.assertTrue(blob.startswith(b"LPV2"))
            self.assertNotIn(b"a-long-secret", blob)
            self.assertNotIn(recovery.encode("utf-8"), blob)
            self.assertNotIn(b"Email", blob)
            opened, by_phrase = password_app.open_vault("a-long-secret", path)
            self.assertEqual(by_phrase, self._items())
            extra = [password_app.SavedPassword("Bank", "second-secret")]
            password_app.write_vault(opened, self._items() + extra, path)
            rewritten = path.read_bytes()
            self.assertNotIn(recovery.encode("utf-8"), rewritten)
            self.assertNotIn(b"second-secret", rewritten)
            typed = recovery.upper().replace(" ", "  ")
            _key, by_recovery = password_app.open_vault(typed, path)
            self.assertEqual(by_recovery, self._items() + extra)
            with self.assertRaises(ValueError) as caught:
                password_app.open_vault("another-secret", path)
            self.assertIn("did not unlock", str(caught.exception))

    def test_reused_password_groups_and_warning(self) -> None:
        items = [
            password_app.SavedPassword("Email", "shared"),
            password_app.SavedPassword("Bank", "shared"),
            password_app.SavedPassword("Unique", "solo"),
        ]
        groups = password_app.reused_password_groups(items)
        self.assertEqual(set(groups), {"shared"})
        self.assertEqual(groups["shared"], ["Email", "Bank"])
        self.assertEqual(
            password_app.reuse_warning_for(items[0], items),
            "Same password as Bank.",
        )
        self.assertEqual(password_app.reuse_warning_for(items[2], items), "")

    def test_browseable_url_accepts_http_and_adds_https(self) -> None:
        self.assertEqual(password_app.browseable_url("https://mail.example"), "https://mail.example")
        self.assertEqual(password_app.browseable_url("mail.example"), "https://mail.example")
        self.assertEqual(password_app.browseable_url("localhost:8080"), "https://localhost:8080")
        self.assertIsNone(password_app.browseable_url(""))
        self.assertIsNone(password_app.browseable_url("javascript:alert(1)"))
        self.assertIsNone(password_app.browseable_url("file:///tmp/x"))

    def test_optional_copy_fields_for_url_and_notes(self) -> None:
        bare = password_app.SavedPassword("Bare", "secret-value-here")
        self.assertEqual(password_app.optional_copy_fields(bare), [])
        with_url = password_app.SavedPassword(
            "Mail",
            "secret-value-here",
            url="  mail.example/login  ",
        )
        self.assertEqual(
            password_app.optional_copy_fields(with_url),
            [("Copy URL", "mail.example/login")],
        )
        with_notes = password_app.SavedPassword(
            "Bank",
            "secret-value-here",
            notes="recovery codes\nkeep private",
        )
        self.assertEqual(
            password_app.optional_copy_fields(with_notes),
            [("Copy notes", "recovery codes\nkeep private")],
        )
        both = password_app.SavedPassword(
            "Work",
            "secret-value-here",
            url="https://work.example",
            notes="  desk drawer  ",
        )
        self.assertEqual(
            password_app.optional_copy_fields(both),
            [
                ("Copy URL", "https://work.example"),
                ("Copy notes", "  desk drawer  "),
            ],
        )
        whitespace_only = password_app.SavedPassword(
            "Empty",
            "secret-value-here",
            url="   ",
            notes="\n\t",
        )
        self.assertEqual(password_app.optional_copy_fields(whitespace_only), [])

    def test_login_copy_text_joins_username_and_password(self) -> None:
        bare = password_app.SavedPassword("Bare", "secret-value-here")
        self.assertEqual(password_app.login_copy_text(bare), "")
        whitespace_user = password_app.SavedPassword(
            "Empty",
            "secret-value-here",
            username="   ",
        )
        self.assertEqual(password_app.login_copy_text(whitespace_user), "")
        with_user = password_app.SavedPassword(
            "Mail",
            "secret-value-here",
            username="  me@example.com  ",
        )
        self.assertEqual(
            password_app.login_copy_text(with_user),
            "me@example.com\tsecret-value-here",
        )

    def test_password_health_flags_weak_and_reused(self) -> None:
        from datetime import date

        today = date(2024, 12, 1)
        recent = "2024-11-15T00:00:00Z"
        weak = password_app.SavedPassword("Old", "abc123", modified=recent)
        strong = password_app.SavedPassword(
            "Bank",
            "correct-horse-battery-staple-extra",
            modified=recent,
        )
        reused_a = password_app.SavedPassword(
            "Email",
            "Qm7#vT2!pL9x-shared",
            modified=recent,
        )
        reused_b = password_app.SavedPassword(
            "Shop",
            "Qm7#vT2!pL9x-shared",
            modified=recent,
        )
        items = [weak, strong, reused_a, reused_b]
        self.assertTrue(password_app.entry_is_weak(weak.password))
        self.assertFalse(password_app.entry_is_weak(strong.password))
        self.assertEqual(password_app.weak_password_names(items), ["Old"])
        warning = password_app.strength_warning_for(weak)
        self.assertIn("bits)", warning)
        self.assertIn("password", warning)
        self.assertEqual(password_app.strength_warning_for(strong), "")
        self.assertTrue(password_app.entry_needs_attention(weak, items, today=today))
        self.assertFalse(password_app.entry_needs_attention(strong, items, today=today))
        self.assertTrue(password_app.entry_needs_attention(reused_a, items, today=today))
        weak_count, reuse_count, stale_count, breached_count, attention_count = (
            password_app.password_health_summary(items, today=today)
        )
        self.assertEqual(weak_count, 1)
        self.assertEqual(reuse_count, 1)
        self.assertEqual(stale_count, 0)
        self.assertEqual(breached_count, 0)
        self.assertEqual(attention_count, 3)

    def test_stale_password_flags_old_unchanged_entries(self) -> None:
        from datetime import date

        today = date(2024, 12, 1)
        stale = password_app.SavedPassword(
            "Legacy",
            "correct-horse-battery-staple-extra",
            modified="2024-01-01T00:00:00Z",
        )
        fresh = password_app.SavedPassword(
            "Current",
            "correct-horse-battery-staple-fresh",
            modified="2024-11-01T00:00:00Z",
        )
        created_only = password_app.SavedPassword(
            "CreatedOnly",
            "correct-horse-battery-staple-created",
            created="2023-01-01T00:00:00Z",
        )
        self.assertTrue(password_app.entry_is_stale(stale, today=today))
        self.assertFalse(password_app.entry_is_stale(fresh, today=today))
        self.assertTrue(password_app.entry_is_stale(created_only, today=today))
        self.assertEqual(
            password_app.stale_warning_for(stale, today=today),
            "Not changed since 2024-01-01.",
        )
        self.assertEqual(password_app.stale_warning_for(fresh, today=today), "")
        items = [stale, fresh, created_only]
        self.assertEqual(
            password_app.stale_password_names(items, today=today),
            ["Legacy", "CreatedOnly"],
        )
        self.assertTrue(password_app.entry_needs_attention(stale, items, today=today))
        self.assertFalse(password_app.entry_needs_attention(fresh, items, today=today))
        weak_count, reuse_count, stale_count, breached_count, attention_count = (
            password_app.password_health_summary(items, today=today)
        )
        self.assertEqual(weak_count, 0)
        self.assertEqual(reuse_count, 0)
        self.assertEqual(stale_count, 2)
        self.assertEqual(breached_count, 0)
        self.assertEqual(attention_count, 2)

    def test_hibp_k_anonymity_matches_suffix_without_full_hash(self) -> None:
        # SHA-1("password") is a well-known HIBP example.
        digest = password_app.password_sha1_hex("password")
        self.assertEqual(len(digest), 40)
        prefix, suffix = digest[:5], digest[5:]
        body = f"{suffix}:3861493\nABCDEF0123456789ABCDEF0123456789ABCD:2\n"
        self.assertEqual(password_app.match_hibp_range(body, suffix), 3861493)
        self.assertEqual(password_app.match_hibp_range(body, "deadbeef"), 0)
        self.assertEqual(
            password_app.breach_warning_for(3861493),
            "Found in 3,861,493 known breaches. Replace it.",
        )
        self.assertEqual(password_app.breach_warning_for(0), "")

        seen: list[str] = []

        def fake_fetch(prefix_arg: str, *, timeout: float = 15.0) -> str:
            seen.append(prefix_arg)
            self.assertEqual(len(prefix_arg), 5)
            self.assertEqual(prefix_arg, prefix)
            return body

        self.assertEqual(
            password_app.check_passwords_pwned(["password"], fetch_range=fake_fetch),
            {password_app.password_sha1_hex("password"): 3861493},
        )
        self.assertEqual(seen, [prefix])
        counts = password_app.check_passwords_pwned(
            ["password", "password", "unique-safe-value"],
            fetch_range=lambda prefix_arg, **_kwargs: (
                f"{password_app.password_sha1_hex('password')[5:]}:9\n"
                if prefix_arg == prefix
                else ""
            ),
        )
        self.assertEqual(counts[digest], 9)
        safe = password_app.password_sha1_hex("unique-safe-value")
        self.assertEqual(counts[safe], 0)
        item = password_app.SavedPassword("Email", "password")
        self.assertTrue(
            password_app.entry_needs_attention(
                item, [item], breach_counts={digest: 9}
            )
        )
        summary = password_app.password_health_summary(
            [item], breach_counts={digest: 9}
        )
        self.assertEqual(summary[3], 1)
        self.assertGreaterEqual(summary[4], 1)

    def test_replace_entry_password_keeps_fields_and_is_strong(self) -> None:
        item = password_app.SavedPassword(
            "Old",
            "abc123",
            username="me",
            url="https://old.example",
            notes="keep",
            category="web",
            favorite=True,
            created="2024-01-01T00:00:00Z",
        )
        fresh = password_app.strong_replacement_password()
        self.assertFalse(password_app.entry_is_weak(fresh))
        updated = password_app.replace_entry_password([item], item, fresh)
        self.assertEqual(len(updated), 1)
        self.assertEqual(updated[0].name, "Old")
        self.assertEqual(updated[0].password, fresh)
        self.assertEqual(updated[0].username, "me")
        self.assertEqual(updated[0].url, "https://old.example")
        self.assertEqual(updated[0].notes, "keep")
        self.assertEqual(updated[0].category, "web")
        self.assertTrue(updated[0].favorite)
        self.assertEqual(updated[0].created, "2024-01-01T00:00:00Z")
        self.assertTrue(updated[0].modified)
        self.assertNotEqual(updated[0].modified, item.modified)
        self.assertEqual(len(updated[0].history), 1)
        self.assertEqual(updated[0].history[0].password, "abc123")

    def test_edit_entry_writes_only_what_changed_in_the_window(self) -> None:
        opened = password_app.SavedPassword(
            "Shop", "old", username="sam", url="https://shop.example", notes="note", category="Shopping",
            created="2024-01-01T00:00:00Z", extras={"totp": "GEZDGNBVGY3TQOJQ", "future": 1},
        )
        now = replace(
            password_app.replace_entry_password([opened], opened, "newer")[0], notes="note from the phone",
            url="https://shop.example/login", archived=True, extras={**opened.extras, "future": 2},
        )
        other = password_app.SavedPassword("Mail", "secret")

        edited = replace(opened, name="Shop 2", username="sam@shop.example", favorite=True, extras={"future": 1})
        first, second = edit_entry([other, now], opened, edited)
        self.assertEqual(second, other)
        self.assertEqual((first.name, first.username, first.favorite), ("Shop 2", "sam@shop.example", True))
        self.assertEqual((first.password, first.notes, first.url), ("newer", "note from the phone", "https://shop.example/login"))
        self.assertEqual((first.archived, first.category, first.created), (True, "Shopping", "2024-01-01T00:00:00Z"))
        self.assertEqual(first.extras, {"future": 2}, "the two-factor key was removed in the window")
        self.assertEqual([revision.password for revision in first.history], ["old"])

        typed = replace(opened, password="typed", extras={**opened.extras, "totp": "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"})
        (saved, _other) = edit_entry([now, other], opened, typed)
        self.assertEqual([saved.password, *(revision.password for revision in saved.history)], ["typed", "newer", "old"])
        self.assertEqual(saved.extras, {"totp": "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", "future": 2})

        with self.assertRaisesRegex(ValueError, "gone"):
            edit_entry([other], opened, edited)
        with self.assertRaisesRegex(ValueError, "already uses that name"):
            edit_entry([now, other], opened, replace(opened, name="mail"))

    def test_a_field_saved_over_its_limit_stays_and_blocks_nothing_else(self) -> None:
        long = password_app.SavedPassword(
            "n" * 81, "old", username="u" * 201, url="h" * 501, notes="\N{KEY}" * 2002, category="c" * 41,
        )
        self.assertEqual(password_app._decode_saved(password_app._encode_saved([long])), [long])
        (changed,) = password_app.replace_entry_password([long], long, "new")
        self.assertEqual((changed.name, changed.password, changed.notes), (long.name, "new", long.notes))
        (edited,) = edit_entry([changed], changed, replace(changed, url="https://a.example"))
        self.assertEqual(edited, replace(changed, url="https://a.example", modified=edited.modified))

        for field, limit in {"name": 80, "username": 200, "url": 500, "notes": 2000, "category": 40}.items():
            with self.subTest(field):
                (full,) = edit_entry([long], long, replace(long, **{field: "\N{KEY}" * limit}))
                self.assertEqual(getattr(full, field), "\N{KEY}" * limit, "an emoji is one character")
                with self.assertRaisesRegex(ValueError, f"{limit} characters or fewer"):
                    edit_entry([long], long, replace(long, **{field: "\N{KEY}" * (limit + 1)}))

    def test_duplicate_entry_copies_fields_and_names_uniquely(self) -> None:
        item = password_app.SavedPassword(
            "Bank",
            "secret-bank-value",
            username="me",
            url="https://bank.example",
            notes="keep",
            category="finance",
            favorite=True,
            created="2024-01-01T00:00:00Z",
            modified="2024-02-01T00:00:00Z",
            last_used="2024-03-01T00:00:00Z",
            history=(password_app.PasswordRevision("old-secret", "2024-01-15T00:00:00Z"),),
        )
        other = password_app.SavedPassword("Email", "secret-email-value")
        updated = password_app.duplicate_entry([item, other], item, when="2024-04-01T00:00:00Z")
        self.assertEqual(updated[0].name, "Bank (copy)")
        self.assertEqual(updated[0].password, "secret-bank-value")
        self.assertEqual(updated[0].username, "me")
        self.assertEqual(updated[0].url, "https://bank.example")
        self.assertEqual(updated[0].notes, "keep")
        self.assertEqual(updated[0].category, "finance")
        self.assertTrue(updated[0].favorite)
        self.assertEqual(updated[0].created, "2024-04-01T00:00:00Z")
        self.assertEqual(updated[0].modified, "2024-04-01T00:00:00Z")
        self.assertEqual(updated[0].last_used, "")
        self.assertEqual(updated[0].history, ())
        self.assertEqual(updated[1].name, "Bank")
        self.assertEqual(updated[1].last_used, "2024-03-01T00:00:00Z")
        self.assertEqual(len(updated[1].history), 1)
        again = password_app.duplicate_entry(updated, updated[1], when="2024-04-02T00:00:00Z")
        self.assertEqual(again[0].name, "Bank (copy 2)")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            material = password_app.new_vault_key("passphrase-here", password_app.new_recovery_key(), n=2**14)
            password_app.write_vault(material, again, path)
            _key, loaded = password_app.open_vault("passphrase-here", path)
            names = {entry.name for entry in loaded}
            self.assertEqual(names, {"Bank", "Bank (copy)", "Bank (copy 2)", "Email"})

    def test_toggle_entry_favorite_keeps_timestamps(self) -> None:
        item = password_app.SavedPassword(
            "Bank",
            "secret-bank-value",
            favorite=False,
            created="2024-01-01T00:00:00Z",
            modified="2024-02-01T00:00:00Z",
            last_used="2024-03-01T00:00:00Z",
        )
        other = password_app.SavedPassword("Email", "secret-email-value", favorite=True)
        updated = password_app.toggle_entry_favorite([item, other], item)
        self.assertTrue(updated[0].favorite)
        self.assertEqual(updated[0].modified, "2024-02-01T00:00:00Z")
        self.assertEqual(updated[0].last_used, "2024-03-01T00:00:00Z")
        self.assertEqual(updated[0].password, "secret-bank-value")
        self.assertTrue(updated[1].favorite)
        cleared = password_app.toggle_entry_favorite(updated, updated[0])
        self.assertFalse(cleared[0].favorite)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            material = password_app.new_vault_key("passphrase-here", password_app.new_recovery_key(), n=2**14)
            password_app.write_vault(material, cleared, path)
            _key, loaded = password_app.open_vault("passphrase-here", path)
            loaded_bank = next(entry for entry in loaded if entry.name == "Bank")
            self.assertFalse(loaded_bank.favorite)
            self.assertEqual(loaded_bank.modified, "2024-02-01T00:00:00Z")

    def test_last_used_label_and_recently_used_entries(self) -> None:
        alpha = password_app.SavedPassword(
            "Alpha",
            "secret-alpha-value",
            modified="2024-01-02T00:00:00Z",
        )
        beta = password_app.SavedPassword(
            "Beta",
            "secret-beta-value",
            modified="2024-03-01T00:00:00Z",
            last_used="2024-02-01T12:30:00Z",
        )
        gamma = password_app.SavedPassword(
            "Gamma",
            "secret-gamma-value",
            modified="2024-01-01T00:00:00Z",
            last_used="2024-04-01T08:00:00Z",
        )
        self.assertEqual(password_app.last_used_label(alpha), "Not used yet")
        self.assertEqual(password_app.last_used_label(beta), "Last used Feb 1, 2024")
        recent = password_app.recently_used_entries([alpha, beta, gamma], 2)
        self.assertEqual([item.name for item in recent], ["Gamma", "Beta"])
        unused_only = password_app.recently_used_entries([alpha], 5)
        self.assertEqual([item.name for item in unused_only], ["Alpha"])

    def test_remove_and_restore_entry(self) -> None:
        bank = password_app.SavedPassword(
            "Bank",
            "secret-bank-value",
            username="me",
            notes="keep",
            favorite=True,
            created="2024-01-01T00:00:00Z",
            modified="2024-02-01T00:00:00Z",
            last_used="2024-03-01T00:00:00Z",
            history=(password_app.PasswordRevision("old-secret", "2024-01-15T00:00:00Z"),),
        )
        email = password_app.SavedPassword("Email", "secret-email-value")
        removed = password_app.remove_entry([bank, email], bank)
        self.assertEqual([item.name for item in removed], ["Email"])
        restored = password_app.restore_removed_entry(removed, bank)
        self.assertEqual(restored[0].name, "Bank")
        self.assertEqual(restored[0].password, "secret-bank-value")
        self.assertEqual(restored[0].username, "me")
        self.assertEqual(restored[0].notes, "keep")
        self.assertTrue(restored[0].favorite)
        self.assertEqual(restored[0].last_used, "2024-03-01T00:00:00Z")
        self.assertEqual(len(restored[0].history), 1)
        conflicted = password_app.restore_removed_entry(
            [password_app.SavedPassword("Bank", "other"), email],
            bank,
        )
        self.assertEqual(conflicted[0].name, "Bank (restored)")
        self.assertEqual(conflicted[0].password, "secret-bank-value")
        with self.assertRaises(ValueError):
            password_app.remove_entry([email], bank)

    def test_entry_dates_label_shows_created_and_changed(self) -> None:
        bare = password_app.SavedPassword("Bare", "secret-bare-value")
        created_only = password_app.SavedPassword(
            "Created",
            "secret-created-value",
            created="2024-01-15T09:00:00Z",
        )
        both = password_app.SavedPassword(
            "Both",
            "secret-both-value",
            created="2024-01-15T09:00:00Z",
            modified="2024-03-20T18:30:00Z",
        )
        self.assertEqual(password_app.entry_dates_label(bare), "")
        self.assertEqual(password_app.entry_dates_label(created_only), "Created Jan 15, 2024")
        self.assertEqual(
            password_app.entry_dates_label(both),
            "Created Jan 15, 2024\nChanged Mar 20, 2024",
        )

    def test_sorted_saved_entries_and_touch_last_used(self) -> None:
        alpha = password_app.SavedPassword(
            "Alpha",
            "secret-alpha-value",
            favorite=True,
            modified="2024-01-02T00:00:00Z",
        )
        beta = password_app.SavedPassword(
            "Beta",
            "secret-beta-value",
            modified="2024-03-01T00:00:00Z",
            last_used="2024-02-01T00:00:00Z",
        )
        gamma = password_app.SavedPassword(
            "Gamma",
            "secret-gamma-value",
            modified="2024-01-01T00:00:00Z",
            last_used="2024-04-01T00:00:00Z",
        )
        items = [alpha, beta, gamma]
        by_name = password_app.sorted_saved_entries(items, password_app.SAVED_SORT_NAME)
        self.assertEqual([item.name for item in by_name], ["Alpha", "Beta", "Gamma"])
        by_recent = password_app.sorted_saved_entries(items, password_app.SAVED_SORT_RECENT)
        self.assertEqual([item.name for item in by_recent], ["Gamma", "Beta", "Alpha"])
        by_changed = password_app.sorted_saved_entries(items, password_app.SAVED_SORT_CHANGED)
        self.assertEqual([item.name for item in by_changed], ["Beta", "Alpha", "Gamma"])
        stamped = password_app.touch_last_used(items, alpha, when="2024-05-01T00:00:00Z")
        self.assertEqual(stamped[0].last_used, "2024-05-01T00:00:00Z")
        self.assertEqual(stamped[0].modified, alpha.modified)
        self.assertEqual(stamped[0].password, alpha.password)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            material = password_app.new_vault_key("passphrase-here", password_app.new_recovery_key(), n=2**14)
            password_app.write_vault(material, stamped, path)
            _key, loaded = password_app.open_vault("passphrase-here", path)
            loaded_alpha = next(item for item in loaded if item.name == "Alpha")
            self.assertEqual(loaded_alpha.last_used, "2024-05-01T00:00:00Z")

    def test_password_history_restore_and_cap(self) -> None:
        item = password_app.SavedPassword("Site", "one")
        items = [item]
        for secret in ("two", "three", "four", "five", "six", "seven"):
            items = password_app.replace_entry_password(items, items[0], secret)
        self.assertEqual(items[0].password, "seven")
        self.assertEqual(len(items[0].history), password_app.MAX_PASSWORD_HISTORY)
        self.assertEqual([entry.password for entry in items[0].history], ["six", "five", "four", "three", "two"])
        restored = password_app.restore_entry_password(items, items[0], 1)
        self.assertEqual(restored[0].password, "five")
        self.assertEqual(restored[0].history[0].password, "seven")
        self.assertNotIn("five", [entry.password for entry in restored[0].history])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            material = password_app.new_vault_key("passphrase-here", password_app.new_recovery_key(), n=2**14)
            password_app.write_vault(material, restored, path)
            _key, loaded = password_app.open_vault("passphrase-here", path)
            self.assertEqual(loaded[0].password, "five")
            self.assertEqual([entry.password for entry in loaded[0].history], [entry.password for entry in restored[0].history])
            self.assertEqual(loaded[0].history[0].replaced_at, restored[0].history[0].replaced_at)

    def test_parse_password_csv_and_merge_imported(self) -> None:
        text = (
            "name,username,password,url,notes,category\n"
            "Email,me@example.com,secret-one,https://mail.example,work mail,web\n"
            "Bank,,abc123,https://bank.example,,finance\n"
            '"Quoted, Name",user,"pass,word",https://q.example,,\n'
        )
        items = password_app.parse_password_csv(text)
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0].name, "Email")
        self.assertEqual(items[0].username, "me@example.com")
        self.assertEqual(items[0].password, "secret-one")
        self.assertEqual(items[0].url, "https://mail.example")
        self.assertEqual(items[0].notes, "work mail")
        self.assertEqual(items[0].category, "web")
        self.assertEqual(items[2].name, "Quoted, Name")
        self.assertEqual(items[2].password, "pass,word")
        local = [password_app.SavedPassword("Email", "different-secret")]
        merged, splits = password_app.merge_entries(local, items, conflict_suffix=" (imported)")
        self.assertEqual(splits, 1)
        names = {item.name for item in merged}
        self.assertIn("Email", names)
        self.assertIn("Email (imported)", names)
        self.assertIn("Bank", names)
        chrome = "name,url,username,password\nSite,https://site.example,u,p\n"
        chrome_items = password_app.parse_password_csv(chrome)
        self.assertEqual(chrome_items[0].name, "Site")
        with self.assertRaises(ValueError):
            password_app.parse_password_csv("title,login\nA,B\n")

    def test_format_password_csv_round_trips(self) -> None:
        items = [
            password_app.SavedPassword(
                "Email",
                "secret-one",
                username="me@example.com",
                url="https://mail.example",
                notes="work mail",
                category="web",
            ),
            password_app.SavedPassword(
                "Quoted, Name",
                "pass,word",
                username="user",
                url="https://q.example",
            ),
        ]
        text = password_app.format_password_csv(items)
        self.assertTrue(text.startswith("name,username,password,url,notes,category,totp\n"))
        self.assertIn('"Quoted, Name"', text)
        self.assertIn('"pass,word"', text)
        back = password_app.parse_password_csv(text)
        self.assertEqual(len(back), 2)
        self.assertEqual(back[0].name, "Email")
        self.assertEqual(back[0].password, "secret-one")
        self.assertEqual(back[0].username, "me@example.com")
        self.assertEqual(back[1].name, "Quoted, Name")
        self.assertEqual(back[1].password, "pass,word")
        with self.assertRaises(ValueError):
            password_app.format_password_csv([])

    def test_spreadsheet_safe_export_matches_the_android_vectors(self) -> None:
        vectors = json.loads(
            (Path(__file__).resolve().parents[1] / "android/vault/src/test/resources/csv_export_vectors.json").read_text(encoding="utf-8")
        )
        for case in vectors["cells"]:
            with self.subTest(value=case["value"]):
                self.assertEqual(password_app.spreadsheet_safe_cell(case["value"]), case["safe"])
        items = [
            password_app.SavedPassword(
                entry["name"], entry["password"], username=entry["username"], url=entry["url"],
                notes=entry["notes"], category=entry["category"],
            )
            for entry in vectors["entries"]
        ]
        self.assertEqual(password_app.format_password_csv(items), vectors["export"])
        self.assertEqual(password_app.format_password_csv(items, spreadsheet_safe=True), vectors["safe_export"])

    def test_two_factor_keys_import_from_each_manager_and_export(self) -> None:
        key = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        link = f"otpauth://totp/Site:me?secret={key}&issuer=Site"
        for header, value, stored in (
            ("login_totp", key.lower(), key),
            ("OTPAuth", link, link),
            ("TOTP", "gezd gnbv gy3t qojq gezd gnbv gy3t qojq", key),
            ("totp", "not-a-key", "not-a-key"),
        ):
            with self.subTest(header=header):
                items = password_app.parse_password_csv(f"name,password,{header}\nSite,secret,{value}\n")
                self.assertEqual(items[0].extras, {"totp": stored})
        plain = password_app.parse_password_csv("name,password\nSite,secret\n")
        self.assertEqual(plain[0].extras, {})
        item = password_app.SavedPassword("Site", "secret", extras={"totp": key})
        back = password_app.parse_password_csv(password_app.format_password_csv([item]))
        self.assertEqual(back[0].extras, {"totp": key})

    def test_two_factor_key_survives_the_vault_and_merges(self) -> None:
        key = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            material = password_app.new_vault_key("passphrase-here", password_app.new_recovery_key(), n=2**14)
            password_app.write_vault(material, [password_app.SavedPassword("Site", "secret", extras={"totp": key})], path)
            _key, loaded = password_app.open_vault("passphrase-here", path)
        self.assertEqual(loaded[0].extras, {"totp": key})
        merged, _splits = password_app.merge_entries(
            [password_app.SavedPassword("Site", "secret")], loaded, conflict_suffix=" (imported)"
        )
        self.assertEqual(merged[0].extras, {"totp": key})

    def test_change_vault_credentials_keeps_items_and_retires_old_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            old_recovery = password_app.new_recovery_key()
            material = password_app.new_vault_key("old-passphrase", old_recovery, n=2**14)
            password_app.write_vault(material, self._items(), path)
            new_recovery = password_app.new_recovery_key()
            fresh, shown = password_app.change_vault_credentials(
                self._items(),
                "new-passphrase",
                recovery_key=new_recovery,
                path=path,
                n=2**14,
            )
            self.assertEqual(shown, password_app.require_recovery_key(new_recovery))
            self.assertTrue(fresh.recovery_wrap)
            _key, by_phrase = password_app.open_vault("new-passphrase", path)
            self.assertEqual(by_phrase, self._items())
            _key, by_recovery = password_app.open_vault(new_recovery, path)
            self.assertEqual(by_recovery, self._items())
            with self.assertRaises(ValueError):
                password_app.open_vault("old-passphrase", path)
            with self.assertRaises(ValueError):
                password_app.open_vault(old_recovery, path)

    def test_optional_fields_round_trip_and_unknown_keys_survive(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            material = password_app.new_vault_key("a-long-secret", password_app.new_recovery_key(), n=2**14)
            rich = password_app.SavedPassword(
                "Email",
                "secret",
                username="me@example.com",
                url="https://mail.example",
                notes="work account",
                category="Mail",
                favorite=True,
                created="2020-01-01T00:00:00Z",
                modified="2020-02-01T00:00:00Z",
                extras={"label_color": "green", "priority": 2},
            )
            password_app.write_vault(material, [rich], path)
            _key, items = password_app.open_vault("a-long-secret", path)
            self.assertEqual(items, [rich])

    def test_old_name_password_entries_still_open(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            material = password_app.new_vault_key("a-long-secret", password_app.new_recovery_key(), n=2**14)
            password_app.write_vault(
                material,
                [password_app.SavedPassword("Email", "secret")],
                path,
            )
            _key, items = password_app.open_vault("a-long-secret", path)
            self.assertEqual(items[0].name, "Email")
            self.assertEqual(items[0].password, "secret")
            self.assertEqual(items[0].username, "")
            self.assertFalse(items[0].favorite)

    def test_archive_hides_from_active_health_and_recent(self) -> None:
        from datetime import date

        today = date(2024, 12, 1)
        recent = "2024-11-15T00:00:00Z"
        active = password_app.SavedPassword(
            "Email",
            "correct-horse-battery-staple-extra",
            modified=recent,
            last_used="2024-11-20T00:00:00Z",
        )
        archived = password_app.SavedPassword(
            "Old",
            "abc123",
            archived=True,
            modified="2020-01-01T00:00:00Z",
            last_used="2024-11-21T00:00:00Z",
        )
        items = [active, archived]
        self.assertEqual(
            [item.name for item in password_app.active_saved_entries(items)],
            ["Email"],
        )
        toggled = password_app.toggle_entry_archived(items, active)
        self.assertTrue(toggled[0].archived)
        restored = password_app.toggle_entry_archived(toggled, toggled[0])
        self.assertFalse(restored[0].archived)
        health = password_app.password_health_summary(items, today=today)
        self.assertEqual(health, (0, 0, 0, 0, 0))
        recent_names = [item.name for item in password_app.recently_used_entries(items)]
        self.assertEqual(recent_names, ["Email"])
        sealed = password_app._entry_to_json(archived)
        self.assertTrue(sealed["archived"])
        round_trip = password_app._entry_from_json(sealed)
        self.assertTrue(round_trip.archived)

    def test_rename_entry_changes_name_and_refuses_clash(self) -> None:
        email = password_app.SavedPassword(
            "Email",
            "secret-value-here",
            username="me",
            notes="keep",
            favorite=True,
            created="2020-01-01T00:00:00Z",
            modified="2020-02-01T00:00:00Z",
            last_used="2020-03-01T00:00:00Z",
        )
        bank = password_app.SavedPassword("Bank", "other-secret-value")
        same = password_app.rename_entry([email, bank], email, "Email")
        self.assertEqual([item.name for item in same], ["Email", "Bank"])
        self.assertEqual(same[0].modified, "2020-02-01T00:00:00Z")
        updated = password_app.rename_entry(
            [email, bank],
            email,
            "  Work email  ",
            when="2024-05-01T00:00:00Z",
        )
        self.assertEqual([item.name for item in updated], ["Work email", "Bank"])
        self.assertEqual(updated[0].username, "me")
        self.assertEqual(updated[0].notes, "keep")
        self.assertTrue(updated[0].favorite)
        self.assertEqual(updated[0].created, "2020-01-01T00:00:00Z")
        self.assertEqual(updated[0].modified, "2024-05-01T00:00:00Z")
        self.assertEqual(updated[0].last_used, "2020-03-01T00:00:00Z")
        with self.assertRaises(ValueError) as raised:
            password_app.rename_entry([email, bank], email, "Bank")
        self.assertIn("already uses that name", str(raised.exception))
        with self.assertRaises(ValueError):
            password_app.rename_entry([bank], email, "Mailbox")

    def test_upsert_can_rename_and_edit_fields(self) -> None:
        existing = [
            password_app.SavedPassword(
                "Email",
                "secret",
                created="2020-01-01T00:00:00Z",
            )
        ]
        edited = password_app.SavedPassword(
            "Work email",
            "secret",
            username="me",
            category="Mail",
            favorite=True,
        )
        updated = password_app.upsert_entry(existing, edited, previous_name="Email")
        self.assertEqual(len(updated), 1)
        self.assertEqual(updated[0].name, "Work email")
        self.assertEqual(updated[0].username, "me")
        self.assertEqual(updated[0].created, "2020-01-01T00:00:00Z")
        self.assertTrue(updated[0].favorite)

    def test_search_matches_username_and_category(self) -> None:
        item = password_app.SavedPassword(
            "Mailbox",
            "secret",
            username="me@example.com",
            category="Mail",
        )
        self.assertTrue(password_app.entry_matches(item, "example"))
        self.assertTrue(password_app.entry_matches(item, "mail"))
        self.assertFalse(password_app.entry_matches(item, "bank"))


class EnterpriseEntropyTests(unittest.TestCase):
    def test_meter_fills_toward_256_bits(self) -> None:
        self.assertEqual(password_app.METER_CAP_BITS, 256)

    def test_full_alphabet_reaches_256_bits_at_40_characters(self) -> None:
        pool = password_app.character_pool(digits=True, letters=True, symbols=True)
        alphabet = len(password_app.generator.unique_characters(pool))
        length = 40
        reached = password_app.generator.password_entropy_bits(length, alphabet)
        short = password_app.generator.password_entropy_bits(length - 1, alphabet)
        self.assertGreaterEqual(reached, 256)
        self.assertLess(short, 256)
        result = password_app.generate(
            mode="characters",
            length=length,
            words=6,
            count=1,
            digits=True,
            letters=True,
            symbols=True,
        )
        self.assertEqual(result.fraction, 1.0)
        self.assertEqual(result.label, "Very strong")
        self.assertEqual(len(result.text), 40)

    def test_twenty_words_reach_256_bits(self) -> None:
        size = len(password_app.generator.load_wordlist())
        short = password_app.generator.passphrase_entropy_bits(19, size)
        reached = password_app.generator.passphrase_entropy_bits(20, size)
        self.assertLess(short, 256)
        self.assertGreaterEqual(reached, 256)
        result = password_app.generate(
            mode="passphrase",
            length=16,
            words=20,
            count=1,
            digits=True,
            letters=True,
            symbols=True,
        )
        self.assertEqual(result.fraction, 1.0)
        self.assertEqual(len(result.text.split()), 20)


def dark_mode() -> bool:
    return password_app.resolve_dark_mode(password_app.load_appearance_mode())


class AppearanceTests(unittest.TestCase):
    def test_dark_choice_stays_private_on_this_computer(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            previous = os.environ.get("XDG_DATA_HOME")
            os.environ["XDG_DATA_HOME"] = directory
            try:
                self.assertFalse(dark_mode())
                password_app.store_appearance_mode(password_app.THEME_DARK)
                path = password_app.appearance_path()
                self.assertEqual(path.read_text(encoding="utf-8"), "dark\n")
                if os.name != "nt":
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                self.assertTrue(dark_mode())
                password_app.store_appearance_mode(password_app.THEME_LIGHT)
                self.assertFalse(dark_mode())
                path.unlink()
                try:
                    path.symlink_to(path.with_name("other"))
                except OSError as exc:
                    if getattr(exc, "winerror", None) == 1314:
                        self.skipTest("Windows symlink privilege is unavailable")
                    raise
                with self.assertRaises(ValueError):
                    password_app.store_appearance_mode(password_app.THEME_DARK)
                self.assertFalse(dark_mode())
            finally:
                if previous is None:
                    os.environ.pop("XDG_DATA_HOME", None)
                else:
                    os.environ["XDG_DATA_HOME"] = previous

    def test_security_preferences_stay_private_on_this_computer(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            previous = os.environ.get("XDG_DATA_HOME")
            os.environ["XDG_DATA_HOME"] = directory
            try:
                defaults = password_app.load_preferences()
                self.assertEqual(defaults.clipboard_clear_seconds, 30)
                self.assertEqual(defaults.auto_lock_seconds, 300)
                self.assertFalse(defaults.confirm_before_reveal)
                self.assertFalse(defaults.lock_on_open)
                password_app.store_preferences(
                    password_app.Preferences(
                        clipboard_clear_seconds=15,
                        auto_lock_seconds=60,
                        confirm_before_reveal=True,
                        lock_on_open=True,
                    )
                )
                path = password_app.preferences_path()
                if os.name != "nt":
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                loaded = password_app.load_preferences()
                self.assertEqual(loaded.clipboard_clear_seconds, 15)
                self.assertEqual(loaded.auto_lock_seconds, 60)
                self.assertTrue(loaded.confirm_before_reveal)
                self.assertTrue(loaded.lock_on_open)
                path.write_text(
                    "clipboard_clear_seconds=999\nauto_lock_seconds=abc\n"
                    "confirm_before_reveal=yes\nlock_on_open=on\n",
                    encoding="utf-8",
                )
                repaired = password_app.load_preferences()
                self.assertEqual(repaired.clipboard_clear_seconds, 30)
                self.assertEqual(repaired.auto_lock_seconds, 300)
                self.assertTrue(repaired.confirm_before_reveal)
                self.assertTrue(repaired.lock_on_open)
                path.unlink()
                try:
                    path.symlink_to(path.with_name("other"))
                except OSError as exc:
                    if getattr(exc, "winerror", None) == 1314:
                        self.skipTest("Windows symlink privilege is unavailable")
                    raise
                with self.assertRaises(ValueError):
                    password_app.store_preferences(password_app.Preferences())
            finally:
                if previous is None:
                    os.environ.pop("XDG_DATA_HOME", None)
                else:
                    os.environ["XDG_DATA_HOME"] = previous

    def test_a_failed_settings_write_keeps_the_old_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "app" / "preferences"
            password_app.store_preferences(password_app.Preferences(clipboard_clear_seconds=15), path)
            before = path.read_bytes()
            with patch("password_app.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    password_app.store_preferences(password_app.Preferences(clipboard_clear_seconds=60), path)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(sorted(p.name for p in path.parent.iterdir()), ["preferences"])

    def test_settings_files_are_private_from_creation(self) -> None:
        if os.name == "nt":
            self.skipTest("POSIX permissions")
        seen: list[int] = []
        real_replace = os.replace

        def check(source, target):
            seen.append(stat.S_IMODE(os.stat(source).st_mode))
            real_replace(source, target)

        with tempfile.TemporaryDirectory() as directory:
            previous = os.umask(0)
            try:
                with patch("password_app.os.replace", check):
                    password_app.store_onboarding_done(Path(directory) / "onboarding")
                    password_app.store_appearance_mode(password_app.THEME_DARK, Path(directory) / "appearance")
                    password_app.store_preferences(password_app.Preferences(), Path(directory) / "preferences")
            finally:
                os.umask(previous)
            self.assertEqual(seen, [0o600, 0o600, 0o600])
            self.assertTrue(password_app.load_onboarding_done(Path(directory) / "onboarding"))

    def test_saves_flush_the_folder_after_the_rename(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            flushed = MagicMock()
            # One function, imported by each module that saves a file.
            with patch("vault_store.fsync_directory", flushed), patch("preferences.fsync_directory", flushed), patch(
                "folder_sync.fsync_directory", flushed
            ):
                password_app.store_preferences(password_app.Preferences(), folder / "preferences")
                password_app._atomic_write_vault(folder / "passwords.vault", b"LPV2" + b"\x00" * 60)
                password_app.folder_sync._write_atomic(folder / "sync.json", b"{}")
            self.assertEqual([call.args[0] for call in flushed.call_args_list], [folder, folder, folder])

    def test_flushing_a_folder_never_fails_a_save(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            password_app.folder_sync.fsync_directory(Path(directory))
            password_app.folder_sync.fsync_directory(Path(directory) / "missing")
            with patch("folder_sync.os.fsync", side_effect=OSError("unsupported")):
                password_app.folder_sync.fsync_directory(Path(directory))

    def test_vault_blob_helper_rejects_junk(self) -> None:
        self.assertFalse(password_app.is_vault_blob(b"not-a-vault"))
        self.assertFalse(password_app.is_vault_blob(b"LPV2" + b"\0" * 10))
        self.assertTrue(password_app.is_vault_blob(b"LPV2" + b"\0" * 44))

    @unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
    def test_dark_switch_changes_the_window(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        with tempfile.TemporaryDirectory() as directory:
            previous = os.environ.get("XDG_DATA_HOME")
            os.environ["XDG_DATA_HOME"] = directory
            try:
                password_app.install_styles(Gtk, Gdk)
                window = password_app.PasswordWindow(Gtk, Gdk)
                self.assertEqual(window.theme_mode, password_app.THEME_LIGHT)
                self.assertFalse(window.window.get_style_context().has_class("dark"))
                window.set_theme_mode(password_app.THEME_DARK)
                self.assertEqual(window.theme_mode, password_app.THEME_DARK)
                self.assertTrue(window.window.get_style_context().has_class("dark"))
                self.assertTrue(dark_mode())
                self.assertEqual(password_app.load_appearance_mode(), password_app.THEME_DARK)
                window.set_theme_mode(password_app.THEME_SYSTEM)
                self.assertEqual(password_app.load_appearance_mode(), password_app.THEME_SYSTEM)
                window.window.destroy()
                while Gtk.events_pending():
                    Gtk.main_iteration_do(False)
            finally:
                if previous is None:
                    os.environ.pop("XDG_DATA_HOME", None)
                else:
                    os.environ["XDG_DATA_HOME"] = previous


class PassphraseWarningTests(unittest.TestCase):
    def test_warning_says_a_lost_passphrase_cannot_be_recovered(self) -> None:
        self.assertIn("cannot be recovered", password_app.PASSPHRASE_LOSS_WARNING)
        self.assertIn("passphrase", password_app.PASSPHRASE_LOSS_WARNING)
        self.assertIn("recovery key", password_app.PASSPHRASE_LOSS_WARNING)

    @unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
    def test_new_passphrase_dialog_shows_the_warning(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        password_app.install_styles(Gtk, Gdk)
        window = password_app.PasswordWindow(Gtk, Gdk)
        seen: list[str] = []

        def capture_and_cancel(dialog):
            def walk(widget) -> None:
                if isinstance(widget, Gtk.Label):
                    seen.append(widget.get_text())
                for child in getattr(widget, "get_children", lambda: [])():
                    walk(child)

            walk(dialog.get_content_area())
            return Gtk.ResponseType.CANCEL

        with patch.object(Gtk.Dialog, "run", capture_and_cancel):
            self.assertIsNone(window._prompt_passphrase(confirm=True))
        self.assertIn(password_app.PASSPHRASE_LOSS_WARNING, seen)
        window.window.destroy()
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)


class CreatePageTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
    def test_create_page_stays_filled_after_opening_saved_first(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        password_app.install_styles(Gtk, Gdk)
        window = password_app.PasswordWindow(Gtk, Gdk)
        # The app opens on the Vault.
        self.assertEqual(window.section, "saved")
        window.show_section("saved")
        window.window.show_all()
        window.show_section("create")
        self.assertEqual(window.section, "generate")
        self.assertTrue(window.generate_button.get_visible())
        self.assertTrue(window.length.get_visible())
        self.assertTrue(window.digits.get_visible())
        self.assertTrue(window.uppercase.get_visible())
        self.assertTrue(window.lowercase.get_visible())
        self.assertTrue(window.ambiguous.get_visible())
        self.assertTrue(window.single_box.get_visible())
        self.assertTrue(window.create_view.get_visible())
        self.assertFalse(window.settings_view.get_visible())
        self.assertFalse(window.saved_view.get_visible())
        self.assertFalse(window.dashboard_view.get_visible())
        window.show_section("settings")
        self.assertTrue(window.settings_view.get_visible())
        self.assertTrue(window.dark_button.get_visible())
        self.assertTrue(window.send_button.get_visible())
        self.assertTrue(window.receive_button.get_visible())
        self.assertFalse(window.create_view.get_visible())
        self.assertFalse(window.saved_view.get_visible())
        window.show_section("dashboard")
        self.assertTrue(window.dashboard_view.get_visible())
        self.assertTrue(window.dashboard_generate.get_visible())
        self.assertEqual(window.page_title.get_text(), "Checkup")
        window.window.destroy()
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class DesktopMirrorTests(unittest.TestCase):
    def setUp(self):
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk
        self.gtk = Gtk
        self.directory = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"XDG_DATA_HOME": self.directory.name})
        self.environment.start()
        password_app.install_styles(Gtk, Gdk)
        self.window = password_app.PasswordWindow(Gtk, Gdk)

    def tearDown(self):
        self.window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)
        self.environment.stop()
        self.directory.cleanup()

    def test_a_name_already_saved_is_refused_without_writing(self):
        w = self.window
        w.saved = [password_app.SavedPassword("Email", "old")]
        with self.assertRaisesRegex(ValueError, "already saved"):
            w._prepare_new_save("email", ["new"])
        self.assertEqual(w.saved[0].password, "old")
        self.assertEqual(len(w._prepare_new_save("Bank", ["new"])), 2)

    def test_editor_has_readable_width_scroll_and_masked_password(self):
        def inspect(dialog):
            self.assertGreaterEqual(dialog.get_default_size()[0], 600)
            descendants = _gtk_descendants(dialog.get_content_area())
            self.assertTrue(any(isinstance(x, self.gtk.ScrolledWindow) and x.get_policy()[1] == self.gtk.PolicyType.AUTOMATIC for x in descendants))
            self.assertTrue(any(isinstance(x, self.gtk.Entry) and not x.get_visibility() for x in descendants))
            return self.gtk.ResponseType.CANCEL
        with patch.object(self.gtk.Dialog, "run", inspect):
            self.assertIsNone(self.window._edit_entry_dialog(password_app.SavedPassword("Example", "test")))

    def test_editor_offers_the_vault_s_own_categories(self):
        self.window.saved = [password_app.SavedPassword("Club", "x", category="Hobbies")]
        chips = []

        def inspect(dialog):
            chips.extend(x.get_label() for x in _gtk_descendants(dialog) if isinstance(x, self.gtk.Button))
            return self.gtk.ResponseType.CANCEL

        with patch.object(self.gtk.Dialog, "run", inspect):
            self.window._edit_entry_dialog(password_app.SavedPassword("Example", "test"))
        self.assertIn("Hobbies", chips)
        self.assertIn("Work", chips)

    def test_manage_menu_edits_through_one_dialog(self):
        item = password_app.SavedPassword("Example", "test")
        labels = []
        with patch.object(self.window, "_menu_action", lambda _menu, label, _callback: labels.append(label)):
            self.window._saved_row_more_menu(item)
        self.assertIn("Edit", labels)
        for gone in ("Rename", "Category", "Username", "URL", "Notes"):
            self.assertNotIn(gone, labels)

    def _totp_field(self, dialog):
        return next(
            child for child in _gtk_descendants(dialog)
            if isinstance(child, self.gtk.Entry) and child.get_accessible().get_name() == "Two-factor key (TOTP)"
        )

    def test_editor_saves_a_two_factor_key_after_an_unreadable_one_is_fixed(self):
        answers = iter(["not-a-key", "gezd gnbv gy3t qojq gezd gnbv gy3t qojq"])
        problems = []

        def type_key(dialog):
            field = self._totp_field(dialog)
            self.assertFalse(field.get_visibility())
            problems.extend(
                child.get_text() for child in _gtk_descendants(dialog)
                if isinstance(child, self.gtk.Label) and "not recognized" in child.get_text()
            )
            field.set_text(next(answers))
            return self.gtk.ResponseType.OK

        with patch.object(self.gtk.Dialog, "run", type_key):
            edited = self.window._edit_entry_dialog(password_app.SavedPassword("Site", "secret", extras={"other": 1}))
        self.assertEqual(len(problems), 1)
        self.assertEqual(edited.extras, {"other": 1, "totp": "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"})

        def clear_key(dialog):
            self.assertEqual(self._totp_field(dialog).get_text(), "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ")
            self._totp_field(dialog).set_text("")
            return self.gtk.ResponseType.OK

        with patch.object(self.gtk.Dialog, "run", clear_key):
            cleared = self.window._edit_entry_dialog(edited)
        self.assertEqual(cleared.extras, {"other": 1})

    def test_a_two_factor_key_that_cannot_be_read_holds_up_no_other_change(self):
        # An import keeps such a key as the file had it.
        item = password_app.SavedPassword("Site", "secret", extras={"totp": "not-a-key"})

        def rename(dialog):
            name = next(child for child in _gtk_descendants(dialog)
                        if isinstance(child, self.gtk.Entry) and child.get_text() == "Site")
            name.set_text("Shop")
            return self.gtk.ResponseType.OK

        with patch.object(self.gtk.Dialog, "run", rename):
            edited = self.window._edit_entry_dialog(item)
        self.assertEqual((edited.name, edited.extras), ("Shop", {"totp": "not-a-key"}))

    def test_details_show_and_copy_the_current_one_time_code(self):
        import totp

        key = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        item = password_app.SavedPassword("Site", "secret", extras={"totp": key})
        before = totp.totp_code(totp.parse_totp(key))[0]
        row = self.window._saved_detail_row(item)
        after = totp.totp_code(totp.parse_totp(key))[0]
        texts = [child.get_text() for child in _gtk_descendants(row) if isinstance(child, self.gtk.Label)]
        shown = [text for text in texts if ", changes in " in text]
        self.assertEqual(len(shown), 1)
        self.assertTrue(any(totp.grouped_code(code) in shown[0] for code in (before, after)), shown)
        button = next(
            child for child in _gtk_descendants(row)
            if isinstance(child, self.gtk.Button) and child.get_label() == "Copy code"
        )
        self.assertEqual(button.get_accessible().get_name(), "Copy one-time code for Site")
        with patch.object(self.window, "on_copy_text") as copied:
            button.clicked()
        self.assertIn(copied.call_args[0][0], {before, after, totp.totp_code(totp.parse_totp(key))[0]})
        row.destroy()

    def test_details_flag_an_unreadable_two_factor_key(self):
        row = self.window._saved_detail_row(password_app.SavedPassword("Site", "secret", extras={"totp": "nope"}))
        texts = [child.get_text() for child in _gtk_descendants(row) if isinstance(child, self.gtk.Label)]
        self.assertTrue(any("could not be read" in text for text in texts))
        self.assertFalse(any(", changes in " in text for text in texts))
        row.destroy()

    def test_slider_and_switches_control_generated_passwords(self):
        w = self.window
        w.length_scale.set_value(24)
        w.uppercase.set_active(False)
        w.digits.set_active(False)
        w.symbols.set_active(False)
        w.on_generate(None)
        self.assertEqual(len(w.current), 24)
        self.assertTrue(set(w.current) <= set(string.ascii_lowercase))
        self.assertFalse(w.result_revealed)
        self.assertNotIn(w.current, w.buffer.get_text(w.buffer.get_start_iter(), w.buffer.get_end_iter(), False))
        w.length.set_value(32)
        self.assertEqual(w.length_scale.get_value(), 32)

    def test_cancel_save_name_dialog_does_not_write_vault(self):
        w = self.window
        w.on_generate(None)
        with patch.object(self.gtk.Dialog, "run", return_value=self.gtk.ResponseType.CANCEL), patch("password_app.write_vault") as write:
            w.on_save_to_vault(None)
        write.assert_not_called()
        self.assertTrue(w.save_ready)

    def test_save_name_dialog_uses_existing_encrypted_save_flow(self):
        w = self.window
        w.on_generate(None)
        w.vault_key = VaultKey(b"x" * 32, b"", 0, 0, 0)
        def name_and_accept(dialog):
            entry = next(child for child in _gtk_descendants(dialog) if isinstance(child, self.gtk.Entry))
            entry.set_text("Test mail")
            return self.gtk.ResponseType.OK
        with patch.object(self.gtk.Dialog, "run", name_and_accept), patch("password_app.write_vault") as write:
            w.on_save_to_vault(None)
        write.assert_called_once()
        self.assertEqual(w.saved[0].name, "Test mail")
        self.assertEqual(w.saved[0].password, w.current)
        self.assertEqual(w.section, "saved")

    def test_closing_entry_details_masks_password_and_lock_clears_expansion(self):
        w = self.window
        entry = password_app.SavedPassword(name="Test mail", password="Synthetic-only-123!")
        other = password_app.SavedPassword(name="Test bank", password="Synthetic-only-456!")
        w.saved = [entry, other]
        w.locked = False
        w.vault_key = VaultKey(b"x" * 32, b"", 0, 0, 0)
        w.show_section("saved")
        w._choose_saved(entry)
        w.revealed_names.add(entry.name)
        # Choosing another login hides the password that was shown.
        w._choose_saved(other)
        self.assertNotIn(entry.name, w.revealed_names)
        self.assertEqual(w.expanded_entries, {other.name})
        w.locked = True
        w.vault_key = None
        w._refresh_saved_rows()
        self.assertFalse(w.expanded_entries)
        self.assertFalse(w.vault_health.get_visible())


class BatchSaveTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
    def test_one_password_from_a_batch_can_be_saved_alone(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        with tempfile.TemporaryDirectory() as directory:
            previous = os.environ.get("XDG_DATA_HOME")
            os.environ["XDG_DATA_HOME"] = directory
            try:
                password_app.install_styles(Gtk, Gdk)
                window = password_app.PasswordWindow(Gtk, Gdk)
                window.show_section("generate")
                window.count.set_value(3)
                window.on_generate(None)
                self.assertEqual(len(window.batch), 3)
                self.assertFalse(window.single_box.get_visible())
                self.assertTrue(window.batch_scroll.get_visible())
                entries = [
                    child
                    for child in _gtk_descendants(window.batch_box)
                    if isinstance(child, Gtk.Entry)
                ]
                self.assertEqual(len(entries), 3)
                entries[1].set_text("Bank")
                window._prompt_passphrase = lambda **_kwargs: "verify-passphrase-ok"
                window._confirm_recovery_key = lambda _key: True
                window.on_save_one(window.batch[1], entries[1], window.status)
                self.assertEqual([item.name for item in window.saved], ["Bank"])
                self.assertEqual(window.saved[0].password, window.batch[1])
                self.assertNotIn(window.batch[0], [item.password for item in window.saved])
                self.assertNotIn(window.batch[2], [item.password for item in window.saved])
                self.assertEqual(window.section, "generate")
                entries[1].set_text("   ")
                window.on_save_one(window.batch[0], entries[1], window.status)
                self.assertEqual([item.name for item in window.saved], ["Bank"])
                window.window.destroy()
                while Gtk.events_pending():
                    Gtk.main_iteration_do(False)
            finally:
                if previous is None:
                    os.environ.pop("XDG_DATA_HOME", None)
                else:
                    os.environ["XDG_DATA_HOME"] = previous


def _gtk_descendants(widget):
    found = []
    for child in getattr(widget, "get_children", lambda: [])():
        found.append(child)
        found.extend(_gtk_descendants(child))
    return found


class ClipboardTests(unittest.TestCase):
    def test_xclip_receives_the_password_on_stdin(self) -> None:
        with patch("password_app.shutil.which", return_value="/usr/bin/xclip"), patch(
            "password_app.subprocess.run"
        ) as run:
            self.assertTrue(password_app.copy_with_xclip("secret-value"))
        args, kwargs = run.call_args
        self.assertEqual(args[0], ["xclip", "-selection", "clipboard", "-in"])
        self.assertEqual(kwargs["input"], b"secret-value")
        self.assertFalse(kwargs.get("shell", False))

    def test_missing_xclip_does_not_spawn_a_process(self) -> None:
        with patch("password_app.shutil.which", return_value=None), patch(
            "password_app.subprocess.run"
        ) as run:
            self.assertFalse(password_app.copy_with_xclip("secret-value"))
        run.assert_not_called()

    def _window_with_pending_copy(self, value: str):
        fake = type("FakeWindow", (), {})()
        fake._clipboard_value = value
        fake._clipboard_generation = 7
        fake._clipboard_clear_source = 0
        fake.cleared = []
        fake._clear_clipboard_if_unchanged = fake.cleared.append
        return fake

    def test_a_pending_copy_is_cleared_at_once(self) -> None:
        fake = self._window_with_pending_copy("secret-value")
        password_app.PasswordWindow.clear_pending_clipboard(fake)
        self.assertEqual(fake.cleared, [7])

    def test_nothing_is_cleared_without_a_pending_copy(self) -> None:
        fake = self._window_with_pending_copy("")
        password_app.PasswordWindow.clear_pending_clipboard(fake)
        self.assertEqual(fake.cleared, [])

    def test_android_offers_the_same_clear_delays(self) -> None:
        import re

        guard = (Path(__file__).resolve().parents[1] / "android/app/src/main/java/app/localpassword/ClipboardGuard.kt").read_text(
            encoding="utf-8"
        )
        options = re.search(r"val OPTIONS = listOf\(([^)]*)\)", guard).group(1)
        self.assertEqual([int(n) for n in options.split(",")], [seconds for seconds, _label in password_app.CLIPBOARD_CLEAR_OPTIONS])
        default = int(re.search(r"const val DEFAULT_SECONDS = (\d+)", guard).group(1))
        self.assertEqual(default, password_app.DEFAULT_CLIPBOARD_CLEAR_SECONDS)

    def test_quitting_and_locking_clear_a_pending_copy(self) -> None:
        import inspect

        destroyed = inspect.getsource(password_app.PasswordWindow._on_window_destroyed)
        self.assertLess(destroyed.index("clear_pending_clipboard"), destroyed.index("_stop_folder_sync"))
        lock = inspect.getsource(password_app.PasswordWindow._lock_saved)
        self.assertIn("self.clear_pending_clipboard()", lock)


@unittest.skipUnless(os.environ.get("DISPLAY") and shutil.which("xclip"), "needs a graphical session and xclip")
class ClipboardClearWindowTests(unittest.TestCase):
    """The real clipboard, through the window: copy, then lock clears it."""

    def setUp(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = patch.dict(os.environ, {"XDG_DATA_HOME": directory.name})
        environment.start()
        self.addCleanup(environment.stop)
        self.window = password_app.PasswordWindow(Gtk, Gdk)
        self.addCleanup(self.window.window.destroy)
        self.window.preferences = password_app.Preferences(clipboard_clear_seconds=60)

    def _clipboard_text(self) -> str:
        result = subprocess.run(["xclip", "-selection", "clipboard", "-out"], capture_output=True, timeout=5)
        return result.stdout.decode("utf-8", "replace")

    def _wait_for_clipboard(self, text: str) -> None:
        """xclip returns before its copy has reached the clipboard, and a busy machine takes longer."""
        deadline = time.monotonic() + 5
        while self._clipboard_text() != text and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(self._clipboard_text(), text)

    def test_locking_clears_what_the_app_copied(self) -> None:
        self.window.on_copy_text("copied-then-locked")
        self._wait_for_clipboard("copied-then-locked")
        self.window._lock_saved()
        self._wait_for_clipboard("")

    def test_locking_at_once_clears_a_copy_that_is_still_on_its_way(self) -> None:
        copy = password_app.copy_with_xclip
        late = threading.Timer(0.2, copy, ["copied-while-locking"])

        def slowly(text: str) -> bool:
            if text:
                late.start()
                return True
            return copy(text)

        with patch.object(password_app, "copy_with_xclip", slowly):
            self.window.on_copy_text("copied-while-locking")
            self.window._lock_saved()
        late.join()
        self._wait_for_clipboard("")
        for _ in range(10):
            time.sleep(0.05)
            self.assertEqual(self._clipboard_text(), "")

    def test_locking_leaves_text_copied_elsewhere(self) -> None:
        self.window.on_copy_text("copied-by-the-app")
        self._wait_for_clipboard("copied-by-the-app")
        subprocess.run(["xclip", "-selection", "clipboard", "-in"], input=b"user text", timeout=5, check=True)
        self._wait_for_clipboard("user text")
        self.window._lock_saved()
        time.sleep(0.2)
        self.assertEqual(self._clipboard_text(), "user text")


class WindowsPrepTests(unittest.TestCase):
    def test_wordlist_lives_next_to_the_program(self) -> None:
        self.assertTrue(password_app.generator.WORDLIST_PATH.is_file())
        self.assertEqual(
            password_app.generator.app_root(),
            password_app.generator.WORDLIST_PATH.parent,
        )

    def test_windows_vault_uses_local_appdata(self) -> None:
        with patch.object(password_app.sys, "platform", "win32"), patch.dict(
            os.environ, {"LOCALAPPDATA": r"C:\Users\me\AppData\Local"}, clear=False
        ):
            previous = os.environ.pop("XDG_DATA_HOME", None)
            try:
                path = password_app.saved_passwords_path()
            finally:
                if previous is not None:
                    os.environ["XDG_DATA_HOME"] = previous
        self.assertEqual(
            path,
            Path(r"C:\Users\me\AppData\Local") / "local-password" / "saved.txt",
        )

    def test_windows_clipboard_helpers_are_noops_off_win32(self) -> None:
        with patch.object(password_app.sys, "platform", "linux"):
            self.assertFalse(password_app.generator.copy_with_windows("secret-value"))
            self.assertFalse(password_app.generator.clear_windows_clipboard())
            self.assertIsNone(password_app.generator.read_windows_clipboard_text())

    def test_windows_open_clipboard_retries_before_giving_up(self) -> None:
        calls = {"n": 0}

        class FakeUser32:
            def OpenClipboard(self, _hwnd):
                calls["n"] += 1
                return calls["n"] >= 3

        with patch.object(password_app.generator.time, "sleep") as sleep:
            opened = password_app.generator._windows_open_clipboard(FakeUser32(), attempts=5)
        self.assertTrue(opened)
        self.assertEqual(calls["n"], 3)
        self.assertEqual(sleep.call_count, 2)

    def test_copy_prefers_windows_api_on_win32(self) -> None:
        """GTK clipboard success must not skip the real Windows clipboard."""

        class FakeStatus:
            def __init__(self) -> None:
                self.text = ""

            def set_text(self, text: str) -> None:
                self.text = text

        fake = type("FakeWindow", (), {})()
        fake.section = "generate"
        fake.vault_key = None
        fake.preferences = password_app.Preferences(clipboard_clear_seconds=30)
        fake.status = FakeStatus()
        fake.scheduled = None
        fake.activity = 0
        fake.gtk = object()
        fake.gdk = object()

        def note_activity() -> None:
            fake.activity += 1

        def schedule(text: str) -> None:
            fake.scheduled = text

        fake._note_activity = note_activity
        fake._schedule_clipboard_clear = schedule

        order: list[str] = []

        def windows_copy(text: str) -> bool:
            order.append("windows")
            self.assertEqual(text, "secret-value")
            return True

        def xclip_copy(text: str) -> bool:
            order.append("xclip")
            return False

        class BoomClipboard:
            @staticmethod
            def get(_selection):
                order.append("gtk")
                raise AssertionError("GTK clipboard must not run after Win32 success")

        fake.gtk = type("Gtk", (), {"Clipboard": BoomClipboard})()
        fake.gdk = type("Gdk", (), {"SELECTION_CLIPBOARD": object()})()

        with patch.object(password_app.sys, "platform", "win32"), patch.object(
            password_app.generator, "copy_with_windows", side_effect=windows_copy
        ), patch.object(password_app, "copy_with_xclip", side_effect=xclip_copy):
            password_app.PasswordWindow.on_copy_text(fake, "secret-value")

        self.assertEqual(order, ["windows"])
        self.assertIn("Copied", fake.status.text)
        self.assertEqual(fake.scheduled, "secret-value")
        self.assertEqual(fake.activity, 1)


if __name__ == "__main__":
    unittest.main()


class PrivateExportTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_a_new_export_is_private_even_with_an_open_umask(self) -> None:
        path = self.folder / "export.csv"
        previous = os.umask(0)
        try:
            password_app.write_private_export(path, b"name,password\nSite,secret\n")
        finally:
            os.umask(previous)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(path.read_bytes(), b"name,password\nSite,secret\n")

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_replacing_a_readable_file_narrows_it_before_writing(self) -> None:
        path = self.folder / "export.csv"
        path.write_text("old")
        os.chmod(path, 0o644)
        modes = []
        real_write = os.write

        def watch(descriptor, data):
            modes.append(stat.S_IMODE(os.fstat(descriptor).st_mode))
            return real_write(descriptor, data)

        with patch.object(password_app.os, "write", watch):
            password_app.write_private_export(path, b"new")
        self.assertEqual(modes, [0o600])
        self.assertEqual(path.read_bytes(), b"new")

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "needs O_NOFOLLOW")
    def test_a_symlink_at_the_path_is_refused(self) -> None:
        target = self.folder / "elsewhere.txt"
        target.write_text("keep")
        link = self.folder / "export.csv"
        link.symlink_to(target)
        with self.assertRaises(OSError):
            password_app.write_private_export(link, b"secret")
        self.assertEqual(target.read_text(), "keep")

    def test_both_exports_use_the_private_writer(self) -> None:
        import inspect

        for handler in (password_app.PasswordWindow.on_export_csv, password_app.PasswordWindow._export_vault):
            with self.subTest(handler=handler.__name__):
                source = inspect.getsource(handler)
                self.assertIn("write_private_export(", source)
                self.assertNotIn("os.chmod", source)


class AtomicVaultTests(unittest.TestCase):
    def test_failed_replace_preserves_vault_and_removes_temporary_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            material = password_app.new_vault_key("test-passphrase", password_app.new_recovery_key(), n=2**14)
            original = [password_app.SavedPassword("test", "old-secret")]
            password_app.write_vault(material, original, path)
            before = path.read_bytes()
            with patch.object(password_app.os, "replace", side_effect=OSError("disk error")):
                with self.assertRaises(OSError):
                    password_app.write_vault(material, [password_app.SavedPassword("new", "new-secret")], path)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(password_app.open_vault("test-passphrase", path)[1], original)
            self.assertEqual(list(Path(directory).glob(".vault-*.tmp")), [])

    def test_corrupt_payload_is_distinguished_from_wrong_secret(self):
        recovery = "alpha bravo charlie delta echo foxtrot golf hotel"
        material = password_app.new_vault_key("test-passphrase", recovery, n=2**14)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved.vault"
            password_app.write_vault(material, [password_app.SavedPassword("test", "dummy")], path)
            blob = bytearray(path.read_bytes())
            blob[-1] ^= 1
            with self.assertRaisesRegex(ValueError, "did not unlock"):
                password_app.open_vault_bytes("wrong-passphrase", bytes(blob))
            with self.assertRaisesRegex(ValueError, "contents could not be verified"):
                password_app.open_vault_bytes("test-passphrase", bytes(blob))
            with self.assertRaisesRegex(ValueError, "contents could not be verified"):
                password_app.open_vault_bytes(recovery, bytes(blob))


def _backup_material(passphrase: str = "backup-passphrase"):
    return password_app.new_vault_key(passphrase, password_app.new_recovery_key(), n=2**14)


class VaultBackupTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "saved.vault"
        self.material = _backup_material()

    def tearDown(self):
        self.directory.cleanup()

    def test_first_change_keeps_an_encrypted_copy_of_the_previous_file(self):
        password_app.write_vault(self.material, [password_app.SavedPassword("One", "first-secret")], self.path)
        self.assertEqual(password_app.list_vault_backups(self.path), [])
        first = self.path.read_bytes()
        password_app.write_vault(self.material, [password_app.SavedPassword("Two", "second-secret")], self.path)
        backups = password_app.list_vault_backups(self.path)
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), first)
        self.assertEqual(
            password_app.open_vault("backup-passphrase", backups[0])[1],
            [password_app.SavedPassword("One", "first-secret")],
        )
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(backups[0].stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(backups[0].parent.stat().st_mode), 0o700)

    def test_automatic_backup_runs_at_most_once_per_interval(self):
        password_app.write_vault(self.material, [password_app.SavedPassword("A", "secret-a")], self.path)
        for index in range(5):
            password_app.write_vault(
                self.material, [password_app.SavedPassword(f"E{index}", f"secret-{index}")], self.path
            )
        self.assertEqual(len(password_app.list_vault_backups(self.path)), 1)

    def test_a_day_old_backup_triggers_a_new_one(self):
        password_app.write_vault(self.material, [password_app.SavedPassword("A", "secret-a")], self.path)
        old = password_app.datetime.now(password_app.timezone.utc) - timedelta(days=2)
        password_app.backup_vault_file(self.path, now=old)
        password_app.write_vault(
            self.material, [password_app.SavedPassword("B", "secret-b")], self.path, auto_backup=False
        )
        second = self.path.read_bytes()
        password_app.write_vault(self.material, [password_app.SavedPassword("C", "secret-c")], self.path)
        backups = password_app.list_vault_backups(self.path)
        self.assertEqual(len(backups), 2)
        self.assertEqual(backups[0].read_bytes(), second)

    def test_rotation_keeps_only_the_newest_copies(self):
        start = password_app.datetime(2026, 1, 1, tzinfo=password_app.timezone.utc)
        for day in range(password_app.MAX_VAULT_BACKUPS + 3):
            password_app.write_vault(
                self.material,
                [password_app.SavedPassword("Entry", f"secret-{day}")],
                self.path,
                auto_backup=False,
            )
            password_app.backup_vault_file(self.path, now=start + timedelta(days=day))
        backups = password_app.list_vault_backups(self.path)
        self.assertEqual(len(backups), password_app.MAX_VAULT_BACKUPS)
        self.assertIn("20260113T", backups[0].name)
        self.assertIn("20260104T", backups[-1].name)

    def test_identical_bytes_are_not_copied_twice(self):
        password_app.write_vault(self.material, [password_app.SavedPassword("A", "secret-a")], self.path)
        first = password_app.backup_vault_file(self.path, reason="before-import")
        second = password_app.backup_vault_file(self.path, reason="before-import")
        self.assertEqual(first, second)
        self.assertTrue(first.name.endswith("-before-import.vault"))

    def test_missing_vault_has_nothing_to_back_up(self):
        self.assertIsNone(password_app.backup_vault_file(self.path))

    def test_symbolic_link_backup_folder_is_refused(self):
        if not hasattr(os, "symlink"):
            self.skipTest("symbolic links are unavailable")
        password_app.write_vault(self.material, [password_app.SavedPassword("A", "secret-a")], self.path)
        elsewhere = Path(self.directory.name) / "elsewhere"
        elsewhere.mkdir()
        os.symlink(elsewhere, password_app.vault_backup_directory(self.path))
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            password_app.backup_vault_file(self.path)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_a_failed_backup_never_blocks_the_save(self):
        password_app.write_vault(self.material, [password_app.SavedPassword("A", "secret-a")], self.path)
        with patch("vault_store.backup_vault_file", side_effect=OSError("disk full")):
            password_app.write_vault(self.material, [password_app.SavedPassword("B", "secret-b")], self.path)
        self.assertEqual(
            password_app.open_vault("backup-passphrase", self.path)[1],
            [password_app.SavedPassword("B", "secret-b")],
        )

    def test_changing_the_passphrase_removes_backups_sealed_with_the_old_one(self):
        items = [password_app.SavedPassword("A", "secret-a")]
        password_app.write_vault(self.material, items, self.path)
        password_app.write_vault(self.material, items + [password_app.SavedPassword("B", "secret-b")], self.path)
        password_app.backup_vault_file(self.path, reason="before-merge")
        self.assertEqual(len(password_app.list_vault_backups(self.path)), 2)
        password_app.change_vault_credentials(items, "a-new-passphrase", path=self.path, n=2**14)
        self.assertEqual(password_app.list_vault_backups(self.path), [])
        self.assertEqual(password_app.open_vault("a-new-passphrase", self.path)[1], items)

    def test_changing_the_passphrase_keeps_the_backup_of_a_vault_an_import_replaced(self):
        replaced = [password_app.SavedPassword("Old bank", "secret-old")]
        password_app.write_vault(self.material, replaced, self.path)
        kept = password_app.backup_vault_file(self.path, reason="before-import")
        imported = _backup_material("imported-passphrase")
        items = [password_app.SavedPassword("Email", "secret-email")]
        password_app.write_vault(imported, items, self.path, auto_backup=False)
        password_app.backup_vault_file(
            self.path, now=password_app.datetime.now(password_app.timezone.utc) + timedelta(seconds=1)
        )
        self.assertEqual(len(password_app.list_vault_backups(self.path)), 2)

        password_app.change_vault_credentials(items, "a-new-passphrase", path=self.path, n=2**14)

        self.assertEqual(password_app.list_vault_backups(self.path), [kept])
        self.assertEqual(password_app.open_vault("backup-passphrase", kept)[1], replaced)

    def test_changing_the_passphrase_keeps_backups_of_a_legacy_vault(self):
        legacy = legacy_key("legacy-passphrase", n=2**14)
        write_legacy(legacy, [password_app.SavedPassword("Old", "secret-old")], self.path)
        kept = password_app.backup_vault_file(self.path, reason="before-import")
        items = [password_app.SavedPassword("A", "secret-a")]
        password_app.write_vault(self.material, items, self.path, auto_backup=False)
        password_app.change_vault_credentials(items, "a-new-passphrase", path=self.path, n=2**14)
        self.assertEqual(password_app.list_vault_backups(self.path), [kept])

    def test_daily_and_event_backups_are_pruned_separately(self):
        start = password_app.datetime(2026, 1, 1, tzinfo=password_app.timezone.utc)
        for day in range(3):
            password_app.write_vault(
                self.material, [password_app.SavedPassword("Entry", f"daily-{day}")], self.path, auto_backup=False
            )
            password_app.backup_vault_file(self.path, now=start + timedelta(days=day))
        for merge in range(password_app.MAX_VAULT_BACKUPS + 2):
            password_app.write_vault(
                self.material, [password_app.SavedPassword("Entry", f"merge-{merge}")], self.path, auto_backup=False
            )
            password_app.backup_vault_file(
                self.path, reason="before-merge", now=start + timedelta(days=5, minutes=merge)
            )
        backups = password_app.list_vault_backups(self.path)
        daily = [backup for backup in backups if backup.name.endswith("-auto.vault")]
        merges = [backup for backup in backups if backup.name.endswith("-before-merge.vault")]
        self.assertEqual(len(daily), 3)
        self.assertEqual(len(merges), password_app.MAX_VAULT_BACKUPS)

    def test_an_event_backup_does_not_postpone_the_daily_one(self):
        password_app.write_vault(self.material, [password_app.SavedPassword("A", "secret-a")], self.path)
        password_app.backup_vault_file(self.path, reason="before-merge")
        password_app.write_vault(self.material, [password_app.SavedPassword("B", "secret-b")], self.path)
        names = [backup.name for backup in password_app.list_vault_backups(self.path)]
        self.assertEqual(sum(name.endswith("-auto.vault") for name in names), 1)
        self.assertEqual(sum(name.endswith("-before-merge.vault") for name in names), 1)

    def test_locked_material_is_refused_without_touching_the_file(self):
        password_app.write_vault(self.material, [password_app.SavedPassword("A", "secret-a")], self.path)
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "locked"):
            password_app.write_vault(None, [password_app.SavedPassword("B", "secret-b")], self.path)
        self.assertEqual(self.path.read_bytes(), before)


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class VaultSafetyWindowTests(unittest.TestCase):
    def setUp(self):
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk = Gtk
        self.directory = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"XDG_DATA_HOME": self.directory.name})
        self.environment.start()
        password_app.install_styles(Gtk, Gdk)
        self.window = password_app.PasswordWindow(Gtk, Gdk)
        self.material = _backup_material("current-passphrase")
        self.items = [password_app.SavedPassword("Email", "current-secret")]
        password_app.write_vault(self.material, self.items)
        self.before = password_app.vault_path().read_bytes()

    def tearDown(self):
        for window in self.window._open_modal_windows():
            window.destroy()
        self.window.window.destroy()
        self._drain()
        self.environment.stop()
        self.directory.cleanup()

    def _drain(self, seconds: float = 0.0, until=None):
        import time

        deadline = time.monotonic() + seconds
        while True:
            while self.gtk.events_pending():
                self.gtk.main_iteration_do(False)
            if until is not None and until():
                return
            if time.monotonic() >= deadline:
                return
            time.sleep(0.01)

    def _write_import(self, blob: bytes) -> Path:
        source = Path(self.directory.name) / "incoming.vault"
        source.write_bytes(blob)
        return source

    def _import(self, source: Path, secrets: list, *, confirm=True, response=None, offer_merge=True):
        """Run Import with scripted answers. ``response`` overrides the answer to non-file dialogs."""
        gtk = self.gtk
        answers = iter(secrets)
        prompts: list[str] = []

        def prompt(**kwargs):
            prompts.append(kwargs.get("message") or "")
            return next(answers, None)

        def run(dialog):
            if response is not None:
                return response
            return gtk.ResponseType.OK if confirm else gtk.ResponseType.CANCEL

        self.window._prompt_passphrase = prompt
        with patch.object(gtk.Dialog, "run", run), patch.object(
            self.window, "_choose_path", return_value=source
        ):
            self.window.on_import_vault(offer_merge=offer_merge)
        return prompts

    def _other_vault(self, items=None) -> bytes:
        other = _backup_material("other-passphrase")
        scratch = Path(self.directory.name) / "other.vault"
        password_app.write_vault(
            other, items or [password_app.SavedPassword("Bank", "bank-secret")], scratch
        )
        return scratch.read_bytes()

    def test_import_merges_by_default_after_backing_up(self):
        blob = self._other_vault(
            [
                password_app.SavedPassword("Bank", "bank-secret"),
                password_app.SavedPassword("Email", "different-secret"),
            ]
        )
        prompts = self._import(self._write_import(blob), ["other-passphrase", "current-passphrase"])
        self.assertIn("vault on this computer", prompts[1])
        _key, items = password_app.open_vault("current-passphrase")
        self.assertEqual(
            sorted((item.name, item.password) for item in items),
            [
                ("Bank", "bank-secret"),
                ("Email", "current-secret"),
                ("Email (imported)", "different-secret"),
            ],
        )
        # Saving the merge may also take the day's first automatic backup; the
        # copy that matters here is the one made just before the import.
        before_import = [
            backup
            for backup in password_app.list_vault_backups()
            if backup.name.endswith("-before-import.vault")
        ]
        self.assertEqual(len(before_import), 1)
        self.assertEqual(before_import[0].read_bytes(), self.before)
        self.assertEqual(sorted(item.name for item in self.window.saved), ["Bank", "Email", "Email (imported)"])
        self.assertIn("Merged 2 new entries", self.window.sync_status.get_text())

    def test_merge_needs_this_computers_vault_to_unlock(self):
        blob = self._other_vault()
        self._import(self._write_import(blob), ["other-passphrase", None])
        self.assertEqual(password_app.vault_path().read_bytes(), self.before)
        self.assertEqual(password_app.list_vault_backups(), [])
        self.assertIn("Nothing was changed", self.window.sync_status.get_text())

    def test_restore_backup_replaces_after_confirmation(self):
        blob = self._other_vault()
        self._import(self._write_import(blob), ["other-passphrase"], offer_merge=False)
        self.assertEqual(password_app.vault_path().read_bytes(), blob)
        self.assertEqual(password_app.list_vault_backups()[0].read_bytes(), self.before)

    def test_received_vault_is_saved_only_after_it_unlocks(self):
        password_app.vault_path().unlink()
        blob = self._other_vault()
        answers = iter(["not-the-passphrase", None])
        self.window._prompt_passphrase = lambda **_kwargs: next(answers, None)
        self.window._merge_or_store(blob)
        self.assertFalse(password_app.vault_path().exists())
        self.assertIn("Nothing was saved", self.window.sync_status.get_text())
        self.window._prompt_passphrase = lambda **_kwargs: "other-passphrase"
        self.window._merge_or_store(blob)
        self.assertEqual(password_app.vault_path().read_bytes(), blob)
        self.assertIsNotNone(self.window.vault_key)
        self.assertEqual([item.name for item in self.window.saved], ["Bank"])

    def test_damaged_vault_with_a_valid_header_never_replaces_the_current_one(self):
        source = self._write_import(b"LPV2" + os.urandom(44))
        prompts = self._import(source, ["any-passphrase"])
        self.assertEqual(len(prompts), 2)
        self.assertIn("damaged", prompts[1])
        self.assertEqual(password_app.vault_path().read_bytes(), self.before)
        self.assertEqual(password_app.list_vault_backups(), [])
        self.assertIn("not changed", self.window.sync_status.get_text())

    def test_wrong_passphrase_then_cancel_keeps_the_current_vault(self):
        other = _backup_material("other-passphrase")
        scratch = Path(self.directory.name) / "other.vault"
        password_app.write_vault(other, [password_app.SavedPassword("Bank", "bank-secret")], scratch)
        source = self._write_import(scratch.read_bytes())
        prompts = self._import(source, ["not-the-passphrase"])
        self.assertIn("did not unlock", prompts[1])
        self.assertEqual(password_app.vault_path().read_bytes(), self.before)
        self.assertEqual(password_app.list_vault_backups(), [])

    def test_declining_the_replacement_keeps_the_current_vault(self):
        other = _backup_material("other-passphrase")
        scratch = Path(self.directory.name) / "other.vault"
        password_app.write_vault(other, [password_app.SavedPassword("Bank", "bank-secret")], scratch)
        self._import(self._write_import(scratch.read_bytes()), ["other-passphrase"], confirm=False)
        self.assertEqual(password_app.vault_path().read_bytes(), self.before)
        self.assertEqual(password_app.list_vault_backups(), [])

    def test_replace_is_explicit_backs_up_the_current_vault_then_unlocks_the_new_one(self):
        other = _backup_material("other-passphrase")
        scratch = Path(self.directory.name) / "other.vault"
        incoming = [password_app.SavedPassword("Bank", "bank-secret")]
        password_app.write_vault(other, incoming, scratch)
        blob = scratch.read_bytes()
        self._import(
            self._write_import(blob),
            ["other-passphrase"],
            response=password_app.IMPORT_REPLACE_RESPONSE,
        )
        self.assertEqual(password_app.vault_path().read_bytes(), blob)
        backups = password_app.list_vault_backups()
        self.assertEqual(len(backups), 1)
        self.assertTrue(backups[0].name.endswith("-before-import.vault"))
        self.assertEqual(backups[0].read_bytes(), self.before)
        self.assertEqual(password_app.open_vault("current-passphrase", backups[0])[1], self.items)
        self.assertEqual(self.window.saved, incoming)
        self.assertIsNotNone(self.window.vault_key)
        self.assertFalse(self.window.locked)
        self.assertIn(backups[0].name, self.window.sync_status.get_text())

    def test_restore_backup_without_backups_explains_instead_of_opening_a_picker(self):
        with patch.object(self.gtk.Dialog, "run") as run:
            self.window.on_restore_backup()
        run.assert_not_called()
        self.assertIn("No automatic backups yet", self.window.sync_status.get_text())

    def _unlock_window(self, seconds: int = 60):
        w = self.window
        w.vault_key = self.material
        w.saved = list(self.items)
        w.locked = False
        w.preferences = password_app.replace(w.preferences, auto_lock_seconds=seconds)

    def test_idle_lock_cancels_an_open_editor_before_locking(self):
        import time

        from gi.repository import GLib

        w = self.window
        self._unlock_window()
        seen: dict[str, object] = {}

        def go_idle():
            seen["dialogs"] = len(w._open_modal_windows())
            w._last_activity = time.monotonic() - 120
            w._check_auto_lock()
            return False

        def safety():
            for window in w._open_modal_windows():
                if isinstance(window, self.gtk.Dialog):
                    window.response(self.gtk.ResponseType.CANCEL)
            seen["safety"] = True
            return False

        GLib.timeout_add(300, go_idle)
        guard = GLib.timeout_add_seconds(10, safety)
        w.on_add_password()
        self._drain(5, until=lambda: w.vault_key is None)
        if "safety" not in seen:
            GLib.source_remove(guard)
        self.assertEqual(seen.get("dialogs"), 1)
        self.assertNotIn("safety", seen)
        self.assertIsNone(w.vault_key)
        self.assertEqual(w.saved, [])
        self.assertEqual(w.status.get_text(), "The vault locked after sitting idle.")
        self.assertEqual(password_app.vault_path().read_bytes(), self.before)

    def test_typing_in_a_dialog_counts_as_activity(self):
        from gi.repository import Gdk

        w = self.window
        dialog = self.gtk.Dialog(title="Test", transient_for=w.window, modal=True)
        w._match_dialog(dialog)
        w._last_activity = 0.0
        event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        event.key.window = w.window.get_window()
        dialog.emit("key-press-event", event)
        self.assertGreater(w._last_activity, 0.0)
        dialog.destroy()

    def test_lock_safe_dialog_stays_open_while_the_vault_locks(self):
        import time

        w = self.window
        self._unlock_window()
        dialog = self.gtk.Dialog(title="Send vault", transient_for=w.window, modal=True)
        w._match_dialog(dialog)
        dialog._lp_lock_safe = True
        dialog.show_all()
        self._drain(0.2)
        w._last_activity = time.monotonic() - 120
        w._check_auto_lock()
        self.assertIsNone(w.vault_key)
        self.assertTrue(dialog.get_visible())
        dialog.destroy()

    def test_idle_lock_waits_for_an_open_system_file_window(self):
        import time

        w = self.window
        self._unlock_window()

        class Chooser:
            hidden = 0

            def hide(self) -> None:
                Chooser.hidden += 1

        chooser = Chooser()
        w._native_choosers.append(chooser)
        w._last_activity = time.monotonic() - 120
        w._check_auto_lock()
        self.assertIsNotNone(w.vault_key, "the code after the file window still needs the vault")
        self.assertGreater(Chooser.hidden, 0)
        w._native_choosers.remove(chooser)
        self._drain(1, until=lambda: w.vault_key is None)
        self.assertIsNone(w.vault_key)

    def test_saving_after_the_vault_locked_reports_instead_of_crashing(self):
        w = self.window
        self._unlock_window()

        def edit_then_lock(*_args, **_kwargs):
            w._lock_saved()
            return password_app.SavedPassword("New", "new-secret-value")

        w._edit_entry_dialog = edit_then_lock
        w._ensure_vault_key = lambda: True
        w.on_add_password()
        self.assertIn("locked", w.status.get_text())
        self.assertEqual(password_app.vault_path().read_bytes(), self.before)


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class NewPassphraseStrengthTests(unittest.TestCase):
    def setUp(self):
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk = Gtk
        password_app.install_styles(Gtk, Gdk)
        self.window = password_app.PasswordWindow(Gtk, Gdk)

    def tearDown(self):
        self.window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)

    def _answer(self, attempts: list[str], *, confirm: bool, attempt=None):
        gtk = self.gtk
        pending = list(attempts)
        seen: dict[str, list[str]] = {"problems": [], "strength": []}

        def run(dialog):
            labels = [w for w in _gtk_descendants(dialog.get_content_area()) if isinstance(w, gtk.Label)]
            danger = [w.get_text() for w in labels if w.get_style_context().has_class("danger")]
            if danger and danger[-1]:
                seen["problems"].append(danger[-1])
            if not pending:
                return gtk.ResponseType.CANCEL
            text = pending.pop(0)
            for entry in [w for w in _gtk_descendants(dialog.get_content_area()) if isinstance(w, gtk.Entry)]:
                entry.set_text(text)
            seen["strength"].extend(
                w.get_text() for w in labels if "bits (estimate)" in w.get_text()
            )
            seen.setdefault("after_edit", []).append(
                [w.get_text() for w in labels if w.get_style_context().has_class("danger")][-1]
            )
            return gtk.ResponseType.OK

        with patch.object(gtk.Dialog, "run", run):
            result = self.window._prompt_passphrase(confirm=confirm, attempt=attempt)
        seen["left"] = pending
        return result, seen

    def test_a_wrong_passphrase_keeps_the_unlock_window_open(self):
        tried: list[str] = []

        def attempt(phrase: str) -> None:
            tried.append(phrase)
            if phrase != "right horse battery":
                raise ValueError("That passphrase or recovery key did not unlock the vault.")

        result, seen = self._answer(["wrong horse battery", "right horse battery"], confirm=False, attempt=attempt)
        self.assertEqual(result, "right horse battery")
        self.assertEqual(tried, ["wrong horse battery", "right horse battery"])
        self.assertEqual(len(seen["problems"]), 1)
        self.assertIn("did not unlock the vault. Try again, or cancel.", seen["problems"][0])

    def test_cancel_after_a_wrong_passphrase_still_closes(self):
        def attempt(_phrase: str) -> None:
            raise ValueError("That passphrase or recovery key did not unlock the vault.")

        result, seen = self._answer(["wrong horse battery"], confirm=False, attempt=attempt)
        self.assertIsNone(result)
        self.assertEqual(seen["left"], [])

    def test_weak_new_passphrase_is_refused_with_guidance(self):
        result, seen = self._answer(["Password2024!"], confirm=True)
        self.assertIsNone(result)
        self.assertEqual(len(seen["problems"]), 1)
        self.assertIn("too easy to guess", seen["problems"][0])
        self.assertTrue(any(text.startswith("Too weak") for text in seen["strength"]))

    def test_strong_new_passphrase_is_accepted_after_a_weak_one(self):
        result, seen = self._answer(["letmein123", "zebra-quartz-mango-violin"], confirm=True)
        self.assertEqual(result, "zebra-quartz-mango-violin")
        self.assertEqual(len(seen["problems"]), 1)
        self.assertEqual([text for text in seen["after_edit"] if text], [])

    def test_unlocking_does_not_apply_the_new_passphrase_rules(self):
        result, _seen = self._answer(["password1"], confirm=False)
        self.assertEqual(result, "password1")


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class ReceiveVaultPickTests(unittest.TestCase):
    """Receiving lists the offers heard; the code goes only to the one picked."""

    def setUp(self):
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk = Gtk
        password_app.install_styles(Gtk, Gdk)
        self.window = password_app.PasswordWindow(Gtk, Gdk)
        self.found = [
            password_app.vault_sync.FoundOffer("192.168.1.20", 4100),
            password_app.vault_sync.FoundOffer("192.168.1.31", 4200),
        ]

    def tearDown(self):
        self.window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)

    def _radios(self, dialog):
        return [w for w in _gtk_descendants(dialog.get_content_area()) if isinstance(w, self.gtk.RadioButton)]

    def test_every_offer_is_listed_and_the_picked_one_is_used(self):
        gtk = self.gtk
        seen: list[list[str]] = []

        def pick_second(dialog):
            radios = self._radios(dialog)
            seen.append([radio.get_label() for radio in radios])
            radios[1].set_active(True)
            return gtk.ResponseType.OK

        with patch.object(gtk.Dialog, "run", pick_second), patch.object(self.window, "_pull_vault") as pull:
            self.window._pick_offer("123456", self.found)
        self.assertEqual(seen, [["192.168.1.20:4100", "192.168.1.31:4200"]])
        pull.assert_called_once_with("123456", "192.168.1.31:4200")

    def test_a_single_offer_is_still_shown_to_confirm(self):
        gtk = self.gtk
        shown: list[int] = []

        def cancel(dialog):
            shown.append(len(self._radios(dialog)))
            return gtk.ResponseType.CANCEL

        with patch.object(gtk.Dialog, "run", cancel), patch.object(self.window, "_pull_vault") as pull, \
                patch.object(password_app.vault_sync, "receive_vault") as receive:
            self.window._pick_offer("123456", self.found[:1])
        self.assertEqual(shown, [1])
        pull.assert_not_called()
        receive.assert_not_called()
        self.assertEqual(self.window.sync_status.get_text(), "Nothing was received.")

    def test_no_offers_says_so(self):
        with patch.object(self.gtk.Dialog, "run") as run:
            self.window._pick_offer("123456", [])
        run.assert_not_called()
        self.assertEqual(self.window.sync_status.get_text(), password_app.vault_sync.NO_OFFERS)

    def test_the_code_is_not_sent_before_a_device_is_picked(self):
        gtk = self.gtk

        def enter_code(dialog):
            entries = [w for w in _gtk_descendants(dialog.get_content_area()) if isinstance(w, gtk.Entry)]
            entries[0].set_text("123456")
            return gtk.ResponseType.OK

        picked: list[tuple[str, list]] = []
        with patch.object(gtk.Dialog, "run", enter_code), \
                patch.object(password_app.vault_sync, "find_offers", return_value=self.found), \
                patch.object(password_app.vault_sync, "receive_vault") as receive, \
                patch.object(self.window, "_pick_offer", lambda code, found: picked.append((code, found)) and False):
            self.window.on_receive_vault()
            deadline = time.monotonic() + 5
            while not picked and time.monotonic() < deadline:
                while gtk.events_pending():
                    gtk.main_iteration_do(False)
                time.sleep(0.01)
        self.assertEqual(picked, [("123456", self.found)])
        receive.assert_not_called()

    def test_a_typed_address_is_used_without_looking(self):
        gtk = self.gtk

        def enter_code_and_address(dialog):
            entries = [w for w in _gtk_descendants(dialog.get_content_area()) if isinstance(w, gtk.Entry)]
            entries[0].set_text("123456")
            entries[1].set_text("192.168.1.20:4100")
            return gtk.ResponseType.OK

        with patch.object(gtk.Dialog, "run", enter_code_and_address), \
                patch.object(password_app.vault_sync, "find_offers") as find, \
                patch.object(self.window, "_pull_vault") as pull:
            self.window.on_receive_vault()
        find.assert_not_called()
        pull.assert_called_once_with("123456", "192.168.1.20:4100")


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class BrowserFillWindowTests(unittest.TestCase):
    """The running app answers browser fills; one unlock covers a short session."""

    ORIGIN = "https://example.com"

    def setUp(self):
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk = Gtk
        self.directory = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"XDG_DATA_HOME": self.directory.name})
        self.environment.start()
        password_app.install_styles(Gtk, Gdk)
        self.items = [
            password_app.SavedPassword("Example", "synthetic-example", username="synthetic-user", url="https://example.com/login"),
            password_app.SavedPassword("Other", "synthetic-other", url="https://other.example"),
        ]
        password_app.write_vault(_backup_material("browser-passphrase"), self.items)
        self.window = password_app.PasswordWindow(Gtk, Gdk)
        self.now = [1000.0]
        self.window._browser_session = BrowserSession(clock=lambda: self.now[0])
        self.prompts: list[str] = []
        self.answers = iter(())
        self.chosen: list[list[str]] = []

        def prompt(**kwargs):
            self.prompts.append(kwargs.get("message") or "")
            return next(self.answers, None)

        def choose(origin, candidates):
            self.chosen.append([item.name for item in candidates])
            return candidates[0]

        self.window._prompt_passphrase = prompt
        self.window._choose_browser_login = choose

    def tearDown(self):
        self.window.stop_browser_bridge()
        for window in self.window._open_modal_windows():
            window.destroy()
        self.window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)
        self.environment.stop()
        self.directory.cleanup()

    def _fill(self, *passphrases):
        self.answers = iter(passphrases)
        return self.window.answer_browser_request(self.ORIGIN)

    def _approved(self):
        return {"ok": True, "origin": self.ORIGIN, "username": "synthetic-user", "password": "synthetic-example"}

    def test_two_fills_take_one_unlock(self):
        self.assertIsNone(self.window.vault_key)
        self.assertEqual(self._fill("browser-passphrase"), self._approved())
        self.assertEqual(self._fill(), self._approved())
        self.assertEqual(len(self.prompts), 1)
        self.assertIn(self.ORIGIN, self.prompts[0])
        self.assertEqual(self.chosen, [["Example"], ["Example"]])
        self.assertIsNotNone(self.window.vault_key)
        self.assertFalse(self.window.locked)

    def test_an_unlocked_window_still_asks_once_for_the_browser(self):
        self.window._prompt_passphrase = lambda **_kwargs: "browser-passphrase"
        self.assertTrue(self.window._ensure_vault_key())
        self.window._prompt_passphrase = lambda **kwargs: self.prompts.append("") or next(self.answers, None)
        self.assertEqual(self._fill("browser-passphrase"), self._approved())
        self.assertEqual(self._fill(), self._approved())
        self.assertEqual(len(self.prompts), 1)

    def test_the_session_runs_out(self):
        self._fill("browser-passphrase")
        self.now[0] += password_app.BrowserSession().seconds - 1
        self.assertEqual(self._fill(), self._approved())
        self.now[0] += 1
        self.assertEqual(self._fill(), {"ok": False, "error": "cancelled"})
        self.assertEqual(self._fill("browser-passphrase"), self._approved())
        self.assertEqual(len(self.prompts), 3)

    def test_locking_ends_the_session(self):
        self._fill("browser-passphrase")
        self.window._lock_saved()
        self.assertFalse(self.window._browser_session.active)
        self.assertEqual(self._fill(), {"ok": False, "error": "cancelled"})
        self.assertEqual(len(self.prompts), 2)

    def test_a_wrong_passphrase_releases_nothing(self):
        self.assertEqual(self._fill("wrong-passphrase"), {"ok": False, "error": "unlock_failed"})
        self.assertIsNone(self.window.vault_key)
        self.assertFalse(self.window._browser_session.active)
        self.assertEqual(self.chosen, [])

    def test_a_wrong_passphrase_can_be_retried_in_the_same_window(self):
        errors: list[str] = []

        def prompt(**kwargs):
            # The real window calls attempt for each try and stays open on ValueError.
            self.prompts.append(kwargs.get("message") or "")
            for phrase in ("wrong-passphrase", "browser-passphrase"):
                try:
                    kwargs["attempt"](phrase)
                except ValueError as exc:
                    errors.append(str(exc))
                    continue
                return phrase
            return None

        self.window._prompt_passphrase = prompt
        self.assertEqual(self.window.answer_browser_request(self.ORIGIN), self._approved())
        self.assertEqual(len(self.prompts), 1)
        self.assertEqual(len(errors), 1)
        self.assertIn("did not unlock", errors[0])

    def test_no_match_is_reported_without_offering_logins(self):
        self.answers = iter(["browser-passphrase"])
        result = self.window.answer_browser_request("https://unknown.example")
        self.assertEqual(result, {"ok": False, "error": "no_matching_login"})
        self.assertEqual(self.chosen, [])
        self.assertIn("https://unknown.example", self.window.status.get_text())

    def test_declining_the_login_releases_nothing(self):
        self.window._choose_browser_login = lambda origin, candidates: None
        self.assertEqual(self._fill("browser-passphrase"), {"ok": False, "error": "cancelled"})

    def test_the_chooser_offers_the_matches_and_needs_approval(self):
        del self.window._choose_browser_login
        self.window._browser_session.start()
        seen = {}

        def run(dialog, response):
            texts = []
            stack = list(dialog.get_content_area().get_children())
            while stack:
                child = stack.pop()
                if isinstance(child, self.gtk.Label):
                    texts.append(child.get_text())
                if isinstance(child, self.gtk.ComboBoxText):
                    seen["active"] = child.get_active_text()
                if isinstance(child, self.gtk.Container):
                    stack.extend(child.get_children())
            seen["texts"] = texts
            return response

        matches = self.items[:1]
        with patch.object(self.gtk.Dialog, "run", lambda dialog: run(dialog, self.gtk.ResponseType.OK)):
            self.assertIs(self.window._choose_browser_login(self.ORIGIN, matches), matches[0])
        self.assertEqual(seen["active"], "Example — synthetic-user")
        self.assertIn(self.ORIGIN, seen["texts"])
        self.assertTrue(any("10 minutes" in text for text in seen["texts"]))
        self.assertTrue(any("will not be submitted" in text for text in seen["texts"]))
        with patch.object(self.gtk.Dialog, "run", lambda dialog: run(dialog, self.gtk.ResponseType.CANCEL)):
            self.assertIsNone(self.window._choose_browser_login(self.ORIGIN, matches))

    def test_two_host_requests_through_the_bridge_take_one_unlock(self):
        import threading

        import browser_native

        self.answers = iter(["browser-passphrase"])
        self.assertTrue(self.window.start_browser_bridge())
        results = []

        def host():
            for _ in range(2):
                results.append(browser_native.answer(self.ORIGIN))

        def never(origin):
            raise AssertionError("the host asked for the passphrase itself")

        with patch.object(browser_native, "choose_login", never):
            thread = threading.Thread(target=host)
            thread.start()
            while thread.is_alive():
                self.gtk.main_iteration_do(False)
            thread.join()
        self.assertEqual(results, [self._approved(), self._approved()])
        self.assertEqual(len(self.prompts), 1)
        self.window.stop_browser_bridge()
        self.assertFalse((password_app.vault_path().parent / ".browser-bridge.key").exists())


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class BrowserPasskeyWindowTests(unittest.TestCase):
    """The running app creates passkeys and signs in with them for the browser extension."""

    ORIGIN = "https://example.com"
    setUp = BrowserFillWindowTests.setUp
    tearDown = BrowserFillWindowTests.tearDown

    def create_options(self, **changes):
        options = {
            "rp": {"id": "example.com", "name": "Example"},
            "user": {"id": "dXNlci0x", "name": "synthetic-user", "displayName": "Synthetic"},
            "challenge": "Y2hhbGxlbmdl",
            "pubKeyCredParams": [{"type": "public-key", "alg": -7}],
        }
        options.update(changes)
        return options

    def ask(self, action, options, *passphrases, origin=None, approve=True):
        from browser_bridge import PasskeyRequest

        self.answers = iter(passphrases)
        self.approvals = []

        def approve_passkey(title, site, account, note, action_label, *, choices=None):
            self.approvals.append((title, site, account, choices))
            if callable(approve):
                approve()
            if not approve:
                return None if choices else False
            return 0 if choices else True

        self.window._approve_passkey = approve_passkey
        return self.window.answer_passkey_request(PasskeyRequest(action, origin or self.ORIGIN, options))

    def saved_passkeys(self):
        import passkeys

        _key, items = password_app.open_vault("browser-passphrase")
        return {item.name: passkeys.passkeys_of(item.extras) for item in items if passkeys.has_passkeys(item.extras)}

    def test_a_passkey_approved_after_the_browser_left_is_not_saved(self):
        waits = [True]
        self.window._browser_waits = lambda: waits[0]
        reply = self.ask("passkey-create", self.create_options(), "browser-passphrase", approve=lambda: waits.clear() or waits.append(False))
        self.assertEqual(reply, {"ok": False, "error": "timed_out"})
        self.assertEqual(self.saved_passkeys(), {})
        self.assertEqual(self.window.saved, self.items)
        # The passphrase can come too late as well: then nothing is asked any more.
        self.window._browser_session.end()
        self.assertEqual(self.ask("passkey-create", self.create_options(), "browser-passphrase"), {"ok": False, "error": "timed_out"})
        self.assertEqual(self.approvals, [])

    def test_the_approval_window_closes_when_the_browser_leaves(self):
        from gi.repository import GLib

        waits = [True]
        self.window._browser_waits = lambda: waits[0]
        GLib.timeout_add(700, lambda: waits.__setitem__(0, False))
        # Were the window still open after 10 seconds, this would approve it, and the test would fail instead of hang.
        late = GLib.timeout_add_seconds(10, lambda: [dialog.response(self.gtk.ResponseType.OK)
                                                     for dialog in self.window._open_modal_windows()] and False)
        self.addCleanup(GLib.source_remove, late)
        self.assertFalse(self.window._approve_passkey("Create a passkey", self.ORIGIN, "ana", "", "Create passkey"))
        self.assertEqual(self.window._open_modal_windows(), [])

    def test_a_passkey_is_created_saved_and_then_used_to_sign_in(self):
        import hashlib

        import passkey_signing

        created = self.ask("passkey-create", self.create_options(), "browser-passphrase")
        self.assertTrue(created["ok"], created)
        self.assertEqual(self.approvals[0][1:3], (self.ORIGIN, "synthetic-user"))
        saved = self.saved_passkeys()
        self.assertEqual(list(saved), ["Example"])
        passkey = saved["Example"][0]
        self.assertEqual(created["credential"]["id"], passkey["credential_id"])
        client = json.loads(passkey_signing.from_b64url(created["credential"]["response"]["clientDataJSON"]))
        self.assertEqual((client["type"], client["origin"]), ("webauthn.create", self.ORIGIN))
        self.assertIn("Example", self.window.status.get_text())

        signed = self.ask("passkey-get", {"rpId": "example.com", "challenge": "c2lnbi1pbg"})
        self.assertTrue(signed["ok"], signed)
        self.assertEqual(len(self.prompts), 1)  # The browser session covers the second request.
        self.assertEqual(self.approvals[0][3], ["Example — synthetic-user"])
        response = signed["credential"]["response"]
        auth_data = passkey_signing.from_b64url(response["authenticatorData"])
        public_key = passkey_signing.private_key_of(passkey).public_key()
        digest = hashlib.sha256(passkey_signing.from_b64url(response["clientDataJSON"])).digest()
        self.assertTrue(passkey_signing.verify(public_key, auth_data, digest, passkey_signing.from_b64url(response["signature"])))
        self.assertEqual(auth_data[32] & 0x04, 0)  # No passphrase for this request: not "user verified".
        self.assertTrue(self.saved_passkeys()["Example"][0]["last_used"])

    def test_a_site_that_requires_verification_asks_for_the_passphrase_again(self):
        import passkey_signing

        self.assertTrue(self.ask("passkey-create", self.create_options(), "browser-passphrase")["ok"])
        signed = self.ask("passkey-get", {"rpId": "example.com", "challenge": "AAEC", "userVerification": "required"},
                          "browser-passphrase")
        self.assertEqual(len(self.prompts), 2)
        auth_data = passkey_signing.from_b64url(signed["credential"]["response"]["authenticatorData"])
        self.assertEqual(auth_data[32] & 0x04, 0x04)

    def test_without_a_login_the_passkey_gets_its_own(self):
        options = self.create_options(user={"id": "dXNlci0y", "name": "someone-new"})
        self.assertTrue(self.ask("passkey-create", options, "browser-passphrase")["ok"])
        self.assertEqual(list(self.saved_passkeys()), ["example.com"])

    def test_cancel_saves_nothing_and_signs_nothing(self):
        self.assertEqual(self.ask("passkey-create", self.create_options(), "browser-passphrase", approve=False),
                         {"ok": False, "error": "cancelled"})
        self.assertEqual(self.saved_passkeys(), {})
        self.assertTrue(self.ask("passkey-create", self.create_options())["ok"])
        self.assertEqual(self.ask("passkey-get", {"rpId": "example.com", "challenge": "AAEC"}, approve=False),
                         {"ok": False, "error": "cancelled"})

    def test_a_known_passkey_is_not_created_twice(self):
        first = self.ask("passkey-create", self.create_options(), "browser-passphrase")
        known = [{"type": "public-key", "id": first["credential"]["id"]}]
        self.assertEqual(self.ask("passkey-create", self.create_options(excludeCredentials=known)),
                         {"ok": False, "error": "passkey_exists"})
        self.assertEqual(self.approvals, [("Passkey already saved", self.ORIGIN, "synthetic-user", None)])
        self.assertEqual(len(self.saved_passkeys()["Example"]), 1)

    def test_a_site_learns_of_a_saved_passkey_only_if_the_user_agrees(self):
        first = self.ask("passkey-create", self.create_options(), "browser-passphrase")
        known = [{"type": "public-key", "id": first["credential"]["id"]}]
        self.assertEqual(self.ask("passkey-create", self.create_options(excludeCredentials=known), approve=False),
                         {"ok": False, "error": "cancelled"})
        self.assertEqual(len(self.approvals), 1)
        self.assertNotIn("already has", self.window.status.get_text())
        # Another website that lists the same passkey is asked about a new one, as if it had listed nothing.
        other = self.create_options(rp={"id": "other.example", "name": "Other"}, excludeCredentials=known)
        self.assertTrue(self.ask("passkey-create", other, origin="https://other.example")["ok"])
        self.assertEqual(self.approvals[0][0], "Create a passkey")

    def test_another_site_is_refused_before_anything_is_asked(self):
        for origin, options in (("https://evil.example", self.create_options()),
                                ("https://example.com", self.create_options(rp={"id": "com", "name": "x"})),
                                ("https://example.com", {"challenge": "AAEC"})):
            with self.subTest(origin=origin, options=options):
                self.assertEqual(self.ask("passkey-create", options, origin=origin), {"ok": False, "error": "passkey_refused"})
        self.assertEqual(self.prompts, [])

    def test_no_saved_passkey_is_reported(self):
        self.assertEqual(self.ask("passkey-get", {"rpId": "example.com", "challenge": "AAEC"}, "browser-passphrase"),
                         {"ok": False, "error": "no_matching_passkey"})
        self.assertEqual(self.approvals, [])

    def ask_from_macos(self, action, *passphrases, touch_id=None):
        """A request from Safari through the AutoFill extension. [touch_id]: None for off, else its answer."""
        from browser_bridge import SystemPasskeyRequest

        self.answers = iter(passphrases)
        self.approvals = []
        self.touch_id_asked = []

        def approve_passkey(title, site, account, note, action_label, *, choices=None):
            self.approvals.append((title, site, account, choices))
            return 0 if choices else True

        class TouchID:
            name = "Touch ID"

            def has_item(inner):
                return True

            def read(inner, reason):
                self.touch_id_asked.append(reason)
                return "browser-passphrase" if touch_id else None

        self.window._approve_passkey = approve_passkey
        self.window._run_blocking = lambda work: work()
        request = SystemPasskeyRequest(action, "example.com", bytes(32), "preferred", frozenset(),
                                       user_name="synthetic-user", user_handle=b"user-1")
        with patch("desktop_biometrics.store", return_value=TouchID() if touch_id is not None else None):
            return self.window.answer_passkey_request(request)

    def test_safari_needs_no_second_approval_after_unlocking(self):
        created = self.ask_from_macos("system-passkey-create", "browser-passphrase", touch_id=True)
        self.assertTrue(created["ok"], created)
        self.assertEqual(len(self.prompts), 1)  # The unlock itself is the approval.
        self.assertEqual((self.approvals, self.touch_id_asked), ([], []))
        self.assertEqual(len(self.saved_passkeys()), 1)

    def test_safari_asks_touch_id_when_the_vault_is_already_open(self):
        self.assertTrue(self.ask_from_macos("system-passkey-create", "browser-passphrase")["ok"])
        signed = self.ask_from_macos("system-passkey-get", touch_id=True)
        self.assertTrue(signed["ok"], signed)
        self.assertEqual(self.approvals, [])
        self.assertEqual(self.touch_id_asked, ["sign in to example.com with a passkey"])

    def test_safari_falls_back_to_the_window_without_touch_id(self):
        self.assertTrue(self.ask_from_macos("system-passkey-create", "browser-passphrase")["ok"])
        for touch_id in (None, False):  # Off, or cancelled.
            with self.subTest(touch_id=touch_id):
                self.assertTrue(self.ask_from_macos("system-passkey-get", touch_id=touch_id)["ok"])
                self.assertEqual([title for title, *_rest in self.approvals], ["Sign in with a passkey"])

    def test_the_approval_window_shows_the_site_and_account(self):
        seen = {}

        def run(dialog, response):
            texts = []
            stack = list(dialog.get_content_area().get_children())
            while stack:
                child = stack.pop()
                if isinstance(child, self.gtk.Label):
                    texts.append(child.get_text())
                if isinstance(child, self.gtk.ComboBoxText):
                    seen["active"] = child.get_active_text()
                if isinstance(child, self.gtk.Container):
                    stack.extend(child.get_children())
            seen["texts"] = texts
            return response

        with patch.object(self.gtk.Dialog, "run", lambda dialog: run(dialog, self.gtk.ResponseType.OK)):
            self.assertTrue(self.window._approve_passkey("Create a passkey", self.ORIGIN, "ana", "note", "Create passkey"))
            self.assertIn("Account: ana", seen["texts"])
            self.assertEqual(self.window._approve_passkey("Sign in", self.ORIGIN, "", "note", "Sign in", choices=["A", "B"]), 0)
        self.assertEqual(seen["active"], "A")
        self.assertIn(self.ORIGIN, seen["texts"])
        with patch.object(self.gtk.Dialog, "run", lambda dialog: run(dialog, self.gtk.ResponseType.CANCEL)):
            self.assertFalse(self.window._approve_passkey("Create a passkey", self.ORIGIN, "ana", "note", "Create passkey"))
            self.assertIsNone(self.window._approve_passkey("Sign in", self.ORIGIN, "", "note", "Sign in", choices=["A"]))


class BrowserWindowsInFrontTests(unittest.TestCase):
    """Browser requests keep their windows above the browser; setup says what it did."""

    setUp = BrowserFillWindowTests.setUp
    tearDown = BrowserFillWindowTests.tearDown

    def _new_dialog(self):
        dialog = self.gtk.Dialog(title="test", transient_for=self.window.window)
        self.window._match_dialog(dialog)
        self.addCleanup(dialog.destroy)
        return dialog

    def test_only_browser_request_windows_stay_on_top(self):
        with patch.object(self.gtk.Window, "set_keep_above") as above:
            self._new_dialog()
            above.assert_not_called()
            self.window._browser_requests = 1
            self._new_dialog()
            above.assert_called_once_with(True)

    def test_the_counter_covers_each_request_and_resets(self):
        import threading

        seen = []

        def answer(origin):
            seen.append(self.window._browser_requests)
            return {"ok": False, "error": "cancelled"}

        self.window.answer_browser_request = answer
        replies = []
        worker = threading.Thread(target=lambda: replies.append(self.window._browser_request_from_thread("https://example.com")))
        worker.start()
        deadline = time.monotonic() + 10
        while worker.is_alive() and time.monotonic() < deadline:
            self.gtk.main_iteration_do(False)
        worker.join(1)
        self.assertEqual(seen, [1])
        self.assertEqual(self.window._browser_requests, 0)
        self.assertEqual(replies, [{"ok": False, "error": "cancelled"}])

    def _setup_result(self, outcomes):
        import browser_setup

        browsers = [browser_setup.Browser(name, name.title(), name == "firefox", "", "", "", "") for name in outcomes]

        def register(browser, host):
            if not outcomes[browser.key]:
                raise OSError("denied")
            return Path(host)

        with patch.object(browser_setup, "bundled_host", return_value=Path("/synthetic/host")), \
                patch.object(browser_setup, "installed", return_value=browsers), \
                patch.object(browser_setup, "register", side_effect=register), \
                patch.object(browser_setup, "registered", return_value=[]):
            self.window.on_set_up_browser_fill()
        windows = self.window._open_modal_windows()
        self.assertEqual(len(windows), 1)
        texts = []
        stack = list(windows[0].get_content_area().get_children())
        while stack:
            child = stack.pop(0)
            if isinstance(child, self.gtk.Label):
                texts.append(child.get_text())
            elif isinstance(child, self.gtk.Container):
                stack.extend(child.get_children())
        windows[0].response(self.gtk.ResponseType.OK)
        return texts

    def test_setup_shows_which_browsers_are_ready(self):
        texts = self._setup_result({"chrome": True, "firefox": True})
        self.assertEqual(texts[0], "Browser fill is set up")
        self.assertIn("✓ Chrome", texts)
        self.assertIn("✓ Firefox", texts)
        self.assertTrue(any(text.startswith("Next: restart each browser") for text in texts))
        self.assertEqual(self.window._open_modal_windows(), [])

    def test_setup_names_the_browsers_that_failed(self):
        texts = self._setup_result({"chrome": True, "firefox": False})
        self.assertEqual(texts[0], "Browser fill is set up for some browsers")
        self.assertIn("✗ Firefox: could not be set up", texts)
        texts = self._setup_result({"chrome": False})
        self.assertEqual(texts[0], "Browser fill is not set up")
        self.assertFalse(any(text.startswith("Next:") for text in texts))


class BiometricSwitchTests(unittest.TestCase):
    """Settings → Unlock with Windows Hello / Touch ID."""

    class Store:
        name = "Windows Hello"

        def __init__(self) -> None:
            self.kept = True

        def available(self) -> bool:
            return True

        def save(self, secret: str) -> bool:
            self.kept = True
            return True

        def read(self, reason: str):
            return None

        def has_item(self) -> bool:
            return self.kept

        def remove(self) -> None:
            self.kept = False

    def setUp(self):
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk
        self.gtk = Gtk
        self.directory = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"XDG_DATA_HOME": self.directory.name})
        self.environment.start()
        self.store = self.Store()
        self.store_patch = patch("desktop_biometrics.store", return_value=self.store)
        self.store_patch.start()
        vault = os.path.join(self.directory.name, "saved.vault")
        with open(vault, "wb") as stream:
            stream.write(b"vault")
        self.path_patch = patch("page_settings.vault_path", return_value=password_app.Path(vault))
        self.path_patch.start()
        password_app.install_styles(Gtk, Gdk)
        self.window = password_app.PasswordWindow(Gtk, Gdk)

    def tearDown(self):
        self.window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)
        self.path_patch.stop()
        self.store_patch.stop()
        self.environment.stop()
        self.directory.cleanup()

    def test_turning_it_off_asks_first_and_cancel_keeps_it_on(self):
        w = self.window
        self.assertTrue(w.biometric_button.get_active())
        with patch.object(w, "_prompt_passphrase", return_value=None) as asked:
            w.biometric_button.set_active(False)
        self.assertEqual(asked.call_count, 1)
        self.assertIsNotNone(asked.call_args.kwargs["attempt"])  # Tries Windows Hello before the passphrase.
        self.assertTrue(self.store.kept)
        self.assertTrue(w.biometric_button.get_active())
        self.assertIn("still on", w.status.get_text())

    def test_a_failed_turn_on_asks_once_and_goes_back_to_off(self):
        # GTK runs the handler again after it sets the switch back; that must not ask to turn it off.
        w = self.window
        self.store.kept = False
        w._show_biometric_state()
        with patch.object(self.store, "save", return_value=False), \
             patch.object(w, "_show_notice") as notice, \
             patch.object(w, "_prompt_passphrase", return_value="passphrase") as asked:
            w.biometric_button.set_active(True)
        self.assertEqual(asked.call_count, 1)
        self.assertIn("turn on", asked.call_args.kwargs["message"])
        self.assertFalse(w.biometric_button.get_active())
        self.assertIn("not on", notice.call_args.args[0])

    def test_a_cancelled_turn_on_asks_once_and_stays_off(self):
        w = self.window
        self.store.kept = False
        w._show_biometric_state()
        with patch.object(w, "_prompt_passphrase", return_value=None) as asked:
            w.biometric_button.set_active(True)
        self.assertEqual(asked.call_count, 1)
        self.assertFalse(w.biometric_button.get_active())

    def test_turning_it_on_keeps_it_on(self):
        w = self.window
        self.store.kept = False
        w._show_biometric_state()
        with patch.object(w, "_prompt_passphrase", return_value="passphrase") as asked:
            w.biometric_button.set_active(True)
        self.assertEqual(asked.call_count, 1)
        self.assertTrue(self.store.kept)
        self.assertTrue(w.biometric_button.get_active())

    def test_turning_it_off_after_the_check_removes_it(self):
        w = self.window
        with patch.object(w, "_prompt_passphrase", return_value="passphrase"):
            w.biometric_button.set_active(False)
        self.assertFalse(self.store.kept)
        self.assertFalse(w.biometric_button.get_active())
        self.assertIn("is off", w.status.get_text())
