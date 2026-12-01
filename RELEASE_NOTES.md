# Release notes

## Unreleased

- Desktop **Import vault** no longer replaces your vault silently. The imported file must unlock first; with a vault already on this computer, **Merge** is the default and **Replace this vault** is an explicit choice.
- An encrypted backup of the current vault is saved in `backups/` (newest five kept) before Import, Receive, or CSV import changes it.
- Receiving a vault on a computer with no vault now asks for that vault's passphrase before saving it.
- Send vault stops after five wrong pairing codes on desktop and Android, so the 6-digit code cannot be guessed within the two-minute offer.
- Android: **App lock is on by default**, with a 1-minute lock delay. Anyone who turned it off keeps it off. Turning it off also forgets the remembered passphrase.
- Windows: copied passwords are kept out of clipboard history (Win+V) and cloud clipboard sync, and the clipboard code now uses 64-bit-safe handles.
- Vault search waits for a pause in typing, and password-health checks no longer slow down sharply as the vault grows.
- Tests now run on every push and pull request for desktop (Linux and Windows), Android, and the browser extension.

## 1.31.10

Available on [GitHub Releases](https://github.com/Rj268/local-password/releases/tag/v1.31.10) for Windows, macOS, Linux, and Android. Android is also available on [Zapstore](https://zapstore.dev/apps/app.localpassword). The Intel macOS 12 DMG is experimental and still needs testing on an actual Monterey Mac.

- Prevent accidental replacement when saving under an existing name, including case-only differences and archived entries.
- Require explicit confirmation to replace a password while preserving account details and password history.
- Improve desktop editing with a larger dialog, scrolling, and password visibility controls.
- Apply duplicate protection and explicit replacement to Android and the shared Windows, macOS, and Linux code.

## 1.31.8 (Windows desktop)

- Android-style Create, Vault, and Settings flow adapted for desktop, with light and dark emerald themes.
- Generator length slider and character switches, masked results, and a Save to Vault naming prompt.
- Compact vault list with favorites, expandable details, and local password-health summary.
- Atomic vault replacement preserves the previous file if saving fails. Payload-verification errors are distinguished from an incorrect unlock secret.
- Desktop validation: 121 tests ran without failures; 3 platform-related skips.

## 1.31.7 (Android)

- Automatic biometric unlock on return to the app, including from recent apps, with passphrase fallback.
- Android Autofill service with destination details, biometric unlock, and a login-selection panel.
- Updated Create, Vault, entry details, and Settings screens, generator options, and local password-health checks.
- Updated dependencies and build tools; Android API 37 is required to compile. Target SDK remains 36; minimum SDK remains 26.
- Closed-testing bundle uses version code 13109. Release checks passed 47 unit tests with 0 lint errors; 16 lint warnings remain.

## 1.31.6 (Android)

- Official diagonal-key Premium Emerald launcher icon for Google Play

## 1.31.0

- Public-release prep: `PRIVACY.md`, `LICENSE` (MIT), `PUBLIC_RELEASE.md` checklist
- About summarizes the privacy policy; Debian package includes `vault_sync.py` and docs
- Windows build bundles privacy/security docs and imports `vault_sync` explicitly

## 1.30.5

- Generate declutter: shorter hints, recovery warning only at passphrase prompts, clear stale “locked” status after unlock

## 1.30.4

- Dashboard locked state: one unlock path (header), hide empty stats and the extra Open vault / unlock hint

## 1.30.3

- Settings declutter: drop the page lede and long section essays; one short line per block, About stays detailed

## 1.30.2

- EFF wordlist credit lives only in Settings → About; removed the always-on window footer

## 1.30.1

- Saved page declutter: short lede, one filter strip (Needs attention + All/Favorites/Archived + sort), row actions are Show / Copy / Replace / **More**
- Page Lock button hidden while unlocked (header Lock remains)

## 1.30.0

- Saved: **Check breaches** / per-row **Check breach** — optional Have I Been Pwned k-anonymity check (only a short hash prefix leaves this computer; vault never uploaded)
- Breached passwords count toward Needs attention for the session until you lock or replace them

## 1.29.2

- Settings: optional **Lock on open** — when on, ask for the passphrase as soon as the app starts (off by default)

## 1.29.1

- Settings, Dashboard, and Generate controls scroll on short windows so About and other sections stay reachable

## 1.29.0

- Generate: **Also exclude** — leave out specific characters a site rejects
- CLI: `--exclude`
- Windows share text covers vault location, uninstall, and SmartScreen
- Short `USER_GUIDE.md` for first-run and backup

## 1.28.0

Polish release that closes the main gaps from the product plan without more Stage-by-stage drips.

### Desktop

- Skippable first-run welcome
- Light / Dark / System theme
- About section with version and privacy note
- Add password manually from Dashboard or Saved
- Default category presets (Personal, Work, Banking, Social Media, Shopping, Entertainment, Other)
- Set URL and Notes on a Saved row without Edit
- Confirm before reveal preference
- Lock vault now in Settings
- Favorites count on the Dashboard
- Clear search when a Saved filter finds nothing
- Strength line on each batch-generated password
- `SECURITY.md` documents encryption limits before public release

### Android

- URL and Notes without Edit
- Category presets in the category dialog
- Same vault helpers as desktop

### Packaging

- Debian and Windows installer version strings set to **1.28.0**

## Still later (not required for daily use)

- Global header search
- Sidebar icon navigation
- Signed installers and monetization
- Independent security review
