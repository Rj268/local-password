import AuthenticationServices
import LocalAuthentication
import LocalPasswordKit
import Security
import SwiftUI
import UIKit

/// Moving logins and passkeys to and from other password managers on this iPhone, with Apple's
/// credential exchange (iOS 26). The data goes from one app to the other through the system; it
/// never leaves the iPhone. See docs/CREDENTIAL_EXCHANGE.md.
extension AppModel {
    /// Whether this iPhone can send logins to another app.
    static var canExchangeCredentials: Bool {
        if #available(iOS 26.0, *) { return true }
        return false
    }

    /// Another app chose Local Password to receive its logins. They are read once the vault is
    /// unlocked; with no vault yet, the person creates one and sends them again.
    func receiveImportToken(_ token: UUID) {
        pendingImportToken = token
        switch screen {
        case .welcome:
            pendingImportToken = nil
            transferMessage = String(localized: "Create your vault first, then send the logins from the other app again.")
        case .locked:
            notice = String(localized: "Unlock your vault to add the logins the other app is sending.")
        case .unlocked:
            Task { await runPendingImport() }
        }
    }

    /// Reads the logins another app sent, once the vault is unlocked.
    func runPendingImport() async {
        guard screen == .unlocked, let token = pendingImportToken else { return }
        pendingImportToken = nil
        guard #available(iOS 26.0, *) else { return }
        if isReadOnly {
            transferMessage = String(localized: "This vault is read-only on this iPhone, so the logins were not added.")
            return
        }
        do {
            let data = try await ASCredentialImportManager().importCredentials(token: token)
            let json = try AppleCredentialExchange.json(from: data)
            let result = try await Task.detached(priority: .userInitiated) { try CredentialExchange.read(json) }.value
            let report = try addImported(result.items)
            transferMessage = Self.appImportText(report, result)
            Diagnostics.shared.note(.importApp, [
                .added: report.added, .matched: report.matched,
                .renamed: report.renamed.count + result.renamed.count, .skipped: result.skipped.count,
            ])
        } catch let error as CredentialExchangeError {
            transferMessage = Self.text(error)
        } catch {
            transferMessage = String(localized: "The logins from the other app could not be added. Try sending them again.")
        }
    }

    /// Sends every login, two-step code key and passkey to the app the person picks in Apple's
    /// sheet. Returns how many entries were sent.
    func exportToApp() async throws -> Int {
        guard #available(iOS 26.0, *) else { return 0 }
        guard let anchor = UIApplication.shared.connectedScenes
            .compactMap({ $0 as? UIWindowScene })
            .flatMap(\.windows)
            .first(where: \.isKeyWindow) else { return 0 }
        let manager = ASCredentialExportManager(presentationAnchor: anchor)
        _ = try await manager.requestExport()
        var accountId = [UInt8](repeating: 0, count: 16)
        guard SecRandomCopyBytes(kSecRandomDefault, accountId.count, &accountId) == errSecSuccess else { return 0 }
        let everything = items
        let data = try await Task.detached(priority: .userInitiated) {
            try AppleCredentialExchange.exported(everything, accountId: accountId)
        }.value
        try await manager.exportCredentials(data)
        Diagnostics.shared.note(.exportApp, [.entries: everything.count])
        return everything.count
    }

    /// Face ID, Touch ID or the iPhone's passcode, before every login leaves the vault. An iPhone
    /// without a passcode has nothing to ask, as for a CSV export.
    static func confirmOwner(reason: String) async -> Bool {
        let context = LAContext()
        var problem: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &problem) else {
            return (problem as? LAError)?.code == .passcodeNotSet
        }
        return (try? await context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason)) ?? false
    }

    static func text(_ error: CredentialExchangeError) -> String {
        switch error.kind {
        case "too_large": return String(localized: "That transfer is too large to import.")
        case "version": return String(localized: "These logins use a newer transfer format. Update Local Password and try again.")
        case "too_many": return String(localized: "That transfer has more than \(CredentialExchange.maxItems) items.")
        default: return String(localized: "Those logins could not be read. Try the transfer again.")
        }
    }

    /// What an import from another app did: added, combined, renamed, skipped and left out.
    static func appImportText(_ report: MergeReport, _ result: CredentialExchange.Import) -> String {
        var parts = [ImportSummary.text(report)]
        if !result.renamed.isEmpty {
            let names = result.renamed.map { "\($0.0) → \($0.1)" }.joined(separator: ", ")
            parts.append(String(localized: "Renamed because the name was taken: \(names)."))
        }
        if !result.skipped.isEmpty {
            let entries = result.skipped.map { item -> String in
                let title = item.title.isEmpty ? String(localized: "(no name)") : item.title
                switch item.reason {
                case CredentialExchange.skipNoPassword: return String(localized: "\(title) (no password)")
                case CredentialExchange.skipMultilinePassword: return String(localized: "\(title) (password on more than one line)")
                case CredentialExchange.skipNothingToKeep: return String(localized: "\(title) (nothing Local Password keeps)")
                default: return String(localized: "\(title) (\(KitText.translate(item.detail)))")
                }
            }.joined(separator: ", ")
            parts.append(String(localized: "Skipped: \(entries)."))
        }
        let leftOut = result.notKept.values.reduce(0, +)
        if leftOut > 0 {
            parts.append(String(localized: "Left out \(leftOut) items Local Password does not store, such as cards, addresses or extra passwords."))
        }
        return parts.joined(separator: " ")
    }
}

/// Opens Local Password's side of Apple's credential exchange when another app sends logins.
struct ReceivesCredentialExchange: ViewModifier {
    let model: AppModel

    func body(content: Content) -> some View {
        if #available(iOS 26.0, *) {
            content.onContinueUserActivity(ASCredentialExchangeActivity) { activity in
                let value = activity.userInfo?[ASCredentialImportToken]
                if let token = (value as? UUID) ?? (value as? String).flatMap(UUID.init(uuidString:)) {
                    model.receiveImportToken(token)
                }
            }
        } else {
            content
        }
    }
}
