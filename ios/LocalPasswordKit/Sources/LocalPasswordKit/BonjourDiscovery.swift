import Darwin
import Foundation
import dnssd

/// Sync over Wi-Fi discovery through the system's Bonjour service (mDNSResponder): announces
/// a random name with the beacon in its TXT record, and hands `WifiSync` the other
/// announcements it resolves to a local IPv4 address. The same as MacDiscovery in
/// wifi_discovery.py. Nothing here leaves the local network. Join over Wi-Fi uses its own
/// service type; a start with port 0 only listens and announces nothing.
public final class BonjourDiscovery: WifiDiscovery {
    /// macOS 15 and iOS answer this when the app may not use the local network.
    static let policyDenied: DNSServiceErrorType = -65570
    private static let flagAdd: DNSServiceFlags = 0x2
    private static let protocolIPv4: DNSServiceProtocol = 0x1

    /// One service being resolved, then looked up.
    final class Job {
        unowned let owner: BonjourDiscovery
        let name: String
        var ref: DNSServiceRef?
        var lookup: DNSServiceRef?
        var port: UInt16 = 0
        var txt: [String: String] = [:]

        init(owner: BonjourDiscovery, name: String) {
            self.owner = owner
            self.name = name
        }
    }

    private let queue = DispatchQueue(label: "app.localpassword.wifi-bonjour")
    private let lock = NSLock()
    private var registration: DNSServiceRef?
    private var browser: DNSServiceRef?
    private var jobs: [ObjectIdentifier: Job] = [:]
    private var names: [String: String] = [:]
    private var own = ""
    private var stopped = false
    private var refused = false
    private var found: (WifiPeer) -> Void = { _ in }
    private var lost: (String) -> Void = { _ in }

    private let serviceType: String

    public init(serviceType: String = WifiSyncProtocol.serviceType) {
        self.serviceType = serviceType
    }

    public var denied: Bool {
        lock.lock()
        defer { lock.unlock() }
        return refused
    }

    public func start(port: UInt16, txt: [String: String], found: @escaping (WifiPeer) -> Void,
                      lost: @escaping (String) -> Void) throws {
        own = "lp-" + wifiHex(WifiSyncProtocol.randomBytes(6))
        self.found = found
        self.lost = lost
        let context = Unmanaged.passUnretained(self).toOpaque()
        if port != 0 {
            let record = Self.encodeTXT(txt)
            var registered: DNSServiceRef?
            let error = record.withUnsafeBytes { raw in
                DNSServiceRegister(&registered, 0, 0, own, serviceType, nil, nil, port.bigEndian,
                                   UInt16(record.count), raw.baseAddress, { _, _, error, _, _, _, context in
                                       guard let context else { return }
                                       Unmanaged<BonjourDiscovery>.fromOpaque(context).takeUnretainedValue().note(error)
                                   }, context)
            }
            guard error == 0, let registered else {
                note(error)
                throw VaultError.invalid("Bonjour did not start.")
            }
            registration = registered
            DNSServiceSetDispatchQueue(registered, queue)
        }
        var browsing: DNSServiceRef?
        let browseError = DNSServiceBrowse(&browsing, 0, 0, serviceType, nil, {
            _, flags, interface, error, name, type, domain, context in
            guard let context else { return }
            Unmanaged<BonjourDiscovery>.fromOpaque(context).takeUnretainedValue()
                .browsed(flags: flags, interface: interface, error: error, name: name, type: type, domain: domain)
        }, context)
        guard browseError == 0, let browsing else {
            note(browseError)
            stop()
            throw VaultError.invalid("Bonjour did not start.")
        }
        browser = browsing
        DNSServiceSetDispatchQueue(browsing, queue)
    }

    public func stop() {
        queue.sync {
            stopped = true
            for ref in [registration, browser].compactMap({ $0 }) {
                DNSServiceRefDeallocate(ref)
            }
            registration = nil
            browser = nil
            for job in jobs.values {
                if let ref = job.ref { DNSServiceRefDeallocate(ref) }
                if let lookup = job.lookup { DNSServiceRefDeallocate(lookup) }
            }
            jobs.removeAll()
        }
    }

    private func note(_ error: DNSServiceErrorType) {
        guard error == Self.policyDenied else { return }
        lock.lock()
        refused = true
        lock.unlock()
    }

    // Called on `queue`.
    private func browsed(flags: DNSServiceFlags, interface: UInt32, error: DNSServiceErrorType,
                         name: UnsafePointer<CChar>?, type: UnsafePointer<CChar>?, domain: UnsafePointer<CChar>?) {
        note(error)
        guard error == 0, !stopped, let name, let type, let domain else { return }
        let text = String(cString: name)
        guard text != own else { return }
        if flags & Self.flagAdd == 0 {
            if let nonce = names.removeValue(forKey: text) { lost(nonce) }
            return
        }
        let job = Job(owner: self, name: text)
        var ref: DNSServiceRef?
        let context = Unmanaged.passUnretained(job).toOpaque()
        let result = DNSServiceResolve(&ref, 0, interface, name, type, domain, {
            _, _, interface, error, _, host, port, size, txt, context in
            guard let context else { return }
            let job = Unmanaged<Job>.fromOpaque(context).takeUnretainedValue()
            job.owner.resolved(job, interface: interface, error: error, host: host, port: port, size: size, txt: txt)
        }, context)
        guard result == 0, let ref else { return }
        job.ref = ref
        jobs[ObjectIdentifier(job)] = job
        DNSServiceSetDispatchQueue(ref, queue)
    }

    // Called on `queue`.
    private func resolved(_ job: Job, interface: UInt32, error: DNSServiceErrorType, host: UnsafePointer<CChar>?,
                          port: UInt16, size: UInt16, txt: UnsafePointer<UInt8>?) {
        if let ref = job.ref {
            DNSServiceRefDeallocate(ref)
            job.ref = nil
        }
        note(error)
        guard error == 0, !stopped, let host else {
            finish(job)
            return
        }
        job.port = UInt16(bigEndian: port)
        if let txt {
            job.txt = Self.decodeTXT(Array(UnsafeBufferPointer(start: txt, count: Int(size))))
        }
        var lookup: DNSServiceRef?
        let context = Unmanaged.passUnretained(job).toOpaque()
        let result = DNSServiceGetAddrInfo(&lookup, 0, interface, Self.protocolIPv4, host, {
            _, _, _, error, _, address, _, context in
            guard let context else { return }
            let job = Unmanaged<Job>.fromOpaque(context).takeUnretainedValue()
            job.owner.addressed(job, error: error, address: address)
        }, context)
        guard result == 0, let lookup else {
            finish(job)
            return
        }
        job.lookup = lookup
        DNSServiceSetDispatchQueue(lookup, queue)
    }

    // Called on `queue`.
    private func addressed(_ job: Job, error: DNSServiceErrorType, address: UnsafePointer<sockaddr>?) {
        note(error)
        defer { finish(job) }
        guard error == 0, !stopped, let address, address.pointee.sa_family == sa_family_t(AF_INET) else { return }
        var host = [CChar](repeating: 0, count: Int(NI_MAXHOST))
        guard getnameinfo(address, socklen_t(MemoryLayout<sockaddr_in>.size), &host, socklen_t(host.count), nil, 0,
                          NI_NUMERICHOST) == 0,
              let peer = Self.peer(host: String(cString: host), port: job.port, txt: job.txt) else { return }
        names[job.name] = peer.name
        found(peer)
    }

    private func finish(_ job: Job) {
        if let lookup = job.lookup {
            DNSServiceRefDeallocate(lookup)
            job.lookup = nil
        }
        jobs[ObjectIdentifier(job)] = nil
    }

    // MARK: TXT records

    static func encodeTXT(_ values: [String: String]) -> [UInt8] {
        var out: [UInt8] = []
        for key in values.keys.sorted() {
            let item = Array("\(key)=\(values[key] ?? "")".utf8)
            guard item.count < 256 else { continue }
            out.append(UInt8(item.count))
            out += item
        }
        return out
    }

    static func decodeTXT(_ record: [UInt8]) -> [String: String] {
        var out: [String: String] = [:]
        var index = 0
        while index < record.count {
            let size = Int(record[index])
            index += 1
            guard index + size <= record.count else { break }
            let item = record[index..<index + size]
            index += size
            guard let equals = item.firstIndex(of: UInt8(ascii: "=")),
                  let key = String(bytes: item[item.startIndex..<equals], encoding: .ascii),
                  let value = String(bytes: item[(equals + 1)...], encoding: .ascii) else { continue }
            out[key.lowercased()] = value
        }
        return out
    }

    /// A peer from an announcement, or nil when it is not a Local Password beacon.
    static func peer(host: String, port: UInt16, txt: [String: String]) -> WifiPeer? {
        guard let nonce = unhex(txt["n"] ?? ""), let tag = unhex(txt["t"] ?? ""),
              nonce.count == WifiSyncProtocol.beaconNonceBytes, tag.count == WifiSyncProtocol.beaconTagBytes,
              !host.isEmpty, port > 0 else { return nil }
        return WifiPeer(host: host, port: port, nonce: nonce, tag: tag)
    }

    private static func unhex(_ text: String) -> [UInt8]? {
        let digits = Array(text.utf8)
        guard digits.count % 2 == 0, digits.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }) else {
            return nil
        }
        return stride(from: 0, to: digits.count, by: 2).map { index in
            UInt8(String(bytes: digits[index..<index + 2], encoding: .ascii)!, radix: 16)!
        }
    }
}
