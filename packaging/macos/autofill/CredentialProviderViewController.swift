import AppKit
import AuthenticationServices

/// The Mac AutoFill extension. macOS opens it when someone picks Local Password in Safari's
/// (or another app's) passkey sheet, or from AutoFill's list of password managers. It cannot
/// read the vault: it hands the request to the running Local Password app over the app group
/// folder, the app asks for approval (and the passphrase when the vault is locked), and the
/// extension passes the answer back to macOS. The app (system_logins.py) gives macOS the list
/// of logins it shows by name, sites and usernames only, unless the person turns that off; picking
/// one lands in prepareInterfaceToProvideCredential, which asks the app like any other request.
@objc(CredentialProviderViewController)
final class CredentialProviderViewController: ASCredentialProviderViewController {
    private let label = NSTextField(wrappingLabelWithString: Texts.text("waiting"))
    private let button = NSButton(title: Texts.text("cancel"), target: nil, action: nil)
    private var onButton: () -> Void = {}
    private var finished = false
    private var connection: Connection?

    override func loadView() {
        label.preferredMaxLayoutWidth = 320
        button.target = self
        button.action = #selector(buttonPressed)
        button.keyEquivalent = "\u{1b}"
        let stack = NSStackView(views: [label, button])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 16
        stack.edgeInsets = NSEdgeInsets(top: 20, left: 20, bottom: 20, right: 20)
        stack.translatesAutoresizingMaskIntoConstraints = false
        let container = NSView(frame: NSRect(x: 0, y: 0, width: 360, height: 130))
        container.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: container.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: container.trailingAnchor),
            stack.topAnchor.constraint(equalTo: container.topAnchor),
            stack.bottomAnchor.constraint(equalTo: container.bottomAnchor),
        ])
        view = container
        onButton = { [weak self] in self?.cancel(.userCanceled) }
    }

    @objc private func buttonPressed() {
        onButton()
    }

    // MARK: - What macOS asks for

    /// AutoFill asks for a password, and the person picked Local Password.
    override func prepareCredentialList(for serviceIdentifiers: [ASCredentialServiceIdentifier]) {
        guard let origin = serviceIdentifiers.lazy.compactMap({
            SystemRequests.origin(forServiceIdentifier: $0.identifier, isURL: $0.type == .URL)
        }).first else {
            show("no_matching_login")
            return
        }
        ask(fill: origin)
    }

    /// A website asks for a passkey, and the person picked Local Password.
    override func prepareCredentialList(for serviceIdentifiers: [ASCredentialServiceIdentifier],
                                        requestParameters: ASPasskeyCredentialRequestParameters) {
        signIn(rpId: requestParameters.relyingPartyIdentifier, clientDataHash: requestParameters.clientDataHash,
               allowed: requestParameters.allowedCredentials,
               userVerification: requestParameters.userVerificationPreference.rawValue)
    }

    /// Ask the app to sign in to [rpId] with one of the [allowed] passkeys (any, when empty).
    private func signIn(rpId: String, clientDataHash: Data, allowed: [Data], userVerification: String) {
        let message = SystemRequests.signIn(
            rpId: rpId, clientDataHash: clientDataHash, allowed: allowed, userVerification: userVerification)
        ask(message, check: { SystemRequests.checkSignIn($0, rpId: rpId) }) { [weak self] reply in
            guard let credentialId = Self.bytes(reply["credential_id"]),
                  let authenticatorData = Self.bytes(reply["authenticator_data"]),
                  let signature = Self.bytes(reply["signature"])
            else { self?.show("request_failed"); return }
            let userHandle = Self.bytes(reply["user_handle"]) ?? Data()
            let credential = ASPasskeyAssertionCredential(
                userHandle: userHandle, relyingParty: rpId, signature: signature, clientDataHash: clientDataHash,
                authenticatorData: authenticatorData, credentialID: credentialId)
            self?.finish { $0.completeAssertionRequest(using: credential, completionHandler: nil) }
        }
    }

    /// A website asks to save a new passkey in Local Password.
    override func prepareInterface(forPasskeyRegistration registrationRequest: any ASCredentialRequest) {
        guard let request = registrationRequest as? ASPasskeyCredentialRequest,
              let identity = request.credentialIdentity as? ASPasskeyCredentialIdentity
        else {
            show("request_failed")
            return
        }
        guard request.supportedAlgorithms.contains(ASCOSEAlgorithmIdentifier.ES256) else {
            show("passkey_refused")
            return
        }
        var excluded: [Data] = []
        if #available(macOS 15.0, *) {
            excluded = (request.excludedCredentials ?? []).map(\.credentialID)
        }
        let rpId = identity.relyingPartyIdentifier
        let clientDataHash = request.clientDataHash
        let message = SystemRequests.create(
            rpId: rpId, clientDataHash: clientDataHash, userName: identity.userName, userHandle: identity.userHandle,
            excluded: excluded, userVerification: request.userVerificationPreference.rawValue)
        ask(message, check: { SystemRequests.checkCreate($0, rpId: rpId) }) { [weak self] reply in
            guard let credentialId = Self.bytes(reply["credential_id"]),
                  let attestationObject = Self.bytes(reply["attestation_object"])
            else { self?.show("request_failed"); return }
            let credential = ASPasskeyRegistrationCredential(
                relyingParty: rpId, clientDataHash: clientDataHash, credentialID: credentialId,
                attestationObject: attestationObject)
            self?.finish { $0.completeRegistrationRequest(using: credential, completionHandler: nil) }
        }
    }

    /// macOS first asks for a listed login without showing anything; Local Password always
    /// asks the person (in the app), so it says it needs them.
    override func provideCredentialWithoutUserInteraction(for credentialRequest: any ASCredentialRequest) {
        cancel(.userInteractionRequired)
    }

    /// The person picked one of the logins macOS lists by name.
    override func prepareInterfaceToProvideCredential(for credentialRequest: any ASCredentialRequest) {
        if let request = credentialRequest as? ASPasskeyCredentialRequest,
           let identity = request.credentialIdentity as? ASPasskeyCredentialIdentity {
            signIn(rpId: identity.relyingPartyIdentifier, clientDataHash: request.clientDataHash,
                   allowed: [identity.credentialID], userVerification: request.userVerificationPreference.rawValue)
        } else if let identity = credentialRequest.credentialIdentity as? ASPasswordCredentialIdentity,
                  let origin = SystemRequests.origin(forServiceIdentifier: identity.serviceIdentifier.identifier,
                                                     isURL: identity.serviceIdentifier.type == .URL) {
            ask(fill: origin)
        } else {
            cancel(.credentialIdentityNotFound)
        }
    }

    /// Shown once, when the person turns Local Password on in System Settings.
    override func prepareInterfaceForExtensionConfiguration() {
        label.stringValue = Texts.text("configured")
        button.title = Texts.text("done")
        onButton = { [weak self] in
            self?.finish { $0.completeExtensionConfigurationRequest() }
        }
    }

    // MARK: - Talking to the app

    private func ask(fill origin: String) {
        ask(["version": 1, "action": "fill", "origin": origin], check: { BridgeClient.check($0, origin: origin) }) {
            [weak self] reply in
            guard let username = reply["username"] as? String, let password = reply["password"] as? String else {
                self?.show("request_failed")
                return
            }
            let credential = ASPasswordCredential(user: username, password: password)
            self?.finish { $0.completeRequest(withSelectedCredential: credential, completionHandler: nil) }
        }
    }

    /// Send [message] to the app off the main thread (the app may wait two minutes for the
    /// person), then hand a good reply to [done] or show why there is none.
    private func ask(_ message: [String: Any], check: @escaping (Data) -> [String: Any],
                     done: @escaping ([String: Any]) -> Void) {
        guard let group = Bundle.main.object(forInfoDictionaryKey: "LocalPasswordAppGroup") as? String,
              let folder = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group)
        else {
            show("app_not_running")
            return
        }
        DispatchQueue.global(qos: .userInitiated).async {
            let client = BridgeClient(folder: folder, opened: { connection in
                DispatchQueue.main.async { [weak self] in
                    guard let self, !self.finished else { connection.stop(); return }
                    self.connection = connection
                }
            })
            let reply = client.ask(message, check: check)
            DispatchQueue.main.async { [weak self] in
                guard let self, !self.finished else { return }
                if reply["ok"] as? Bool == true {
                    done(reply)
                } else {
                    let error = reply["error"] as? String ?? "request_failed"
                    if error == "cancelled" {
                        self.cancel(.userCanceled)
                    } else if error == "passkey_exists" {
                        self.cancelAlreadyRegistered()
                    } else {
                        self.show(error)
                    }
                }
            }
        }
    }

    // MARK: - Finishing

    /// Show why the request could not be answered; Close then tells macOS it failed.
    private func show(_ error: String) {
        label.stringValue = Texts.text(error)
        button.title = Texts.text("close")
        onButton = { [weak self] in self?.cancel(.failed) }
    }

    private func finish(_ complete: (ASCredentialProviderExtensionContext) -> Void) {
        guard !finished else { return }
        finished = true
        // After Cancel, the app must not go on asking, or save a passkey the website never gets.
        connection?.stop()
        complete(extensionContext)
    }

    private func cancel(_ code: ASExtensionError.Code) {
        finish { $0.cancelRequest(withError: NSError(domain: ASExtensionErrorDomain, code: code.rawValue)) }
    }

    private func cancelAlreadyRegistered() {
        if #available(macOS 15.0, *) {
            cancel(.matchedExcludedCredential)
        } else {
            show("passkey_exists")
        }
    }

    private static func bytes(_ value: Any?) -> Data? {
        (value as? String).flatMap(SystemRequests.data(base64url:))
    }
}
