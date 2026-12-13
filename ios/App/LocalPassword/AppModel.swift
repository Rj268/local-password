import Foundation
import LocalPasswordKit
import Observation
import SwiftUI

/// The app's state: whether there is a vault, whether it is unlocked, and its logins.
/// The data key and the logins are only held while unlocked.
@MainActor
@Observable
final class AppModel {
    enum Screen {
        case welcome, locked, unlocked
    }

    static let autoLockChoices = [0, 60, 300, 900]
    static let defaultAutoLockSeconds = 300

    private(set) var screen: Screen
    private(set) var items: [SavedPassword] = []
    private(set) var isReadOnly = false
    /// Covers the screen while the app is in the app switcher.
    private(set) var hidesContent = false
    /// A short message for the person, such as why Face ID was turned off.
    var notice: String?
    /// A .vault file sent to the app by AirDrop or opened from Files, waiting for its secret.
    var openedFile: PickedFile?

    private var vault: OpenVault?
    private var leftAt: Date?
    private let defaults = UserDefaults.standard

    private var storedAutoLock: Int
    private var storedClipboard: Int
    private var storedBiometrics: Bool

    var autoLockSeconds: Int {
        get { storedAutoLock }
        set {
            storedAutoLock = newValue
            defaults.set(newValue, forKey: "autoLockSeconds")
        }
    }

    var clipboardSeconds: Int {
        get { storedClipboard }
        set {
            storedClipboard = newValue
            defaults.set(newValue, forKey: "clipboardSeconds")
        }
    }

    private(set) var biometricsEnabled: Bool {
        get { storedBiometrics }
        set {
            storedBiometrics = newValue
            defaults.set(newValue, forKey: "biometricUnlock")
        }
    }

    init() {
        let stored = UserDefaults.standard
        screen = VaultFile.exists ? .locked : .welcome
        let lock = stored.object(forKey: "autoLockSeconds") as? Int
        storedAutoLock = lock.flatMap { Self.autoLockChoices.contains($0) ? $0 : nil } ?? Self.defaultAutoLockSeconds
        let clear = stored.object(forKey: "clipboardSeconds") as? Int
        storedClipboard = clear.flatMap { Clipboard.choices.contains($0) ? $0 : nil } ?? Clipboard.defaultSeconds
        storedBiometrics = stored.bool(forKey: "biometricUnlock") && VaultFile.exists
    }

    // MARK: Creating, opening and locking

    func create(passphrase: String, recoveryKey: String) async throws {
        let created = try await Task.detached(priority: .userInitiated) {
            try Vault.create(passphrase: passphrase, recoveryKey: recoveryKey, items: [])
        }.value
        try VaultFile.write(created.file)
        turnOffBiometrics()
        show(created.vault)
    }

    /// Unlocks with the passphrase or the recovery key.
    func unlock(secret: String) async throws {
        let file = try VaultFile.read()
        let opened = try await Task.detached(priority: .userInitiated) {
            try Vault.open(secret: secret, file: file)
        }.value
        if biometricsEnabled && !opened.isReadOnly {
            // A passphrase changed on another device gives a new data key; keep Face ID working.
            try? BiometricKey.store(opened.dataKey)
        }
        show(opened)
    }

    func unlockWithBiometrics() async {
        guard biometricsEnabled, screen == .locked else { return }
        do {
            let key = try await BiometricKey.read(reason: String(localized: "Unlock your vault"))
            show(try Vault.open(dataKey: key, file: try VaultFile.read()))
        } catch BiometricKey.Failure.missing {
            turnOffBiometrics()
            notice = String(localized: "Face ID unlock was turned off because the faces or fingers on this iPhone changed. Unlock with your passphrase, then turn it on again in Settings.")
        } catch VaultError.wrongSecret {
            turnOffBiometrics()
            notice = String(localized: "The vault's passphrase changed, so Face ID unlock was turned off. Unlock with your passphrase, then turn it on again in Settings.")
        } catch {
            // Cancelled, or Face ID did not match: the passphrase field is still there.
        }
    }

    /// Replaces this iPhone's vault with a vault file, after checking the secret opens it.
    func importVault(from url: URL, secret: String) async throws {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        let file = Array(try Data(contentsOf: url))
        let opened = try await Task.detached(priority: .userInitiated) {
            try Vault.open(secret: secret, file: file)
        }.value
        try VaultFile.write(file)
        turnOffBiometrics()
        show(opened)
    }

    func lock() {
        vault = nil
        items = []
        isReadOnly = false
        Clipboard.clearIfOurs()
        screen = VaultFile.exists ? .locked : .welcome
    }

    private func show(_ opened: OpenVault) {
        vault = opened
        items = opened.items
        isReadOnly = opened.isReadOnly
        notice = nil
        screen = .unlocked
    }

    // MARK: Logins

    func add(_ item: SavedPassword) throws {
        try save(Edits.add(items, item))
    }

    func update(previousName: String, with item: SavedPassword) throws {
        try save(Edits.update(items, previousName: previousName, with: item))
    }

    func delete(name: String) throws {
        try save(Edits.remove(items, name: name))
    }

    func toggleFavorite(name: String) throws {
        guard var item = items.first(where: { $0.name == name }) else { return }
        item.favorite.toggle()
        try update(previousName: name, with: item)
    }

    func item(named name: String) -> SavedPassword? {
        items.first { $0.name == name }
    }

    private func save(_ next: [SavedPassword]) throws {
        guard let vault else { throw VaultError.readOnly }
        if vault.isReadOnly {
            throw VaultError.invalid(
                String(localized: "This vault was made by an older version and opens read only. Open it once in the computer app to add a recovery key, then copy it here again."))
        }
        try VaultFile.write(try Vault.save(vault, items: next))
        items = next
    }

    func copy(_ text: String) {
        Clipboard.copy(text, clearAfter: clipboardSeconds)
    }

    /// The encrypted vault file, for Export.
    func exportDocument() throws -> VaultDocument {
        VaultDocument(bytes: try VaultFile.read())
    }

    // MARK: Face ID

    func setBiometrics(_ on: Bool) async {
        guard on else {
            turnOffBiometrics()
            return
        }
        guard let vault, !vault.isReadOnly else { return }
        do {
            try await BiometricKey.confirm(reason: String(localized: "Turn on Face ID unlock"))
            try BiometricKey.store(vault.dataKey)
            biometricsEnabled = true
        } catch {
            notice = String(localized: "Face ID unlock could not be turned on.")
        }
    }

    private func turnOffBiometrics() {
        BiometricKey.remove()
        biometricsEnabled = false
    }

    // MARK: Leaving the app

    func scenePhaseChanged(_ phase: ScenePhase) {
        switch phase {
        case .active:
            hidesContent = false
            if screen == .unlocked, let leftAt, Date().timeIntervalSince(leftAt) >= TimeInterval(autoLockSeconds) {
                lock()
            }
            leftAt = nil
        case .inactive:
            hidesContent = true
        case .background:
            hidesContent = true
            if leftAt == nil { leftAt = Date() }
            if autoLockSeconds == 0 { lock() }
        @unknown default:
            break
        }
    }
}
