#!/usr/bin/env python3
"""Walks a built Android app through a new user's first minutes, on an emulator.

    python3 tools/android_release_walk.py APP.apk [--fingerprint]

It installs the app, creates a password, saves it, chooses a passphrase, confirms the
recovery key, opens every tab, then starts the app again and unlocks it. It uses the
screen as a person does (adb, taps and typing), so it works on the shrunk release build,
which the instrumented tests cannot run on. It fails when the app crashes, when Android
reports that it does not respond, or when an expected text never appears.

With --fingerprint it first gives the emulator a PIN and a fingerprint, so the app offers
fingerprint unlock after the vault is created, as on most real phones.

For emulators only: it uninstalls the app first, with any vault in it.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable

PACKAGE = "app.localpassword"
PASSPHRASE = "Quiet-Harbor-Lantern-Orbit-73"
PIN = "2580"
LOGIN = "Example Mail"


class WalkError(Exception):
    """The app did not do what a user expects."""


def adb(*args: str, timeout: float = 60, check: bool = True) -> str:
    done = subprocess.run(["adb", *args], capture_output=True, timeout=timeout, check=False)
    text = done.stdout.decode("utf-8", "replace").replace("\r\n", "\n")
    if check and done.returncode != 0:
        raise WalkError(f"adb {' '.join(args[:4])} failed: {text}{done.stderr.decode('utf-8', 'replace')}")
    return text


def shell(command: str, timeout: float = 60, check: bool = False) -> str:
    return adb("shell", command, timeout=timeout, check=check)


class Node:
    """One element on the screen."""

    def __init__(self, element: ET.Element) -> None:
        self.text = element.get("text", "")
        self.label = element.get("content-desc", "")
        self.kind = element.get("class", "")
        self.package = element.get("package", "")
        self.enabled = element.get("enabled") == "true"
        left, top, right, bottom = (int(part) for part in re.findall(r"-?\d+", element.get("bounds", "[0,0][0,0]")))
        self.box = (left, top, right, bottom)

    @property
    def center(self) -> tuple[int, int]:
        left, top, right, bottom = self.box
        return (left + right) // 2, (top + bottom) // 2


def screen() -> list[Node]:
    """What is on the screen now; an empty list when Android could not say."""
    shell("rm -f /sdcard/walk.xml; uiautomator dump /sdcard/walk.xml", timeout=90)
    text = shell("cat /sdcard/walk.xml")
    start = text.find("<?xml")
    if start < 0:
        return []
    try:
        root = ET.fromstring(text[start:])
    except ET.ParseError:
        return []
    return [Node(element) for element in root.iter("node")]


def words_on(nodes: list[Node]) -> str:
    return " | ".join(dict.fromkeys(part for node in nodes for part in (node.text, node.label) if part))


class Walk:
    def __init__(self, package: str) -> None:
        self.package = package
        self.started = ""
        self.steps: list[str] = []

    # The app itself

    def pid(self) -> str:
        return shell(f"pidof {self.package}").strip()

    def crashes(self) -> str:
        """This app's crashes in Android's crash log, without those of other installs of it."""
        log = shell("logcat -d -b crash -v brief")
        name = re.escape(self.package)
        if not re.search(rf"Process: {name},|>>> {name} <<<", log):
            return ""
        return log

    def check_alive(self) -> None:
        crash = self.crashes()
        if crash:
            raise WalkError(f"the app crashed:\n{crash}")
        now = self.pid()
        if now != self.started:
            raise WalkError(f"the app closed by itself (process {self.started or 'none'}, now {now or 'none'})")

    def start(self) -> None:
        shell(f"am start -W -n {self.package}/app.localpassword.MainActivity", check=True)
        self.started = self.pid()
        if not self.started:
            time.sleep(2)
            self.started = self.pid()

    def stop(self) -> None:
        shell(f"am force-stop {self.package}")
        self.started = ""

    # Looking and tapping

    def find(self, wanted: str | re.Pattern[str], nodes: list[Node], last: bool = False) -> Node | None:
        matches = [
            node
            for node in nodes
            if any(
                part and (wanted.search(part) if isinstance(wanted, re.Pattern) else part == wanted)
                for part in (node.text, node.label)
            )
        ]
        if not matches:
            return None
        return matches[-1] if last else matches[0]

    def wait(self, wanted: str | re.Pattern[str], seconds: float = 40, last: bool = False) -> Node:
        """The element with this text, scrolling down once in a while in case it is further below."""
        deadline = time.monotonic() + seconds
        nodes: list[Node] = []
        looks = 0
        while time.monotonic() < deadline:
            nodes = screen()
            found = self.find(wanted, nodes, last)
            if found:
                return found
            self.check_alive()
            self.dismiss_system_dialogs(nodes)
            looks += 1
            time.sleep(0.5)
        name = wanted.pattern if isinstance(wanted, re.Pattern) else wanted
        raise WalkError(f"never saw “{name}”. On the screen: {words_on(nodes) or 'nothing readable'}")

    def dismiss_system_dialogs(self, nodes: list[Node]) -> None:
        """Another app's “isn't responding” on a slow emulator, or Google's offer to save the text typed."""
        for title in nodes:
            if re.search(r"isn.t responding|keeps stopping|has stopped", title.text):
                if "Local Password" in title.text:
                    raise WalkError(f"Android says: {title.text}")
                button = self.find("Wait", nodes) or self.find("Close app", nodes)
                if button:
                    self.tap_at(button)
                return

    def tap_at(self, node: Node) -> None:
        x, y = node.center
        shell(f"input tap {x} {y}")

    def tap(self, wanted: str | re.Pattern[str], last: bool = False, seconds: float = 40) -> None:
        self.tap_at(self.wait(wanted, seconds, last))
        time.sleep(0.6)

    def type(self, text: str) -> None:
        safe = text.replace(" ", "%s")
        shell(f"input text '{safe}'", check=True)
        time.sleep(0.6)

    def hide_keyboard(self) -> None:
        if "mInputShown=true" in shell("dumpsys input_method"):
            shell("input keyevent KEYCODE_BACK")
            time.sleep(0.8)

    # One step of the walk

    def step(self, name: str, act: Callable[[], None]) -> None:
        print(f"- {name}", flush=True)
        self.steps.append(name)
        act()
        time.sleep(1)
        self.check_alive()

    def field(self, label: str, text: str) -> None:
        self.tap(label)
        self.type(text)
        self.hide_keyboard()


def add_fingerprint(walk: Walk) -> None:
    """Sets a PIN and one fingerprint on the emulator, through Android's own screens."""
    shell(f"locksettings set-pin {PIN}", check=True)
    shell("am start -a android.settings.FINGERPRINT_ENROLL || am start -a android.settings.BIOMETRIC_ENROLL")
    onward = re.compile(r"(?i)^(next|continue|more|i agree|agree|start|ok|got it|confirm|fingerprint|fingerprint unlock|add fingerprint)$")
    touches = 0
    for _ in range(80):
        nodes = screen()
        words = words_on(nodes)
        if re.search(r"(?i)re-?enter your pin|confirm your pin|enter your (device )?pin|\bpin\b", words) and not touches:
            walk.type(PIN)
            shell("input keyevent KEYCODE_ENTER")
        elif re.search(r"(?i)fingerprint added|all set", words):
            break
        elif re.search(r"(?i)touch the sensor|lift, then touch|put your finger|keep lifting|sensor", words) and (
            touches or not walk.find(onward, nodes)
        ):
            adb("emu", "finger", "touch", "1", check=False)
            time.sleep(0.4)
            adb("emu", "finger", "remove", "1", check=False)
            touches += 1
        else:
            button = walk.find(onward, nodes, last=True)
            if button:
                walk.tap_at(button)
        time.sleep(0.8)
    listed = shell("dumpsys fingerprint")
    if not re.search(r'"count":[1-9]', listed):
        raise WalkError(f"could not add a fingerprint to the emulator. On the screen: {words_on(screen())}\n{listed[:600]}")
    shell("input keyevent KEYCODE_HOME")


def first_minutes(walk: Walk, fingerprint: bool) -> None:
    walk.step("start the app", walk.start)
    walk.step("open Create", lambda: walk.tap("Create", last=True))
    walk.step("generate a password", lambda: walk.tap(re.compile(r"^Generate (password|another)$")))
    walk.step("save it to the vault", lambda: walk.tap("Save to Vault"))

    def name_it() -> None:
        walk.field("Name", LOGIN)
        walk.tap("Continue")

    walk.step("name it", name_it)

    def choose_passphrase() -> None:
        walk.wait("Choose a passphrase")
        walk.field("Passphrase", PASSPHRASE)
        walk.field("Repeat the passphrase", PASSPHRASE)
        walk.tap("Continue")

    walk.step("choose a passphrase", choose_passphrase)

    def confirm_recovery_key() -> None:
        walk.wait("Write down this recovery key", seconds=120)
        nodes = screen()
        key = next((node.text for node in nodes if len(re.findall(r"[a-z]{3,}", node.text)) == len(re.split(r"[\s-]+", node.text.strip())) >= 8), "")
        words = re.split(r"[\s-]+", key.strip())
        if len(words) < 8:
            raise WalkError(f"could not read the recovery key. On the screen: {len(nodes)} elements")
        walk.tap("Next")
        walk.wait("Check your recovery key")
        for label in [node.text for node in screen() if re.fullmatch(r"Word \d+", node.text)]:
            walk.field(label, words[int(label.split()[1]) - 1])
        walk.tap("Confirm")

    walk.step("confirm the recovery key", confirm_recovery_key)
    if fingerprint:
        walk.step("see the fingerprint offer", lambda: walk.wait("Unlock with fingerprint or face?") and None)
        walk.step("turn it on", lambda: walk.tap("Turn on"))

        def touch() -> None:
            walk.wait(re.compile("Enable biometric unlock"))
            time.sleep(2)
            adb("emu", "finger", "touch", "1", check=False)
            time.sleep(1)
            adb("emu", "finger", "remove", "1", check=False)

        walk.step("touch the sensor", touch)
    walk.step("see the login in the vault", lambda: (walk.tap("Vault", last=True), walk.wait(LOGIN), None)[-1])
    walk.step("open the login", lambda: walk.tap(LOGIN))
    walk.step("go back", lambda: shell("input keyevent KEYCODE_BACK") and None)
    walk.step("open Codes", lambda: walk.tap("Codes"))
    walk.step("open Checkup", lambda: walk.tap("Checkup", last=True))
    walk.step("open Settings", lambda: walk.tap("Settings", last=True))
    walk.step("wait for the background work", lambda: time.sleep(20))

    def again() -> None:
        walk.stop()
        walk.start()
        walk.wait(re.compile("Unlock"))

    walk.step("start the app again", again)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("apk", help="the app to test")
    parser.add_argument("--package", default=PACKAGE, help="its application ID")
    parser.add_argument("--fingerprint", action="store_true", help="give the emulator a fingerprint first")
    options = parser.parse_args()

    if shell("getprop ro.kernel.qemu").strip() != "1" and shell("getprop ro.boot.qemu").strip() != "1":
        print("This is not an emulator. The walk deletes the app's vault, so it never runs on a real phone.", file=sys.stderr)
        return 2
    walk = Walk(options.package)
    print(f"Android {shell('getprop ro.build.version.release').strip()} (API {shell('getprop ro.build.version.sdk').strip()})")
    shell(f"pm uninstall {options.package}")
    adb("install", options.apk, timeout=300)
    shell("logcat -c")
    shell("logcat -b crash -c")
    try:
        if options.fingerprint:
            walk.step("give the emulator a fingerprint", lambda: add_fingerprint(walk))
        first_minutes(walk, options.fingerprint)
    except WalkError as error:
        print(f"FAILED at “{walk.steps[-1] if walk.steps else 'install'}”: {error}")
        log = shell("logcat -d -v threadtime -t 400")
        lines = [line for line in log.splitlines() if re.search(r"AndroidRuntime|localpassword|DEBUG|ActivityManager|ActivityTaskManager", line)]
        print("Last log lines about it:")
        print("\n".join(lines[-80:]))
        return 1
    print("The app did all of it without a crash.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
