// swift-tools-version:5.9
// The iPhone app's vault code: the file format, the entries and the passkey records,
// the same rules as vault_store.py on the computer and Vault.kt on Android. It uses
// only Apple's own frameworks (CryptoKit, Security, Foundation), no packages.
import PackageDescription

let package = Package(
    name: "LocalPasswordKit",
    platforms: [.iOS(.v17), .macOS(.v14)],
    products: [
        .library(name: "LocalPasswordKit", targets: ["LocalPasswordKit"]),
    ],
    targets: [
        .target(name: "LocalPasswordKit"),
        .testTarget(name: "LocalPasswordKitTests", dependencies: ["LocalPasswordKit"]),
    ]
)
