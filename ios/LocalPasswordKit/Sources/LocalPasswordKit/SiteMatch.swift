import Foundation

/// Which saved logins AutoFill offers for a requested web domain. A port of SiteMatch.kt.
public enum SiteMatch {
    /// Lowercase ASCII host of a saved URL or a bare domain; one without a scheme is taken as https.
    public static func host(_ value: String) -> String? {
        let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty || trimmed.unicodeScalars.contains(where: { $0.value <= 32 }) { return nil }
        let rest: Substring
        if let scheme = trimmed.range(of: "://") {
            rest = trimmed[scheme.upperBound...]
        } else {
            rest = Substring(trimmed)
        }
        var authority = rest.prefix { $0 != "/" && $0 != "?" && $0 != "#" }
        if let at = authority.lastIndex(of: "@") { authority = authority[authority.index(after: at)...] }
        if authority.hasPrefix("[") {
            guard let close = authority.firstIndex(of: "]") else { return nil }
            let inside = authority[..<close]
            if inside.isEmpty { return nil }
            return (inside + "]").lowercased()
        }
        let raw = authority.prefix { $0 != ":" }
        return toASCII(String(raw))
    }

    /// Treats www.example.com and example.com as one site. Other subdomains stay separate:
    /// telling a shared suffix (co.uk) from a site needs the Public Suffix List.
    public static func siteHost(_ value: String) -> String? {
        guard let found = host(value) else { return nil }
        let apex = found.hasPrefix("www.") ? String(found.dropFirst(4)) : found
        return found.hasPrefix("www.") && apex.contains(".") ? apex : found
    }

    public static func sameSite(_ savedUrl: String, _ requestedDomain: String) -> Bool {
        guard let saved = siteHost(savedUrl) else { return false }
        return saved == siteHost(requestedDomain)
    }

    // MARK: - International names

    /// The ASCII form of a host name as browsers make it (UTS #46): "straße" and "strasse" are two
    /// sites. Letters are lowercased one by one, because a whole word that ends in "Σ" could get
    /// another last letter ("ς").
    static func toASCII(_ name: String) -> String? {
        var host = name
        if !name.unicodeScalars.allSatisfy(\.isASCII) {
            var kept = String.UnicodeScalarView()
            kept.append(contentsOf: name.unicodeScalars.filter { !isLeftOut($0) })
            let text = String(kept).precomposedStringWithCompatibilityMapping
            let lower = text.unicodeScalars.map { scalar in
                switch scalar {
                case "\u{3002}": "."
                case "\u{1E9E}": "\u{DF}"
                default: scalar.properties.lowercaseMapping
                }
            }.joined().precomposedStringWithCanonicalMapping
            let labels = lower.split(separator: ".", omittingEmptySubsequences: false).map { label in
                label.unicodeScalars.allSatisfy(\.isASCII) ? String(label) : punycode(String(label)).map { "xn--" + $0 }
            }
            if labels.contains(nil) { return nil }
            host = labels.compactMap { $0 }.joined(separator: ".")
        }
        host = host.lowercased()
        if host.hasSuffix(".") { host.removeLast() }
        let labels = host.split(separator: ".", omittingEmptySubsequences: false)
        return labels.allSatisfy { (1...63).contains($0.utf8.count) } ? host : nil
    }

    /// Characters a host name loses: soft hyphen, zero-width space, word joiner, variation selectors.
    private static func isLeftOut(_ scalar: Unicode.Scalar) -> Bool {
        switch scalar.value {
        case 0xAD, 0x34F, 0x180B...0x180D, 0x200B, 0x2060, 0x2064, 0xFE00...0xFE0F, 0xFEFF: true
        default: false
        }
    }

    /// RFC 3492 Punycode encoding of one label.
    static func punycode(_ input: String) -> String? {
        let base = 36, tMin = 1, tMax = 26, skew = 38, damp = 700
        let scalars = input.unicodeScalars.map { Int($0.value) }
        var output = scalars.filter { $0 < 0x80 }.map { Character(UnicodeScalar(UInt8($0))) }
        let basicCount = output.count
        var handled = basicCount
        if basicCount > 0 { output.append("-") }
        var n = 0x80, delta = 0, bias = 72

        func digit(_ value: Int) -> Character {
            Character(UnicodeScalar(UInt8(value < 26 ? value + 97 : value + 22)))
        }
        func adapt(_ delta: Int, _ count: Int, _ first: Bool) -> Int {
            var delta = first ? delta / damp : delta / 2
            delta += delta / count
            var k = 0
            while delta > ((base - tMin) * tMax) / 2 {
                delta /= base - tMin
                k += base
            }
            return k + (base - tMin + 1) * delta / (delta + skew)
        }

        while handled < scalars.count {
            guard let next = scalars.filter({ $0 >= n }).min() else { return nil }
            let (product, overflow) = (next - n).multipliedReportingOverflow(by: handled + 1)
            if overflow { return nil }
            delta += product
            n = next
            for scalar in scalars {
                if scalar < n { delta += 1 }
                if scalar == n {
                    var q = delta
                    var k = base
                    while true {
                        let t = k <= bias ? tMin : (k >= bias + tMax ? tMax : k - bias)
                        if q < t { break }
                        output.append(digit(t + (q - t) % (base - t)))
                        q = (q - t) / (base - t)
                        k += base
                    }
                    output.append(digit(q))
                    bias = adapt(delta, handled + 1, handled == basicCount)
                    delta = 0
                    handled += 1
                }
            }
            delta += 1
            n += 1
        }
        return String(output)
    }
}
