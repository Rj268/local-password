# Linux AppImage

`LocalPassword-VERSION-x86_64.AppImage` is one file that runs on most 64-bit Linux
distributions without installing anything. Python, GTK, its themes and icons, and
the app's Python packages are inside it. It uses only the system's C library
(glibc), the X11 client library (libxcb) and the Wayland client libraries, which
every desktop has.

## Which systems it runs on

It is built on Ubuntu 22.04, so it needs **glibc 2.35 or newer** on an x86_64 PC:
Ubuntu 22.04 and later, Debian 12 and later, Fedora 36 and later, Linux Mint 21 and
later, Arch, Manjaro and openSUSE Tumbleweed. Every CI build starts it on Debian 12,
the newest Fedora, Arch and openSUSE Tumbleweed, as well as on Ubuntu 22.04 where it
was built. It does not run on RHEL, Rocky or AlmaLinux 9 (glibc 2.34), and there is no
ARM build. On Debian or Ubuntu, the `.deb` package is still the better choice: APT
keeps it updated with the system's GTK.

## Running it

```bash
chmod +x LocalPassword-VERSION-x86_64.AppImage
./LocalPassword-VERSION-x86_64.AppImage
```

Most file managers can also mark it executable (**Properties → Permissions**) and
open it with a double-click. If it says FUSE is missing, install `libfuse2`
(Ubuntu, Debian) or `fuse-libs` (Fedora), or run it with
`APPIMAGE_EXTRACT_AND_RUN=1`. To add it to the application menu, use your
distribution's AppImage integration tool, such as Gear Lever or AppImageLauncher.

The vault, backups and settings are in the same folder as with the `.deb`
(`~/.local/share/local-password`), so you can switch between the two. **Settings → Browser fill → Set up browser fill** works too: it
writes a small launcher at `~/.local/share/local-password/local-password-browser-host`
that starts the AppImage as the browser fill helper. If you move or rename the
AppImage, open it once and set up browser fill again.

The AppImage is not updated automatically. **Settings → Check for updates** tells you
when a new version is out; download it and replace the old file.

## Building it

On x86_64 Ubuntu 22.04 (or a newer Ubuntu, which raises the glibc it needs):

```bash
sudo apt install python3-venv python3-gi python3-gi-cairo gir1.2-gtk-3.0 squashfs-tools xvfb
python3 -m venv --system-site-packages .venv-appimage
.venv-appimage/bin/python -m pip install --require-hashes -r packaging/appimage/build-requirements.txt
PYTHON=.venv-appimage/bin/python bash packaging/appimage/build.sh
```

`build.sh`:

1. Downloads the AppImage runtime (the small program at the front of the file that
   mounts the image) from the AppImage project's `type2-runtime` release, pinned by
   SHA-256. No other downloaded program runs.
2. Bundles the app with PyInstaller (`LocalPassword.spec`), using Ubuntu's PyGObject
   and GTK. `main.py` starts the app, the browser fill helper (`--browser-host`) or
   the self-test; `runtime.py` keeps the bundle's library paths out of programs the
   app starts, such as your web browser or `xclip`.
3. Writes `THIRD_PARTY_NOTICES.txt` inside the bundle with the licences of Python,
   the Python packages, and the Ubuntu package each bundled library came from.
4. Packs the AppDir with `mksquashfs` and joins it to the runtime.
5. Starts the finished AppImage with an empty home directory and a minimal
   environment, runs its self-test (GTK, fonts, generation, an encrypted vault,
   the pages) and checks that the browser fill helper inside it answers.

The output is `dist/appimage/` with the AppImage, `SHA256SUMS.txt` and
`smoke-test.json`. The **Build Linux AppImage** workflow does the same on every
change to these files and on every tag, signs an attestation of the AppImage, and
starts it on the other distributions.

The Python packages are pinned by hash in `build-requirements.txt`; Dependabot
proposes updates weekly. To change a version by hand, edit its line and run
`python3 tools/lock_build_requirements.py appimage`. pycparser stays below 3.12,
which needs a newer Python than Ubuntu 22.04's 3.10.
