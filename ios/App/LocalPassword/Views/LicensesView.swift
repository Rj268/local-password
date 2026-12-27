import LocalPasswordKit
import SwiftUI

/// Credit and licences for what others made in the app: the two word lists.
struct LicensesView: View {
    var body: some View {
        ScrollView {
            Text(verbatim: Generator.wordlistNotice + "\n\n" + PassphrasePolicy.commonWordsNotice)
                .font(.footnote)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding()
        }
        .navigationTitle("Third-party licenses")
        .navigationBarTitleDisplayMode(.inline)
    }
}
