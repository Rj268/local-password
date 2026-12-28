# Shared test files

The desktop, Android and iPhone tests read these files, so the three apps cannot
drift apart. They are test input, not build output or anyone's saved vault. Keep
them when cleaning the repository, and never put personal data in them: every
passphrase, key and login here is made up, and the test source holds them too.

Where a tool is named, change the rule in every app, run
`python3 tools/NAME.py`, and review the changed values by hand before committing
them.

## Vaults

| File | What it holds |
| --- | --- |
| `format_vectors.json` | The vaults, unlock cases and damaged copies described in [VAULT_FORMAT.md](../../../../../docs/VAULT_FORMAT.md#test-vectors). Passphrase `vector café passphrase`, recovery phrase `alpha bravo charlie delta echo foxtrot golf hotel`. Tool: `make_format_vectors`. |
| `computer.vault` | A vault made by the desktop app. The phone tests open it. |
| `android.vault` | A vault made by `Vault.create` on Android with the secrets and entries of `format_vectors.json`. The desktop and iPhone tests open it. To refresh it, run `./gradlew :vault:test` in `android/` and copy `android/vault/build/format/android.vault` here. |
| `decomposed-passphrase.vault` | A vault sealed the way versions up to 1.31.10 did, from the decomposed (NFD) bytes of the passphrase `contraseña-café`, with the recovery phrase above. It must open whether the passphrase is typed composed or decomposed. |
| `computer.lpsync` | A device copy written by the desktop's sync code for device `c0ffee00c0ffee00`, with `Email`, `Router` and a deletion of `Old site`. Passphrase `correct horse battery`, recovery phrase `one two three four five six seven eight`. The phone tests open and merge it. |
| `name_vectors.json` | Which names count as the same login name, and how a reader renames two that differ only in letter case. |

## Rules

| File | What it holds | Tool |
| --- | --- | --- |
| `passphrase_policy_vectors.json` | The limits of the vault passphrase check, and the strength it expects for each example. | `make_passphrase_vectors`, also after `common_words.txt` changes |
| `strength_corpus.json` | Examples the password check must call weak or strong. The passwords are chosen by hand. | `make_passphrase_vectors` writes their strength |
| `breach_vectors.json` | Have I Been Pwned answers, and the 5-character prefixes sent. | |
| `totp_vectors.json` | RFC 6238 codes, and the setup keys accepted and refused. | |
| `code_vectors.json` | QR codes and set-up links, and which login each code is suggested for ([WEBSITE_CODES.md](../../../../../docs/WEBSITE_CODES.md)). | `make_code_vectors` |
| `site_host_vectors.json` | Host names as a person may type them, and the form a browser gives each. `extensions/test-background.cjs` checks them against Node's URL parser too. | |
| `import_vectors.json` | CSV files and vaults to add, and what the report says about each row. | |
| `csv_export_vectors.json` | Which cells of a spreadsheet-safe export get a leading apostrophe, and a whole export with the option off and on. | |
| `recovery_words_vectors.json` | How pasted recovery words are cleaned, and which are refused. | |
| `credential_exchange_vectors.json` | Logins handed over by other password managers, and what Local Password sends ([CREDENTIAL_EXCHANGE.md](../../../../../docs/CREDENTIAL_EXCHANGE.md)). | `make_credential_exchange_vectors` |

## Sync and transfer

| File | What it holds | Tool |
| --- | --- | --- |
| `sync_vectors.json` | Merge cases, each with a note that says what it shows: which value of a field wins, when a deletion wins, how renames, history and rows from 1.39.0 and earlier are read, and how ties break. | `make_sync_vectors` |
| `sync_random_vectors.json` | Merges of random changes on three devices. They are not for reading: they show that the apps do the same when many things happen at once. | `make_sync_vectors` |
| `wifi_sync_vectors.json` | The Sync over Wi-Fi protocol, with a public Noise vector that is not ours ([WIFI_SYNC.md](../../../../../docs/WIFI_SYNC.md)). | `make_wifi_sync_vectors` |
| `transfer_vectors.json` | The key exchange of **Send vault** and **Receive vault** (CPace), with the test vectors of its published draft. | |

## Passkeys

[PASSKEYS.md](../../../../../docs/PASSKEYS.md) has the rules.

| File | What it holds | Tool |
| --- | --- | --- |
| `passkey_format_vectors.json` | Which stored passkeys are valid, which logins have only a passkey, and how passkeys and deletion records merge. The keys are placeholder text. | `make_passkey_vectors` |
| `passkey_signing_vectors.json` | CBOR, COSE keys, authenticator data, client data, the attestation object, the answers to a website, and signatures made by Python and by Java, which every app verifies. Signatures already in the file are kept while they still verify. | `make_passkey_signing_vectors` |
| `passkey_site_vectors.json` | Which page may use which `rp_id`, checked against the real `public_suffixes.txt`. Every expected answer is written in the tool by hand. Only the desktop and Android read it: on the iPhone, iOS makes this check. | `make_passkey_site_vectors` |
