import AuthenticationServices
import LocalPasswordKit
import SwiftUI

/// The AutoFill extension: iOS opens it when someone picks Local Password from the Passwords
/// key above the keyboard, or from the passkey sheet when a website makes or uses a passkey. It
/// unlocks the vault itself (Face ID or the passphrase), shows the logins saved for the site
/// first, and hands back the chosen username and password, the one-time code, or a passkey
/// signature. It changes the vault only to save a new passkey or when a login or passkey was last
/// used. Nothing stays unlocked after it closes. When "List my logins in Safari and other apps" is on, the app gives iOS each login's
/// site and username and each passkey's account name (SystemLoginStore), never a password or
/// a key, and picking one of those opens this extension too.
final class CredentialProviderViewController: ASCredentialProviderViewController {
    private let model = AutoFillModel()

    override func viewDidLoad() {
        super.viewDidLoad()
        model.fillPassword = { [weak self] item in
            let credential = ASPasswordCredential(user: item.username, password: item.password)
            self?.extensionContext.completeRequest(withSelectedCredential: credential, completionHandler: nil)
        }
        model.fillCode = { [weak self] code in self?.completeOneTimeCode(code) }
        model.fillPasskey = { [weak self] made in
            let credential = ASPasskeyAssertionCredential(
                userHandle: Data(made.userHandle), relyingParty: made.rpId, signature: Data(made.signature),
                clientDataHash: Data(made.clientDataHash), authenticatorData: Data(made.authData),
                credentialID: Data(made.credentialId))
            self?.extensionContext.completeAssertionRequest(using: credential, completionHandler: nil)
        }
        model.finishRegistration = { [weak self] made in
            let credential = ASPasskeyRegistrationCredential(
                relyingParty: made.rpId, clientDataHash: Data(made.clientDataHash), credentialID: Data(made.credentialId),
                attestationObject: Data(made.attestationObject))
            self?.extensionContext.completeRegistrationRequest(using: credential, completionHandler: nil)
        }
        model.alreadyRegistered = { [weak self] in self?.cancelAlreadyRegistered() }
        model.cancel = { [weak self] in self?.cancel(.userCanceled) }
        let host = UIHostingController(rootView: AutoFillView().environment(model))
        addChild(host)
        host.view.frame = view.bounds
        host.view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.addSubview(host.view)
        host.didMove(toParent: self)
    }

    private func cancel(_ code: ASExtensionError.Code) {
        extensionContext.cancelRequest(withError: NSError(domain: ASExtensionErrorDomain, code: code.rawValue))
    }

    private func cancelAlreadyRegistered() {
        if #available(iOS 18.0, *) {
            cancel(.matchedExcludedCredential)
        } else {
            cancel(.failed)
        }
    }

    override func prepareCredentialList(for serviceIdentifiers: [ASCredentialServiceIdentifier]) {
        model.start(sites: serviceIdentifiers.map(\.identifier), wants: .password)
    }

    /// A website asks for a passkey, and the person picked Local Password.
    override func prepareCredentialList(for serviceIdentifiers: [ASCredentialServiceIdentifier],
                                        requestParameters: ASPasskeyCredentialRequestParameters) {
        let allowed = Set(requestParameters.allowedCredentials.map { PasskeySigning.b64url(Array($0)) })
        model.startSignIn(
            sites: serviceIdentifiers.map(\.identifier),
            request: .init(rpId: requestParameters.relyingPartyIdentifier,
                           clientDataHash: Array(requestParameters.clientDataHash), allowed: allowed))
    }

    @available(iOS 18.0, *)
    override func prepareOneTimeCodeCredentialList(for serviceIdentifiers: [ASCredentialServiceIdentifier]) {
        model.start(sites: serviceIdentifiers.map(\.identifier), wants: .oneTimeCode)
    }

    /// A website asks to save a new passkey in Local Password.
    override func prepareInterface(forPasskeyRegistration registrationRequest: any ASCredentialRequest) {
        guard let request = registrationRequest as? ASPasskeyCredentialRequest,
              let identity = request.credentialIdentity as? ASPasskeyCredentialIdentity,
              request.supportedAlgorithms.contains(ASCOSEAlgorithmIdentifier.ES256) else {
            cancel(.failed)
            return
        }
        var excluded = Set<String>()
        if #available(iOS 18.0, *) {
            excluded = Set((request.excludedCredentials ?? []).map { PasskeySigning.b64url(Array($0.credentialID)) })
        }
        model.startCreate(.init(
            rpId: identity.relyingPartyIdentifier, userName: identity.userName, userHandle: Array(identity.userHandle),
            clientDataHash: Array(request.clientDataHash), excluded: excluded))
    }

    /// iOS asks to fill a listed login without showing anything. The vault is locked, so the
    /// answer is always that the person must unlock first; iOS then calls the method below.
    override func provideCredentialWithoutUserInteraction(for credentialRequest: any ASCredentialRequest) {
        cancel(.userInteractionRequired)
    }

    /// The person picked a login or passkey from iOS's list: unlock, then fill that one.
    override func prepareInterfaceToProvideCredential(for credentialRequest: any ASCredentialRequest) {
        if let request = credentialRequest as? ASPasskeyCredentialRequest,
           let identity = request.credentialIdentity as? ASPasskeyCredentialIdentity {
            model.startSignIn(
                sites: [identity.relyingPartyIdentifier],
                request: .init(rpId: identity.relyingPartyIdentifier, clientDataHash: Array(request.clientDataHash),
                               allowed: [PasskeySigning.b64url(Array(identity.credentialID))]),
                picked: true)
        } else if let identity = credentialRequest.credentialIdentity as? ASPasswordCredentialIdentity {
            model.start(sites: [identity.serviceIdentifier.identifier], wants: .password, pickedUser: identity.user)
        } else {
            cancel(.credentialIdentityNotFound)
        }
    }

    private func completeOneTimeCode(_ code: String) {
        if #available(iOS 18.0, *) {
            extensionContext.completeOneTimeCodeRequest(using: ASOneTimeCodeCredential(code: code), completionHandler: nil)
        }
    }
}
