# Vault compatibility fixture

`computer.vault` is a synthetic desktop-created vault used by Android tests to verify cross-platform decoding, recovery, and invalid-data handling. Its test passphrase and recovery phrase are intentionally present in test source.

Keep this fixture when cleaning the repository. It is test input, not a build artifact or a user's saved vault. Never replace it with personal password data.

`decomposed-passphrase.vault` was sealed the way versions up to 1.31.10 did, from the decomposed (NFD) bytes of the synthetic passphrase `contraseña-café`; its recovery phrase is `alpha bravo charlie delta echo foxtrot golf hotel`. Desktop and Android tests check that it opens whether the passphrase is typed composed or decomposed.

# Passphrase policy vectors

`passphrase_policy_vectors.json` holds the common-password list, limits, and expected strength estimates shared by `random_password_generator.py` (desktop), `PassphrasePolicy.kt` (Android) and `PassphrasePolicy.swift` (iPhone). Every test suite reads it, so the implementations cannot drift apart. When the rules or `common_words.txt` change, change every implementation, regenerate it with `python3 tools/make_passphrase_vectors.py`, and review the printed changes by hand.

`totp_vectors.json` holds RFC 6238 test codes and the accepted and rejected setup-key forms shared by `totp.py` (desktop) and `Totp.kt` (Android). Both test suites read it.

# Folder sync

`sync_vectors.json` holds merge cases shared by `folder_sync.py` (desktop), `LoginMerge.kt` (Android) and `LoginMerge.swift` (iPhone): which value of a field wins, when a deletion wins, how renames, history and rows from 1.39.0 and earlier are read, and how ties break. Each case has a note that says what it shows. Regenerate it with `python3 tools/make_sync_vectors.py` and review the expected values by hand.

`sync_random_vectors.json` holds merges of random changes on three devices, written by the same tool. They are not for reading: they show that the three apps do the same when many things happen at once.

`computer.lpsync` is a synthetic device copy written by the desktop sync code for device `c0ffee00c0ffee00`, sealed with the test passphrase `correct horse battery` (recovery phrase `one two three four five six seven eight`). It holds `Email` and `Router` and a deletion of `Old site`. Android tests open and merge it.

# Vault format

`format_vectors.json` holds the vaults, unlock cases and damaged copies described in `docs/VAULT_FORMAT.md`, shared by `tests/test_vault_format.py` (desktop) and `VaultFormatTest.kt` (Android). Regenerate it with `python3 tools/make_format_vectors.py`. Its synthetic passphrase is `vector café passphrase` and its recovery phrase `alpha bravo charlie delta echo foxtrot golf hotel`.

`android.vault` is a vault created by `Vault.create` on Android with the same secrets and entries. The desktop test opens it. To refresh it, run `./gradlew :vault:test` and copy `android/vault/build/format/android.vault` here.

# Passkeys

`passkey_format_vectors.json` holds the stored-passkey rules shared by `passkeys.py` (desktop) and `Passkeys.kt` (Android): which passkeys are valid, which logins have only a passkey, and how passkeys and deletion records merge. Its keys are placeholder text, not real keys. Regenerate it with `python3 tools/make_passkey_vectors.py` and review the printed results by hand.

`passkey_signing_vectors.json` holds the signing cases shared by `passkey_signing.py` and `PasskeySigning.kt`: CBOR, COSE keys, authenticator data, client data, the attestation object, the registration and sign-in answers, and signatures made by Python and by Java, which both apps verify. Its keys are test keys made from fixed text and used nowhere else. Regenerate it with `python3 tools/make_passkey_signing_vectors.py`; signatures already in the file are kept while they still verify. The Java signature is made once with `SHA256withECDSA` and kept in the tool.

`passkey_site_vectors.json` holds the site check shared by `passkey_sites.py` and `PasskeySites.kt`: public suffixes, which page may use which `rp_id`, and the default `rp_id`. Both apps check it against the real `public_suffixes.txt` at the repository root. Regenerate it with `python3 tools/make_passkey_site_vectors.py`; every expected answer is written in the script by hand, and it refuses to write the file if the code disagrees.

# Website addresses

`site_host_vectors.json` holds host names as a person may type or import them, and the ASCII form each has in a browser, shared by `browser_native.py` (desktop), `SiteMatch.kt` (Android) and `SiteMatch.swift` (iPhone). `extensions/test-background.cjs` checks the same expected names against Node's URL parser, which follows the browsers' rules (UTS #46).

# CSV export

`csv_export_vectors.json` holds the spreadsheet-safe CSV rule shared by `password_app.py` (desktop) and `Vault.kt` (Android): which cells get a leading apostrophe, and a whole export with the option off and on. Both test suites read it.

# Recovery words

`recovery_words_vectors.json` holds how pasted recovery words are cleaned before saving (spaces, line breaks, list numbering, commas) and which inputs are refused, shared by `recovery_words.py` (desktop) and `RecoveryWords.kt` (Android). Both test suites read it. The words in it are made-up examples, not a real wallet.
