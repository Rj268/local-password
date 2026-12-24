import Foundation
import LocalPasswordKit

/// Website codes (two-factor sign-in): scanning, set-up links and Google Authenticator's codes.
/// docs/WEBSITE_CODES.md has the rules; the other apps work the same way.
extension AppModel {
    /// Which step of adding a code is on screen.
    enum CodeStep: Equatable {
        /// Scan, open a picture or type a key, with the parts of a Google Authenticator export read so far.
        case scan(ExportProgress)
        /// Choose the login one code goes into.
        case place(CodeSetup)
        /// Look over the codes from Google Authenticator before they are added.
        case review(ExportProgress)
    }

    /// A short message at the bottom of the Vault; a new one each time, so a repeated copy shows again.
    struct CodeNote: Equatable {
        let id = UUID()
        let text: String
    }

    func startAddingCode() {
        codeProblem = nil
        codeStep = .scan(ExportProgress())
    }

    func cancelAddingCode() {
        codeStep = nil
        codeProblem = nil
    }

    /// A website's set-up link, opened with this app from Safari or "Set Up Codes In".
    func openCodeLink(_ link: String) {
        lockIfLeftTooLong()
        if screen == .welcome {
            codeAlert = String(localized: "To keep website codes here, create your vault first. Then open the website's link again.")
            return
        }
        do {
            found(try WebsiteCodes.read(link))
        } catch {
            codeAlert = error.displayText
        }
    }

    /// A QR code the camera sees. It keeps looking until the screen changes, so later ones are ignored.
    func codeSeen(_ text: String) {
        if case .scan = codeStep { take { try WebsiteCodes.pick([text]) } }
    }

    func codeTyped(_ text: String) {
        take { try WebsiteCodes.read(text) }
    }

    /// Reads the QR codes in a picture the person chose. It is not kept.
    func readCodePicture(_ data: Data?) async {
        codeProblem = nil
        let read = await Task.detached(priority: .userInitiated) { data.flatMap { QrPicture.texts(in: $0) } }.value
        guard case .scan = codeStep else { return }
        guard let texts = read else {
            codeProblem = String(localized: "That file is not a picture this app can open. Use a PNG or JPEG picture.")
            return
        }
        if texts.isEmpty {
            codeProblem = String(localized: "No QR code was found in that picture. Make sure the whole code shows, with a little space around it.")
        } else {
            take { try WebsiteCodes.pick(texts) }
        }
    }

    private func take(_ read: () throws -> CodeScan) {
        do {
            found(try read())
        } catch {
            codeProblem = error.displayText
        }
    }

    private func found(_ scan: CodeScan) {
        codeProblem = nil
        guard screen == .unlocked else {
            waitingCode = scan
            notice = String(localized: "A website is setting up two-factor sign-in. Unlock your vault to save its code.")
            return
        }
        switch scan {
        case .setup(let setup):
            codeStep = .place(setup)
        case .export(let part):
            var progress = ExportProgress()
            if case .scan(let soFar) = codeStep { progress = soFar }
            progress.add(part)
            codeStep = progress.isComplete ? .review(progress) : .scan(progress)
        }
    }

    /// Goes on with a code that waited for the vault to be unlocked.
    func takeWaitingCode() {
        guard let scan = waitingCode else { return }
        waitingCode = nil
        found(scan)
    }

    /// Saves the code in the login called `name`, or in a new login called `newName`, and copies it.
    func saveCode(_ setup: CodeSetup, into name: String?, newName: String) {
        do {
            var (next, saved) = try WebsiteCodes.saving(setup, into: name, in: items, now: Edits.utcNow())
            if name == nil {
                saved = try Entries.cleanName(newName)
                let key = Entries.nameKey(saved)
                if items.contains(where: { Entries.nameKey($0.name) == key }) {
                    throw VaultError.invalid("Another login already uses that name.")
                }
                next[0].name = saved
            }
            try save(next)
            showCodes()
            if let item = item(named: saved), let config = Totp.of(item) { copy(Totp.code(config).code, from: saved) }
            codeNote = CodeNote(text: String(localized: "Code for \(saved) saved and copied."))
        } catch {
            codeProblem = error.displayText
        }
    }

    /// Adds every code from Google Authenticator that is not in the vault yet.
    func addCodes(_ progress: ExportProgress) {
        do {
            let placed = try WebsiteCodes.place(progress.setups, in: items)
            let count = placed.filter { !$0.already }.count
            try save(try WebsiteCodes.saving(placed, in: items, now: Edits.utcNow()))
            showCodes()
            codeNote = CodeNote(text: String(localized: "\(count) codes added."))
        } catch {
            codeProblem = error.displayText
        }
    }

    private func showCodes() {
        cancelAddingCode()
        codesOnly = true
        vaultPath = []
        tab = .vault
    }

    func copyCode(_ item: SavedPassword) {
        guard let config = Totp.of(item) else { return }
        copy(Totp.code(config).code, from: item.name)
        codeNote = CodeNote(text: String(localized: "Code for \(item.name) copied."))
    }
}
