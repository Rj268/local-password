import Foundation

/// The vault code from the iPhone app names the package's resources; Xcode writes this for a
/// package build. Nothing the transfer uses reads one.
extension Bundle {
    static var module: Bundle { .main }
}
