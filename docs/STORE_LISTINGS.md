# Store packages and listings

The browser extension is published on the Chrome Web Store and Firefox
Add-ons, the iPhone app in the App Store, and the Android app on Zapstore
([how](RELEASING.md#zapstore)). On Google Play the Android app is in closed
testing, and the Microsoft Store package is waiting for certification. The
project owner uploads to each store from their own developer accounts; each
store then runs its own review. Every listing shows **rj268.dev@proton.me** as
the contact.

| Store | Package | Listing text |
| --- | --- | --- |
| Chrome Web Store (also Brave, Edge) | `dist/extensions/store/local-password-chromium-VERSION.zip` | `extensions/store/listing/` |
| Firefox Add-ons (AMO) | `dist/extensions/store/local-password-firefox-VERSION.zip` | `extensions/store/listing/` |
| Google Play | the signed release AAB from `docs/BUILDING.md` | `android/fastlane/metadata/android/` |
| Microsoft Store | the `LocalPassword-microsoft-store` artifact of the Windows CI job ([packaging/windows/msix](../packaging/windows/msix/README.md)) | [below](#microsoft-store) |
| App Store (iPhone) | uploaded to TestFlight by `.github/workflows/ios-testflight.yml` ([docs/IOS.md](IOS.md#testflight)) | [below](#app-store-iphone) |

Build the extension packages with `python3 extensions/build.py`. The same
sources always produce byte-identical ZIPs. `tests/test_store_packages.py`
checks their contents and the store length limits for every listing text.

Listings are in English and Spanish. From 1.36.0 the apps, the extension and
the command-line generator are in both languages too, and follow the system
language.

## Browser extension

The name and summary come from `extensions/_locales/` (`extName`,
`extDescription`), so each store shows them in the browser's language. Use
`listing/<language>/description.txt` as the long description.

The store assigns a new extension ID when the package is first uploaded, before
review. The Chrome Web Store ID is `dmadlnapjlnlelfkemhlpomgnifffjkl`, in
`CHROMIUM_STORE_IDS` in `browser_setup.py` from 1.36.0, so **Settings → Browser
fill** allows it. The listing is published at
https://chromewebstore.google.com/detail/local-password/dmadlnapjlnlelfkemhlpomgnifffjkl.
The Firefox Add-ons listing is at
https://addons.mozilla.org/firefox/addon/local-password/, and its ID stays
`browser@localpassword.app`. Store ZIPs leave out the development key, so they
do not take the development ID.

### Chrome Web Store privacy tab

- **Single purpose:** fill a login that the user approves in the Local Password
  desktop app into the current page.
- **activeTab:** reads the address of the current tab only when the user clicks
  the toolbar button, to match logins saved for that exact HTTPS origin.
- **scripting:** writes the approved username and password into the current
  page after the user approves them. It does not submit the form.
- **nativeMessaging:** talks to the Local Password desktop app on the same
  computer, which holds the encrypted vault and asks the user to approve.
- **Optional host permissions** (`https://*/*`, `http://localhost/*`, from
  1.38.0): requested only when the user turns on **Use Local Password for passkeys** in the popup, and
  removed when they turn it off. While granted, a content script in each top
  frame wraps `navigator.credentials.create` and `get`, so a site's passkey
  request can be answered by the desktop app after the user approves it there.
  Requests the app does not answer go to the browser's own WebAuthn. The
  scripts read no page content and send nothing over the network.
- **Remote code:** No. All code ships in the package; there is no `eval`,
  remote script or network request.
- **Data usage:** tick **Authentication information** only. The extension
  handles the username and password the user approves, carrying them from the
  desktop app into the page the user chose; it does not store them or send them
  anywhere else, so nothing leaves the computer. Password managers are expected
  to declare this. It reads only the current tab's address, only on a click, and
  keeps no history, so **Web history** stays unticked. Tick all three
  certifications.
- **Test instructions** (Access → Test instructions): reviewers need the desktop
  app 1.36.0 or later. Ask them to install it, add a login with a full HTTPS
  address, choose **Settings → Browser fill → Set up browser fill**, restart
  Chrome, then click the toolbar button on that site and approve the login.
- **Account:** contact email rj268.dev@proton.me (verified), publisher display
  name **Local Password**, non-trader.
- **Homepage:** https://localpassword.org/ (the extension's `homepage_url` too)
- **Privacy policy:** https://github.com/Rj268/local-password/blob/main/PRIVACY.md
- **Category:** Tools. **Support:** rj268.dev@proton.me and https://github.com/Rj268/local-password/issues

### Firefox Add-ons

- The manifest declares `data_collection_permissions: none`.
- From 1.38.0 the manifest also has `optional_host_permissions`, asked for only
  when the user turns on **Use Local Password for passkeys**. Reviewer note: "All-websites access is
  optional and off by default. It is requested only when the user turns on
  "Use Local Password for passkeys", and lets a content script hand a page's WebAuthn passkey request to
  the Local Password desktop app on the same computer through native messaging.
  Nothing is sent over the network."
- **Source code:** the ZIP is the source. Nothing is bundled, minified or
  generated except `manifest.json`, which `extensions/build.py` writes.
- **Categories:** Privacy & Security.
- **Homepage:** https://localpassword.org/
- **Contributions URL:** https://paypal.me/rjsamuelii
- **Platforms:** desktop Firefox only. The extension needs the desktop app,
  which does not run on Android. The package needs Firefox 140 or later
  because of `data_collection_permissions`.
- `npx addons-linter dist/extensions/store/local-password-firefox-VERSION.zip`
  reports no errors and one warning, which is about Firefox for Android
  (`KEY_FIREFOX_ANDROID_UNSUPPORTED_BY_MIN_VERSION`). Leaving Android unticked
  on upload is the answer to it.

### Screenshots

`extensions/store/screenshots/` holds three 1280 × 800 screenshots for both
stores: the popup on a sign-in page, the desktop app asking which login to
fill, and the filled form, not submitted. They come from a real fill in
Chromium 159 on Linux with the 1.40.0 desktop app, on a demo page served from
this computer (`accounts.example.test`) and a vault with synthetic entries
only. A script pressed the buttons, so that copy of the extension was allowed
to reach the demo page without a toolbar click.

## Microsoft Store

Submission 1 (version 1.37.0) went to certification on 10 December 2026 with
**Private audience** visibility and was approved, so it has no public page.
Submission 2 first went in with 1.38.0 and was refused on 22 December 2026. It was
sent again on 23 December 2026 with 1.39.0, the narrower package below and
**Public** visibility, and was refused again on 31 December 2026 (policy 10.6.3), with
six questions that [STORE_VIRTUALIZATION.md](STORE_VIRTUALIZATION.md) answers. It was
sent a third time on 1 January 2027 with 1.40.2, the first version with the texts and
tests the answers name, and is in certification. The name **LocalPassword** is reserved
(Store ID `9PNZ4D9WFZRQ`).
[packaging/windows/msix/README.md](../packaging/windows/msix/README.md) has the
upload steps.

- **Pricing:** choose **Free** from the Retail price list; a typed `0` is
  rejected. No in-app purchases. The Support links in the app are voluntary
  donations that give nothing in return, which Store policy 10.8.2 allows
  through a third-party payment page (PayPal).
- **Category:** Security (or Utilities & tools).
- **Privacy policy:** Yes, `https://github.com/Rj268/local-password/blob/main/PRIVACY.md`
- **Website:** `https://localpassword.org`
- **Support contact:** rj268.dev@proton.me. Leave phone and address empty; they
  are shown publicly.
- **Product declarations:** untick automatic OneDrive backups (the vault is not
  in the app's data folder) and recording/broadcasting clips.
- **Age ratings:** All Other App Types. No violence, user content, purchases,
  location sharing, ads or unrestricted web access; the app reaches the
  internet only for the optional breach and update checks.
- **Packages:** Windows 11 Desktop only, from 1.39.0 (see
  [STORE_VIRTUALIZATION.md](STORE_VIRTUALIZATION.md)). Remove any older package
  from the submission: it still asks for the wider access that was refused.
- **Screenshots:** PNG only, at least one desktop screenshot of 1366×768 or
  larger per language. Submission 1 used five per language (Dashboard, Vault
  with one login open, Create with characters, Create with words, Settings) at
  1440×900, made with sample logins. From 1.39.0 the five are Vault with one
  login open, Create with characters, Create with words, Checkup and Settings,
  at 2400×1500. Store logos: 9:16 poster art and 1:1 box
  art made from `packaging/branding/app-icon.png` on the site's green.
- **Supplemental fields:** short description, keywords, copyright and license
  terms below; leave short title and voice title empty (Xbox only).

### Restricted capabilities

Partner Center asks why the package needs each one, in boxes of at most 500
characters. Paste:

**runFullTrust**

```
Local Password is a classic Win32 desktop app (Python and GTK 3, built with PyInstaller), not a UWP app, so it runs full trust like other desktop programs. It writes its encrypted vault with normal file APIs and starts a small helper (LocalPasswordBrowser.exe) that browsers launch via native messaging for the optional browser extension. No admin rights or system-wide changes.
```

**unvirtualizedResources**

```
New since the denial: the submitted 1.39.0 manifest, answers to all 6 questions, uninstall notice in the app, and automated tests of uninstall, reinstall, browser fill and Remove. Covers 2 folders in %LOCALAPPDATA% (local-password, LocalPasswordBrowser) and our own HKCU key for 5 browsers. Without it, uninstalling deletes the user's only vault with its backups, and browsers can't find the helper. All answers: https://github.com/Rj268/local-password/blob/main/docs/STORE_VIRTUALIZATION.md
```

Submission 2 was refused on 22 and 31 December 2026 (policy 10.6.3).
[STORE_VIRTUALIZATION.md](STORE_VIRTUALIZATION.md) answers each of the reviewer's
questions; it must be on `main`, with the test results filled in, before the package is
submitted, since the text links to it.

### Additional testing information

Testers see this; customers do not. It repeats the reviewer's questions with short
answers, so nobody has to open the link.

```
REPLY TO 10.6.3 (unvirtualizedResources), full answers and test results:
https://github.com/Rj268/local-password/blob/main/docs/STORE_VIRTUALIZATION.md
1 Manifest: the 1.39.0 AppxManifest.xml is linked there. MinVersion 10.0.22000.0; excluded: %LOCALAPPDATA%\local-password, %LOCALAPPDATA%\LocalPasswordBrowser and HKCU\Software\X\NativeMessagingHosts\app.localpassword.browser (X = Google\Chrome, Chromium, BraveSoftware\Brave-Browser, Microsoft\Edge, Mozilla). No desktop6 opt-out.
2 Virtualized storage: Windows would delete the vault and its automatic backups together. No account or server has a copy, and an export exists only if the user made one.
3 After uninstall: entries hold no secrets and name an alias Windows removes, so browsers start nothing. Settings > Browser fill > Remove deletes them; Windows may make the keys again, empty.
4 Only our published extension IDs may start the helper. The app asks for approval of every login.
5 The app, Store description and privacy policy say uninstalling keeps the vault and backups. Delete vault erases the vault and all automatic backups; files the user exported or synced stay.
6 Tests: uninstall and reinstall, browser fill and Remove, results linked there.

TO TEST
No account; works offline. Create a vault with any passphrase and confirm the recovery key. Create > Save to Vault adds a login. Uninstall, reinstall: the same passphrase opens it.
Browser fill (optional): install the free Local Password extension, choose Settings > Browser fill > Set up browser fill, restart the browser, open an https page whose address a login has, click the extension and approve in the app. Then choose Remove.
Delete vault is at the bottom of Settings.
Optional network use, off by default: breach check (5 characters of a SHA-1 hash to api.pwnedpasswords.com), Wi-Fi transfer and sync.
```

### Short description, keywords, copyright

- **Short description (English):** An offline password manager and password
  generator. Your logins stay in an encrypted vault on your own computer: no
  account, no server, no tracking. Free and open source.
- **Short description (Spanish):** Gestor y generador de contraseñas sin
  conexión. Tus inicios de sesión quedan en una bóveda cifrada en tu propio
  equipo: sin cuenta, sin servidor y sin rastreo. Gratis y de código abierto.
- **Keywords:** at most 7, and 21 words across all of them.
- **Copyright:** Copyright (c) 2026 Ronnie Samuel
- **Additional license terms:** Local Password is free and open-source software
  under the MIT License:
  https://github.com/Rj268/local-password/blob/main/LICENSE

### Description (English)

```
Local Password generates strong passwords and word passphrases and keeps your logins in an encrypted vault on this computer. There is no account, no server and no tracking.

• Character passwords and word passphrases, with length and exclusions you choose
• An encrypted vault (scrypt and AES-256-GCM) that you unlock with your passphrase or a recovery key
• Search, categories, favourites, two-factor codes and archived logins
• Password health: weak and reused passwords, and an optional breach check that sends only five characters of a hash
• Fill logins in Chrome, Edge, Brave and Firefox with the free browser extension, after you approve each one in the app
• Passkeys in the same browsers, kept in your vault and approved in the app each time
• Encrypted backups, and sync with your phones and other computers over your own Wi-Fi or a folder you choose
• English and Spanish

Uninstalling keeps your encrypted vault and its automatic backups on this computer, so your passwords do not go with the app. To erase them, choose Settings > Danger zone > Delete vault before you uninstall.

Local Password is free and open source under the MIT License. The source code, the privacy policy and the security notes are at https://localpassword.org.
```

### Description (Spanish)

```
Local Password genera contraseñas seguras y frases de contraseña, y guarda tus inicios de sesión en una bóveda cifrada en este equipo. Sin cuenta, sin servidor y sin rastreo.

• Contraseñas de caracteres y frases de palabras, con la longitud y las exclusiones que elijas
• Una bóveda cifrada (scrypt y AES-256-GCM) que abres con tu frase de contraseña o una clave de recuperación
• Búsqueda, categorías, favoritos, códigos de dos pasos e inicios de sesión archivados
• Salud de las contraseñas: débiles y repetidas, y una comprobación opcional de filtraciones que solo envía cinco caracteres de un hash
• Rellena inicios de sesión en Chrome, Edge, Brave y Firefox con la extensión gratuita, después de aprobar cada uno en la app
• Llaves de acceso en los mismos navegadores, guardadas en tu bóveda y aprobadas en la app cada vez
• Copias de seguridad cifradas y sincronización con tus teléfonos y otros equipos por tu propia red Wi-Fi o una carpeta que elijas
• Español e inglés

Al desinstalar la app, tu bóveda cifrada y sus copias de seguridad automáticas se quedan en este equipo, así que tus contraseñas no se van con la app. Para borrarlas, elige Ajustes > Zona de peligro > Eliminar bóveda antes de desinstalar.

Local Password es gratis y de código abierto con licencia MIT. El código fuente, la política de privacidad y las notas de seguridad están en https://localpassword.org/es/.
```

## App Store (iPhone)

Version 1.40.0 has been in the App Store since 29 December 2026:
<https://apps.apple.com/app/id6846853502>. 1.40.1 changes only the Android app and 1.40.2
only the computer apps, so neither need be submitted here. If one is, the texts below
still fit: they are 1.40.0's.
Recheck them against [docs/IOS.md](IOS.md) before each submission. `tests/test_store_packages.py`
checks the App Store length limits, and that **What's New** is about the app's version.

- **Name:** Local Password: Offline Vault ("Local Password" was taken). The Home Screen
  name stays Local Password. **SKU:** localpassword-ios. **Bundle ID:** app.localpassword.
- **Category:** Productivity (secondary: Utilities)
- **Price:** Free. No in-app purchases.
- **Support URL and Marketing URL:** https://localpassword.org/ (English),
  https://localpassword.org/es/ (Spanish).
- **Other phone systems:** App Review Guideline 2.3.10 does not allow naming them in the
  listing, so the descriptions say "your other phones and computers".
- **Privacy policy URL:** https://github.com/Rj268/local-password/blob/main/PRIVACY.md
- **Copyright:** 2026 Ronnie Samuel
- **Age rating:** answer "None" to every content question; the app has no web browsing of its
  own and no user-generated content shared with others.
- **App Privacy:** **Data Not Collected.** The vault stays on the device. The breach check
  the user starts sends a 5-character SHA-1 prefix that Have I Been Pwned answers at once;
  nothing is kept for the developer, so under Apple's definition nothing is collected.
  The privacy manifests say the same ([docs/IOS.md](IOS.md#privacy-manifest)).
- **Sign-in for App Review:** none needed; the reviewer creates a vault on first launch.
- **Review notes:** "Local Password is an offline password manager. Create a vault with any
  passphrase of 12 or more characters on first launch; the app shows a recovery key once. To
  try AutoFill, turn on Local Password in Settings → General → AutoFill & Passwords. The app
  uses the network only to sync or send the encrypted vault between the user's own devices on
  the same Wi-Fi (off until turned on) and for an optional breach check the user starts."

### Subtitle, promotional text and keywords

| | English | Spanish |
| --- | --- | --- |
| Subtitle (30) | Offline vault. No account. | Bóveda sin conexión ni cuenta |
| Promotional text (170) | Your logins in an encrypted vault on your iPhone. No account, no server, no ads. Fill passwords, two-step codes and passkeys with AutoFill. | Tus inicios de sesión en una bóveda cifrada en tu iPhone. Sin cuenta, sin servidor y sin anuncios. Rellena contraseñas, códigos y llaves de acceso con Autorrelleno. |
| Keywords (100) | password manager,passkeys,offline,vault,generator,passphrase,2FA,autofill,open source,private | gestor de contraseñas,llaves de acceso,sin conexión,bóveda,generador,2FA,autorrelleno,privado |

### App Store description (English)

```
Local Password keeps your logins in an encrypted vault on your iPhone. There is no account to create, no Local Password server, and no ads, analytics or tracking. The app is in English and Spanish and follows your iPhone's language.

WHAT IT DOES
• Generate strong passwords or word passphrases, with the length and characters you choose.
• Save logins with a username, website, notes and category.
• Two-factor codes: scan a website's QR code and see all your current codes in one place. Bring in your codes from Google Authenticator at once.
• AutoFill passwords, two-step codes and passkeys in Safari and other apps. You unlock with Face ID or your passphrase before anything is filled.
• Save new passkeys and sign in with them, kept in your encrypted vault.
• Save recovery words, such as a wallet seed phrase. They are never offered in AutoFill.
• Search, favorites, categories, archived logins and password history.
• Security checkup: weak, reused and older passwords, worked out on the iPhone.
• Optional breach check: when you start it, the app asks Have I Been Pwned whether your passwords appear in known leaks. Only the first five characters of each password's SHA-1 hash are sent, never the password.
• Copied passwords expire from the clipboard after a delay you choose.
• Import a CSV export from another password manager, with a report of what was added, renamed or skipped, and export to CSV.
• With iOS 26 or later, move logins and passkeys to and from apps such as Apple Passwords, with no file.
• Automatic encrypted backups, daily and before each import, with Restore.

USE IT ON MORE THAN ONE DEVICE
• Sync over Wi-Fi: devices that share your vault keep it in step on your own Wi-Fi. Nothing goes through the internet. Off until you turn it on.
• Join my other devices: a new device gets your vault over Wi-Fi with a 6-digit code.
• Sync folder: choose a folder in iCloud Drive or another Files location that your devices share. Each device writes its own encrypted file there and merges the others'. Your passphrase is never written to the folder.
• Wi-Fi transfer: send the encrypted vault to another device on the same network, checked with a pairing code.
• Works with the Local Password apps for your other phones and computers, which open the same vault.

YOUR RECOVERY KEY
When you create the vault, you get a recovery key, shown once. Either the passphrase or the recovery key opens the vault. If you lose both, nobody can recover your passwords, including the developer.

PRIVACY
• Your passwords are not sent to the developer or anyone else.
• The app uses the network only to sync or send the encrypted vault between your own devices on the same Wi-Fi, and for the breach check you start yourself.
• Open source under the MIT License: https://github.com/Rj268/local-password
• No independent security audit has been published yet.
```

### App Store description (Spanish)

```
Local Password guarda tus inicios de sesión en una bóveda cifrada en tu iPhone. No hay cuenta que crear, no hay servidor de Local Password y no hay anuncios, analíticas ni rastreo. La app está en inglés y en español y sigue el idioma de tu iPhone.

QUÉ HACE
• Genera contraseñas seguras o frases de contraseña con palabras, con la longitud y los caracteres que elijas.
• Guarda inicios de sesión con usuario, sitio web, notas y categoría.
• Códigos de dos pasos: escanea el código QR de un sitio web y ve todos tus códigos actuales en un solo lugar. Trae a la vez tus códigos de Google Authenticator.
• Rellena contraseñas, códigos de dos pasos y llaves de acceso con Autorrelleno en Safari y otras apps. Desbloqueas con Face ID o tu frase de contraseña antes de que se rellene nada.
• Guarda nuevas llaves de acceso e inicia sesión con ellas, dentro de tu bóveda cifrada.
• Guarda palabras de recuperación, como la frase semilla de una cartera. Nunca se ofrecen en Autorrelleno.
• Búsqueda, favoritos, categorías, inicios de sesión archivados e historial de contraseñas.
• Revisión de seguridad: contraseñas débiles, repetidas y antiguas, calculadas en el iPhone.
• Comprobación de filtraciones opcional: cuando la inicias, la app pregunta a Have I Been Pwned si tus contraseñas aparecen en filtraciones conocidas. Solo se envían los cinco primeros caracteres del hash SHA-1 de cada contraseña, nunca la contraseña.
• Las contraseñas copiadas caducan del portapapeles tras el tiempo que elijas.
• Importa un CSV exportado de otro gestor de contraseñas, con un informe de lo añadido, renombrado u omitido, y exporta a CSV.
• Con iOS 26 o posterior, mueve inicios de sesión y llaves de acceso desde y hacia apps como Contraseñas de Apple, sin archivos.
• Copias de seguridad cifradas automáticas, a diario y antes de cada importación, con Restaurar.

ÚSALA EN MÁS DE UN DISPOSITIVO
• Sincronizar por Wi-Fi: los dispositivos que comparten tu bóveda la mantienen al día en tu propia red Wi-Fi. Nada pasa por internet. Desactivado hasta que lo actives.
• Unirme a mis otros dispositivos: un dispositivo nuevo recibe tu bóveda por Wi-Fi con un código de 6 dígitos.
• Carpeta de sincronización: elige una carpeta en iCloud Drive u otra ubicación de Archivos que compartan tus dispositivos. Cada dispositivo escribe ahí su propio archivo cifrado y combina los de los demás. Tu frase de contraseña nunca se escribe en la carpeta.
• Transferencia por Wi-Fi: envía la bóveda cifrada a otro dispositivo de la misma red, comprobada con un código de emparejamiento.
• Funciona con las apps de Local Password para tus otros teléfonos y computadoras, que abren la misma bóveda.

TU CLAVE DE RECUPERACIÓN
Al crear la bóveda recibes una clave de recuperación, que se muestra una sola vez. La frase de contraseña o la clave de recuperación abren la bóveda. Si pierdes las dos, nadie puede recuperar tus contraseñas, ni siquiera el desarrollador.

PRIVACIDAD
• Tus contraseñas no se envían al desarrollador ni a nadie más.
• La app usa la red solo para sincronizar o enviar la bóveda cifrada entre tus propios dispositivos en la misma red Wi-Fi, y para la comprobación de filtraciones que inicias tú.
• Código abierto con licencia MIT: https://github.com/Rj268/local-password
• Todavía no se ha publicado ninguna auditoría de seguridad independiente.
```

### What's New in 1.40.2 (English)

App Store Connect asks for this text with every new version.

```
Local Password can now be your authenticator app.

• Codes shows every two-factor code in your vault, with the seconds it has left. Tap one to copy it.
• Scan a website's QR code with the camera, open a picture of it, or type the setup key.
• Bring in all your codes from Google Authenticator at once.
• When a website has a link that sets up codes in an app, you can open it in Local Password.

Also in this version:
• Changing the passphrase can no longer lose your logins when the app locks at that moment.
• Sync no longer brings back a password that another device had just replaced. Update all your devices, because an older version can still do this.
• AutoFill shows the website each login is saved for, and warns you above the logins of other sites.
• The app switcher no longer shows an open sheet, such as the login you are editing.
• The strength check knows many more common passwords, names, places and words.

A login can now hold only a code. Once your vault has one, version 1.39.0 and earlier can't open it, so update your other devices first.
```

### What's New in 1.40.2 (Spanish)

```
Ahora Local Password puede ser tu app de códigos.

• Códigos muestra todos los códigos de dos pasos de tu bóveda, con los segundos que les quedan. Toca uno para copiarlo.
• Escanea el código QR de un sitio web con la cámara, abre una imagen o escribe la clave de configuración.
• Trae a la vez todos tus códigos de Google Authenticator.
• Cuando un sitio web tiene un enlace para configurar códigos en una app, puedes abrirlo en Local Password.

También en esta versión:
• Cambiar la frase de contraseña ya no puede hacer que pierdas tus inicios de sesión si la app se bloquea en ese momento.
• La sincronización ya no trae de vuelta una contraseña que otro dispositivo acababa de cambiar. Actualiza todos tus dispositivos, porque una versión anterior todavía puede hacerlo.
• Autorrelleno muestra el sitio web de cada inicio de sesión y te avisa encima de los que son de otros sitios.
• El selector de apps ya no muestra una hoja abierta, como el inicio de sesión que estás editando.
• La comprobación de fuerza conoce muchas más contraseñas comunes, nombres, lugares y palabras.

Ahora un inicio de sesión puede tener solo un código. Cuando tu bóveda tiene uno, la versión 1.39.0 y las anteriores no pueden abrirla, así que actualiza antes tus otros dispositivos.
```

### Screenshots

App Store Connect's version page asks for the "iPhone with Dynamic Island (medium display)"
set, 1206 × 2622, and scales it for other iPhones. The app is iPhone-only, so no iPad or Watch
set is needed. To take them, run the **iPhone store screenshots** workflow (Actions →
iPhone store screenshots → Run workflow). It starts a 6.3-inch iPhone Pro Simulator and runs
`StoreScreenshotsTests`, which creates a vault of made-up logins and captures the list of
logins, one login, Create, Checkup, Settings and the locked vault, in that order. Its
`iphone-store-screenshots` artifact holds 24-bit PNGs without alpha, in `en` and `es`.
Look through them before uploading.

## Google Play

`android/fastlane/metadata/android/` uses the fastlane `supply` layout. It
contains the title, short and full descriptions for `en-US` and `es-419`, the
512 × 512 icon, a 1024 × 500 feature graphic for each language, and six
screenshots per language for phones (1080 × 1920, `phoneScreenshots`), 7-inch
tablets (1200 × 1920, `sevenInchScreenshots`) and 10-inch tablets (1600 × 2560,
`tenInchScreenshots`). Add `changelogs/VERSION_CODE.txt` (500 characters at
most) for each release, and delete the notes of releases that are no longer on
Play: an upload reads only the ones of its own version code.

The app blocks screenshots (`FLAG_SECURE`). To redo the screenshots, run the
**Store screenshots** workflow (Actions → Store screenshots → Run workflow).
It starts an emulator at each size and runs `StoreScreenshotsDeviceTest`, which
opens the isolated `reviewtest` debug install with a vault of made-up logins,
clears the flag on that test's own window only, and captures the generator,
the locked vault, Checkup, the list of logins, one login and
Settings in English and Spanish. Its three `store-screenshots-*` artifacts
hold 24-bit PNGs without alpha, as Play asks, and unzip into this folder's
layout. Three more `dark-screenshots-*` artifacts show the list and one login in
dark mode, for checking only. The phone size stays within Play's 2:1 limit.
The app itself is unchanged, and release builds still block screenshots.

To redo the feature graphic after a text change:

```bash
google-chrome --headless=new --hide-scrollbars --window-size=1024,500 \
  --screenshot=featureGraphic.png "file://$PWD/tools/feature_graphic.html?lang=en"
```

Use `?lang=es` for `es-419`. Save the result as a 24-bit PNG without alpha;
`tests/test_store_packages.py` checks the sizes and format of every store
image.

### Store settings

- **Website:** https://localpassword.org/. **Email:** rj268.dev@proton.me. **Privacy policy:**
  https://github.com/Rj268/local-password/blob/main/PRIVACY.md
- The content rating, target audience and other App content declarations are done, and the
  developer account is declared as not a trader. The app targets API 36.
- **Tell a friend** in Settings → About copies the website address; it is not a
  store-rating prompt and adds no Google library.

### Data safety answers

These are the answers in Play Console (**Monitor and improve → Policy and
programs → App content → Data safety**), as submitted in December 2026 for
1.36.0:

- **Collects or shares required user data types:** Yes. **Encrypted in
  transit:** Yes. **Account creation:** the app does not allow users to create
  an account, and users cannot log in with accounts created outside it.
  **Data deletion request:** No; nothing is stored.
- **Data types:** only **Personal info → Other info**: the breach check the user
  starts with **Check breaches** sends a 5-character prefix of each password's
  SHA-1 hash to Have I Been Pwned (k-anonymity), never a password or vault
  data. Play counts anything sent off the device as collected, even to a third
  party, so it is declared: **collected**, **not shared** (the user starts it),
  **processed ephemerally**, **optional** (users can choose), purpose **App
  functionality** only.
- **Store listing result:** ephemeral data is not shown, so the listing reads
  "No data collection declared" and "No data shared with third parties".
- **Vault contents** stay on the device unless the user moves the encrypted
  file: by backup, Wi-Fi transfer or Sync over Wi-Fi to their own devices, or a
  sync folder they choose. None of these go to the developer or a third party.
- **Internet permission:** used for Wi-Fi transfer and Sync over Wi-Fi between
  the user's own devices, and for the breach check above. If any of these
  changes, or a new permission or network request is added, update this form
  before the release ships ([docs/RELEASING.md](RELEASING.md)).
- **1.38.0 passkeys** add no network request and no new data type: they are
  answered on the device through Android's Credential Manager, and the private
  keys stay in the vault, so the answers above are unchanged.
- **1.39.0 moving logins to another password manager** (Android's credential
  transfer, with the Google Play services libraries) adds no permission and no
  network request. Logins go from one app to the other on the phone, only when
  the user starts it in one app and unlocks Local Password to approve it. Play's
  definitions do not count a transfer the user starts to an app they choose as
  sharing, so the answers above stay the same; recheck them if Play's wording
  changes.
- **1.40.0 camera** (scanning a website's QR code): the app asks for the camera only
  when the user chooses **Scan a QR code**. Pictures are read on the phone and never
  saved or sent, so nothing is collected and the answers above stay the same.
- **Autofill:** Android passes form details to the app on the device; the chosen
  login goes only to that form.
- **1.40.0 app lookups:** the manifest lets the app see other apps that have an icon
  (a `<queries>` entry for the launcher intent, not the `QUERY_ALL_PACKAGES`
  permission). Autofill looks up only the app that asks for a login, to show its
  name and check who signed it. Nothing is sent, so the answers above stay the same.
- **Ads:** none. **Account required:** no, so reviewers need no login details.
- **In-app purchases:** none. The app and this listing have no donation
  link, because Play's payments policy allows outside payment links only in
  narrow cases. Donations are asked for on the website and in the README; see
  `docs/SUSTAINABILITY.md`.

### Closed testing

New personal developer accounts must run a closed test before Play allows a
production release. When this was written, the rule for accounts created
after November 2023 was at least 12 testers opted in for the last 14 days in
a row; the Play Console dashboard shows the requirement for your account.
The days count only while enough testers stay opted in, so recruit a few
more than the minimum.

1. Get the app bundle: the **Draft release** run for the tag has an artifact
   `LocalPassword-android`; upload `bundle/release/app-release.aab` from it.
   It is signed with the Play upload key (certificate SHA-256 `5842131a…bf73ce`),
   whose secrets are in the `android-release` environment since December 2026.
   Google re-signs what it delivers with the Play app signing key
   (`c6a65e2d…e13b56`), so Play installs and GitHub or Zapstore installs
   cannot update each other ([SECURITY.md](../SECURITY.md#checking-a-download)).
2. **Test and release → Testing → Closed testing**: create a track (or use
   **Alpha**), then under **Testers** add an email list or a Google Group.
3. **Create new release** on that track, upload the bundle, and paste
   `changelogs/VERSION_CODE.txt` for each language as the release notes.
4. Review and roll out to the track, then copy the track's opt-in link from
   **Testers** and send it with the invite below.
   The Draft release workflow does steps 1 and 3 for every new tag, on the
   `alpha` track or the one named in the `PLAY_TRACK` variable, while the
   `PLAY_SERVICE_ACCOUNT_JSON` secret is set
   ([docs/RELEASING.md](RELEASING.md#google-play-uploads-once)).
5. Keep a note of feedback and what you changed because of it: the
   production access form asks how testers were recruited, how they used the
   app, and what feedback led to changes.

Invite (English):

> I'm testing Local Password, a free password manager that keeps your logins
> in an encrypted vault on your phone, with no account and no ads. Google
> needs testers to stay in the test for 14 days before it can go public.
> Join with your Google account here: OPT-IN LINK, then install it from the
> Play Store. Please keep it installed for the 14 days and try it a few
> times: create a vault, save or import a few logins (test logins are fine),
> fill one with Autofill, and lock and unlock it. Tell me anything that is
> confusing or broken.

Invitación (español):

> Estoy probando Local Password, un gestor de contraseñas gratuito que guarda
> tus inicios de sesión en una bóveda cifrada en tu teléfono, sin cuenta y
> sin anuncios. Google pide que los probadores sigan en la prueba 14 días
> antes de publicarla. Únete con tu cuenta de Google aquí: ENLACE, y luego
> instálala desde Play Store. Mantenla instalada esos 14 días y úsala
> algunas veces: crea una bóveda, guarda o importa algunos inicios de sesión
> (pueden ser de prueba), rellena uno con Autocompletar, y bloquéala y
> desbloquéala. Cuéntame lo que sea confuso o no funcione. La app está en
> español y sigue el idioma de tu teléfono.
