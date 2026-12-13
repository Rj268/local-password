import AuthenticationServices
import LocalPasswordKit
import SwiftUI

/// The AutoFill extension: iOS opens it when someone picks Local Password from the Passwords
/// key above the keyboard. It unlocks the vault itself (Face ID or the passphrase), shows the
/// logins saved for the site first, and hands back the chosen username and password, or the
/// one-time code. It reads the vault and never changes it, and nothing stays unlocked after it
/// closes.
final class CredentialProviderViewController: ASCredentialProviderViewController {
    private let model = AutoFillModel()

    override func viewDidLoad() {
        super.viewDidLoad()
        model.fillPassword = { [weak self] item in
            let credential = ASPasswordCredential(user: item.username, password: item.password)
            self?.extensionContext.completeRequest(withSelectedCredential: credential, completionHandler: nil)
        }
        model.fillCode = { [weak self] code in self?.completeOneTimeCode(code) }
        model.cancel = { [weak self] in
            self?.extensionContext.cancelRequest(withError: NSError(
                domain: ASExtensionErrorDomain, code: ASExtensionError.Code.userCanceled.rawValue))
        }
        let host = UIHostingController(rootView: AutoFillView().environment(model))
        addChild(host)
        host.view.frame = view.bounds
        host.view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.addSubview(host.view)
        host.didMove(toParent: self)
    }

    override func prepareCredentialList(for serviceIdentifiers: [ASCredentialServiceIdentifier]) {
        model.start(sites: serviceIdentifiers.map(\.identifier), wants: .password)
    }

    @available(iOS 18.0, *)
    override func prepareOneTimeCodeCredentialList(for serviceIdentifiers: [ASCredentialServiceIdentifier]) {
        model.start(sites: serviceIdentifiers.map(\.identifier), wants: .oneTimeCode)
    }

    private func completeOneTimeCode(_ code: String) {
        if #available(iOS 18.0, *) {
            extensionContext.completeOneTimeCodeRequest(using: ASOneTimeCodeCredential(code: code), completionHandler: nil)
        }
    }
}
