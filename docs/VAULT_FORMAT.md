# Vault file format

This is the format of `saved.vault` and every other file Local Password seals
with it: automatic backups, **Export vault** files, vaults sent over Wi-Fi, and
`.lpsync` files in a sync folder. The desktop (`vault_store.py`), Android
(`Vault.kt` in `android/vault`) and the iPhone (`Vault.swift` in
`ios/LocalPasswordKit`) implement it separately. All three test suites check the
same vectors, described at the end, so they cannot drift apart.

Nothing in this document is secret. The security of a vault rests on the
passphrase and the recovery key, not on the format being unknown.

## Building blocks

- **scrypt** (RFC 7914) turns a passphrase or recovery key into a 32-byte key.
  New keys use N = 2^17, r = 8, p = 1 (128 MiB of memory) from 1.37.0;
  earlier releases used N = 2^15 (32 MiB). Readers accept N from 2^14 to 2^18
  (256 MiB) if it is a power of two, and only r = 8, p = 1. Anything else is
  treated as a damaged file, so a changed header cannot make a reader spend
  unbounded memory. Readers before 1.36.0 stop at 2^16, so they cannot open a
  file keyed at 2^17. On Android, a phone that cannot spare the memory says so
  instead of opening the file, and one that cannot spare it while creating a
  vault creates it at N = 2^15.
- A vault keeps its N when it is saved. N changes only when both secrets are
  chosen again: a new vault, a passphrase change (which also makes a new
  recovery key), or adding a recovery key to an LPV1 vault. Both wraps share
  the header's N, and the recovery key is never stored, so an ordinary save
  cannot re-wrap it at a new cost. A vault made before 1.37.0 therefore stays
  at 2^15 until its passphrase is changed.
- **AES-256-GCM** with a 12-byte random nonce and a 16-byte tag. Every
  encryption uses a fresh nonce from the operating system's random source.
- All integers are 4-byte unsigned big-endian.

## LPV2 (current)

Written by every version since recovery keys were added. A random 32-byte data
key encrypts the entries. That key is stored twice, wrapped once by a key
derived from the passphrase and once by a key derived from the recovery key.

| Offset | Size | Field |
| --- | --- | --- |
| 0 | 4 | `LPV2` in ASCII |
| 4 | 4 | scrypt N |
| 8 | 4 | scrypt r |
| 12 | 4 | scrypt p |
| 16 | 16 | passphrase salt |
| 32 | 16 | recovery salt |
| 48 | 60 | passphrase wrap: nonce (12), then AES-GCM of the data key (32) and tag (16) |
| 108 | 60 | recovery wrap, laid out the same way |
| 168 | 12 | entries nonce |
| 180 | rest | AES-GCM ciphertext of the entries, then the 16-byte tag |

The first 48 bytes are the **header**.

- Each wrap is `AES-GCM(key = scrypt(secret, salt), plaintext = data key,
  associated data = header)`. Changing any header byte makes both wraps fail.
- The entries are `AES-GCM(key = data key, plaintext = entries JSON,
  associated data = header + passphrase wrap + recovery wrap)`, that is, the
  first 168 bytes. Swapping in a wrap from another file makes the entries fail
  to verify even when that wrap still opens.

To open a file, a reader tries the secret as a passphrase, in each form listed
under **Secrets**, then as a recovery key. If no wrap opens, the secret is
wrong. If a wrap opens but the entries do not verify, the file is damaged.

## LPV1 (read only)

Early versions wrote this before recovery keys existed. Readers still open it.
From 1.36.0 no app writes it: an LPV1 vault opens read only until a
recovery key is added (desktop offers one when it unlocks; on a phone, change
the passphrase), and the next save writes LPV2. Up to 1.32.0 the desktop app
kept writing LPV1 when the recovery key was declined. New writers must not
produce it.

| Offset | Size | Field |
| --- | --- | --- |
| 0 | 4 | `LPV1` in ASCII |
| 4 | 12 | scrypt N, r, p as in LPV2 |
| 16 | 16 | salt |
| 32 | 12 | nonce |
| 44 | rest | AES-GCM ciphertext of the entries and tag; key = scrypt(passphrase, salt), associated data = the first 32 bytes |

LPV1 cannot tell a wrong passphrase from a damaged file, so readers report
both as a wrong passphrase.

## Secrets

- **Passphrase.** UTF-8 bytes of the text. New vaults use its composed form
  (Unicode NFC). Readers try NFC, then NFD, then the text exactly as typed,
  because vaults made up to version 1.31.10 used the text as typed and
  keyboards differ in how they send accented letters. Input shorter than 8
  characters is rejected before any key is derived. New passphrases must also
  pass the strength check, which is not part of the format.
- **Recovery key.** Eight words from the EFF large wordlist. Before deriving,
  readers lower-case it and join the words with single spaces, so a key
  written down in capitals or with extra spaces still works. The words are
  plain ASCII, so the lower-casing of every app gives the same result.

## Entries

The plaintext is UTF-8 JSON. From 1.37.0 every save writes the array of
entries, one object per saved login, wrapped in an object; readers from 1.36.0
accept it:

```json
{"version": 2, "entries": [ ... ], "meta": {}}
```

`version` must be the whole number 2, or 3 from 1.38.0, or 4 from 1.40.0.
Version 3 is written only when the vault holds a login with a passkey and no
password (see [PASSKEYS.md](PASSKEYS.md)), and 4 only when it holds one with a
website code and neither a password nor a passkey (see
[WEBSITE_CODES.md](WEBSITE_CODES.md)); otherwise 2 is written, so the vault
still opens in 1.36.0 and later. A higher version is refused with a
message that the vault needs a newer app, not as damaged; a lower one, a
missing one or one that is not a whole number is damaged. `entries` must be an
array and `meta`, if present, an object. `meta` is reserved, and other keys are
ignored. Releases up to 1.36.0 write the bare array, which every reader
still accepts, and LPV1 files always hold the bare array. A release before
1.36.0 cannot read the wrapper, so it treats a vault saved by 1.37.0 as
damaged and leaves it unchanged.

Each object in the array:

| Key | Type | Notes |
| --- | --- | --- |
| `name` | string | Required. One line, spaces collapsed, at most 80 characters. Unique ignoring letter case (see below). |
| `password` | string | Required. One line, not empty, except that from 1.38.0 a login with a valid passkey may have an empty password, and from 1.40.0 also one with a `totp` that is not blank. |
| `username` | string | At most 200 characters. |
| `url` | string | At most 500 characters. |
| `notes` | string | Line breaks as `\n`, at most 2000 characters. |
| `category` | string | At most 40 characters. |
| `favorite`, `archived` | boolean | |
| `created`, `modified`, `last_used` | string | UTC times such as `2026-11-30T18:45:00Z`. |
| `history` | array | Up to 5 earlier passwords, newest first, each `{"password": ..., "replaced_at": ...}`. |

A character is a Unicode code point, so an emoji counts as one. The limits are
for what someone types or imports. From 1.40.0 a reader accepts a longer field
and keeps it, so one long field does not keep the whole vault closed; Android up
to 1.39.0 counted an emoji as two and refused such a vault.

Two names are the same name when their composed (NFC) forms match after
upper-casing and then lower-casing, so `Gmail`, `GMAIL` and `gmail`, or `STRASSE`
and `straße`, are one name. Readers drop an exact repeat of a name and, from
1.36.0, rename names that differ only in letter case: in each such group the name
that sorts first by Unicode code point stays and the others get ` (2)`, ` (3)` and
so on, the first number whose name is free. Every device picks the same renames,
so folder sync converges. `name_vectors.json` beside the format vectors holds
cases all three apps check.

Keys that are left out, `null`, or empty mean "not set". Any other key is kept
exactly as read and written back unchanged, so a newer version can add a field
without an older one deleting it. The two-factor setup key is stored this way,
as `totp`. Since 1.37.0 an entry with `"kind": "recovery_words"` holds a seed
phrase or another app's recovery words in `password`, one space between words;
the apps leave it out of browser fill, autofill, the breach check and the
weak, reused and old checks (`recovery_words.py`, `RecoveryWords.kt`,
`Health.swift`). From
1.38.0 a login's passkeys are stored in `passkeys` and the ones deleted in
`passkeys_deleted`, as described in [PASSKEYS.md](PASSKEYS.md#in-the-vault);
releases before 1.38.0 keep them as unknown keys. Android keeps the apps a login
was filled into in `android_apps`, a list of text: each app's package name and,
from 1.40.0, `package@fingerprint` for each certificate the app is signed with
(SHA-256, written as `AB:CD:...`; `AutofillTrust.kt`).

## Sync-folder files

A `.lpsync` file uses the LPV2 layout with the vault's own header, wraps and
data key; only the plaintext differs. It is a JSON object with
`"format": "local-password-sync"`, `"version": 1` (or 2, from 1.38.0, when
the copy holds a login with a passkey and no password, or 3, from 1.40.0, when it
holds one with only a website code), the device ID, the time it
was written, the device's entries, and recent deletions.

Each row of `"entries"` holds the entry and when it changed. Each row of
`"deleted"` holds the name of a login that was removed or renamed, and when. A
time in either is a UTC time such as `2026-11-30T18:45:00Z`:

| Key | In | Notes |
| --- | --- | --- |
| `entry` | `entries` | The login, as in a vault. |
| `changed` | `entries` | When the login last changed. |
| `name`, `deleted` | `deleted` | The name, and when it was removed or renamed. |
| `created` | `deleted` | The removed login's own `created`, left out when it had none. |
| `renamed` | `deleted` | `true` when the login has another name now. |
| `others` | both | No field changed later than this, except the ones in `fields`. |
| `fields` | both | `{<field>: <time>}` for each change a device saw. `name` is when the login got its name, and `created` when it was put back, or kept, after a removal. In `deleted`, the times are those of the version that was removed. |
| `ids` | both | Which login this is, a list of `"<created> <name>"` with the values from its first copy. Left out while that is still its name. It has several when devices had saved the login separately. |

The last five are new in 1.40.0. 1.39.0 and earlier ignore them, and take the
login with the latest `changed` whole; an entry row without `others`, or a
deletion without it, was written by one of those. Local Password then uses
`changed` as the time of every field except the password. The password's time
comes from the entry: the latest `replaced_at` in its `history`, or its
`created`. That is not certain when the entry was edited but has no history, or
when 1.39.0 has merged it, so that a `replaced_at` is later than `modified`. The
password then counts as changed at `modified`, but loses to a version whose
history has it as an earlier password.

A device dates what changed in a login since its last copy by the login's
`modified`, and a new password by its time in the history. If it could not write a
copy between two changes, because the folder was out of reach, the first one
gets the later time too.

The merge takes each field from the version that changed it last, and so
settles on the same list on every device. `folder_sync.py` describes the rules,
and `sync_vectors.json` and `sync_random_vectors.json`, beside the format
vectors, hold cases that all three apps check.

From 1.36.0 a reader treats any entry or deletion time later than its own
clock plus 10 minutes as that bound, and writes the lowered time, so a device
whose clock runs ahead cannot win every later edit. Files larger than 32 MiB
are not read.

From 1.39.0 a copy may also hold two optional fields, which older versions
ignore:

- `"kind"`: the kind of device that wrote it, one of `windows`, `mac`,
  `linux`, `android`, `iphone` or `ipad`. **Manage devices** shows it with the
  first four characters of the device ID, such as "iPhone · 3f9a". Nothing
  else about the device is stored, not even its name.
- `"forgotten"`: a list of `{"device": <device ID>, "forgotten": <time>}`,
  the devices removed with **Manage devices**. Every device merges these lists,
  keeps the newest time for each device (for 180 days, at most 256 devices,
  never itself) and passes them on in its own copy. A copy written no later
  than its device's time is merged one last time, so nothing only it held is
  lost, and then its file is deleted and it is not counted or fetched over
  Wi-Fi again. A copy written later brings the device back, so removing a
  device that is still in use only hides it until its next change. To stop a
  lost device from syncing, change the passphrase.

## Size limits

The format sets no maximum number of entries, but every save rewrites and
re-encrypts the whole file, and a few features have byte limits:

- A typical entry (name, password, username, address, category, times and two
  earlier passwords) takes about 460 bytes; a 200-character note adds about
  210. Measured on desktop, a vault of 10,000 such entries is about 4.6 MB,
  saves in about 60 ms and decodes in about 120 ms.
- **Send vault** moves files up to 16 MB, about 35,000 typical entries.
- A `.lpsync` file over 32 MiB is skipped by the other devices.
- The desktop vault list was measured with 2,000 entries (a keystroke in
  search about 52 ms) and shows 100 at a time.

Up to 10,000 entries, far more than most people keep, were measured, and only on
the desktop, which still saves and opens them quickly. Larger vaults work but have
not been measured. Each automatic backup is a full copy, so 10 daily and 10 event
backups of a 4.6 MB vault use about 92 MB.

## Compatibility promises

- A version that reads a file can write it back without losing fields.
- A new layout would get a new magic (such as `LPV3`). Older versions reject a
  file whose magic they do not know as damaged, and do not change it. A
  release that starts writing a new layout cannot be rolled back without the
  older app losing access to vaults saved since; [Rolling back](RELEASING.md#rolling-back)
  says how to ship such a change in two releases. `tools/upgrade_check.py rollback`
  checks, before each release, that the previous release still opens what this
  one saves.

## Test vectors

`android/vault/src/test/resources/format_vectors.json` holds one LPV2 and one
LPV1 vault with the bare array, sealed from fixed salts, nonces and data key
with N = 2^14 so tests stay fast; `lpv2-versioned`, the same at N = 2^14 with
the versioned object that 1.37.0 writes; and `lpv2-next`, an LPV2 vault at
N = 2^18 whose plaintext is the versioned object. For each it lists the header fields, the data key, the exact
plaintext and the decoded entries. It also lists unlock cases (the passphrase,
the same passphrase decomposed, the recovery key in mixed case, wrong secrets),
damaged copies (a flipped byte, a cut-off file, N = 2^19), each with its
expected result: `opens`, `wrong_secret` or `damaged`, and `plaintext` cases:
decrypted payloads with the result `opens` (and the names read), `newer` or
`damaged`.

- `tests/test_vault_format.py` decrypts every vector using only scrypt and
  AES-GCM as described here, then checks the desktop reader against every case
  and that the vectors match what the desktop writes today.
- `VaultFormatTest.kt` checks the Android reader against the same cases,
  re-seals the vector and opens it with both secrets, and creates a vault the
  Android way. `VaultFormatTests.swift` does the same for the iPhone.
- `android.vault` beside the vectors is one such Android-made vault. The
  desktop and iPhone tests open it with both secrets.

Regenerate the vectors with `python3 tools/make_format_vectors.py`. To refresh
`android.vault`, run the Android vault tests and copy
`android/vault/build/format/android.vault` into the resources folder.

One message differs: when a wrap opens but the entries do not verify, the desktop
says the contents could not be verified, and the phone apps say the file is
damaged. All of them refuse to open it.
