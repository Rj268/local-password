import LocalPasswordKit
import SwiftUI

/// Credit and licence for the one thing in the app that others made: the word list.
struct LicensesView: View {
    var body: some View {
        ScrollView {
            Text(verbatim: Generator.wordlistNotice)
                .font(.footnote)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding()
        }
        .navigationTitle("Third-party licenses")
        .navigationBarTitleDisplayMode(.inline)
    }
}
