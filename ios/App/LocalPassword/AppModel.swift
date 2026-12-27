import Foundation
import LocalPasswordKit
import Observation
import SwiftUI
import UIKit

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
    private(set) var items: [SavedPassword] = [] {
        didSet { updateSystemList() }
    }
    private(set) var isReadOnly = false
    /// Covers the screen while the app is in the app switcher.
    private(set) var hidesContent = false
    /// A short message for the person, such as why Face ID was turned off.
    var notice: String?
    /// Face ID offered right after the vault is made, or once later as a reminder.
    enum BiometricOffer: Identifiable {
        case afterCreate, reminder
        var id: Self { self }
    }

    var biometricOffer: BiometricOffer?
    /// Passphrase unlocks before the one-time reminder, for someone who said Not now.
    static let reminderUnlocks = 5
    /// A .vault file sent to the app by AirDrop or opened from Files, waiting for its secret.
    var openedFile: PickedFile?
    enum Tab: Hashable {
        case vault, create, checkup, settings
    }

    /// The tab shown while unlocked. The app opens on the Vault, as on Android and the computer.
    var tab: Tab = .vault
    /// The logins open in the Vault tab, so Create's View button can open the one it saved.
    var vaultPath: [String] = []
    /// Another app's offer to send logins (Apple's credential exchange), read once the vault is unlocked.
    var pendingImportToken: UUID?
    /// What sending logins to or from another app did.
    var transferMessage: String?

    // Website codes; see AppModelCodes.swift.
    /// The Codes view: only logins with a website code, with their current codes.
    var codesOnly = false
    var codeStep: CodeStep?
    var codeProblem: String?
    var codeAlert: String?
    var codeNote: CodeNote?
    /// A code from a set-up link that waits for the vault to be unlocked.
    var waitingCode: CodeScan?

    /// Whether a sync folder is chosen, its name, and what the last sync did.
    private(set) var syncOn = SyncFolder.isChosen
    private(set) var syncFolderName = SyncFolder.url()?.lastPathComponent ?? ""
    private(set) var syncStatus: String?
    /// Another device's file in the folder uses a different passphrase.
    private(set) var syncOtherPassphrase = false
    /// The other devices the last sync read, for Manage devices; nil before a sync has run.
    private(set) var syncPeers: [PeerDevice]?
    /// Devices whose files in a chosen sync folder another passphrase sealed.
    private(set) var syncLocked: [String] = []
    /// Devices removed with Manage devices that this iPhone has not published yet.
    private var pendingForget: [String: String] = [:]
    /// A sync, or a move to another key, is using the copies: only one does at a time.
    private var syncRunning = false
    /// Sync over Wi-Fi: on, what it last found, and the running exchange.
    private(set) var wifiSyncOn = SyncFolder.wifiOn
    private(set) var wifiStatus: String?
    private var wifi: WifiSync?
    private var wifiStatusTask: Task<Void, Never>?
    /// A sync folder or Sync over Wi-Fi.
    private var syncing: Bool { syncOn || wifiSyncOn }
    private var syncFolderURL: URL? { wifiSyncOn ? SyncFolder.wifiFolder : SyncFolder.url() }
    private var syncSoon: Task<Void, Never>?
    private var syncLoop: Task<Void, Never>?
    static let syncSeconds: UInt64 = 45

    private var vault: OpenVault?
    /// Join over Wi-Fi: the vault being opened came from Add a device, so Sync over Wi-Fi turns on once it opens.
    var joinTurnsOnWifiSync = false
    /// The vault file as this app last read or wrote it (see reloadIfSavedElsewhere).
    private var fileSeen: [UInt8]?
    private var leftAt: Date?
    /// Logins copied from since the last save (name to time), shown at once and saved with the next
    /// change, when the app locks or is left, or within a minute, so copying does not rewrite the
    /// vault each time.
    private var unsavedUses: [String: String] = [:]
    private var saveUsesSoon: Task<Void, Never>?
    static let saveUsesSeconds: UInt64 = 60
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
        VaultFile.moveIntoSharedContainer()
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
        if BiometricKey.name != nil { biometricOffer = .afterCreate }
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
        remindAboutBiometrics()
    }

    /// After a few passphrase unlocks with Face ID off, offers it once more. Never again after that.
    private func remindAboutBiometrics() {
        guard !biometricsEnabled, !isReadOnly, codeStep == nil, BiometricKey.name != nil,
              !defaults.bool(forKey: "biometricReminderShown") else { return }
        let unlocks = defaults.integer(forKey: "passphraseUnlocks") + 1
        defaults.set(unlocks, forKey: "passphraseUnlocks")
        if unlocks >= Self.reminderUnlocks {
            defaults.set(true, forKey: "biometricReminderShown")
            biometricOffer = .reminder
        }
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
    func importVault(from url: URL, secret: String, received: Bool = false) async throws {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        let file = Array(try Data(contentsOf: url))
        let before = screen
        let opened = try await Task.detached(priority: .userInitiated) {
            try Vault.open(secret: secret, file: file)
        }.value
        guard screen == before else { throw lockedMeanwhile() }
        try VaultBackups.make(.beforeImport)
        try VaultFile.write(file)
        turnOffBiometrics()
        // Replaced on purpose: the next sync merges it instead of deleting what it lacks.
        SyncFolder.settings = FolderSync.forgetBase(SyncFolder.settings)
        show(opened)
        Diagnostics.shared.note(received ? .receiveVault : .importVault, [.entries: opened.items.count])
        if joinTurnsOnWifiSync {
            joinTurnsOnWifiSync = false
            setWifiSync(true)
            if wifiSyncOn {
                wifiStatus = String(localized: "This iPhone has joined your other devices. Sync over Wi-Fi is on.")
            }
        }
    }

    func lock() {
        saveUses()
        stopSync()
        tab = .vault
        vaultPath = []
        vault = nil
        items = []
        breachCounts = [:]
        breachMessage = nil
        isReadOnly = false
        codesOnly = false
        codeNote = nil
        cancelAddingCode()
        Clipboard.clearIfOurs()
        screen = VaultFile.exists ? .locked : .welcome
    }

    /// For a change that waits for a slow key derivation: the app can lock meanwhile, and the screen
    /// that asked is then gone, so the lock screen says what happened.
    private func lockedMeanwhile() -> VaultError {
        let message = String(localized: "The app locked before that was done, so your vault did not change. It still opens with the passphrase it had.")
        if screen == .locked { notice = message }
        return .invalid(message)
    }

    private func show(_ opened: OpenVault) {
        unsavedUses = [:]
        vault = opened
        items = opened.items
        isReadOnly = opened.isReadOnly
        fileSeen = VaultFile.fingerprint()
        notice = nil
        screen = .unlocked
        // Copies from before a passphrase change, which an earlier version left here.
        if !syncRunning, let folder = SyncFolder.existingWifiFolder {
            Task.detached(priority: .utility) { _ = FolderSync.deleteOtherKeys(folder: folder, opened: opened) }
        }
        scheduleSync()
        takeWaitingCode()
    }

    // MARK: Logins

    func add(_ item: SavedPassword) throws {
        try save(Edits.add(items, item))
    }

    /// Saves a generated password as a new login. A name that is already saved is refused,
    /// so nothing is replaced by accident; Edit changes an existing login's password.
    @discardableResult
    func saveGenerated(name: String, password: String) throws -> String {
        try add(SavedPassword(name: name, password: password))
        let key = Entries.nameKey(name.trimmingCharacters(in: .whitespacesAndNewlines))
        return items.first { Entries.nameKey($0.name) == key }?.name ?? name
    }

    /// Saves an edit. `opened` is the login as the form showed it.
    func update(_ opened: SavedPassword, with item: SavedPassword, twoStepKey: String? = nil) throws {
        try save(Edits.update(items, opened: opened, with: item, twoStepKey: twoStepKey))
    }

    func delete(name: String) throws {
        try save(Edits.remove(items, name: name))
    }

    func toggleFavorite(name: String) throws {
        guard let item = item(named: name) else { return }
        var changed = item
        changed.favorite.toggle()
        try update(item, with: changed)
    }

    func item(named name: String) -> SavedPassword? {
        items.first { $0.name == name }
    }

    func save(_ next: [SavedPassword]) throws {
        guard let vault else { throw VaultError.readOnly }
        if vault.isReadOnly {
            throw VaultError.invalid(
                String(localized: "This vault was made by an older version and opens read only. Open it once in the computer app to add a recovery key, then copy it here again."))
        }
        VaultBackups.makeDailyIfDue()
        try VaultFile.write(try Vault.save(vault, items: next))
        fileSeen = VaultFile.fingerprint()
        items = next
        unsavedUses = [:]
        scheduleSync()
    }

    func duplicate(name: String) throws -> String {
        guard let item = item(named: name) else { throw VaultError.invalid("That login is gone.") }
        let next = try VaultActions.duplicate(items, item)
        try save(next)
        return next[0].name
    }

    func restorePassword(name: String, _ revision: PasswordRevision) throws {
        guard let item = item(named: name) else { throw VaultError.invalid("That login is gone.") }
        try save(VaultActions.restorePassword(items, item, revision))
    }

    func deletePasskey(loginName: String, credentialId: String) throws {
        try save(VaultActions.deletePasskey(items, loginName: loginName, credentialId: credentialId))
    }

    // MARK: Security checkup

    /// Breach counts by password SHA-1 from a check run since the last unlock.
    private(set) var breachCounts: [String: Int] = [:]
    private(set) var breachMessage: String?
    private(set) var breachRunning = false

    var health: Health {
        Health(items: items, breached: Set(breachCounts.filter { $0.value > 0 }.keys))
    }

    /// The day (UTC, yyyy-MM-dd) the vault last left this iPhone: an export, or a sync that wrote.
    var lastCopy: String { defaults.string(forKey: "lastCopy") ?? "" }

    func recordCopy() {
        let today = String(Edits.utcNow().prefix(10))
        if lastCopy != today { defaults.set(today, forKey: "lastCopy") }
    }

    /// Days since the last copy, or nil when there has been none.
    var copyAgeDays: Int? {
        guard let day = Health.changedDay(SavedPassword(name: "", password: "", created: lastCopy)) else { return nil }
        return max(0, Calendar(identifier: .gregorian).dateComponents([.day], from: day, to: Date()).day ?? 0)
    }

    /// Asks Have I Been Pwned about every password, sending only the first five characters of
    /// each SHA-1. Opt-in: the person confirms first. Recovery words are never checked.
    func checkBreaches() async {
        guard !breachRunning else { return }
        let passwords = RecoveryWords.passwordEntries(items.filter { !$0.archived }).map(\.password)
        guard !passwords.isEmpty else { return }
        breachRunning = true
        defer { breachRunning = false }
        let results = await BreachCheck.check(passwords) { prefix in
            guard BreachCheck.validPrefix(prefix), let url = URL(string: BreachCheck.rangeUrl + prefix) else {
                throw URLError(.badURL)
            }
            var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 20)
            request.setValue("true", forHTTPHeaderField: "Add-Padding")
            // The same header as the computer and Android, as PRIVACY.md says. No cookies, no disk cache.
            request.setValue("LocalPassword", forHTTPHeaderField: "User-Agent")
            let (data, response) = try await URLSession(configuration: .ephemeral).data(for: request)
            guard (response as? HTTPURLResponse)?.statusCode == 200, data.count <= BreachCheck.maxRangeBytes else {
                throw URLError(.badServerResponse)
            }
            return String(decoding: data, as: UTF8.self)
        }
        guard vault != nil else { return }
        breachCounts = results.counts
        let found = health.summary.breached
        var parts = [found == 0
            ? String(localized: "No saved password was found in known breaches.")
            : String(localized: "\(found) passwords were found in known breaches. Change them on those websites.")]
        if results.failed > 0 {
            parts.append(String(localized: "\(results.failed) passwords could not be checked. Check your connection and try again."))
        }
        breachMessage = parts.joined(separator: " ")
    }

    // MARK: Sorting

    var sortMode: SavedSort {
        get { storedSort }
        set {
            storedSort = newValue
            defaults.set(newValue.rawValue, forKey: "savedSort")
        }
    }

    /// A to Z unless Recently used or Recently changed was picked; the old "needs a look first" order reads as A to Z.
    private var storedSort: SavedSort = {
        let saved = SavedSort(rawValue: UserDefaults.standard.string(forKey: "savedSort") ?? "") ?? .name
        return saved == .attention ? .name : saved
    }()

    // MARK: Importing and exporting

    /// Adds the logins of another vault file to this one. Logins with the same name and password
    /// are combined; the same name with another password is added as "name (imported)".
    func mergeVault(from url: URL, secret: String) async throws -> MergeReport {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        let file = Array(try Data(contentsOf: url))
        let other = try await Task.detached(priority: .userInitiated) {
            try Vault.open(secret: secret, file: file)
        }.value
        let (merged, report) = VaultActions.merge(items, other.items)
        try VaultBackups.make(.beforeMerge)
        try save(merged)
        Diagnostics.shared.note(.importVault, [.added: report.added, .matched: report.matched,
                                               .renamed: report.renamed.count])
        return report
    }

    /// Adds the logins in a CSV file from another password manager or browser.
    func importCsv(from url: URL) throws -> (MergeReport, [SkippedRow]) {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        let data = try Data(contentsOf: url)
        guard data.count <= 20 * 1024 * 1024 else { throw VaultError.invalid(String(localized: "That CSV file is too large.")) }
        guard let text = String(data: data, encoding: .utf8) else {
            throw VaultError.invalid(String(localized: "That CSV file is not UTF-8 text. Export it again as UTF-8."))
        }
        let parsed = try VaultActions.readCsv(text)
        let (merged, report) = VaultActions.merge(items, parsed.items)
        try VaultBackups.make(.beforeCsvImport)
        try save(merged)
        Diagnostics.shared.note(.importCsv, [.added: report.added, .matched: report.matched,
                                             .renamed: report.renamed.count, .skipped: parsed.skipped.count])
        return (report, parsed.skipped)
    }

    /// Adds logins another password manager sent with Apple's credential exchange.
    func addImported(_ incoming: [SavedPassword]) throws -> MergeReport {
        let (merged, report) = VaultActions.merge(items, incoming)
        try VaultBackups.make(.beforeAppImport)
        try save(merged)
        return report
    }

    /// The logins as plaintext CSV. Anyone who gets this file can read every password.
    func exportCsv(spreadsheetSafe: Bool) throws -> CsvDocument {
        CsvDocument(text: try VaultActions.formatCsv(items, spreadsheetSafe: spreadsheetSafe))
    }

    // MARK: Passphrase and backups

    /// Checks `current` opens this vault, then seals the logins with a new passphrase, recovery
    /// key and data key. The backups and synced copies here that the old passphrase opens are deleted.
    func changePassphrase(current: String, passphrase: String, recoveryKey: String) async throws {
        guard let opened = vault else { throw VaultError.readOnly }
        let old = try VaultFile.read()
        let created = try await Task.detached(priority: .userInitiated) {
            guard try Vault.open(secret: current, file: old).dataKey == opened.dataKey else { throw VaultError.wrongSecret }
            return try Vault.create(passphrase: passphrase, recoveryKey: recoveryKey, items: []).vault
        }.value
        let hadBiometrics = biometricsEnabled
        let copiesGone = try await moveVault(from: opened, to: created)
        try? FileManager.default.removeItem(at: VaultFile.previousURL)
        VaultBackups.removeSealedLike(old)
        var parts = [String(localized: "Passphrase changed. Use the new recovery key from now on.")]
        if hadBiometrics { parts.append(String(localized: "Turn on Face ID unlock again below.")) }
        if !copiesGone {
            parts.append(String(localized: "Some copies from your other devices could not be deleted, and the old passphrase still opens them. Local Password tries again the next time you unlock."))
        }
        if wifiSyncOn {
            parts.append(String(localized: "Your other devices sync again once they use the new passphrase: choose Send vault here and Receive vault on each of them."))
        } else if syncOn {
            parts.append(String(localized: "Your other devices will ask for the new passphrase at their next sync."))
            parts.append(String(localized: "In the sync folder, the old passphrase still opens each other device's file until that device uses the new one. Remove the file of a device you no longer have with Manage devices."))
        }
        notice = parts.joined(separator: " ")
    }

    /// Gives the open vault another key and moves the copies for the other devices with it, so the
    /// old passphrase opens none of those kept here. Returns false when one could not be deleted.
    private func moveVault(from opened: OpenVault, to new: OpenVault) async throws -> Bool {
        // A sync or an exchange still running could store a copy sealed with the old key after this.
        let running = wifi
        stopWifi()
        defer { scheduleSync() }
        await Task.detached(priority: .userInitiated) { running?.stop() }.value
        let deadline = Date().addingTimeInterval(15)
        while syncRunning {
            guard Date() < deadline else {
                throw VaultError.invalid(String(localized: "A sync is still running. Try again in a moment."))
            }
            try? await Task.sleep(nanoseconds: 50_000_000)
        }
        syncRunning = true
        defer { syncRunning = false }

        // Locked meanwhile, `items` is empty. Nothing else runs between this check and the write, and
        // the logins come from the file, where AutoFill may have saved a passkey since.
        guard vault?.dataKey == opened.dataKey else { throw lockedMeanwhile() }
        var moved = new
        moved.items = LastUse.ofLogins(try Vault.open(dataKey: opened.dataKey, file: try VaultFile.read()).items, unsavedUses)
        try VaultFile.write(try Vault.save(new, items: moved.items))
        turnOffBiometrics() // It holds the old data key.
        show(moved)

        let settings = SyncFolder.settings
        let folder = syncing ? syncFolderURL : nil
        let wifiFolder = SyncFolder.existingWifiFolder
        let (resealed, gone) = await Task.detached(priority: .userInitiated) {
            var resealed = settings
            if let folder {
                let scoped = folder.startAccessingSecurityScopedResource()
                defer { if scoped { folder.stopAccessingSecurityScopedResource() } }
                resealed = FolderSync.resealOwnCopy(store: CoordinatedSyncStore(folder: folder), settings: settings,
                                                    old: opened, new: new)
            }
            return (resealed, wifiFolder.map { FolderSync.deleteOtherKeys(folder: $0, opened: new) } ?? true)
        }.value
        if SyncFolder.settings == settings { SyncFolder.settings = resealed }
        return gone
    }

    /// Whether `secret` opens the vault this iPhone has unlocked.
    func opensThisVault(_ secret: String) async -> Bool {
        guard let opened = vault, let file = try? VaultFile.read() else { return false }
        let checked = try? await Task.detached(priority: .userInitiated) {
            try Vault.open(secret: secret, file: file)
        }.value
        return checked?.dataKey == opened.dataKey
    }

    /// Puts a backup back. The current vault is copied first, so this can be undone. A copy made
    /// with another passphrase needs that passphrase or its recovery key.
    func restoreBackup(_ backup: VaultBackups.Backup, secret: String?) async throws {
        guard let opened = vault else { throw VaultError.readOnly }
        let file = Array(try Data(contentsOf: backup.url))
        let restored: OpenVault
        if let secret, !secret.isEmpty {
            restored = try await Task.detached(priority: .userInitiated) {
                try Vault.open(secret: secret, file: file)
            }.value
        } else {
            restored = try Vault.open(dataKey: opened.dataKey, file: file)
        }
        guard vault != nil else { throw lockedMeanwhile() }
        try VaultBackups.make(.beforeRestore)
        try VaultFile.write(file)
        if restored.dataKey != opened.dataKey { turnOffBiometrics() }
        // Restored on purpose: the next sync merges it instead of deleting what it lacks.
        SyncFolder.settings = FolderSync.forgetBase(SyncFolder.settings)
        show(restored)
    }

    /// Whether a backup opens with the data key this vault is unlocked with.
    func backupOpensNow(_ backup: VaultBackups.Backup) -> Bool {
        guard let opened = vault, let data = try? Data(contentsOf: backup.url) else { return false }
        return (try? Vault.open(dataKey: opened.dataKey, file: Array(data))) != nil
    }

    /// Copies `text`; from a saved login, it also marks that login as used now.
    func copy(_ text: String, from login: String? = nil) {
        Clipboard.copy(text, clearAfter: clipboardSeconds)
        guard let login, !text.isEmpty, vault != nil, !isReadOnly else { return }
        unsavedUses[login] = Edits.utcNow()
        items = LastUse.ofLogins(items, unsavedUses)
        guard saveUsesSoon == nil else { return }
        saveUsesSoon = Task {
            try? await Task.sleep(nanoseconds: Self.saveUsesSeconds * 1_000_000_000)
            guard !Task.isCancelled else { return }
            saveUses()
        }
    }

    /// Saves the last-used times kept in memory. The copy already worked, so a failure only waits for
    /// the next save.
    private func saveUses() {
        saveUsesSoon?.cancel()
        saveUsesSoon = nil
        guard !unsavedUses.isEmpty, self.vault != nil else { return }
        // Something AutoFill saved meanwhile stays.
        reloadIfSavedElsewhere()
        guard let vault, !vault.isReadOnly, let file = try? Vault.save(vault, items: items),
              (try? VaultFile.write(file)) != nil else { return }
        fileSeen = VaultFile.fingerprint()
        unsavedUses = [:]
    }

    /// The encrypted vault file, for Export. Saving it counts as a copy off this iPhone.
    func exportDocument() throws -> VaultDocument {
        VaultDocument(bytes: try VaultFile.read())
    }

    // MARK: Listed in iOS

    /// Whether iOS keeps the logins' sites and usernames so Safari can offer them by name.
    var listInSystem: Bool {
        get { storedListInSystem }
        set {
            storedListInSystem = newValue
            SystemLoginStore.isOn = newValue
            systemListSent = nil
            if newValue {
                updateSystemList()
            } else {
                Task { await SystemLoginStore.clear() }
            }
        }
    }

    private var storedListInSystem = SystemLoginStore.isOn
    /// What iOS was last given, so an unchanged list is not sent again.
    private var systemListSent: SystemLogins.List?

    /// Gives iOS the vault's sites and usernames. Only while unlocked; the list stays while locked.
    private func updateSystemList() {
        guard vault != nil, storedListInSystem else { return }
        let list = SystemLogins.list(items)
        guard list != systemListSent else { return }
        systemListSent = list
        Task { await SystemLoginStore.replace(list) }
    }

    /// iOS drops the list while AutoFill is off for Local Password, so send it again once it may be on.
    func resendSystemList() {
        systemListSent = nil
        updateSystemList()
    }

    // MARK: Face ID

    /// Set when Face ID was cancelled while turning it off: Settings then asks for the passphrase.
    var askPassphraseToTurnOffBiometrics = false

    func setBiometrics(_ on: Bool) async {
        guard on else {
            // Turning it off asks who is there first: Face ID, or the passphrase if that is
            // cancelled. Someone holding an unlocked iPhone cannot quietly switch it off.
            do {
                try await BiometricKey.confirm(reason: String(localized: "Turn off Face ID unlock"))
                turnOffBiometrics()
                notice = String(localized: "Face ID unlock is off.")
            } catch {
                askPassphraseToTurnOffBiometrics = true
            }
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

    /// Turns Face ID unlock off once `secret` opens this vault; otherwise it stays on.
    func turnOffBiometrics(secret: String) async {
        if await opensThisVault(secret) {
            turnOffBiometrics()
            notice = String(localized: "Face ID unlock is off.")
        } else {
            notice = String(localized: "That passphrase or recovery key did not open this vault. Face ID unlock is still on.")
        }
    }

    func keepBiometrics() {
        notice = String(localized: "Face ID unlock is still on.")
    }

    private func turnOffBiometrics() {
        BiometricKey.remove()
        biometricsEnabled = false
    }

    // MARK: Sync folder

    /// Remembers the folder picked in Files and syncs with it.
    func chooseSyncFolder(_ url: URL) {
        do {
            let same = try SyncFolder.remember(url)
            if !same { SyncFolder.settings = SyncSettings(device: SyncFolder.settings.device) }
        } catch {
            syncStatus = String(localized: "Local Password can no longer open the sync folder. Choose it again.")
            return
        }
        if wifiSyncOn {
            stopWifi()
            SyncFolder.wifiOn = false
            wifiSyncOn = false
            wifiStatus = String(localized: "Sync over Wi-Fi is off: this iPhone now syncs through the folder.")
        }
        syncOn = true
        syncFolderName = url.lastPathComponent
        syncOtherPassphrase = false
        syncNow()
    }

    // MARK: Sync over Wi-Fi

    func setWifiSync(_ on: Bool) {
        guard on else {
            guard wifiSyncOn else { return }
            stopWifi()
            SyncFolder.wifiOn = false
            wifiSyncOn = false
            wifiStatus = String(localized: "Sync over Wi-Fi is off.")
            return
        }
        guard let opened = vault else {
            wifiStatus = String(localized: "Unlock the vault to turn on Sync over Wi-Fi.")
            return
        }
        guard !opened.isReadOnly else {
            wifiStatus = String(localized: "Add a recovery key in Settings before syncing this vault.")
            return
        }
        stopSync()
        if syncOn {
            SyncFolder.forget()
            syncOn = false
            syncFolderName = ""
            syncStatus = nil
        }
        let settings = SyncFolder.settings
        if !SyncFolder.wifiOn { SyncFolder.settings = SyncSettings(device: settings.device) }
        SyncFolder.wifiOn = true
        wifiSyncOn = true
        syncOtherPassphrase = false
        wifiStatus = String(localized: "Sync over Wi-Fi is on. It runs while the app is open and the vault is unlocked.")
        syncNow()
    }

    /// Starts the network side when it should run, or restarts it after a passphrase change.
    private func startWifiIfOn() {
        guard wifiSyncOn, let opened = vault, !opened.isReadOnly else { return }
        if let wifi {
            if (try? WifiSyncProtocol.syncKey(opened)) == wifi.key { return }
            stopWifi()
        }
        let device = SyncFolder.settings.device
        // The first sync makes this iPhone's device ID; it starts after that.
        guard device.range(of: "^[0-9a-f]{16}$", options: .regularExpression) != nil,
              let sync = try? WifiSync(folder: SyncFolder.wifiFolder, opened: opened, device: device,
                                       discovery: BonjourDiscovery(),
                                       received: { [weak self] _ in Task { @MainActor in self?.syncNow() } })
        else { return }
        wifi = sync
        Task.detached(priority: .utility) { sync.start() }
        wifiStatusTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 1_000_000_000)
                guard let self, self.wifi === sync else { return }
                let status = await Task.detached { sync.status() }.value
                self.showWifiStatus(status)
                try? await Task.sleep(nanoseconds: 4_000_000_000)
            }
        }
    }

    private func stopWifi() {
        wifiStatusTask?.cancel()
        wifiStatusTask = nil
        guard let sync = wifi else { return }
        wifi = nil
        Task.detached(priority: .utility) { sync.stop() }
    }

    private func showWifiStatus(_ status: WifiSyncStatus) {
        switch status.problem {
        case .noNetwork:
            wifiStatus = String(localized: "Not connected to Wi-Fi. Sync over Wi-Fi tries again when you come back to the app on Wi-Fi.")
        case .noDiscovery:
            wifiStatus = String(localized: "This iPhone could not look for other devices on the network. Open the app again to retry.")
        case .denied:
            wifiStatus = String(localized: "Local Password may not use the local network. Turn it on in Settings > Privacy & Security > Local Network.")
        case .none:
            if status.devices > 0, let last = status.lastSync {
                let time = last.formatted(date: .omitted, time: .shortened)
                wifiStatus = String(localized: "Sync over Wi-Fi is on. In step with \(status.devices) devices on this network.")
                    + " " + String(localized: "Last sync: \(time).")
            } else {
                wifiStatus = String(localized: "Sync over Wi-Fi is on. No other device with this vault found on this Wi-Fi yet.")
            }
        }
    }

    /// Makes this iPhone's vault from the device files in `url`, a sync folder the other devices
    /// use, with their passphrase or recovery key. It is checked here and sent nowhere; this
    /// iPhone then has the same passphrase and recovery key as the others and syncs with them.
    func joinDevices(folder url: URL, secret: String) async throws {
        guard !VaultFile.exists else {
            throw VaultError.invalid(
                "This iPhone already has a vault. Choose sync folder in Settings to sync it with your other devices.")
        }
        let joined = try await Task.detached(priority: .userInitiated) {
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            return try FolderSync.join(store: CoordinatedSyncStore(folder: url), secret: secret)
        }.value
        guard !VaultFile.exists else {
            throw VaultError.invalid(
                "This iPhone already has a vault. Choose sync folder in Settings to sync it with your other devices.")
        }
        try VaultFile.write(try Vault.save(joined.vault, items: joined.vault.items))
        turnOffBiometrics()
        try? SyncFolder.remember(url)
        SyncFolder.settings = joined.settings
        syncOn = SyncFolder.isChosen
        syncFolderName = url.lastPathComponent
        syncOtherPassphrase = joined.otherPassphrase > 0
        show(joined.vault)
        let count = joined.vault.items.count
        notice = String(localized: "Joined your other devices. \(count) logins came from them.")
        syncStatus = notice ?? ""
        if BiometricKey.name != nil { biometricOffer = .afterCreate }
    }

    func syncNow() {
        guard syncing else { return }
        guard vault != nil else {
            syncStatus = String(localized: "Unlock the vault to start syncing.")
            return
        }
        syncSoon?.cancel()
        Task { await syncFolder() }
        scheduleSync()
    }

    func turnOffSync() {
        stopSync()
        SyncFolder.forget()
        let device = SyncFolder.settings.device
        SyncFolder.settings = SyncSettings(device: device)
        syncOn = false
        syncFolderName = ""
        syncOtherPassphrase = false
        syncStatus = device.isEmpty
            ? String(localized: "Sync is off.")
            : String(localized: "Sync is off. This iPhone's file \(FolderSync.fileName(device)) stays in the folder so the other devices keep what it shared; delete it there if this iPhone should no longer take part.")
    }

    /// Syncs shortly after an unlock or a save, then every 45 seconds while unlocked.
    private func scheduleSync() {
        guard syncing, vault != nil else { return }
        startWifiIfOn()
        syncSoon?.cancel()
        syncSoon = Task {
            try? await Task.sleep(nanoseconds: 500_000_000)
            guard !Task.isCancelled else { return }
            await syncFolder()
        }
        if syncLoop == nil {
            syncLoop = Task {
                while !Task.isCancelled {
                    try? await Task.sleep(nanoseconds: Self.syncSeconds * 1_000_000_000)
                    guard !Task.isCancelled else { return }
                    await syncFolder()
                }
            }
        }
    }

    private func stopSync() {
        stopWifi()
        syncSoon?.cancel()
        syncSoon = nil
        syncLoop?.cancel()
        syncLoop = nil
    }

    /// Merges with the other devices' files. The new merge base is stored only after the
    /// merged vault is written here, so a failed write makes the next sync read this iPhone's
    /// file as another device's instead of counting what it lacks as deletions.
    private func syncFolder() async {
        guard syncing, !syncRunning else { return }
        reloadIfSavedElsewhere()
        guard let opened = vault else { return }
        guard let folder = syncFolderURL else {
            syncStatus = String(localized: "Local Password can no longer open the sync folder. Choose it again.")
            return
        }
        syncRunning = true
        defer { syncRunning = false }
        let settings = SyncFolder.settings
        let local = items
        let forget = pendingForget
        let kind = Self.deviceKind
        do {
            let outcome = try await Task.detached(priority: .utility) {
                let scoped = folder.startAccessingSecurityScopedResource()
                defer { if scoped { folder.stopAccessingSecurityScopedResource() } }
                return try FolderSync.sync(store: CoordinatedSyncStore(folder: folder), settings: settings,
                                           opened: opened, local: local, forget: forget, kind: kind)
            }.value
            // Locked, turned off or edited (here or by AutoFill) while the sync ran: try again later with what is here now.
            guard syncing, syncFolderURL == folder, let current = vault, current.dataKey == opened.dataKey,
                  items == local, VaultFile.fingerprint() == fileSeen else { return }
            if let merged = outcome.items {
                try VaultFile.write(try Vault.save(current, items: merged))
                fileSeen = VaultFile.fingerprint()
                items = merged
                unsavedUses = [:]
            }
            SyncFolder.settings = outcome.settings
            // The removals are now in this iPhone's published copy.
            for (device, removed) in forget where pendingForget[device] == removed {
                pendingForget[device] = nil
            }
            syncPeers = outcome.peers
            syncLocked = wifiSyncOn ? [] : outcome.locked
            if outcome.wrote { recordCopy() }
            if wifiSyncOn {
                startWifiIfOn()
                if outcome.wrote { wifi?.poke() }
            }
            syncOtherPassphrase = outcome.otherPassphrase > 0
            syncStatus = summary(outcome)
            noteSync(outcome)
        } catch {
            syncStatus = error.displayText
        }
    }

    /// Quiet syncs that changed nothing are not logged; they run all the time.
    private func noteSync(_ outcome: SyncOutcome) {
        let changes = [outcome.added, outcome.updated, outcome.removed, outcome.conflicts, outcome.kept,
                       outcome.otherPassphrase, outcome.unreadable]
        guard changes.contains(where: { $0 > 0 }) else { return }
        Diagnostics.shared.note(.sync, [
            .added: outcome.added, .updated: outcome.updated, .removed: outcome.removed, .conflicts: outcome.conflicts,
            .kept: outcome.kept, .devices: outcome.devices, .otherPassphrase: outcome.otherPassphrase,
            .unreadable: outcome.unreadable,
        ])
    }

    // MARK: Manage devices

    static var deviceKind: String { UIDevice.current.userInterfaceIdiom == .pad ? "ipad" : "iphone" }

    /// "iPhone · 3f9a": the kind of device and the start of its random ID.
    static func deviceTitle(_ device: String, kind: String) -> String {
        let name: String
        switch kind {
        case "windows": name = String(localized: "Windows computer")
        case "mac": name = "Mac"
        case "linux": name = String(localized: "Linux computer")
        case "android": name = String(localized: "Android device")
        case "iphone": name = "iPhone"
        case "ipad": name = "iPad"
        default: name = String(localized: "Device")
        }
        return "\(name) · \(device.prefix(4))"
    }

    var thisDeviceTitle: String { Self.deviceTitle(SyncFolder.settings.device, kind: Self.deviceKind) }

    var isSyncing: Bool { syncing }

    /// The other devices to list: those the last sync read, less any just removed.
    var knownDevices: [PeerDevice]? {
        syncPeers.map { peers in peers.filter { pendingForget[$0.device] == nil } }
    }

    /// Removes a device this vault no longer syncs with. Its copy is merged one last time and
    /// deleted here; the removal goes into this iPhone's copy, so the other devices drop it too.
    func removeDevice(_ peer: PeerDevice) {
        pendingForget[peer.device] = max(Edits.utcNow(), peer.written)
        syncNow()
    }

    /// Deletes the file of a device that never took over the new passphrase; the old one still
    /// opens it. Returns what to tell the person.
    func removeLockedDevice(_ device: String) async -> String {
        guard let opened = vault, !wifiSyncOn, let folder = SyncFolder.url() else { return "" }
        let gone = await Task.detached(priority: .userInitiated) {
            let scoped = folder.startAccessingSecurityScopedResource()
            defer { if scoped { folder.stopAccessingSecurityScopedResource() } }
            return FolderSync.removeLockedFiles(store: CoordinatedSyncStore(folder: folder), device: device, opened: opened)
        }.value
        guard gone else {
            return String(localized: "Could not delete that device's file. Delete \(FolderSync.fileName(device)) in the sync folder yourself.")
        }
        syncLocked.removeAll { $0 == device }
        syncNow()
        return String(localized: "\(Self.deviceTitle(device, kind: "")) was removed: its file is no longer in the sync folder.")
    }

    private func summary(_ outcome: SyncOutcome) -> String {
        let time = Date().formatted(date: .omitted, time: .shortened)
        var parts = outcome.devices > 0
            ? [String(localized: "Synced with \(outcome.devices) other devices."), String(localized: "Last sync: \(time).")]
            : [wifiSyncOn
                ? String(localized: "Checked at \(time). No other device's copy has arrived over Wi-Fi yet.")
                : String(localized: "Sync folder checked at \(time). No other device has synced there yet.")]
        if outcome.items != nil, outcome.added + outcome.updated + outcome.removed > 0 {
            parts.append(String(localized: "Changes here: added \(outcome.added), updated \(outcome.updated), removed \(outcome.removed)."))
        }
        if outcome.conflicts > 0 {
            parts.append(String(localized: "\(outcome.conflicts) logins changed here were also changed or removed on another device. The newer changes were kept; passwords they replaced are under Previous."))
        }
        if outcome.kept > 0 {
            parts.append(String(localized: "\(outcome.kept) logins removed on one device were changed on another, so they were kept. Remove them again if you do not need them."))
        }
        if outcome.clamped > 0 {
            parts.append(String(localized: "A device's clock is ahead, so its changes were dated 10 minutes from now. Check the date and time on your devices."))
        }
        if outcome.otherPassphrase > 0 {
            parts.append(String(localized: "\(outcome.otherPassphrase) devices use a different passphrase, so their passwords were not read."))
        }
        if outcome.unreadable > 0 {
            parts.append(String(localized: "\(outcome.unreadable) files could not be read yet. The sync app may still be copying them."))
        }
        return parts.joined(separator: " ")
    }

    /// The keys of another device's file that `secret` opens, or nil.
    func otherDeviceVault(secret: String) async -> OpenVault? {
        guard let opened = vault, let folder = SyncFolder.url() else { return nil }
        let settings = SyncFolder.settings
        return await Task.detached(priority: .userInitiated) {
            let scoped = folder.startAccessingSecurityScopedResource()
            defer { if scoped { folder.stopAccessingSecurityScopedResource() } }
            return FolderSync.unlockOtherCopy(store: CoordinatedSyncStore(folder: folder), settings: settings,
                                              opened: opened, secret: secret)
        }.value
    }

    /// Reseals this iPhone's vault with the other device's keys, keeping the logins here,
    /// then syncs so the two merge.
    func useOtherDevicePassphrase(_ other: OpenVault) async throws {
        guard let opened = vault else { return }
        try VaultBackups.make(.beforeMerge)
        _ = try await moveVault(from: opened, to: other)
        syncOtherPassphrase = false
        syncStatus = String(localized: "This vault now opens with the other device's passphrase and recovery key.")
    }

    /// The AutoFill extension saves new passkeys and last-used times into the vault file while the
    /// app is in the background. Reading the file again before anything else is saved keeps them:
    /// the app would otherwise write its older copy over them.
    private func reloadIfSavedElsewhere() {
        guard let opened = vault, let now = VaultFile.fingerprint(), now != fileSeen else { return }
        guard let file = try? VaultFile.read(), let fresh = try? Vault.open(dataKey: opened.dataKey, file: file) else {
            return
        }
        vault = fresh
        items = LastUse.ofLogins(fresh.items, unsavedUses)
        isReadOnly = fresh.isReadOnly
        fileSeen = now
    }

    // MARK: Danger zone

    /// Deletes the vault, its backups and everything on this iPhone that belongs to it, then
    /// starts again at the welcome screen. It asks for no passphrase, only the typed word:
    /// deleting the app would delete the same files. Exported files, copies in a sync folder and
    /// other devices are not touched.
    func deleteVault() async {
        let running = wifi
        // Closed first: a sync still running finds no vault and saves nothing.
        stopSync()
        vault = nil
        // Waited for, so it cannot store another device's copy after this.
        await Task.detached(priority: .userInitiated) { running?.stop() }.value
        do {
            try VaultFile.deleteAll()
        } catch {
            lock()
            notice = String(localized: "The vault could not be deleted completely. Try again.")
            return
        }
        SyncFolder.reset()
        syncOn = false
        wifiSyncOn = false
        syncFolderName = ""
        syncStatus = nil
        wifiStatus = nil
        syncOtherPassphrase = false
        syncPeers = nil
        syncLocked = []
        pendingForget = [:]
        turnOffBiometrics()
        biometricOffer = nil
        systemListSent = nil
        // Choices such as auto-lock stay; what they remember of the old vault goes.
        for key in ["lastCopy", "passphraseUnlocks", "biometricReminderShown"] { defaults.removeObject(forKey: key) }
        unsavedUses = [:]
        Diagnostics.shared.clear()
        fileSeen = nil
        notice = nil
        // With no vault file left, this shows the welcome screen.
        lock()
        await SystemLoginStore.clear()
    }

    // MARK: Leaving the app

    /// Locks when the app was left for longer than the auto-lock time. A link that opens the app
    /// can arrive before iOS says the app is active.
    func lockIfLeftTooLong() {
        if screen == .unlocked, let leftAt, Date().timeIntervalSince(leftAt) >= TimeInterval(autoLockSeconds) { lock() }
    }

    func scenePhaseChanged(_ phase: ScenePhase) {
        switch phase {
        case .active:
            hidesContent = false
            lockIfLeftTooLong()
            if screen == .unlocked {
                reloadIfSavedElsewhere()
                resendSystemList()
                scheduleSync()
            }
            leftAt = nil
        case .inactive:
            hidesContent = true
        case .background:
            hidesContent = true
            if leftAt == nil { leftAt = Date() }
            // Saved before AutoFill can write to the vault in another app.
            saveUses()
            // Sync over Wi-Fi runs only while the app is open: iOS stops it in the background anyway.
            stopWifi()
            if autoLockSeconds == 0 { lock() }
        @unknown default:
            break
        }
    }
}
