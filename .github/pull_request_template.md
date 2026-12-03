## What changes for users

<!-- One or two sentences. Write "None" for build, test, or docs-only changes. -->

## Platforms

- [ ] Desktop (Windows, macOS, Linux)
- [ ] Android
- [ ] Browser extension
- [ ] Not app code

If only one platform changes, say why the other does not need the same change. Behaviour shared by desktop and Android changes on both in the same pull request.

## Checks run

<!-- For example: python -m unittest discover -s tests -t ., ./gradlew :vault:test, manual test on Android 15. -->

## Security-sensitive changes

Fill this in if the change touches the vault format or crypto, saving and backups, sync, Send/Receive vault, autofill or browser fill, the clipboard, imports and exports, or `.github/workflows`. Otherwise delete it.

- What could an attacker or a bug do with this change that it could not do before?
- How is that prevented, and which test shows it?
- Does any data leave the device that did not before? If so, `PRIVACY.md`, `privacy-android.txt`, and the store data safety answers are updated.
