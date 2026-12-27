"""Saved list health index, paging, lazy details, and debounced search."""

from __future__ import annotations

import os
import random
import tempfile
import time
import unittest
from datetime import date
from unittest.mock import patch

import password_app
from vault_store import VaultKey

TODAY = date(2026, 6, 1)


def synthetic_vault(count: int, *, seed: int = 7) -> list[password_app.SavedPassword]:
    rng = random.Random(seed)
    shared = ["Shared-Synthetic-Value-1!", "Shared-Synthetic-Value-2!", "short"]
    items = []
    for index in range(count):
        roll = rng.random()
        if roll < 0.2:
            password = rng.choice(shared)
        elif roll < 0.35:
            password = f"weak{index}"
        else:
            password = f"Synthetic-{index}-{rng.getrandbits(64):x}-Value!"
        modified = rng.choice(["2025-01-01T00:00:00Z", "2026-05-20T00:00:00Z", ""])
        items.append(
            password_app.SavedPassword(
                f"Site {index}",
                password,
                modified=modified,
                created="2024-06-01T00:00:00Z",
                favorite=rng.random() < 0.1,
                archived=rng.random() < 0.1,
            )
        )
    return items


def quadratic_needs_attention(item, items, *, breach_counts=None) -> bool:
    """The pre-index definition, kept here as the reference behavior."""
    if breach_counts and breach_counts.get(password_app.password_sha1_hex(item.password), 0) > 0:
        return True
    names = password_app.reused_password_groups(items).get(item.password) or []
    reused = any(name != item.name for name in names)
    return (
        password_app.entry_is_weak(item.password)
        or reused
        or password_app.entry_is_stale(item, today=TODAY)
    )


class HealthIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        self.items = synthetic_vault(300)
        self.breach_counts = {password_app.password_sha1_hex(self.items[5].password): 12}

    def test_matches_reference_for_every_entry(self) -> None:
        health = password_app.HealthIndex(self.items, today=TODAY, breach_counts=self.breach_counts)
        for item in self.items:
            with self.subTest(item=item.name):
                self.assertEqual(
                    health.needs_attention(item),
                    quadratic_needs_attention(item, self.items, breach_counts=self.breach_counts),
                )
                self.assertEqual(health.reuse_warning(item), password_app.reuse_warning_for(item, self.items))

    def test_summary_counts_match_reference(self) -> None:
        active = password_app.active_saved_entries(self.items)
        expected = (
            len(password_app.weak_password_names(active)),
            len(password_app.reused_password_groups(active)),
            len(password_app.stale_password_names(active, today=TODAY)),
            sum(1 for item in active if password_app.password_sha1_hex(item.password) in self.breach_counts),
            sum(1 for item in active if quadratic_needs_attention(item, active, breach_counts=self.breach_counts)),
        )
        self.assertEqual(
            password_app.password_health_summary(self.items, today=TODAY, breach_counts=self.breach_counts),
            expected,
        )

    def test_name_sort_is_plain_a_to_z(self) -> None:
        expected = sorted(self.items, key=lambda item: item.name.casefold())
        ordered = password_app.sorted_saved_entries(self.items, password_app.SAVED_SORT_NAME)
        self.assertEqual([item.name for item in ordered], [item.name for item in expected])

    def test_vault_summary_counts_with_correct_plurals(self) -> None:
        from vault_entries import vault_summary_text

        self.assertEqual(
            vault_summary_text(6, weak=2, reuse=1, stale=1),
            "6 logins. Password health: 2 potentially weak, 1 reuse group, 1 older.",
        )
        self.assertEqual(
            vault_summary_text(1, archived=2, reuse=2),
            "1 login, plus 2 archived. Password health: 2 reuse groups.",
        )
        self.assertEqual(vault_summary_text(3), "3 logins. Password health: nothing to review.")
        self.assertEqual(vault_summary_text(1, archived_only=True), "1 archived login.")

    def test_display_date_reads_like_a_date(self) -> None:
        from vault_entries import display_date

        self.assertEqual(display_date("2026-11-01T09:30:00Z"), "Nov 1, 2026")
        self.assertEqual(display_date(""), "")
        self.assertEqual(display_date("2026-13-01T00:00:00Z"), "2026-13-01")

    def test_summary_groups_reuse_once(self) -> None:
        real = password_app.reused_password_groups
        with patch("vault_health.reused_password_groups", side_effect=real) as groups:
            password_app.password_health_summary(self.items, today=TODAY)
            self.assertEqual(groups.call_count, 1)

    def test_same_name_twice_is_not_reuse_of_itself(self) -> None:
        one = password_app.SavedPassword("Mail", "Shared-Synthetic-Value-1!")
        health = password_app.HealthIndex([one, one], today=TODAY)
        self.assertEqual(health.reused_with(one), [])
        self.assertEqual(health.reuse_warning(one), "")


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class SavedListWindowTests(unittest.TestCase):
    def setUp(self) -> None:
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
        self.window.vault_key = VaultKey(b"x" * 32, b"", 0, 0, 0)
        self.window.locked = False

    def tearDown(self) -> None:
        self.window._cancel_pending_search()
        self.window.window.destroy()
        self.pump()
        self.environment.stop()
        self.directory.cleanup()

    def pump(self) -> None:
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)

    def rows(self) -> list:
        return [
            child
            for child in self.window.saved_box.get_children()
            if child.get_style_context().has_class("login-row")
        ]

    def more_button(self):
        buttons = [
            child
            for child in self.window.saved_box.get_children()
            if isinstance(child, self.gtk.Button) and not child.get_style_context().has_class("login-row")
        ]
        return buttons[0] if buttons else None

    def detail_title(self) -> str:
        from tests.test_password_app import _gtk_descendants

        titles = [
            child.get_text()
            for child in _gtk_descendants(self.window.saved_detail)
            if isinstance(child, self.gtk.Label) and child.get_style_context().has_class("detail-title")
        ]
        return titles[0] if titles else ""

    def show(self, count: int) -> None:
        self.window.saved = [
            password_app.SavedPassword(f"Site {index:03d}", f"Synthetic-{index}-Strong-Value-42!")
            for index in range(count)
        ]
        self.window.show_section("saved")

    def test_rows_are_paged_with_show_more(self) -> None:
        self.show(250)
        self.assertEqual(len(self.rows()), password_app.SAVED_PAGE_SIZE)
        self.assertEqual(self.more_button().get_label(), "Show 100 more (150 not shown)")
        self.more_button().clicked()
        self.assertEqual(len(self.rows()), 200)
        self.assertEqual(self.more_button().get_label(), "Show 50 more (50 not shown)")
        self.more_button().clicked()
        self.assertEqual(len(self.rows()), 250)
        self.assertIsNone(self.more_button())

    def test_extra_pages_survive_a_refresh_but_not_a_new_search(self) -> None:
        self.show(250)
        self.more_button().clicked()
        self.window._refresh_saved_rows()
        self.assertEqual(len(self.rows()), 200)
        self.window.find_entry.set_text("Site")
        self.window._refresh_saved_rows()
        self.assertEqual(len(self.rows()), password_app.SAVED_PAGE_SIZE)

    def test_details_show_one_chosen_login_and_survive_a_refresh(self) -> None:
        self.show(3)
        self.assertEqual(len(self.rows()), 3)
        self.assertEqual(self.detail_title(), "Site 000")
        self.assertEqual(self.window.expanded_entries, {"Site 000"})
        self.rows()[1].clicked()
        self.assertEqual(self.detail_title(), "Site 001")
        self.assertEqual(self.window.expanded_entries, {"Site 001"})
        selected = [row for row in self.rows() if row.get_style_context().has_class("selected")]
        self.assertEqual(selected, [self.rows()[1]])
        self.window._refresh_saved_rows()
        self.assertEqual(self.detail_title(), "Site 001")
        self.assertTrue(self.rows()[1].get_style_context().has_class("selected"))

    def test_search_waits_for_typing_to_pause(self) -> None:
        self.show(20)
        self.assertEqual(len(self.rows()), 20)
        for text in ("S", "Si", "Site 01"):
            self.window.find_entry.set_text(text)
        self.assertEqual(len(self.rows()), 20)
        self.assertTrue(self.window._search_source)
        deadline = time.monotonic() + 2
        while self.window._search_source and time.monotonic() < deadline:
            self.gtk.main_iteration_do(False)
            time.sleep(0.01)
        self.assertFalse(self.window._search_source)
        self.assertEqual([row.get_accessible().get_name().removeprefix("View details for ") for row in self.rows()],
                         [f"Site {index:03d}" for index in range(10, 20)])

    def test_direct_refresh_cancels_pending_search(self) -> None:
        self.show(20)
        self.window.find_entry.set_text("Site 01")
        self.assertTrue(self.window._search_source)
        self.window.on_clear_search()
        self.assertFalse(self.window._search_source)
        self.assertEqual(len(self.rows()), 20)

    def test_lock_resets_paging(self) -> None:
        self.show(250)
        self.more_button().clicked()
        self.window.locked = True
        self.window.vault_key = None
        self.window._refresh_saved_rows()
        self.assertEqual(self.window._saved_row_limit, password_app.SAVED_PAGE_SIZE)
        self.assertEqual(self.window._saved_more, [])

    def test_refresh_groups_reuse_a_bounded_number_of_times(self) -> None:
        self.show(400)
        real = password_app.reused_password_groups
        with patch("vault_health.reused_password_groups", side_effect=real) as groups:
            self.window._refresh_saved_rows()
        self.assertGreaterEqual(groups.call_count, 1)
        self.assertLessEqual(groups.call_count, 3)


if __name__ == "__main__":
    unittest.main()
