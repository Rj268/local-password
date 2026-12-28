"""The published privacy policy, the in-app Android policy, and the security notes stay in step."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import draft_release  # noqa: E402

CONTACT = "rj268.dev@proton.me"
PLAY_APP_SIGNING_SHA256 = "c6a65e2de46846dab76679377d6ad86a16401134e680b2378fee7a71f4e13b56"


def text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


# Pages the import help links to. The browser opens them on a click; the app never connects to them.
EXPORT_HELP_HOSTS = {
    "support.google.com",
    "support.microsoft.com",
    "support.mozilla.org",
    "bitwarden.com",
    "support.1password.com",
    "community.lastpass.com",
    "keepassxc.org",
}

class PrivacyPolicyTests(unittest.TestCase):
    def test_both_policies_cover_what_the_android_app_does(self) -> None:
        # Play links to PRIVACY.md; the app shows privacy-android.txt. Each Android feature that
        # touches user data must appear in both.
        policies = {"PRIVACY.md": text("PRIVACY.md"), "privacy-android.txt": text("android/app/src/main/assets/privacy-android.txt")}
        for topic in ("crash diagnostics", "biometric", "autofill", "sync folder", "sync over wi-fi", "clipboard", "uninstall", CONTACT):
            for name, policy in policies.items():
                with self.subTest(topic=topic, policy=name):
                    self.assertIn(topic, policy.lower())

    def test_android_permissions_and_hosts_are_the_ones_the_policies_describe(self) -> None:
        # Adding a permission or a network host must come with updated policies and Data safety notes
        # (docs/RELEASING.md); this list changes only together with them.
        import re

        manifest = text("android/app/src/main/AndroidManifest.xml")
        permissions = set(re.findall(r'<uses-permission android:name="android\.permission\.(\w+)"', manifest))
        self.assertEqual(
            permissions, {"INTERNET", "ACCESS_WIFI_STATE", "CHANGE_WIFI_MULTICAST_STATE", "USE_BIOMETRIC", "CAMERA"}
        )
        for policy in ("PRIVACY.md", "android/app/src/main/assets/privacy-android.txt"):
            self.assertIn("camera is used only while", text(policy))
            # The manifest's <queries> for the launcher intent.
            self.assertIn("It looks up only the app that asks for a login", text(policy))
        sources = [
            *(ROOT / "android/app/src/main/java").rglob("*.kt"),
            *(ROOT / "android/vault/src/main/kotlin").rglob("*.kt"),
        ]
        def hosts_in(paths) -> set[str]:
            return {
                host
                for path in paths
                for host in re.findall(r"https://([a-z0-9.-]+\.[a-z]+)", path.read_text(encoding="utf-8"))
            }

        help_file = ROOT / "android/app/src/main/java/app/localpassword/ImportHelp.kt"
        # github.com pages open in the browser when tapped; the app itself only calls the breach service.
        self.assertEqual(hosts_in(p for p in sources if p != help_file), {"github.com", "api.pwnedpasswords.com"})
        # Each password manager's export help, opened in the browser only when its name is tapped.
        self.assertEqual(hosts_in([help_file]), EXPORT_HELP_HOSTS)
        self.assertIn("export help link uses your browser", text("android/app/src/main/assets/privacy-android.txt"))
        self.assertIn("api.pwnedpasswords.com", text("android/app/src/main/assets/privacy-android.txt"))
        self.assertIn("Check breaches", text("docs/STORE_LISTINGS.md"))

    def test_only_the_known_desktop_modules_use_the_network(self) -> None:
        # The app is offline. The opt-in breach check and update check go online, and Wi-Fi
        # transfer talks to the user's other device on the local network. Anything else that
        # opens a connection must be added here on purpose, with the privacy policy.
        import re

        network = re.compile(r"urllib\.request|http\.client|^import (socket|ssl)|^from (socket|ssl) import"
                             r"|^(import|from) (requests|httpx|aiohttp|websockets)\b", re.MULTILINE)
        users = {path.name for path in ROOT.glob("*.py") if network.search(path.read_text(encoding="utf-8"))}
        # Sync over Wi-Fi (wifi_sync.py, with discovery in wifi_discovery.py) talks to the
        # user's own devices on the local network.
        self.assertEqual(users, {"breach_check.py", "update_check.py", "vault_sync.py", "wifi_sync.py",
                                 "wifi_discovery.py"})

    def test_wifi_sync_stays_on_the_local_network(self) -> None:
        # Wi-Fi sync names no host, URL or internet address, and refuses every address
        # outside the local network ranges.
        import re

        import wifi_sync

        kotlin = "android/vault/src/main/kotlin/app/localpassword/"
        swift = "ios/LocalPasswordKit/Sources/LocalPasswordKit/"
        for name in (
            "wifi_sync.py",
            "wifi_sync_protocol.py",
            "wifi_discovery.py",
            "wifi_join.py",
            kotlin + "WifiSync.kt",
            kotlin + "WifiSyncProtocol.kt",
            "android/app/src/main/java/app/localpassword/NsdDiscovery.kt",
            "android/app/src/main/java/app/localpassword/PasswordModelWifi.kt",
            "android/app/src/main/java/app/localpassword/PasswordModelJoin.kt",
            kotlin + "WifiJoin.kt",
            swift + "WifiSync.swift",
            swift + "WifiSyncProtocol.swift",
            swift + "BonjourDiscovery.swift",
            swift + "WifiJoin.swift",
            "ios/App/LocalPassword/Views/JoinWifiView.swift",
        ):
            path = ROOT / name
            self.assertTrue(path.exists(), name)
            # Import lines name packages (java.io), not hosts.
            lines = path.read_text(encoding="utf-8").splitlines()
            source = "\n".join(line for line in lines if not line.startswith("import "))
            self.assertNotRegex(source, r"https?://|\.(com|org|net|io)\b", name)
            for address in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", source):
                self.assertTrue(address.startswith(("10.", "172.16.", "192.168.", "169.254.", "127.", "192.0.2.")), address)
        for address in ("8.8.8.8", "1.1.1.1", "100.64.0.1", "2001:4860::1"):
            self.assertFalse(wifi_sync.is_local_address(address, allow_loopback=True), address)
        self.assertIn("Sync over Wi-Fi", text("PRIVACY.md"))
        self.assertIn("Join over Wi-Fi", text("PRIVACY.md"))
        self.assertIn("Join over Wi-Fi", text("android/app/src/main/assets/privacy-android.txt"))

    def test_only_the_known_iphone_files_use_the_network(self) -> None:
        import re

        network = re.compile(r"URLSession|URLRequest|NWConnection|NWListener|NWBrowser|socket\(|CloudKit"
                             r"|NSUbiquitous|kSecAttrSynchronizable|DNSService|Connection\.connect\(|Listener\(host:")
        users = {
            str(path.relative_to(ROOT))
            for path in (ROOT / "ios").rglob("*.swift")
            if "Tests" not in path.parts and network.search(path.read_text(encoding="utf-8"))
        }
        # The opt-in breach check, Wi-Fi transfer and Sync over Wi-Fi on the local network.
        self.assertEqual(users, {"ios/App/LocalPassword/AppModel.swift",
                                 "ios/LocalPasswordKit/Sources/LocalPasswordKit/VaultTransfer.swift",
                                 "ios/LocalPasswordKit/Sources/LocalPasswordKit/WifiSync.swift",
                                 "ios/LocalPasswordKit/Sources/LocalPasswordKit/BonjourDiscovery.swift"})

    def test_only_the_known_android_files_use_the_network(self) -> None:
        import re

        # URI and IDN only read an address; every other java.net class can open a connection.
        network = re.compile(r"java\.net\.(?!URI\b|IDN\b)\w|javax\.net\.|java\.nio\.channels\.\w*(Socket|Datagram)"
                             r"|android\.net\.(?!Uri\b)\w|android\.webkit|DownloadManager|okhttp|retrofit|io\.ktor")
        users = {
            path.name
            for folder in ("android/app/src/main/java", "android/vault/src/main/kotlin")
            for path in (ROOT / folder).rglob("*.kt")
            if network.search(path.read_text(encoding="utf-8"))
        }
        # The opt-in breach check, Wi-Fi transfer (with the lock Android asks for to hear it) and
        # Sync over Wi-Fi on the local network.
        self.assertEqual(users, {"BreachService.kt", "VaultSync.kt", "PasswordModelSync.kt",
                                 "WifiSync.kt", "NsdDiscovery.kt"})

    def test_biometric_unlock_stays_on_this_device(self) -> None:
        source = text("desktop_biometrics.py")
        # Mac: the keychain item never syncs. Windows: no attestation, the one Windows Hello
        # call that can ask Microsoft's servers.
        self.assertIn("kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly", source)
        self.assertNotIn("kSecAttrSynchronizable", source)
        self.assertNotIn("_SLOT_RENEW", source)
        self.assertNotRegex(source, r"_SLOT_\w*ATTESTATION")

    def test_privacy_policy_is_dated(self) -> None:
        self.assertRegex(text("PRIVACY.md"), r"Last updated: \d{1,2} [A-Z][a-z]+ \d{4}\.")

    def test_contact_email_is_published(self) -> None:
        for path in ("SECURITY.md", "README.md", "docs/STORE_LISTINGS.md", "docs/CODE_SIGNING.md"):
            with self.subTest(path=path):
                self.assertIn(CONTACT, text(path))


class SigningIdentityTests(unittest.TestCase):
    def test_security_notes_list_both_android_signing_certificates(self) -> None:
        security = text("SECURITY.md")
        self.assertIn(draft_release.APK_CERT_SHA256, security)
        self.assertIn(PLAY_APP_SIGNING_SHA256, security)
        self.assertIn("cannot update each other", security)


if __name__ == "__main__":
    unittest.main()
