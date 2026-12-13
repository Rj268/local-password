/// Why a vault could not be opened or saved. `message` is the English text the other
/// apps show for the same case; translations come with the app.
public enum VaultError: Error, Equatable {
    /// No wrap opened: the passphrase or recovery key is wrong.
    case wrongSecret
    /// LPV1 has only a passphrase, so it says this instead.
    case wrongPassphrase
    /// The file is damaged, or a wrap opened but the entries did not verify.
    case damaged
    /// Saved by a later release that this one cannot read safely.
    case newerVault
    /// The passphrase is too short to try.
    case passphraseTooShort
    case recoveryKeyIncomplete
    /// An LPV1 vault opens read only until it gets a recovery key.
    case readOnly
    /// A field broke a rule, such as a name over 80 characters.
    case invalid(String)

    public var message: String {
        switch self {
        case .wrongSecret: return "That passphrase or recovery key did not unlock the vault."
        case .wrongPassphrase: return "That passphrase did not unlock the vault."
        case .damaged: return "The vault file is damaged."
        case .newerVault: return "This vault was saved by a newer version of Local Password. Update this app to open it."
        case .passphraseTooShort: return "Use at least \(Vault.minPassphraseLength) characters for the passphrase."
        case .recoveryKeyIncomplete: return "The recovery key is not complete."
        case .readOnly: return "The vault is locked. Unlock it and try again."
        case .invalid(let text): return text
        }
    }
}
