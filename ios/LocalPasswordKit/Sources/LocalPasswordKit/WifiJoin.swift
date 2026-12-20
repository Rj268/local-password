import Foundation

/// Join over Wi-Fi: give a new device this vault with a 6-digit code and no address to type.
/// The same exchange as wifi_join.py and WifiJoin.kt.
///
/// The device with the vault chooses Add a device. It offers the encrypted vault with
/// `VaultTransfer.Offer` (CPace on the code, then the vault sealed with the resulting key) and
/// announces the offer as `WifiSyncProtocol.joinServiceType`. The announcement holds only a
/// random name, the port and a random value: nothing about the vault or the person.
///
/// The new device chooses Join my other devices, then Over Wi-Fi, and types the code. It
/// listens for those announcements (it announces nothing itself) and presents the code to each
/// offer it hears. The code never crosses the network; three wrong codes stop an offer. The
/// vault is kept only once its passphrase or recovery key opens it on the new device.
public enum WifiJoin {
    public static let lookSeconds: TimeInterval = 10
    public static let gatherSeconds: TimeInterval = 1.5
    public static let maxOffers = 8

    public static let noDeviceFound =
        "No device is waiting to add this one. On a device that has your vault, choose Add a device, keep it open, and check that both devices are on the same Wi-Fi."
    public static let cannotLook =
        "This device cannot look for others on the network. Use Receive vault and type the address instead."

    /// A TXT record for an offer: a fresh random value and an empty tag, so it says nothing about the vault.
    public static func announcement() -> [String: String] {
        [
            "n": wifiHex(WifiSyncProtocol.randomBytes(WifiSyncProtocol.beaconNonceBytes)),
            "t": String(repeating: "00", count: WifiSyncProtocol.beaconTagBytes),
        ]
    }

    /// Add a device: offer the encrypted vault until a new device presents the code.
    public final class DeviceOffer {
        public let offer: VaultTransfer.Offer
        private let discovery: WifiDiscovery
        public private(set) var announced = false

        public init(payload: [UInt8], discovery: WifiDiscovery, host: String? = nil) throws {
            offer = try VaultTransfer.Offer(payload: payload, host: host)
            self.discovery = discovery
        }

        public var code: String { offer.code }
        public var sent: Bool { offer.sent }
        public var failure: VaultError? { offer.failure }
        public var expired: Bool { offer.expired }
        public var whereToConnect: String { offer.whereToConnect }

        public func start() throws {
            try offer.start()
            do {
                try discovery.start(port: offer.port, txt: WifiJoin.announcement(), found: { _ in }, lost: { _ in })
                announced = true
            } catch {
                // Still reachable by its address through Receive vault.
                announced = false
            }
        }

        public func stop() {
            discovery.stop()
            offer.stop()
        }
    }

    /// Every device announcing Add a device on this network, as "host:port", in the order heard.
    public static func findDevices(discovery: WifiDiscovery, seconds: TimeInterval = lookSeconds,
                                   gather: TimeInterval = gatherSeconds, allowLoopback: Bool = false,
                                   stop: (() -> Bool)? = nil) throws -> [String] {
        let lock = NSLock()
        var found: [String] = []
        var heard = false
        try discovery.start(port: 0, txt: [:], found: { peer in
            guard WifiNetwork.isLocal(peer.host, allowLoopback: allowLoopback) else { return }
            let address = "\(peer.host):\(peer.port)"
            lock.withLock {
                if found.count < maxOffers, !found.contains(address) { found.append(address) }
                heard = true
            }
        }, lost: { _ in })
        defer { discovery.stop() }
        var deadline = Date().addingTimeInterval(seconds)
        while Date() < deadline, stop?() != true {
            let now = lock.withLock { () -> Bool in
                let value = heard
                heard = false
                return value
            }
            if now { deadline = min(deadline, Date().addingTimeInterval(gather)) }
            Thread.sleep(forTimeInterval: 0.1)
        }
        return lock.withLock { found }
    }

    /// The encrypted vault from the device that shows this code. Throws `VaultError` with a message.
    public static func join(code: String, discovery: () -> WifiDiscovery, address: String = "",
                            seconds: TimeInterval = lookSeconds, allowLoopback: Bool = false,
                            stop: (() -> Bool)? = nil) throws -> [UInt8] {
        let pairing = try VaultTransfer.normalizeCode(code)
        let typed = address.trimmingCharacters(in: .whitespaces)
        if !typed.isEmpty { return try VaultTransfer.receive(code: pairing, address: typed) }
        let offers: [String]
        do {
            offers = try findDevices(discovery: discovery(), seconds: seconds, allowLoopback: allowLoopback, stop: stop)
        } catch {
            throw VaultError.invalid(cannotLook)
        }
        guard !offers.isEmpty else { throw VaultError.invalid(noDeviceFound) }
        var problem: Error = VaultError.invalid(noDeviceFound)
        for offer in offers {
            do {
                return try VaultTransfer.receive(code: pairing, address: offer)
            } catch {
                problem = error
            }
        }
        throw problem
    }
}
