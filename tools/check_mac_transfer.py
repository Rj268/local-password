"""Call the Mac app's credential exchange library on a real Mac with macOS 26 (used by CI).

    packaging/macos/transfer/build.sh --bundle build
    python3 tools/check_mac_transfer.py build/LocalPasswordTransfer.bundle

Uses only Python's own modules. No other password manager takes part. It checks what can break without one: the library loads,
macOS's delegate calls bring the import token and a set-up link to Python, and a made-up token and a send without
a chosen app are answered as failures instead of crashing or never answering.
"""

from __future__ import annotations

import ctypes
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app_transfer  # noqa: E402
import macos_objc  # noqa: E402


def expect(condition: bool, what: str) -> None:
    if not condition:
        raise SystemExit(f"FAILED: {what}")
    print(f"ok: {what}")


def main(bundle: Path) -> None:
    objc = macos_objc.load("AppKit")
    assert objc is not None, "needs a Mac"
    core = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    core.CFRunLoopRunInMode.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_bool]
    mode = ctypes.c_void_p.in_dll(core, "kCFRunLoopDefaultMode")

    def wait(answers: list, seconds: float = 60) -> None:
        end = time.monotonic() + seconds
        while not answers and time.monotonic() < end:
            core.CFRunLoopRunInMode(mode, 0.1, True)

    transfer = app_transfer.AppTransfer(ctypes.CDLL(str(bundle / "Contents/MacOS/LocalPasswordTransfer")))
    with objc.pool():
        app = objc.send(objc.cls("NSApplication"), "sharedApplication")
        tokens: list[str] = []
        links: list[str] = []
        expect(transfer.listen(tokens.append, lambda: None, links.append), "the library is the application's delegate")
        # GTK does not finish launching, and without that macOS's events never reach the delegate.
        event = [int.from_bytes(code, "big") for code in (b"aevt", b"odoc")]
        handler, context = ctypes.c_void_p(), ctypes.c_void_p()
        services = ctypes.CDLL("/System/Library/Frameworks/CoreServices.framework/CoreServices")
        services.AEGetEventHandler.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p,
                                               ctypes.c_ubyte]
        services.AEGetEventHandler.restype = ctypes.c_int16
        expect(services.AEGetEventHandler(*event, ctypes.byref(handler), ctypes.byref(context), 0) == 0,
               "macOS can hand the app something")
        delegate = objc.send(app, "delegate")
        selector = "application:continueUserActivity:restorationHandler:"
        expect(objc.responds(delegate, selector), "it takes user activities")

        token = str(uuid.uuid4()).upper()
        value = objc.send(objc.send(objc.cls("NSUUID"), "alloc"), "initWithUUIDString:", objc.string(token),
                          argtypes=[ctypes.c_void_p])

        def hand_over(kind: str) -> bool:
            activity = objc.send(objc.send(objc.cls("NSUserActivity"), "alloc"), "initWithActivityType:",
                                 objc.string(kind), argtypes=[ctypes.c_void_p])
            info = objc.send(objc.cls("NSDictionary"), "dictionaryWithObject:forKey:", value,
                             objc.string("ASCredentialImportToken"), argtypes=[ctypes.c_void_p] * 2)
            objc.send(activity, "setUserInfo:", info, restype=None, argtypes=[ctypes.c_void_p])
            handler = objc.block(lambda _value: None, ctypes.c_void_p, b"@")
            return bool(objc.send(delegate, selector, app, activity, handler, restype=ctypes.c_bool,
                                  argtypes=[ctypes.c_void_p] * 3))

        expect(not hand_over("app.localpassword.other") and not tokens, "another activity is left alone")
        expect(hand_over("ASCredentialExchangeActivity") and tokens == [token], "the import token reaches Python")

        link = "otpauth://totp/Example:sam?secret=JBSWY3DPEHPK3PXP&issuer=Example"
        url = objc.send(objc.cls("NSURL"), "URLWithString:", objc.string(link), argtypes=[ctypes.c_void_p])
        urls = objc.send(objc.cls("NSArray"), "arrayWithObject:", url, argtypes=[ctypes.c_void_p])
        objc.send(delegate, "application:openURLs:", app, urls, restype=None, argtypes=[ctypes.c_void_p] * 2)
        expect(links == [link], "a website's set-up link reaches Python")

    answers: list[tuple[int, str]] = []
    transfer.receive(token, lambda *reply: answers.append(reply))
    wait(answers)
    expect(bool(answers) and answers[0][0] != app_transfer.DONE, f"a made-up token is refused: {answers}")

    answers.clear()
    transfer.send({"accounts": []}, lambda *reply: answers.append(reply))
    wait(answers)
    expect(answers == [(app_transfer.FAILED, "export 0")], "nothing is sent without a chosen app")
    transfer.forget()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
