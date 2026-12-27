# Sync over Wi-Fi (design)

Status: built for 1.39.0 on the desktop (Windows, macOS, Linux), Android
and iPhone. This document says how devices that share one
vault keep it in step over the home network, with no sync folder, no sync app and
no internet.

## The problem

Today two ways move a vault between devices:

- **Sync folder.** Automatic, but it needs a folder that another app (iCloud
  Drive, Google Drive, Syncthing) copies between the devices.
- **Wi-Fi transfer.** No folder and no other app, but it is a one-time copy:
  each later change has to be sent again by hand.

Sync over Wi-Fi joins the two: automatic like the sync folder, with no other
app, like Wi-Fi transfer.

## What stays the same

- **Local Password stays offline.** Devices talk only to other devices on the
  same local network. There is no server, no relay, no account and no
  internet address anywhere in the feature. Connections to or from addresses
  outside the private ranges (10/8, 172.16/12, 192.168/16, 169.254/16, IPv6
  link-local and unique-local) are refused.
- **It is off until you turn it on**, on each device.
- **Only devices that already share the vault take part.** They prove it to
  each other with the vault's own key. There is no new code to type and no
  pairing step. **Manage devices** (from 1.39.0) lists the devices whose
  copies this one holds, so one you no longer use can be removed; see
  [VAULT_FORMAT.md](VAULT_FORMAT.md#sync-folder-files).
- **The passphrase is never sent.** Neither is the vault key. Device copies
  travel already encrypted, as in the sync folder, and inside an encrypted
  connection on top.
- **The merge is the one the sync folder already uses**, so conflicts,
  deletions (180 days) and history behave exactly as they do today.

## How it looks

Settings gets one switch, under Sync: **Sync over Wi-Fi**.

> Keeps this vault in step with your other devices on the same Wi-Fi while
> Local Password is open and unlocked. Only devices with this vault can
> connect. Nothing goes through the internet.

The sync status line reports it like folder sync does, for example "Synced
with 2 devices over Wi-Fi, 1 minute ago". A device that has never synced
with anyone says "No other device with this vault found on this Wi-Fi yet."

To add a new device, set it up with **Join** (folder) or **Receive vault**
(Wi-Fi transfer), then turn the switch on there too.

## How it works

### 1. One key for syncing, made from the vault key

When the vault is unlocked, each device works out a sync key:

```
sync_key = HKDF-SHA256(ikm = vault key,
                       salt = SHA-256(vault header and key wraps),
                       info = "LocalPassword Wi-Fi sync v1")
```

The salt is the same envelope prefix that marks a sync-folder file as "sealed
with this key". After a passphrase change, the sync key changes too, just as
the folder files then need **Use the other device's passphrase**. Over Wi-Fi the
other devices take the new passphrase over with **Send vault** and **Receive
vault**.

The private folder only ever keeps copies this vault's key opens. A passphrase
change stops the exchange, seals this device's own copy with the new key, so the
next sync still knows what it last published, and deletes every other copy: the
old passphrase would still open it. The same clean-up runs at each unlock, for
copies that 1.39.0 left there.

The sync key exists only while the vault is unlocked. Locking the vault stops
Wi-Fi sync and wipes the key.

### 2. Finding the other devices

Each device with the switch on announces itself on the local network and
listens for the others. Its announcement holds:

- a random port,
- a fresh 16-byte random value,
- a tag: `HMAC-SHA256(sync_key, "beacon" || random value)`, first 16 bytes.

Only a device with the same vault can check the tag. To anyone else on the
network the announcement is random bytes that change every time, so it does
not tell them which vault it is.

It does not stop someone from following the device from one network to another:

- On Windows, macOS, iOS and Linux it also carries the device's own network
  name, such as `anas-laptop.local`, as every app's Bonjour announcement does.
  Android puts a general or random name there.
- An announcement does not expire. Someone who recorded one can send it again
  on another network, and a device with the same vault answers it. That shows
  that such a device is there and nothing else: the connection ends in step 3,
  before any copy is sent.

Stopping this needs a different announcement, which 1.39.0 would not
understand.

The announcement travels by Bonjour (DNS-SD), service type
`_localpassword._tcp`, with a random instance name and the tag in its TXT
record. Each system's own Bonjour service sends and reads it (decision 1
below). The Wi-Fi transfer broadcast is not used: iOS lets an app send and
hear broadcasts only with an entitlement Apple must approve.

### 3. Connecting: proving the same vault

When two devices find each other, the one whose announced random value sorts
first connects over TCP (device IDs are not announced, so they cannot be used). The handshake follows the Noise pattern `NNpsk0` with X25519,
AES-GCM and SHA-256, using the sync key as the pre-shared key:

1. Each side sends a fresh X25519 public key.
2. Both sides mix the shared X25519 secret and the sync key into the session
   keys, along with every byte sent so far.
3. Each side's first encrypted message proves it holds the sync key. A device
   without the vault cannot produce it, and cannot guess it: the vault key is
   256 random bits, not a code or a passphrase.

A failed handshake closes the connection without sending anything else. The
fresh X25519 keys mean a recording of the traffic cannot be read later, even
by someone who gets the vault key afterwards.

The Python, Kotlin and Swift code (`wifi_sync_protocol.py`,
`WifiSyncProtocol.kt`, `WifiSyncProtocol.swift`) are each checked against the
same test vectors file (`android/vault/src/test/resources/wifi_sync_vectors.json`,
made by `tools/make_wifi_sync_vectors.py`), the way the CPace pairing in Wi-Fi
transfer is today. The file also holds the public `Noise_NNpsk0_25519_AESGCM_SHA256`
vector from the cacophony project, so the handshake is checked against an
implementation that is not ours.

Handshake details: protocol name `Noise_NNpsk0_25519_AESGCM_SHA256`, prologue
`LocalPassword Wi-Fi sync v1`, empty handshake payloads. After the handshake,
data travels in records: one type byte (1 list of copies, 2 copies wanted,
3 one copy, 4 done), a 4-byte big-endian length and the body, cut into Noise
transport messages of at most 65535 bytes, each sent after a 2-byte length.
A list is at most 256 KB and 256 devices; a copy at most 16 MB.

The responder sends nothing after the handshake until the initiator's first
record has arrived and opened, so a recorded first message played back by
someone else gets no answer worth having.

### 4. What the devices exchange: device copies

The exchange reuses the sync folder's files. Each device already knows how to
write its own copy, `local-password-<device id>.lpsync`, sealed with the vault
key, and how to merge everyone's copies.

With Wi-Fi sync on, each device keeps a private folder inside its own app
storage that holds:

- its own latest copy, and
- the latest copy it has seen of every other device.

Once connected, the two devices:

1. send a list of the copies they hold: device ID, when it was written, and
   its SHA-256 (the initiator first, then the responder);
2. ask for every copy that the other side has newer (the responder asks first,
   and the initiator answers with the copies, its own request, and then the
   responder sends what was asked of it). A device never takes its own copy
   from another device: it is the only one that writes it;
3. check each copy they receive: it must open with this vault's key (as
   `same_key_bytes` does today), have the right device ID and be no larger
   than 16 MB. A copy that fails is dropped;
4. run the normal folder merge on the private folder, then write their own
   new copy.

Because devices pass on the copies of other devices, changes travel even
between devices that are never on the network at the same time. A phone and
a laptop that each meet the desktop stay in step through it.

### 5. When it runs

| Device | When it syncs |
| --- | --- |
| Computer | While the app is open and the vault unlocked. Every 30 seconds, and straight after a change. |
| Android | While the app is open in front and unlocked. |
| iPhone | While the app is open in front and unlocked. iOS does not let an app accept network connections in the background. |

None of the apps keeps a key around to sync while locked. That would mean
keeping the vault key outside the vault, for convenience only.

### 6. Together with a sync folder

A device can use both. The merge reads the copies from the sync folder and
from the private Wi-Fi folder, and keeps the newest copy of each device.
Phase 1 ships Wi-Fi sync on its own; using both together is phase 2.

## Security notes

| Risk | What stops it |
| --- | --- |
| A stranger on the same Wi-Fi connects | The handshake needs the sync key; without it the connection closes before any copy is sent. |
| Someone on the network watches | The announcements are random per message; the connection is encrypted with fresh keys; copies are encrypted with the vault key as well. |
| Someone follows a device from one network to another | Not stopped: see step 2, [Finding the other devices](#2-finding-the-other-devices). They learn that the device is there, and nothing from the vault. |
| Guessing, as with a 6-digit code | Nothing to guess: the key is 256 random bits. |
| A device with the vault sends junk or a huge file | Copies must open with the vault key; 16 MB limit; time limits; one connection per device at a time. |
| A lost or old device | Like the sync folder, any device with this vault can sync. Changing the passphrase changes the sync key, so a lost device that never unlocks the new vault cannot take part, and the copies other devices sent are deleted here. The data that device already holds cannot be taken back. |
| The app reaching the internet | Only private and link-local addresses; listening only on local network addresses; a test fails if Wi-Fi sync code names a host or an internet address. |
| Join over Wi-Fi announces a waiting device | The `_lpjoin._tcp` announcement holds only a random name, port and value. The new device only listens. The code is checked with CPace, as in Wi-Fi transfer: it never crosses the network, an impostor offer gets one guess at most, three wrong codes end the offer, and a received vault is kept only once the person's own passphrase opens it. |
| Clocks | Same rule as the folder: each field keeps its newest value, and a password that loses stays in history. A copy dated more than a day ahead is not trusted to win. |

## What changes outside the code

- **PRIVACY.md**, the Android in-app policy and the iPhone privacy text add
  "Sync over Wi-Fi, if you turn it on: devices with your vault connect to each
  other on the local network." `tests/test_privacy_policy.py` is updated with
  them.
- **Android**: no new permission. INTERNET, ACCESS_WIFI_STATE and
  CHANGE_WIFI_MULTICAST_STATE are already there for Wi-Fi transfer.
- **iPhone**: the local network prompt text covers sync too, and, with
  Bonjour, the service types `_localpassword._tcp` and `_lpjoin._tcp` (Join over
  Wi-Fi) are listed in `Info.plist` and in the Mac app.
- **Play Data safety and App Store privacy**: unchanged. Nothing is collected
  and nothing leaves the user's devices.
- **USER_GUIDE.md**, the website's feature list and docs/PARITY.md.

## Phases

1. **Protocol.** Shared vectors for the sync key, beacon tag and handshake;
   the copy exchange with tests in Python, Kotlin and Swift. No UI yet.
2. **Computer.** Settings switch, discovery, listener, status line; two-app
   test over localhost in CI.
3. **Android.** The same, foreground only; emulator test.
4. **iPhone.** The same, foreground only; Network.framework.
5. **Docs and policies**, then release. Then using it together with a sync
   folder.

It is a larger feature than Join: new network code in every app.

## Decisions

1. **How devices find each other: decided, Bonjour through each system's own
   service.** The maintainer chose the most secure option:
   - Android uses `NsdManager` and the iPhone uses Network.framework, both
     built in.
   - The computer app asks the system's own Bonjour service through ctypes
     and D-Bus: `dns_sd` (mDNSResponder) on Mac, `DnsServiceRegister` and
     `DnsServiceBrowse` on Windows 10 and later, Avahi on Linux through Gio's
     D-Bus support, which the app already has with GTK.
   - Why it is the more secure choice: no new third-party code in the app; the
     network packets that announce devices are read by a service the system
     already runs and updates, not by Local Password; and the app opens no
     multicast socket of its own.
   - Cost: three small pieces of platform code, each tested on its own CI
     runner. Where the service is missing (Linux without Avahi), the status
     line says so and Wi-Fi sync cannot find devices; the sync folder and
     Wi-Fi transfer still work.
   - Not chosen: the `zeroconf` Python package (a new dependency that would
     read raw network packets inside the app) and UDP broadcast (the iPhone
     would need Apple's multicast entitlement).
2. **Decided: off by default.** Each device turns it on in Settings.
3. **Decided: devices pass on other devices' copies**, so changes reach
   devices that are never on the network at the same time.
4. **Decided: in 1.39.0**, released together with Touch ID, Windows Hello,
   Join and Safari passkeys as one release.
