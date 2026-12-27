import Foundation

/// When the fields of one login last changed.
///
/// `known` has the time of every change a device saw, by field name. "name" is when the login
/// got its name, and "created" when it was put back, or kept, after a device had removed it.
/// No other field changed later than `others`. When "password" is not in there, nobody knows
/// whether it changed after another device's.
public struct FieldTimes: Equatable {
    public var others: String
    public var known: [String: String]

    public init(others: String = "", known: [String: String] = [:]) {
        self.others = others
        self.known = known
    }

    func at(_ name: String) -> String { known[name] ?? others }

    func latest() -> String { known.values.reduce(others, LoginMerge.later) }

    func edited() -> String {
        known.filter { $0.key != "created" }.values.reduce(others, LoginMerge.later)
    }
}

/// A login in a device's copy. `changed` is the one time 1.39.0 and earlier go by. In a row
/// they wrote, `times` is nil. `ids` is empty when the login has only the id that its name and
/// creation time give; it has several when devices had saved it separately.
public struct StampedEntry: Equatable {
    public var entry: [String: JSONValue]
    public var changed: String
    public var times: FieldTimes?
    public var ids: [String]

    public init(entry: [String: JSONValue], changed: String, times: FieldTimes? = nil, ids: [String] = []) {
        self.entry = entry
        self.changed = changed
        self.times = times
        self.ids = ids
    }

    public var name: String { entry["name"]?.stringValue ?? "" }
}

/// Which login a `Removal` is about: its name, and when it was made ("" in rows from 1.39.0 and earlier).
public struct RemovedLogin: Hashable {
    public var name: String
    public var created: String

    public init(_ name: String, created: String = "") {
        self.name = name
        self.created = created
    }

    public static func == (left: RemovedLogin, right: RemovedLogin) -> Bool {
        ExactText(left.name) == ExactText(right.name) && left.created == right.created
    }

    public func hash(into hasher: inout Hasher) {
        hasher.combine(ExactText(name))
        hasher.combine(created)
    }
}

/// A login that is gone from a name since `time`: removed, or `renamed`. `seen` has the times of
/// the version the removing device had. It is nil in a row from 1.39.0 or earlier, which has only
/// the name and the time.
public struct Removal: Equatable {
    public var time: String
    public var seen: FieldTimes?
    public var ids: [String]
    public var renamed: Bool

    public init(_ time: String, seen: FieldTimes? = nil, ids: [String] = [], renamed: Bool = false) {
        self.time = time
        self.seen = seen
        self.ids = ids
        self.renamed = renamed
    }
}

/// Text that is equal only when every character is the same, as in Python and Kotlin. To Swift's
/// String, an accent typed as one character or as two is the same text, so a set of names or
/// passwords would lose one of them.
struct ExactText: Hashable {
    let text: String

    init(_ text: String) { self.text = text }

    static func == (left: ExactText, right: ExactText) -> Bool { left.text.utf8.elementsEqual(right.text.utf8) }

    func hash(into hasher: inout Hasher) {
        var text = text
        text.withUTF8 { hasher.combine(bytes: UnsafeRawBufferPointer($0)) }
    }
}

/// A dictionary that remembers the order keys were first added, as Kotlin's LinkedHashMap.
struct OrderedMap<Key: Hashable, Value> {
    private(set) var keys: [Key] = []
    private var values: [Key: Value] = [:]

    subscript(key: Key) -> Value? {
        get { values[key] }
        set {
            if let newValue {
                if values.updateValue(newValue, forKey: key) == nil { keys.append(key) }
            } else if values.removeValue(forKey: key) != nil {
                keys.removeAll { $0 == key }
            }
        }
    }

    var pairs: [(key: Key, value: Value)] { keys.map { ($0, values[$0]!) } }
}

/// The merge behind `FolderSync.merge`. It follows folder_sync.py function by function, whose
/// description at the top explains the rules; sync_vectors.json and sync_random_vectors.json
/// pin them for every app.
enum LoginMerge {
    typealias Entry = [String: JSONValue]

    static let maxHistory = 5
    /// These parts of a login are combined from every version, each by its own rule. All others
    /// take their newest value.
    static let combined: Set<String> = [
        "name", "created", "modified", "last_used", "history", Passkeys.passkeysKey, Passkeys.deletedKey,
    ]
    /// Stored only when true, so a missing one says "no".
    static let flags: Set<String> = ["favorite", "archived"]
    /// What a login is signed in with. A removal never takes a newer one of these along unseen.
    static let passwordless = [Totp.key, Passkeys.passkeysKey]
    static let signIn = Set(passwordless + ["password"])

    // MARK: Text and times

    /// Orders text by code point, as Python does. Times are plain ASCII, so the later one is larger.
    static func less(_ left: String, _ right: String) -> Bool {
        left.utf8.lexicographicallyPrecedes(right.utf8)
    }

    static func later(_ left: String, _ right: String) -> String { less(left, right) ? right : left }

    static func earlier(_ left: String, _ right: String) -> String { less(right, left) ? right : left }

    static func latest(_ texts: some Sequence<String>) -> String { texts.reduce("", later) }

    static func exact(_ texts: some Sequence<String>) -> Set<ExactText> { Set(texts.map(ExactText.init)) }

    static func sorted(_ ids: Set<ExactText>) -> [String] { ids.map(\.text).sorted(by: less) }

    static func less(_ left: [String], _ right: [String]) -> Bool {
        for (one, other) in zip(left, right) where ExactText(one) != ExactText(other) { return less(one, other) }
        return left.count < right.count
    }

    static func ceiling(_ now: String) throws -> String {
        FolderSync.formatStamp(try moment(now).addingTimeInterval(TimeInterval(FolderSync.maxClockSkewMinutes * 60)))
    }

    static func floor(_ now: String) throws -> String {
        FolderSync.formatStamp(try moment(now).addingTimeInterval(-TimeInterval(FolderSync.deletionDays * 24 * 3600)))
    }

    private static func moment(_ now: String) throws -> Date {
        guard let date = FolderSync.parseStamp(now) else { throw VaultError.invalid("The clock time is not valid.") }
        return date
    }

    /// A second later. Text that is not a time stays as it is.
    static func after(_ stamp: String) -> String {
        let text = Array(stamp.utf8), digit = UInt8(ascii: "0")
        func number(_ place: Range<Int>) -> Int32 {
            text[place].reduce(0) { sum, byte in sum * 10 + Int32(byte) - Int32(digit) }
        }
        func written(_ seconds: time_t) -> String {
            var seconds = seconds, parts = tm()
            gmtime_r(&seconds, &parts)
            return String(format: "%04d-%02d-%02dT%02d:%02d:%02dZ", Int(parts.tm_year) + 1900, Int(parts.tm_mon) + 1,
                          Int(parts.tm_mday), Int(parts.tm_hour), Int(parts.tm_min), Int(parts.tm_sec))
        }
        guard text.count == 20 else { return stamp }
        var parts = tm()
        parts.tm_year = number(0..<4) - 1900
        parts.tm_mon = number(5..<7) - 1
        parts.tm_mday = number(8..<10)
        parts.tm_hour = number(11..<13)
        parts.tm_min = number(14..<16)
        parts.tm_sec = number(17..<19)
        let seconds = timegm(&parts)
        // Anything but a real time in this form comes back different.
        return written(seconds) == stamp ? written(seconds + 1) : stamp
    }

    // MARK: Entries

    /// A stored value as text, the same on every platform. Empty means nothing is set.
    static func text(_ value: JSONValue?) -> String {
        switch value {
        case .string(let text)?: return text
        case .bool(let flag)?: return flag ? "true" : "false"
        case .int(let number)?: return String(number)
        case .double(let number)?: return String(format: "%.6f", number)
        case .array(let list)?: return list.map { text($0) }.joined(separator: "\u{1}")
        case .object(let object)?:
            return object.keys.sorted(by: less).map { "\($0)=\(text(object[$0]))" }.joined(separator: "\u{2}")
        case .null?, nil: return ""
        }
    }

    /// Whether two JSON values are equal, with text compared exactly.
    static func equal(_ left: JSONValue?, _ right: JSONValue?) -> Bool {
        switch (left ?? .null, right ?? .null) {
        case (.string(let one), .string(let other)):
            return ExactText(one) == ExactText(other)
        case (.array(let one), .array(let other)):
            return one.count == other.count && zip(one, other).allSatisfy { equal($0, $1) }
        case (.object(let one), .object(let other)):
            return equal(one, other)
        case (let one, let other):
            return one == other
        }
    }

    static func equal(_ left: Entry, _ right: Entry) -> Bool {
        left.count == right.count && left.allSatisfy { key, value in right[key].map { equal(value, $0) } ?? false }
    }

    private static func name(_ entry: Entry) -> String { entry["name"]?.stringValue ?? "" }

    private static func password(_ entry: Entry) -> String { entry["password"]?.stringValue ?? "" }

    private static func created(_ entry: Entry) -> String { entry["created"]?.stringValue ?? "" }

    private static func modified(_ entry: Entry) -> String { entry["modified"]?.stringValue ?? "" }

    /// The earlier passwords, each with when it was replaced.
    private static func history(_ entry: Entry) -> [(password: String, replaced: String)] {
        (entry["history"]?.arrayValue ?? []).compactMap(\.objectValue).map { row in
            (row["password"]?.stringValue ?? "", row["replaced_at"]?.stringValue ?? "")
        }
    }

    private static func fields(_ entry: Entry) -> Set<String> { Set(entry.keys).subtracting(combined) }

    private static func withoutUse(_ passkeys: JSONValue?) -> JSONValue? {
        guard case .array(let rows)? = passkeys else { return passkeys }
        return .array(rows.map { row in row.objectValue.map { .object($0.filter { $0.key != "last_used" }) } ?? row })
    }

    /// Equal apart from the history, and when the login or a passkey in it was last used.
    private static func alike(_ left: Entry, _ right: Entry) -> Bool {
        func plain(_ entry: Entry) -> Entry {
            var rest = entry
            rest["last_used"] = nil
            rest["history"] = nil
            rest[Passkeys.passkeysKey] = withoutUse(entry[Passkeys.passkeysKey])
            return rest
        }
        return equal(plain(left), plain(right))
    }

    /// Whether two entries have a password, now or earlier, a code or a passkey in common.
    private static func linked(_ left: Entry, _ right: Entry) -> Bool {
        func secrets(_ entry: Entry) -> Set<ExactText> {
            let credentials = Passkeys.passkeys(in: entry).map { text($0["credential_id"]) }
            return exact([password(entry), text(entry[Totp.key])] + history(entry).map(\.password) + credentials)
                .subtracting([ExactText("")])
        }
        return !secrets(left).isDisjoint(with: secrets(right))
    }

    // MARK: When fields changed

    /// When the login got its password: when it replaced the one before, or else when the login was made.
    private static func passwordTime(_ entry: Entry) -> String {
        history(entry).map(\.replaced).reduce(password(entry).isEmpty ? "" : created(entry), later)
    }

    /// The times of a row that has only one, and whether the password's is certain.
    ///
    /// That one time stands for every other field. The history tells the password's, but not once
    /// 1.39.0 has merged the login: it dates the passwords that lose like the whole login, later
    /// than its last edit. The password can then be as new as that edit.
    private static func guessedTimes(_ entry: Entry, _ changed: String) -> (times: FieldTimes, certain: Bool) {
        let modified = modified(entry), history = history(entry)
        let recorded = !history.isEmpty || !less(created(entry), modified)
        let certain = recorded && history.allSatisfy { !less(modified, $0.replaced) }
        let time = earlier(certain ? passwordTime(entry) : modified, changed)
        return (FieldTimes(others: changed, known: time.isEmpty ? [:] : ["password": time]), certain)
    }

    private static func times(of row: StampedEntry) -> (times: FieldTimes, certain: Bool) {
        guard let times = row.times else { return guessedTimes(row.entry, row.changed) }
        return (times, times.known["password"] != nil)
    }

    static func defaultId(_ name: String, _ created: String) -> String { "\(created) \(name)" }

    private static func ids(_ stored: [String], _ entry: Entry) -> Set<ExactText> {
        exact(stored.isEmpty ? [defaultId(name(entry), created(entry))] : stored)
    }

    // MARK: Versions of a login

    /// One device's version of a login while merging.
    private final class Version {
        let entry: Entry
        let changed: String
        var times: FieldTimes
        /// Empty until `identify` finds them.
        var ids: Set<ExactText>
        /// The name and time it has in its device's copy.
        let filedName: String
        let filedTime: String
        /// Written by 1.39.0 or earlier.
        let old: Bool
        /// Whether the times were kept as the fields changed, not guessed from the entry.
        var exact: Bool
        /// Whether the password's time is when it was set, not just the latest it can have been.
        var certain: Bool
        /// The name this device has it under; nil for another device's version.
        let ownName: String?

        init(_ entry: Entry, _ changed: String, _ times: FieldTimes, _ ids: Set<ExactText>, filed: (String, String),
             old: Bool = false, exact: Bool = true, certain: Bool = true, ownName: String? = nil) {
            self.entry = entry
            self.changed = changed
            self.times = times
            self.ids = ids
            (filedName, filedTime) = filed
            self.old = old
            self.exact = exact
            self.certain = certain
            self.ownName = ownName
        }

        /// Whether its value of a field counts when it is empty: only when a device saw it being
        /// cleared. Otherwise its version may just never have had the value, and must not remove it.
        /// A row from 1.39.0 cannot tell, and is believed except about a password or website code.
        func sure(_ name: String) -> Bool {
            times.known[name] != nil || (old && !exact && !signIn.contains(name)) || flags.contains(name)
                || !text(entry[name]).isEmpty
        }

        /// Orders the versions of one field: the largest is its value.
        func says(less other: Version, _ name: String) -> Bool {
            if sure(name) != other.sure(name) { return other.sure(name) }
            let time = times.at(name), theirs = other.times.at(name)
            if time != theirs { return less(time, theirs) }
            let value = text(entry[name]), otherValue = text(other.entry[name])
            if ExactText(value) != ExactText(otherValue) { return less(value, otherValue) }
            return times.known[name] == nil && other.times.known[name] != nil
        }
    }

    /// A login while merging: every device's version of it.
    private final class Login {
        /// Where it goes in the list.
        var place: Int
        var versions: [Version] = []
        var ids: Set<ExactText> = []
        var name = ""
        /// When it got that name, and when it was put back or kept after a removal; "" when no device saw that.
        var named = ""
        var returned = ""

        init(place: Int) { self.place = place }

        func newest(_ field: String) -> Version {
            var candidates = versions
            if field == "password" {
                // 1.39.0 may have kept an older password in a merge. It loses to one that is known to have replaced it.
                candidates = versions.filter { one in one.certain || !versions.contains { replaced(one, $0) } }
                if candidates.isEmpty { candidates = versions }
            }
            return candidates.max { $0.says(less: $1, field) }!
        }

        private func replaced(_ one: Version, _ other: Version) -> Bool {
            let password = ExactText(LoginMerge.password(one.entry))
            return other.certain && ExactText(LoginMerge.password(other.entry)) != password
                && history(other.entry).contains { ExactText($0.password) == password }
        }

        /// Works out its name, and when it got it.
        func settle() {
            func time(_ version: Version) -> String { version.times.known["name"] ?? "" }
            let latest = versions.max { left, right in
                time(left) != time(right)
                    ? less(time(left), time(right)) : less(LoginMerge.name(left.entry), LoginMerge.name(right.entry))
            }!
            named = time(latest)
            name = LoginMerge.name(latest.entry)
            returned = LoginMerge.latest(versions.map { $0.times.known["created"] ?? "" })
        }

        var here: Bool { versions.contains { $0.ownName != nil } }

        func join(_ other: Login) {
            versions += other.versions
            ids.formUnion(other.ids)
        }
    }

    // MARK: Steps

    /// For the logins here, the name each has in the copy this device wrote last.
    ///
    /// A login that is not there under its own name was renamed when exactly one login that is
    /// gone was made at the same second and has a password, code or passkey in common. When
    /// several could be it, none counts: the merge then sees a removal and a new login, which
    /// loses nothing.
    private static func filedNames(_ own: OrderedMap<ExactText, Entry>,
                                   _ before: OrderedMap<ExactText, StampedEntry>) -> [ExactText: ExactText] {
        var names: [ExactText: ExactText] = [:]
        for (name, entry) in own.pairs {
            guard let was = before[name]?.entry else { continue }
            let sameTime = created(was).isEmpty || created(entry).isEmpty || created(was) == created(entry)
            if sameTime || linked(was, entry) { names[name] = name }
        }
        var gone: [String: [ExactText]] = [:]
        for (name, row) in before.pairs where names[name] == nil && !created(row.entry).isEmpty {
            gone[created(row.entry), default: []].append(name)
        }
        var pairs: [(old: ExactText, fresh: ExactText)] = []
        for (fresh, entry) in own.pairs where names[fresh] == nil {
            for old in gone[created(entry)] ?? [] where linked(before[old]!.entry, entry) { pairs.append((old, fresh)) }
        }
        let olds = Dictionary(grouping: pairs, by: \.old), news = Dictionary(grouping: pairs, by: \.fresh)
        for (old, fresh) in pairs where olds[old]!.count == 1 && news[fresh]!.count == 1 { names[fresh] = old }
        return names
    }

    /// This device's version of a login in its last copy, and the fields changed here since.
    private static func edited(_ entry: Entry, filed: String, _ row: StampedEntry,
                               now: String) -> (version: Version, changes: Set<String>) {
        let was = row.entry
        var (times, certain) = times(of: row)
        var changes = fields(was).union(fields(entry)).filter { !equal(was[$0], entry[$0]) }
        if !equal(withoutUse(was[Passkeys.passkeysKey]), withoutUse(entry[Passkeys.passkeysKey])) {
            changes.insert(Passkeys.passkeysKey)
        }
        if ExactText(name(entry)) != ExactText(filed) { changes.insert("name") }
        var changed = row.changed
        if !changes.isEmpty {
            var modified = modified(entry)
            if !less(LoginMerge.modified(was), modified) || less(now, modified) || after(modified) == modified { modified = now }
            var known = times.known
            for key in changes {
                // Another field may have been edited after the password.
                let time = key == "password" ? earlier(passwordTime(entry), modified) : modified
                // Always later than the value it replaces, whatever the clocks say.
                known[key] = later(less(times.at(key), time) ? time : modified, after(times.at(key)))
            }
            times = FieldTimes(others: times.others, known: known)
            changed = later(times.latest(), after(changed))
            certain = certain || changes.contains("password")
        }
        let version = Version(entry, changed, times, ids(row.ids, was), filed: (filed, row.changed), certain: certain,
                              ownName: name(entry))
        return (version, changes)
    }

    static func newer(_ left: Removal?, _ right: Removal) -> Removal {
        guard let left else { return right }
        func isLess(_ one: Removal, _ other: Removal) -> Bool {
            if one.time != other.time { return less(one.time, other.time) }
            if (one.seen != nil) != (other.seen != nil) { return one.seen == nil }
            if one.renamed != other.renamed { return one.renamed }
            return less(one.ids, other.ids)
        }
        let (older, newer) = isLess(right, left) ? (right, left) : (left, right)
        guard let first = newer.seen, let second = older.seen else { return newer }
        var result = newer
        let known = Set(first.known.keys).union(second.known.keys).map { ($0, later(first.at($0), second.at($0))) }
        result.seen = FieldTimes(others: later(first.others, second.others), known: Dictionary(uniqueKeysWithValues: known))
        result.ids = sorted(exact(newer.ids + older.ids))
        return result
    }

    /// Whether this version of a removed login was changed later, or has what the removing device
    /// had not seen: a password, code or passkey, or another device's login of the same name.
    private static func changedSince(_ removal: Removal, _ version: Version) -> Bool {
        let times = version.times
        if less(removal.time, times.edited()) { return true }
        guard let seen = removal.seen else { return false }
        if !version.ids.isSubset(of: exact(removal.ids)) { return true }
        if less(seen.at("password"), times.at("password")), version.certain || less(seen.latest(), version.changed) {
            return true
        }
        return passwordless.contains { less(seen.at($0), times.known[$0] ?? "") && !text(version.entry[$0]).isEmpty }
    }

    /// Finds the ids of the versions without: rows from 1.39.0, and logins that are not in this
    /// device's last copy.
    ///
    /// Such a login is the one that has its name and creation time in another copy, or had them
    /// before it was removed or renamed. When 1.39.0 renames a login, its copy has a removal of
    /// the old name, and the same password under the new one.
    ///
    /// Two logins here are never one: an older copy of a renamed login that was put back or
    /// imported stays a login of its own.
    private static func identify(_ versions: [Version], _ removals: Removals) {
        var named: [RemovedLogin: [Version]] = [:]
        var moved: [String: [Version]] = [:]
        var here: Set<ExactText> = []
        for version in versions where !version.ids.isEmpty {
            let created = created(version.entry)
            for name in exact([name(version.entry), version.filedName]) {
                named[RemovedLogin(name.text, created: created), default: []].append(version)
                if !created.isEmpty, let removal = removals[name.text], removal.seen == nil {
                    moved[created, default: []].append(version)
                }
            }
            if version.ownName != nil { here.formUnion(version.ids) }
        }
        for version in versions where version.ids.isEmpty {
            let name = name(version.entry), created = created(version.entry)
            func linkedIds(_ found: [Version]?) -> [Set<ExactText>] {
                Array(Set((found ?? []).filter { linked($0.entry, version.entry) }.map(\.ids)))
            }
            let same = linkedIds(named[RemovedLogin(name, created: created)])
            let renamed = linkedIds(moved[created])
            if let first = same.min(by: { less(sorted($0), sorted($1)) }) {
                version.ids = first
            } else if let removal = removals[name, created] {
                version.ids = ids(removal.ids, version.entry)
            } else if version.old, renamed.count == 1 {
                version.ids = renamed[0]
                version.times.known["name"] = version.changed
            } else {
                version.ids = ids([], version.entry)
            }
            if version.ownName != nil {
                if !version.ids.isDisjoint(with: here) { version.ids = [ExactText(defaultId(name, created) + "+")] }
                here.formUnion(version.ids)
            }
        }
    }

    /// The logins that `versions` are of, in the order they first appear.
    private static func grouped(_ versions: [Version]) -> [Login] {
        var logins: [Int: Login] = [:]
        var holder: [ExactText: Int] = [:]
        for (index, version) in versions.enumerated() {
            let numbers = Set(version.ids.compactMap { holder[$0] }).sorted()
            let first = numbers.first ?? index
            let login = logins[first] ?? Login(place: first)
            logins[first] = login
            for other in numbers.dropFirst() { login.join(logins.removeValue(forKey: other)!) }
            login.versions.append(version)
            login.ids.formUnion(version.ids)
            for id in login.ids { holder[id] = first }
        }
        return logins.values.sorted { $0.place < $1.place }
    }

    /// Joins logins that are one account saved on two devices, and gives two accounts under one
    /// name a name each.
    ///
    /// Logins of one name are two accounts when both have a username and the usernames differ.
    /// The name that sorts first stays, or else the older account's; names are the same when only
    /// letter case differs, but such logins are never joined.
    private static func onePerName(_ logins: [Login], now: String) -> [Login] {
        func made(_ login: Login) -> String {
            login.versions.map { created($0.entry) }.filter { !$0.isEmpty }.min(by: less) ?? ""
        }
        func user(_ login: Login) -> ExactText {
            ExactText(Entries.nameKey(text(login.newest("username").entry["username"])))
        }
        func isLess(_ left: Login, _ right: Login) -> Bool {
            if ExactText(left.name) != ExactText(right.name) { return less(left.name, right.name) }
            if made(left) != made(right) { return less(made(left), made(right)) }
            return less(sorted(left.ids), sorted(right.ids))
        }
        let named = Dictionary(grouping: logins) { ExactText(Entries.nameKey($0.name)) }
        var taken = Set(named.keys.map(\.text))
        var result = named.values.filter { $0.count == 1 }.flatMap { $0 }
        for (_, group) in named.filter({ $0.value.count > 1 }).sorted(by: { less($0.key.text, $1.key.text) }) {
            var accounts: [Login] = []
            for login in group.sorted(by: isLess) {
                let same = accounts.first { one in
                    guard ExactText(one.name) == ExactText(login.name) else { return false }
                    let users = [user(one), user(login)]
                    return made(one) == made(login) || users[0] == users[1] || users.contains(ExactText(""))
                }
                guard let same else {
                    accounts.append(login)
                    continue
                }
                same.join(login)
                same.settle()
                same.place = min(same.place, login.place)
            }
            for login in accounts.dropFirst() {
                login.name = Entries.numberedName(login.name, taken: taken)
                login.named = now
                taken.insert(Entries.nameKey(login.name))
            }
            result += accounts
        }
        return result.sorted { $0.place < $1.place }
    }

    /// Every earlier password, the latest replaced first; at most `maxHistory`.
    private static func mergedHistory(_ versions: [Version], password current: String, replacedAt: String) -> [JSONValue] {
        let histories = versions.map { history($0.entry) }
        var past: [ExactText: String] = [:]
        for (password, replaced) in histories.joined() {
            past[ExactText(password)] = later(past[ExactText(password)] ?? "", replaced)
        }
        let lost = exact(versions.map { password($0.entry) }).subtracting([ExactText(current), ExactText("")])
            .filter { past[$0] == nil }
        var rows = histories[0]
        let agree = histories.allSatisfy { other in
            other.count == rows.count && zip(other, rows).allSatisfy { left, right in
                ExactText(left.password) == ExactText(right.password) && left.replaced == right.replaced
            }
        }
        if !agree || !lost.isEmpty || past[ExactText(current)] != nil {
            for password in lost { past[password] = replacedAt }
            past[ExactText(current)] = nil
            rows = past.map { ($0.key.text, $0.value) }
                .sorted { $0.1 != $1.1 ? less($1.1, $0.1) : less($1.0, $0.0) }
                .prefix(maxHistory).map { (password: $0.0, replaced: $0.1) }
        }
        return rows.map { .object(["password": .string($0.password), "replaced_at": .string($0.replaced)]) }
    }

    /// One login from every version of it, or nil when nothing is left to sign in with.
    private static func combine(_ login: Login) throws -> StampedEntry? {
        let versions = login.versions, first = versions[0]
        let ids = sorted(login.ids)
        let settled = ExactText(name(first.entry)) == ExactText(login.name)
            && (first.times.known["name"] ?? "") == login.named && (first.times.known["created"] ?? "") == login.returned
        if settled, versions.allSatisfy({
            $0.changed == first.changed && $0.times == first.times && equal($0.entry, first.entry)
        }) {
            return StampedEntry(entry: first.entry, changed: first.changed, times: first.times, ids: ids)
        }

        let others = latest(versions.map(\.times.others))
        var known = ["name": login.named, "created": login.returned].filter { !$0.value.isEmpty }
        var merged: Entry = [:]
        let keys = versions.reduce(into: Set<String>()) { $0.formUnion(fields($1.entry).union($1.times.known.keys)) }
        for key in keys.subtracting(combined) {
            let newest = login.newest(key)
            merged[key] = newest.entry[key]
            if key == "password" && !newest.certain { continue }
            let time = newest.times.at(key)
            let cleared = !flags.contains(key) && newest.sure(key) && text(newest.entry[key]).isEmpty
            if newest.times.known[key] != nil || time != others || cleared { known[key] = time }
        }
        let passkeyChange = latest(versions.map { $0.times.known[Passkeys.passkeysKey] ?? "" })
        if !passkeyChange.isEmpty { known[Passkeys.passkeysKey] = passkeyChange }
        let ranked = versions.map { (entry: $0.entry, time: $0.times.latest(), text: text(.object($0.entry))) }
            .sorted { $0.time != $1.time ? less($1.time, $0.time) : less($1.text, $0.text) }
        merged = Passkeys.withMerged(merged, versions: ranked.map(\.entry))
        if password(merged).isEmpty && !SignIn.needsNoPassword(merged) {
            // Cleared on one device, while the passkeys or code that replaced it went on another.
            let kept = versions.filter { !password($0.entry).isEmpty }.max { $0.says(less: $1, "password") }
            guard let kept else { return nil }
            merged["password"] = kept.entry["password"]
            known["password"] = after(latest(versions.map { $0.times.at("password") }))
        }
        merged["name"] = .string(login.name)
        for key in ["created", "modified", "last_used"] {
            let found = versions.compactMap { $0.entry[key]?.stringValue }.filter { !$0.isEmpty }
            let pick = key == "created" ? found.min(by: less) : found.max(by: less)
            if let pick { merged[key] = .string(pick) }
        }
        merged["history"] = .array(mergedHistory(versions, password: password(merged),
                                                 replacedAt: known["password"] ?? others))
        let entry = try FolderSync.entryJson(try Entries.entry(from: merged))

        let times = FieldTimes(others: others, known: known)
        var changed = later(times.latest(), latest(versions.map(\.changed)))
        let different = versions.filter { !alike($0.entry, entry) }
        if different.contains(where: \.old), !less(latest(different.map(\.changed)), changed) {
            // 1.39.0 takes the login with the latest time whole, so this one has to be later.
            changed = after(changed)
        }
        return StampedEntry(entry: entry, changed: changed, times: times, ids: ids)
    }

    /// Reads times later than this device's clock plus the limit as that bound, and counts such rows.
    private struct Bounds {
        let ceiling: String
        var lowered = 0

        private func times(_ times: FieldTimes?) -> FieldTimes? {
            times.map { FieldTimes(others: earlier($0.others, ceiling), known: $0.known.mapValues { earlier($0, ceiling) }) }
        }

        mutating func row(_ row: StampedEntry) -> StampedEntry {
            var bounded = row
            bounded.changed = earlier(row.changed, ceiling)
            bounded.times = times(row.times)
            if bounded.changed != row.changed || bounded.times != row.times { lowered += 1 }
            return bounded
        }

        mutating func removal(_ removal: Removal) -> Removal {
            var bounded = removal
            bounded.time = earlier(removal.time, ceiling)
            bounded.seen = times(removal.seen)
            if bounded != removal { lowered += 1 }
            return bounded
        }
    }

    /// The removals of a merge, one for each login and name.
    private struct Removals {
        var rows: [RemovedLogin: Removal] = [:]

        subscript(name: String, created: String = "") -> Removal? { rows[RemovedLogin(name, created: created)] }

        mutating func add(_ name: String, _ created: String, _ removal: Removal) {
            let login = RemovedLogin(name, created: created)
            rows[login] = newer(rows[login], removal)
        }

        /// 1.39.0 passes removals on without their details, at the same time.
        mutating func dropRepeats() {
            var described: [ExactText: String] = [:]
            for (login, removal) in rows where removal.seen != nil {
                described[ExactText(login.name)] = later(described[ExactText(login.name)] ?? "", removal.time)
            }
            rows = rows.filter { login, removal in
                removal.seen != nil || less(described[ExactText(login.name)] ?? "", removal.time)
            }
        }
    }

    // MARK: Merge

    static func merge(local: [SavedPassword], base: DeviceCopy?, peers: [DeviceCopy], device: String, now: String,
                      kind: String, forgotten: [String: String]) throws -> SyncMerge {
        var bounds = Bounds(ceiling: try ceiling(now))
        var before = OrderedMap<ExactText, StampedEntry>()
        for row in base?.entries ?? [] { before[ExactText(row.name)] = bounds.row(row) }
        var removals = Removals()
        for (login, removal) in base?.deleted ?? [:] { removals.rows[login] = bounds.removal(removal) }
        var own = OrderedMap<ExactText, Entry>()
        for item in local {
            let entry = try FolderSync.entryJson(item)
            own[ExactText(name(entry))] = entry
        }

        // This device's logins, dated by what changed since its last copy, and the ones that are gone since.
        let filed = filedNames(own, before)
        var versions: [Version] = []
        var editedHere: [ExactText: Set<String>] = [:]
        for (name, entry) in own.pairs {
            if let filedName = filed[name], let row = before[filedName] {
                let (version, changes) = edited(entry, filed: filedName.text, row, now: now)
                versions.append(version)
                editedHere[name] = changes
                continue
            }
            let time = modified(entry).isEmpty ? created(entry) : modified(entry)
            let row = bounds.row(StampedEntry(entry: entry, changed: time))
            var (times, certain) = guessedTimes(entry, row.changed)
            if let removal = removals[name.text, created(entry)] ?? removals[name.text], !removal.renamed,
               !less(removal.time, row.changed) {
                // Put back after it was removed, for example with Undo.
                times.known["created"] = later(now, after(removal.time))
            }
            versions.append(Version(entry, times.latest(), times, [], filed: (name.text, row.changed), exact: false,
                                    certain: certain, ownName: name.text))
            editedHere[name] = fields(entry).filter { !text(entry[$0]).isEmpty }
        }
        let stillHere = Set(filed.values)
        for (name, row) in before.pairs where !stillHere.contains(name) {
            let removal = Removal(later(now, row.changed), seen: times(of: row).times, ids: sorted(ids(row.ids, row.entry)))
            removals.add(name.text, created(row.entry), removal)
        }

        // The other devices'.
        for peer in peers {
            for stored in peer.entries {
                let row = bounds.row(stored), old = row.times == nil
                let (times, certain) = times(of: row)
                versions.append(Version(row.entry, row.changed, times, old ? [] : ids(row.ids, row.entry),
                                        filed: (row.name, row.changed), old: old, exact: !old, certain: certain))
            }
            for (login, removal) in peer.deleted { removals.add(login.name, login.created, bounds.removal(removal)) }
        }
        removals.dropRepeats()

        identify(versions, removals)
        var removedIds: [ExactText: [Removal]] = [:]
        for removal in removals.rows.values where !removal.renamed {
            for id in removal.ids { removedIds[ExactText(id), default: []].append(removal) }
        }
        var kept = 0
        var staying: [Login] = []
        for login in grouped(versions) {
            for version in login.versions where !version.exact && version.times.known["created"] == nil {
                guard let twin = login.versions.first(where: { $0.exact && alike($0.entry, version.entry) }) else { continue }
                // This row only passes the login on: the other one knows the times.
                version.times = twin.times
                version.exact = true
                version.certain = twin.certain
            }
            login.settle()
            if let unnamed = removals[login.name], unnamed.seen == nil,
               login.versions.allSatisfy({ !less(unnamed.time, $0.times.latest()) }) {
                let fresh = login.versions.contains { version in
                    version.ownName.flatMap { editedHere[ExactText($0)] }.map { !$0.isDisjoint(with: signIn) } ?? false
                }
                if base == nil || !fresh { continue }
                // No other device can have seen the password, code or passkey that is new here since the last sync.
                login.returned = after(unnamed.time)
                kept += 1
            }
            let removal = login.ids.flatMap { removedIds[$0] ?? [] }.reduce(nil as Removal?) { newer($0, $1) }
            if let removal {
                let changed = login.versions.contains { changedSince(removal, $0) }
                let removed = !less(removal.time, login.returned)
                if !changed && removed {
                    for version in login.versions { removals.add(version.filedName, created(version.entry), removal) }
                    continue
                }
                if changed && (removed || !login.here) { kept += 1 }
                login.returned = later(login.returned, after(removal.time))
            }
            staying.append(login)
        }

        let logins = onePerName(staying, now: now)
        var rows = OrderedMap<ExactText, StampedEntry>()
        for login in logins {
            guard let row = try combine(login) else { continue }
            rows[ExactText(login.name)] = row
            for version in login.versions where ExactText(version.filedName) != ExactText(login.name) {
                let moved = Removal(later(login.named, version.filedTime), seen: FieldTimes(), ids: row.ids, renamed: true)
                removals.add(version.filedName, created(version.entry), moved)
            }
        }
        for (login, removal) in removals.rows {
            // 1.39.0 goes by these two times alone.
            let name = ExactText(login.name)
            guard var row = rows[name], !less(removal.time, row.changed) else { continue }
            row.changed = after(removal.time)
            rows[name] = row
        }

        // What became of the logins this device had.
        var came: [ExactText: Entry] = [:]
        for login in logins {
            guard let row = rows[ExactText(login.name)] else { continue }
            for version in login.versions { if let ownName = version.ownName { came[ExactText(ownName)] = row.entry } }
        }
        let copy = DeviceCopy(device: device, written: now, entries: rows.pairs.map(\.value),
                              deleted: published(removals, rows, floor: try floor(now)), kind: kind, forgotten: forgotten)
        var result = SyncMerge(items: try copy.entries.map { try Entries.entry(from: $0.entry) }, copy: copy)
        for (name, entry) in own.pairs {
            let changes = editedHere[name] ?? []
            guard let now = came[name] else {
                result.removed += 1
                if !changes.isEmpty { result.conflicts += 1 }
                continue
            }
            if !equal(now, entry) { result.updated += 1 }
            let replaced = changes.subtracting(["name", Passkeys.passkeysKey]).contains { key in
                ExactText(text(now[key])) != ExactText(text(entry[key]))
            }
            if replaced { result.conflicts += 1 }
        }
        result.added = logins.filter { rows[ExactText($0.name)] != nil && !$0.here }.count
        result.clamped = bounds.lowered
        result.kept = kept
        return result
    }

    /// The removals to pass on: recent, and of logins that are not in the list.
    private static func published(_ removals: Removals, _ rows: OrderedMap<ExactText, StampedEntry>,
                                  floor: String) -> [RemovedLogin: Removal] {
        let present = Set(rows.pairs.map { RemovedLogin($0.key.text, created: created($0.value.entry)) })
        let recent = removals.rows.filter { login, removal in
            !less(removal.time, floor) && !present.contains(login)
                && (removal.seen != nil || rows[ExactText(login.name)] == nil)
        }
        return Dictionary(uniqueKeysWithValues: newestFirst(recent).prefix(FolderSync.maxDeletions).map { ($0.key, $0.value) })
    }

    static func newestFirst(_ deleted: [RemovedLogin: Removal]) -> [(key: RemovedLogin, value: Removal)] {
        deleted.sorted { left, right in
            if left.value.time != right.value.time { return less(right.value.time, left.value.time) }
            if ExactText(left.key.name) != ExactText(right.key.name) { return less(right.key.name, left.key.name) }
            return less(right.key.created, left.key.created)
        }
    }
}
