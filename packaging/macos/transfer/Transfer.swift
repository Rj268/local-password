import AppKit
import AuthenticationServices
import LocalAuthentication

// The Mac app's side of Apple's credential exchange (macOS 26): moving logins and passkeys to and
// from other password managers on this Mac. Apple offers it to Swift only, so the Python app loads
// this small library (app_transfer.py) and calls the C functions below, all on the main thread.
// It keeps no data: Python reads and writes the exchange format's JSON, and AppleCredentialExchange,
// the iPhone app's own code, turns that into Apple's types and back. Nothing here uses the network.
// See docs/CREDENTIAL_EXCHANGE.md.
//
// The C functions are public: Swift hides any other one from the library's users, @_cdecl or not.

/// Gets the import token macOS hands over when another app sends its logins here.
public typealias TokenHandler = @convention(c) (UnsafePointer<CChar>?) -> Void
/// Runs before macOS ends the app (Quit in the Dock, logging out).
public typealias QuitHandler = @convention(c) () -> Void
/// Gets one of the codes below, with the JSON of an import, or "domain code" of a failure.
public typealias ReplyHandler = @convention(c) (Int32, UnsafePointer<UInt8>?, Int) -> Void

private let done: Int32 = 0
private let cancelled: Int32 = 1
private let failed: Int32 = 2

/// macOS gives the token to the application's delegate. GTK sets none, so this is it.
@MainActor
final class LocalPasswordTransferDelegate: NSObject, NSApplicationDelegate {
    let onToken: TokenHandler
    let onQuit: QuitHandler
    let onLink: TokenHandler

    init(onToken: @escaping TokenHandler, onQuit: @escaping QuitHandler, onLink: @escaping TokenHandler) {
        self.onToken = onToken
        self.onQuit = onQuit
        self.onLink = onLink
    }

    /// A website's set-up link for two-factor sign-in, opened with this app ("Set Up Codes In").
    func application(_ application: NSApplication, open urls: [URL]) {
        for url in urls { url.absoluteString.withCString { onLink($0) } }
    }

    /// NSApplication ends the process itself, so what closing the window does has to happen first.
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        onQuit()
        return .terminateNow
    }

    func application(
        _ application: NSApplication, continue userActivity: NSUserActivity,
        restorationHandler: @escaping ([any NSUserActivityRestoring]) -> Void
    ) -> Bool {
        guard userActivity.activityType == ASCredentialExchangeActivity else { return false }
        let value = userActivity.userInfo?[ASCredentialImportToken]
        guard let token = (value as? UUID) ?? (value as? String).flatMap(UUID.init(uuidString:)) else { return false }
        token.uuidString.withCString { onToken($0) }
        return true
    }
}

@MainActor
enum Transfer {
    /// NSApplication does not keep its delegate, so it is kept here.
    static var delegate: LocalPasswordTransferDelegate?
    /// Between choosing the app and sending: the sheet's manager.
    static var export: ASCredentialExportManager?

    static func reply(_ handler: ReplyHandler, _ code: Int32, _ text: String = "") {
        var text = text
        text.withUTF8 { handler(code, $0.baseAddress, $0.count) }
    }

    static func reply(_ handler: ReplyHandler, error: any Error) {
        let problem = error as NSError
        let wasCancelled = error is CancellationError
            || (problem.domain == ASAuthorizationErrorDomain && problem.code == ASAuthorizationError.canceled.rawValue)
            || (problem.domain == LAErrorDomain && [
                LAError.userCancel.rawValue, LAError.appCancel.rawValue, LAError.systemCancel.rawValue,
            ].contains(problem.code))
        // Only the kind of error: its description could name an app or an account.
        reply(handler, wasCancelled ? cancelled : failed, "\(problem.domain) \(problem.code)")
    }

    static var window: NSWindow? {
        NSApplication.shared.mainWindow ?? NSApplication.shared.keyWindow
            ?? NSApplication.shared.windows.first { $0.isVisible && $0.canBecomeKey }
    }
}

/// Start listening for logins other apps send. False when something else is the app's delegate.
///
/// AppKit takes what macOS hands an app only after finishLaunching. NSApplication.run calls it,
/// but GTK runs its own loop and leaves it out, so without it the app comes to the front and the
/// token is lost. The delegate is set first: a waiting token can arrive right after.
@_cdecl("lp_transfer_listen")
public func transferListen(
    _ onToken: @escaping TokenHandler, _ onQuit: @escaping QuitHandler, _ onLink: @escaping TokenHandler
) -> Bool {
    MainActor.assumeIsolated {
        let app = NSApplication.shared
        guard app.delegate == nil || app.delegate === Transfer.delegate else { return false }
        let delegate = LocalPasswordTransferDelegate(onToken: onToken, onQuit: onQuit, onLink: onLink)
        let first = Transfer.delegate == nil
        app.delegate = delegate
        Transfer.delegate = delegate
        if first { app.finishLaunching() }
        return true
    }
}

/// Fetch the logins behind [token] and reply with their JSON. A token works once.
@_cdecl("lp_transfer_receive")
public func transferReceive(_ token: UnsafePointer<CChar>, _ handler: @escaping ReplyHandler) {
    let id = UUID(uuidString: String(cString: token))
    Task { @MainActor in
        guard let id else { return Transfer.reply(handler, failed, "token 0") }
        do {
            let data = try await ASCredentialImportManager().importCredentials(token: id)
            Transfer.reply(handler, done, try AppleCredentialExchange.json(from: data))
        } catch {
            Transfer.reply(handler, error: error)
        }
    }
}

/// Ask for Touch ID or the Mac's password with [reason], then show Apple's list of apps.
/// Nothing is handed over yet: Python calls lp_transfer_send after a reply of 0.
@_cdecl("lp_transfer_choose")
public func transferChoose(_ reason: UnsafePointer<CChar>, _ handler: @escaping ReplyHandler) {
    let reason = String(cString: reason)
    Task { @MainActor in
        do {
            guard try await LAContext().evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason) else {
                return Transfer.reply(handler, cancelled)
            }
            guard let window = Transfer.window else { return Transfer.reply(handler, failed, "window 0") }
            let manager = ASCredentialExportManager(presentationAnchor: window)
            _ = try await manager.requestExport()
            Transfer.export = manager
            Transfer.reply(handler, done)
        } catch {
            Transfer.reply(handler, error: error)
        }
    }
}

/// Hand the logins in the exchange JSON at [bytes] to the app chosen in lp_transfer_choose.
@_cdecl("lp_transfer_send")
public func transferSend(_ bytes: UnsafePointer<UInt8>, _ count: Int, _ handler: @escaping ReplyHandler) {
    let json = Data(bytes: bytes, count: count)
    Task { @MainActor in
        guard let manager = Transfer.export else { return Transfer.reply(handler, failed, "export 0") }
        Transfer.export = nil
        do {
            let data = try AppleCredentialExchange.exported(header: try JSONValue.parse(json))
            try await manager.exportCredentials(data)
            Transfer.reply(handler, done)
        } catch {
            Transfer.reply(handler, error: error)
        }
    }
}

/// Forget the app chosen in lp_transfer_choose: the vault locked before anything was sent.
@_cdecl("lp_transfer_forget")
public func transferForget() {
    MainActor.assumeIsolated { Transfer.export = nil }
}
