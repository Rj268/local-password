## What changes for users

<!-- One or two sentences. Write "None" for build, test, or docs-only changes. -->

## Platforms

- [ ] Desktop (Windows, macOS, Linux)
- [ ] Android
- [ ] iPhone
- [ ] Browser extension
- [ ] Not app code

If only one platform changes, say why the others do not need the same change. Behaviour the desktop, Android and iPhone apps share changes in all three in the same pull request ([PARITY.md](https://github.com/Rj268/local-password/blob/main/docs/PARITY.md)).

## Checks run

<!-- For example: python -m unittest discover -s tests -t ., ./gradlew :vault:test, swift test --package-path ios/LocalPasswordKit, manual test on a phone. -->

## Security-sensitive changes

Fill this in if the change touches the vault format or crypto, saving and backups, sync, Send/Receive vault, autofill or browser fill, passkeys, the clipboard, imports and exports, or `.github/workflows`. Otherwise delete it.

- What could an attacker or a bug do with this change that it could not do before?
- How is that prevented, and which test shows it?
- Does any data leave the device that did not before? If so, `PRIVACY.md`, `privacy-android.txt`, the iPhone app's privacy manifests, and the store data safety answers are updated.
