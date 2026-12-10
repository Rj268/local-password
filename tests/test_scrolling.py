"""Mouse wheels and trackpads scroll the desktop window's pages.

1.32.0 to 1.36.0 counted scrolling as activity for auto-lock with a capture-phase
scroll controller on the window. In GTK 3 that controller also stopped every scroll
event there, so the pages only moved by dragging their scroll bars.
"""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import password_app


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a graphical session")
class ScrollingTests(unittest.TestCase):
    def setUp(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk

        self.gtk, self.gdk = Gtk, Gdk
        password_app.install_styles(Gtk, Gdk)
        self.directory = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(self.directory.name))})
        self.environment.start()
        self.window = password_app.PasswordWindow(Gtk, Gdk)
        self.window.window.set_default_size(700, 360)
        self.window.window.show_all()
        self.window.show_section("settings")
        self.settle()

    def tearDown(self) -> None:
        self.window.window.destroy()
        self.settle()
        self.environment.stop()
        self.directory.cleanup()

    def settle(self) -> None:
        for _ in range(50):
            while self.gtk.events_pending():
                self.gtk.main_iteration_do(False)
            time.sleep(0.01)

    def scrollers(self, widget) -> list:
        found = [widget] if isinstance(widget, self.gtk.ScrolledWindow) else []
        if isinstance(widget, self.gtk.Container):
            for child in widget.get_children():
                found.extend(self.scrollers(child))
        return found

    def test_wheel_and_trackpad_scroll_the_page_and_count_as_activity(self) -> None:
        Gdk = self.gdk
        long_pages = [
            scroller
            for scroller in self.scrollers(self.window.window)
            if scroller.get_mapped()
            and scroller.get_vadjustment().get_upper() > scroller.get_vadjustment().get_page_size() + 50
        ]
        self.assertTrue(long_pages, "the Settings page should be taller than the window")
        scroller = long_pages[0]
        target = scroller.get_child().get_bin_window()
        pointer = Gdk.Display.get_default().get_default_seat().get_pointer()
        for smooth in (True, False):
            adjustment = scroller.get_vadjustment()
            adjustment.set_value(0)
            self.window._last_activity = 0.0
            event = Gdk.Event.new(Gdk.EventType.SCROLL)
            event.scroll.window = target
            event.scroll.x = event.scroll.y = 40
            if smooth:  # trackpads, and most mice on Wayland
                event.scroll.direction = Gdk.ScrollDirection.SMOOTH
                event.scroll.delta_y = 1
            else:  # a mouse wheel's clicks
                event.scroll.direction = Gdk.ScrollDirection.DOWN
            event.set_device(pointer)
            for _ in range(3):
                event.put()
                self.settle()
            with self.subTest(smooth=smooth):
                self.assertGreater(adjustment.get_value(), 0)
                self.assertGreater(self.window._last_activity, 0)


if __name__ == "__main__":
    unittest.main()
