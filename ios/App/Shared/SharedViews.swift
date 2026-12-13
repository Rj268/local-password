import LocalPasswordKit
import SwiftUI

/// A message under a form, in red for problems.
struct MessageText: View {
    let text: String?
    var isError = true

    var body: some View {
        if let text, !text.isEmpty {
            Text(text)
                .font(.callout)
                .foregroundStyle(isError ? Color.red : Color.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

extension Error {
    /// The text to show for an error: the vault's own wording where there is one.
    var displayText: String {
        if let vault = self as? LocalPasswordKit.VaultError { return KitText.translate(vault.message) }
        return localizedDescription
    }
}
