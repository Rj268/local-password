import Foundation
import LocalPasswordKit
import SwiftUI

/// Spanish (and any later language) for the words and messages that come from LocalPasswordKit.
///
/// The vault core is shared with tests and stays in English. The app translates its messages here,
/// with the same keys in Localizable.xcstrings.
enum KitText {
    /// The message in the iPhone's language, or the English text when there is no translation.
    static func translate(_ message: String) -> String {
        if case let (first, _)? = numbers(in: message, matching: #"^Use at least (\d+) characters for the passphrase\.$"#) {
            return String(localized: "Use at least \(first) characters for the passphrase.")
        }
        if case let (bits, needed)? = numbers(
            in: message,
            matching: #"^That passphrase is too easy to guess \(about (\d+) bits; (\d+) needed\)\. Try four or more random words\.$"#
        ) {
            return String(localized: "That passphrase is too easy to guess (about \(bits) bits; \(needed) needed). Try four or more random words.")
        }
        if case let (low, high)? = numbers(in: message, matching: #"^Password length must be between (\d+) and (\d+)\.$"#) {
            return String(localized: "Password length must be between \(low) and \(high).")
        }
        if case let (low, high)? = numbers(in: message, matching: #"^Word count must be between (\d+) and (\d+)\.$"#) {
            return String(localized: "Word count must be between \(low) and \(high).")
        }
        if case let (most, _)? = numbers(
            in: message,
            matching: #"^That is more than (\d+) words\. Save each set of recovery words as its own entry\.$"#
        ) {
            return String(localized: "That is more than \(most) words. Save each set of recovery words as its own entry.")
        }
        return Bundle.main.localizedString(forKey: message, value: message, table: nil)
    }

    /// The one or two whole numbers a message carries, when it has the given shape.
    private static func numbers(in message: String, matching pattern: String) -> (Int, Int)? {
        guard let regex = try? NSRegularExpression(pattern: pattern),
              let match = regex.firstMatch(in: message, range: NSRange(message.startIndex..., in: message))
        else { return nil }
        var found: [Int] = []
        for group in 1..<match.numberOfRanges {
            if let range = Range(match.range(at: group), in: message), let value = Int(message[range]) {
                found.append(value)
            }
        }
        guard let first = found.first else { return nil }
        return (first, found.count > 1 ? found[1] : 0)
    }
}

extension Generator.Tier {
    /// The strength word, in the iPhone's language.
    var title: String {
        switch self {
        case .veryWeak: String(localized: "Very weak")
        case .weak: String(localized: "Weak")
        case .fair: String(localized: "Fair")
        case .strong: String(localized: "Strong")
        case .veryStrong: String(localized: "Very strong")
        }
    }
}

extension PassphrasePolicy.Rating {
    /// The passphrase rating, in the iPhone's language.
    var title: String {
        switch self {
        case .tooWeak: String(localized: "Too weak")
        case .acceptable: String(localized: "Acceptable")
        case .strong: String(localized: "Strong")
        case .veryStrong: String(localized: "Very strong")
        }
    }
}
