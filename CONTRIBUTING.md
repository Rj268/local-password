# Contributing

Report bugs and propose changes through [GitHub Issues](https://github.com/Rj268/local-password/issues). Include the app version, operating system, steps to reproduce, and expected and actual behavior. Use test accounts and synthetic vaults in screenshots and attachments. Follow [SECURITY.md](SECURITY.md) for sensitive reports.

Discuss substantial changes in an issue first. Keep pull requests focused, explain user-visible behavior, and record checks performed and platform limitations.

Follow the [build and test guide](docs/BUILDING.md). For a ready-made setup, open the repository in a dev container (`.devcontainer/`), or install the tools with `pip install -r requirements-dev.txt` after the system GTK packages in that guide. Add regression coverage for changes to vault writes, duplicate handling, encryption, imports, and browser origin matching. Keep vaults compatible, and keep the desktop, Android and iPhone apps doing the same; [PARITY.md](docs/PARITY.md) lists where they differ and why.

Write new on-screen text as whole sentences through `_()` on desktop, `strings.xml` on Android and `Localizable.xcstrings` on iPhone; see [Translations](docs/BUILDING.md#translations). To translate, copy `po/local-password.pot` to `po/<language>.po` for desktop and run `python3 tools/compile_messages.py`, add `values-<language>/strings.xml` for Android (leave strings marked `translatable="false"` alone), and add the language to the String Catalogs in `ios/App`. Spanish (`po/es.po`, `values-es`, `es` in the catalogs) is a worked example, with its glossary in the `.po` header.

Do not commit personal vaults, credentials, signing material, generated installers, or personal test data. Preserve third-party licenses and attribution. Release packages belong in the appropriate distribution channel.

## Where code goes

- `password_app.py` is the desktop window, and each page is in its own `page_*.py`. Do not add new non-UI logic to them.
- New desktop logic that does not draw anything goes in its own module with no GTK import (like `vault_model.py`, `vault_health.py`, `folder_sync.py`), with its own tests. Such modules are type-checked in CI.
- On Android, vault format and crypto belong in the `vault` module, which has no Android dependency; screens and Android services belong in `app`.
- On iPhone, the same rules belong in the Swift package `ios/LocalPasswordKit`, which has no screens; screens belong in `ios/App/LocalPassword`, and what the AutoFill extension needs too in `ios/App/Shared`.
- A rule that every app follows gets shared test cases in `android/vault/src/test/resources`, which all three test suites read.
- When one part of a large file is being changed anyway, moving it into its own module in a separate commit is welcome.

## Security-sensitive changes

Changes to the vault format or crypto, saving and backups, sync, Send/Receive vault, autofill and browser fill, the clipboard, imports and exports, or the release workflows are reviewed by the maintainer before they are merged; GitHub asks for that review by itself (`.github/CODEOWNERS`). Fill in the **Security-sensitive changes** section of the pull request template. This applies to pull requests written with AI coding tools in the same way: a person who understands the change reviews it before it is merged.

