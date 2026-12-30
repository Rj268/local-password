#!/usr/bin/env python3
"""Uses a built Android app as a person does, on an emulator.

    python3 tools/android_release_walk.py APP.apk [--fingerprint] [--update-from OLDER.apk] [--by-way-of BROKEN.apk]
                                                  [--every-button]

It installs the app, creates a password, saves it, chooses a passphrase and confirms the
recovery key. Then it edits the login, adds a website code, opens the camera, saves a second
login, exports the vault to a file, changes the passphrase, and starts the app again to see
that everything was saved. A new user also removes a login, gets it back from the exported
file, turns the phone sideways and returns after Android closed the app in the background.
It only taps, types and reads the screen (adb), so it can use the very file that people
install; the instrumented tests need an app built for them. It fails when the app crashes,
when Android reports that it does not respond, or when an expected text never appears.

--fingerprint first gives the emulator a PIN and a fingerprint, so the app offers fingerprint
unlock after the vault is created, as on most phones.
--update-from makes the vault in an older version, then updates to APP.apk.
--by-way-of first tries another version, which may crash: 1.36.0 to 1.40.0 do. With
--update-from it tries to open the older version's vault, which must come through unharmed.
Without, it tries to make the first vault, and APP.apk must then start like a new app.
--every-button then taps each button of the four tabs and of a login once.
All of them must be signed with one key (android/scripts/sign-for-emulator.sh).

For emulators only: it uninstalls the app first, with any vault in it.
"""

from __future__ import annotations

import argparse
import functools
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable

PACKAGE = "app.localpassword"
PASSPHRASE = "Quiet-Harbor-Lantern-Orbit-73"
NEW_PASSPHRASE = "Velvet-Compass-Meadow-Tundra-58"
PIN = "2580"
LOGIN = "Example Mail"
ACCOUNT = "ana@example.com"
SECOND_LOGIN = "Example Bank"
CODE_LINK = "otpauth://totp/Example%20Mail:ana%40example.com?secret=JBSWY3DPEHPK3PXP&issuer=Example%20Mail"
EXPORTED = "/sdcard/Download/saved.vault"
TABS = ("Vault", "Create", "Checkup", "Settings")
# --every-button leaves these alone: they open the network for other devices, lock the app, or open a browser.
NOT_TAPPED = (
    *("Send vault", "Add a device", "Sync over Wi-Fi"),
    *("Lock now", "Lock the app", "Biometric unlock"),
    *("User guide", "Report a problem", "Source code and licenses"),
)


class WalkError(Exception):
    """The app did not do what a user expects."""


def adb(*args: str, timeout: float = 60, check: bool = True) -> str:
    try:
        done = subprocess.run(["adb", *args], capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as error:
        raise WalkError(f"adb {' '.join(args[:4])} gave no answer in {timeout:g} seconds") from error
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
        self.clickable = element.get("clickable") == "true"
        self.selected = element.get("selected") == "true"
        # A button's words stand in an element inside it.
        words = [part for inner in element.iter("node") for part in (inner.get("content-desc"), inner.get("text")) if part]
        self.name = words[0] if words else ""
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
        self.seen: list[Node] = []
        self.known_crashes = 0

    # The app itself

    def pid(self) -> str:
        return shell(f"pidof {self.package}").strip()

    def crashes(self) -> list[str]:
        """This app's crashes in Android's crash log, without those of other installs of it."""
        name = re.escape(self.package)
        entries = re.split(r"(?m)^(?=.*(?:FATAL EXCEPTION|\*\*\* \*\*\* \*\*\*))", shell("logcat -d -b crash -v brief"))
        return [entry for entry in entries if re.search(rf"Process: {name},|>>> {name} <<<", entry)]

    def check_alive(self) -> None:
        crashes = self.crashes()[self.known_crashes :]
        if crashes:
            raise WalkError("the app crashed:\n" + "\n".join(crashes))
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

    def look(self, wanted: str | re.Pattern[str], seconds: float, last: bool = False) -> Node | None:
        """The element with this text, as soon as it is on the screen, or None after that time."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.seen = screen()
            found = self.find(wanted, self.seen, last)
            if found:
                return found
            self.check_alive()
            self.dismiss_system_dialogs(self.seen)
            time.sleep(0.5)
        return None

    def wait(self, wanted: str | re.Pattern[str], seconds: float = 40, last: bool = False) -> Node:
        found = self.look(wanted, seconds, last)
        if not found:
            name = wanted.pattern if isinstance(wanted, re.Pattern) else wanted
            raise WalkError(f"never saw “{name}”. On the screen: {words_on(self.seen) or 'nothing readable'}")
        return found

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

    def open_tab(self, tab: str) -> None:
        """Opens a tab at its top. The app keeps the place while the tab stays open, so this changes tabs first."""
        self.tap("Create" if tab == "Vault" else "Vault", last=True)
        self.tap(tab, last=True)

    def scroll_down(self) -> int:
        """Moves the page up by a quarter of the screen, and returns the screen's height."""
        width, height = (int(part) for part in re.findall(r"\d+", shell("wm size"))[-2:])
        shell(f"input swipe {width // 2} {int(height * 0.7)} {width // 2} {int(height * 0.45)} 400")
        time.sleep(0.8)
        return height

    def scroll_to(self, wanted: str) -> None:
        """Scrolls down until the element is on the screen, clear of the tabs at its bottom."""
        height = int(re.findall(r"\d+", shell("wm size"))[-1])
        for _ in range(25):
            found = self.find(wanted, screen(), last=True)
            if found and found.center[1] < height * 0.8:
                return
            self.scroll_down()
        raise WalkError(f"could not scroll to “{wanted}”. On the screen: {words_on(screen())}")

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

    def step(self, name: str, act: Callable[[], object]) -> None:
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
        button = walk.find(onward, nodes, last=True)
        if re.search(r"(?i)be careful whose|less secure than", words):
            # Android's introduction. Android 11 shows its button only at the end of it.
            if button:
                walk.tap_at(button)
            else:
                walk.scroll_down()
        elif re.search(r"(?i)re-?enter your pin|confirm your pin|enter your (device )?pin|\bpin\b", words) and not touches:
            walk.type(PIN)
            shell("input keyevent KEYCODE_ENTER")
        elif re.search(r"(?i)fingerprint added|all set", words):
            break
        elif re.search(r"(?i)touch the sensor|lift, then touch|put your finger|keep lifting|sensor", words) and (touches or not button):
            adb("emu", "finger", "touch", "1", check=False)
            time.sleep(0.4)
            adb("emu", "finger", "remove", "1", check=False)
            touches += 1
        elif button:
            walk.tap_at(button)
        time.sleep(0.8)
    listed = shell("dumpsys fingerprint")
    if not re.search(r'"count":[1-9]', listed):
        words = words_on(screen())
        raw = shell("cat /sdcard/walk.xml")
        raise WalkError(f"could not add a fingerprint to the emulator. On the screen: {words}\n{listed[:600]}\n{raw[:6000]}")
    shell("input keyevent KEYCODE_HOME")


def touch_sensor() -> None:
    time.sleep(2)
    adb("emu", "finger", "touch", "1", check=False)
    time.sleep(1)
    adb("emu", "finger", "remove", "1", check=False)


def confirm_recovery_key(walk: Walk) -> None:
    walk.wait("Write down this recovery key", seconds=120)
    # Four words of the list have a hyphen of their own, such as "t-shirt".
    words = walk.wait(re.compile(r"^[a-z-]{3,}( [a-z-]{3,}){7}$")).text.split()
    walk.tap("Next")
    walk.wait("Check your recovery key")
    walk.wait(re.compile(r"^Word \d+$"))
    for label in [node.text for node in walk.seen if re.fullmatch(r"Word \d+", node.text)]:
        walk.field(label, words[int(label.split()[1]) - 1])
    walk.tap("Confirm")


def save_password(walk: Walk, name: str) -> None:
    generate = re.compile(r"^Generate (password|another)$")

    def open_create() -> None:
        # An emulator that is still busy can lose the first tap, so this taps again as a person would.
        for _ in range(3):
            walk.tap("Create", last=True)
            if walk.look(generate, seconds=15):
                return
        walk.wait(generate)

    walk.step("open Create", open_create)
    walk.step("generate a password", lambda: walk.tap(generate))
    walk.step("save it to the vault", lambda: walk.tap("Save to Vault"))

    def name_it() -> None:
        walk.field("Name", name)
        walk.tap("Continue")

    walk.step("name it", name_it)


def make_vault(walk: Walk) -> None:
    """A new user's first minutes, the same in every version so far."""
    walk.step("start the app", walk.start)
    save_password(walk, LOGIN)

    def choose_passphrase() -> None:
        walk.wait("Choose a passphrase")
        walk.field("Passphrase", PASSPHRASE)
        walk.field("Repeat the passphrase", PASSPHRASE)
        walk.tap("Continue")

    walk.step("choose a passphrase", choose_passphrase)
    walk.step("confirm the recovery key", lambda: confirm_recovery_key(walk))


def see_logins(walk: Walk, *names: str) -> None:
    walk.tap("Vault", last=True)
    for name in names:
        walk.wait(name)


def unlock(walk: Walk, passphrase: str) -> None:
    walk.tap("Vault", last=True)
    walk.tap("Unlock Vault")
    walk.field("Passphrase or recovery key", passphrase)
    walk.tap("Continue")


def open_vault(walk: Walk, passphrase: str, *names: str) -> None:
    unlock(walk, passphrase)
    see_logins(walk, *names)


def update(walk: Walk, apk: str) -> None:
    walk.stop()
    adb("install", "-r", apk, timeout=300)
    walk.start()


def try_version(walk: Walk, use: Callable[[], object]) -> None:
    """Uses a version that may crash, and forgets that crash."""
    try:
        use()
        print("  It worked.")
    except WalkError as error:
        reason = re.search(r"java\.lang\.\S+: .*", str(error))
        print(f"  It did not work: {reason.group() if reason else str(error).splitlines()[0]}")
    walk.stop()
    time.sleep(2)
    walk.known_crashes = len(walk.crashes())


def turn_on_fingerprint(walk: Walk) -> None:
    walk.step("see the fingerprint offer", lambda: walk.wait("Unlock with fingerprint or face?"))
    walk.step("turn it on", lambda: walk.tap("Turn on"))

    def confirm_with_finger() -> None:
        walk.wait("Enable biometric unlock")
        touch_sensor()

    walk.step("touch the sensor", confirm_with_finger)
    walk.step("see the login", lambda: see_logins(walk, LOGIN))

    def lock_and_touch() -> None:
        walk.tap("Settings", last=True)
        walk.scroll_to("Lock now")
        walk.tap("Lock now")
        walk.wait("Unlock Local Password")
        touch_sensor()
        see_logins(walk, LOGIN)

    walk.step("lock the app and open it with the fingerprint", lock_and_touch)

    def restart_and_touch() -> None:
        walk.stop()
        walk.start()
        walk.wait("Unlock Local Password")
        touch_sensor()
        see_logins(walk, LOGIN)

    walk.step("start the app again and open it with the fingerprint", restart_and_touch)


def export_vault(walk: Walk) -> None:
    shell(f"rm -f {EXPORTED}")
    walk.open_tab("Settings")
    walk.scroll_to("Export vault")
    walk.tap("Export vault", last=True)
    # Android's own screen for files, with the name already filled in.
    walk.tap(re.compile(r"(?i)^save$"))
    for _ in range(20):
        if shell(f"dd if={EXPORTED} bs=4 count=1 2>/dev/null").startswith("LPV"):
            return
        walk.check_alive()
        time.sleep(1)
    raise WalkError(f"the exported vault is not in Downloads. On the screen: {words_on(screen())}")


def remove_login(walk: Walk) -> None:
    walk.open_tab("Vault")
    walk.tap(SECOND_LOGIN)
    walk.tap(re.compile("^Manage entry"))
    walk.tap("Remove entry")
    walk.tap("Remove")
    for _ in range(20):
        nodes = screen()
        if walk.find("Codes", nodes) and not walk.find(SECOND_LOGIN, nodes):
            return
        walk.check_alive()
        time.sleep(1)
    raise WalkError(f"the login is still there. On the screen: {words_on(screen())}")


def import_vault(walk: Walk) -> None:
    """Merges the exported file, which still has the passphrase from before."""
    walk.open_tab("Settings")
    walk.scroll_to("Import vault")
    walk.tap("Import vault", last=True)
    # Android opens its recent files or the last folder, and the exported file is in both.
    name = EXPORTED.rsplit("/", 1)[1]
    if not walk.look(name, seconds=20):
        walk.tap("Show roots")
        walk.tap("Downloads")
    # Android loses a tap on a file while its list is still loading.
    for _ in range(4):
        if file := walk.look(name, seconds=10):
            walk.tap_at(file)
        if walk.look("Merge", seconds=10):
            break
    walk.tap("Merge")
    walk.field("Passphrase or recovery key", PASSPHRASE)
    walk.tap("Continue")
    walk.wait(SECOND_LOGIN, seconds=90)
    walk.wait(LOGIN)


def turn_sideways(walk: Walk) -> None:
    """Android builds the app's screen again each time, and the vault must stay open."""
    shell("settings put system accelerometer_rotation 0")
    shell("settings put system user_rotation 1")
    time.sleep(3)
    walk.wait("Checkup")
    shell("settings put system user_rotation 0")
    time.sleep(3)
    walk.wait(LOGIN)


def return_later(walk: Walk) -> None:
    """Android closes apps in the background when it needs the memory, and later opens them as they were."""
    shell("input keyevent KEYCODE_HOME")
    for _ in range(20):
        time.sleep(1)
        # Without a user, Android 8 finds no app of that name.
        shell(f"am kill --user 0 {walk.package}")
        if not walk.pid():
            break
    else:
        raise WalkError("Android did not close the app in the background")
    walk.start()
    open_vault(walk, NEW_PASSPHRASE, LOGIN, SECOND_LOGIN)


def no_numbers(words: str) -> str:
    """A website code, its remaining seconds or a count changes from one look to the next."""
    return re.sub(r"\d+", "#", words)


def tap_all(walk: Walk, open_it: Callable[[], object], is_there: Callable[[list[Node]], bool], leave: tuple[str, ...]) -> None:
    """Taps each button of one place once, and returns to the place after each."""

    def come_back() -> list[Node]:
        for _ in range(12):
            nodes = screen()
            if is_there(nodes):
                return nodes
            walk.check_alive()
            walk.dismiss_system_dialogs(nodes)
            if any("launcher" in node.package for node in nodes):
                walk.start()
            # Android 14's own settings have a button "Settings" as well.
            elif any(node.package == walk.package and node.clickable and node.name in TABS for node in nodes):
                open_it()
            else:
                shell("input keyevent KEYCODE_BACK")
            time.sleep(1)
        raise WalkError(f"could not get back. On the screen: {words_on(screen())}")

    open_it()
    done = {*TABS, *leave}
    before = ""
    for _ in range(100):
        nodes = come_back()
        for button in nodes:
            name = no_numbers(button.name)
            if button.clickable and button.enabled and name and name not in done and button.kind != "android.widget.EditText":
                break
        else:
            words = no_numbers(words_on(nodes))
            if words == before:
                return
            before = words
            walk.scroll_down()
            continue
        done.add(name)
        walk.tap_at(button)
        time.sleep(1.5)
        walk.check_alive()
        print(f"  {button.name}: {words_on(screen())[:100]}", flush=True)
    raise WalkError("this place never runs out of buttons")


def every_button(walk: Walk) -> None:
    """The four tabs, the menu More, an opened login, and the menu of a login. Each starts from a freshly opened app."""

    def fresh() -> None:
        walk.stop()
        walk.start()
        open_vault(walk, NEW_PASSPHRASE, LOGIN)

    def in_tab(tab: str, nodes: list[Node]) -> bool:
        return any(node.package == walk.package and node.selected and node.name == tab for node in nodes)

    def in_list(nodes: list[Node]) -> bool:
        return in_tab("Vault", nodes) and walk.find("Codes", nodes) is not None

    def in_login(nodes: list[Node]) -> bool:
        return in_tab("Vault", nodes) and walk.find("Codes", nodes) is None

    def open_login(name: str) -> None:
        walk.open_tab("Vault")
        walk.tap(name)
        walk.wait(re.compile("^Manage entry"))

    def tap_tab(tab: str) -> None:
        fresh()
        there = in_list if tab == "Vault" else functools.partial(in_tab, tab)
        tap_all(walk, functools.partial(walk.open_tab, tab), there, (*NOT_TAPPED, LOGIN, SECOND_LOGIN))

    def open_more() -> None:
        walk.open_tab("Vault")
        walk.tap("More")

    def tap_more() -> None:
        fresh()
        tap_all(walk, open_more, lambda nodes: walk.find("Check breaches", nodes) is not None, ())

    def tap_login() -> None:
        fresh()
        tap_all(walk, functools.partial(open_login, LOGIN), in_login, ("Back to Vault",))

    def tap_menu() -> None:
        fresh()
        for choice in ("Copy login", "Replace", "Favorite", "Duplicate", "Archive"):
            # Only a login with a username can be copied as a whole, and the second one has none.
            open_login(LOGIN if choice == "Copy login" else SECOND_LOGIN)
            walk.tap(re.compile("^Manage entry"))
            walk.tap(choice)
            if choice == "Replace":
                walk.wait("Replace password")
                walk.tap("Replace", last=True)
            time.sleep(3)
            walk.check_alive()
            print(f"  {choice}: {words_on(screen())[:100]}", flush=True)

    places: list[tuple[str, Callable[[], None]]] = [
        *((f"tap every button in {tab}", functools.partial(tap_tab, tab)) for tab in TABS),
        ("tap everything in the menu More", tap_more),
        ("tap every button of a login", tap_login),
        ("use the menu of a login", tap_menu),
        ("start the app again and open the vault", fresh),
    ]
    # Each place starts from a freshly opened app, so a problem in one does not hide the others.
    failed = []
    for name, act in places:
        try:
            walk.step(name, act)
        except WalkError as error:
            print(f"  FAILED: {error}", flush=True)
            failed.append(f"{name}: {error}")
            walk.known_crashes = len(walk.crashes())
    if failed:
        raise WalkError("\n".join(failed))


def use_vault(walk: Walk, new_user: bool) -> None:
    """Everything that writes to the vault, then a new start to see that it was saved."""
    walk.step("see the login in the vault", lambda: see_logins(walk, LOGIN))
    walk.step("open the login", lambda: walk.tap(LOGIN))

    def edit() -> None:
        walk.tap("Edit")
        walk.wait("Edit login")
        walk.field("Username", ACCOUNT)
        walk.tap("Save")
        walk.wait(ACCOUNT)

    walk.step("give it a username", edit)

    def go_back() -> None:
        shell("input keyevent KEYCODE_BACK")
        walk.wait("Codes")

    walk.step("go back to the list", go_back)

    def add_code() -> None:
        shell(f"am start -a android.intent.action.VIEW -c android.intent.category.BROWSABLE -d '{CODE_LINK}' {walk.package}")
        walk.wait("Add code")
        walk.tap("Save and copy code")
        # Android shows what was copied over the tabs for a few seconds.
        time.sleep(8)

    walk.step("open a website's set-up link for codes", add_code)

    def see_code() -> None:
        # The app opens Codes by itself after it saved one. The seconds that count down there make
        # the screen slow to read, so the button that closes Codes comes from the same look.
        walk.wait(re.compile(r"^\d{3} \d{3}$"), seconds=120)
        button = walk.find("Codes", walk.seen)
        if not button:
            raise WalkError(f"no button closes Codes. On the screen: {words_on(walk.seen)}")
        walk.tap_at(button)

    walk.step("see the code and close Codes", see_code)

    def look_through_camera() -> None:
        shell(f"pm grant {walk.package} android.permission.CAMERA")
        # Android's camera service keeps a list of the apps that opened a camera.
        uses = shell("dumpsys media.camera").count(walk.package)
        walk.tap("More")
        walk.tap("Scan a QR code")
        walk.wait("Or type the setup key")
        for _ in range(20):
            if shell("dumpsys media.camera").count(walk.package) > uses:
                break
            walk.check_alive()
            time.sleep(1)
        else:
            raise WalkError("the app never opened the camera")
        time.sleep(5)
        walk.tap("Cancel")

    walk.step("point the camera at a QR code", look_through_camera)
    save_password(walk, SECOND_LOGIN)
    walk.step("see both logins", lambda: see_logins(walk, LOGIN, SECOND_LOGIN))
    walk.step("open Checkup", lambda: walk.tap("Checkup", last=True))
    if new_user:
        walk.step("export the vault to a file", lambda: export_vault(walk))

    def change_passphrase() -> None:
        walk.open_tab("Settings")
        walk.scroll_to("Change passphrase")
        walk.tap("Change passphrase", last=True)
        walk.wait("Current passphrase")
        walk.field("Passphrase or recovery key", PASSPHRASE)
        walk.tap("Continue")
        walk.wait("New passphrase", seconds=90)
        walk.field("Passphrase", NEW_PASSPHRASE)
        walk.field("Repeat the passphrase", NEW_PASSPHRASE)
        walk.tap("Continue")

    walk.step("change the passphrase", change_passphrase)
    walk.step("confirm the new recovery key", lambda: confirm_recovery_key(walk))
    walk.step("wait for the background work", lambda: time.sleep(15))

    def again() -> None:
        walk.stop()
        walk.start()
        open_vault(walk, NEW_PASSPHRASE, LOGIN, SECOND_LOGIN)
        walk.wait(ACCOUNT)

    walk.step("start the app again and open the vault with the new passphrase", again)
    if new_user:
        # Android 11's own list of files does not react to a tap that adb sends.
        if shell("getprop ro.build.version.sdk").strip() == "30":
            print("- Android 11: no import, because adb cannot choose a file there")
        else:
            walk.step("remove a login", lambda: remove_login(walk))
            walk.step("get it back from the exported file", lambda: import_vault(walk))
        walk.step("turn the phone sideways and back", lambda: turn_sideways(walk))
        walk.step("return after Android closed the app in the background", lambda: return_later(walk))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("apk", help="the app to test")
    parser.add_argument("--package", default=PACKAGE, help="its application ID")
    parser.add_argument("--fingerprint", action="store_true", help="give the emulator a fingerprint first")
    parser.add_argument("--update-from", metavar="OLDER.apk", help="make the vault in this version, then update")
    parser.add_argument("--by-way-of", metavar="BROKEN.apk", help="a version to try first, which may crash")
    parser.add_argument("--every-button", action="store_true", help="then tap each button of the app once")
    options = parser.parse_args()

    if shell("getprop ro.kernel.qemu").strip() != "1" and shell("getprop ro.boot.qemu").strip() != "1":
        print("This is not an emulator. The walk deletes the app's vault, so it never runs on a real phone.", file=sys.stderr)
        return 2
    walk = Walk(options.package)
    print(f"Android {shell('getprop ro.build.version.release').strip()} (API {shell('getprop ro.build.version.sdk').strip()})")
    shell(f"pm uninstall {options.package}")
    shell("logcat -c")
    shell("logcat -b crash -c")
    try:
        first = options.update_from or options.by_way_of or options.apk
        walk.step("install the app", lambda: adb("install", first, timeout=300))
        if options.fingerprint:
            walk.step("give the emulator a fingerprint", lambda: add_fingerprint(walk))
        if options.update_from:
            make_vault(walk)
            if options.by_way_of:
                walk.step("update to the version in between", lambda: update(walk, options.by_way_of))
                try_version(walk, lambda: walk.step("open the vault there", lambda: open_vault(walk, PASSPHRASE, LOGIN)))
            walk.step("update the app", lambda: update(walk, options.apk))
            walk.step("open the vault made before", lambda: open_vault(walk, PASSPHRASE, LOGIN))
        else:
            if options.by_way_of:
                try_version(walk, lambda: make_vault(walk))
                walk.step("update the app", lambda: update(walk, options.apk))
            make_vault(walk)
        if options.fingerprint:
            turn_on_fingerprint(walk)
        else:
            use_vault(walk, new_user=not options.update_from and not options.by_way_of)
            if options.every_button:
                every_button(walk)
    except WalkError as error:
        print(f"FAILED at “{walk.steps[-1] if walk.steps else 'install'}”: {error}")
        log = shell("logcat -d -v threadtime -t 400")
        lines = [line for line in log.splitlines() if re.search(r"AndroidRuntime|localpassword|DEBUG|ActivityManager|ActivityTaskManager", line)]
        print("Last log lines about it:")
        print("\n".join(lines[-80:]))
        # When Android itself went down, the app is not to blame.
        crashed = re.findall(r">>> .* <<<|Process: .*|Abort message: .*", shell("logcat -d -b crash -v brief"))
        print("\n".join(["Everything that crashed, Android's own parts too:", *crashed]) if crashed else "Android lists no crash.")
        return 1
    print("The app did all of it without a crash.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
