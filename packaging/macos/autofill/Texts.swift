import Foundation

/// The AutoFill extension's few texts, in English and Spanish like the rest of Local Password.
/// The check program fails the build if a text has no Spanish.
enum Texts {
    static let english: [String: String] = [
        "waiting": "Confirm with Touch ID, or in the Local Password app.",
        "cancel": "Cancel",
        "close": "Close",
        "done": "Done",
        "configured": "Local Password is on. Safari and other apps will offer it for passkeys and passwords. You approve each one in the Local Password app, which must be open.",
        "app_not_running": "Open the Local Password app, then try again.",
        "no_matching_login": "Local Password has no login for this site.",
        "no_matching_passkey": "Local Password has no passkey for this site.",
        "passkey_exists": "This vault already has a passkey for that account.",
        "passkey_refused": "Local Password can't make this kind of passkey.",
        "unlock_failed": "The vault could not be unlocked.",
        "busy": "Local Password is answering another request. Try again in a moment.",
        "timed_out": "Local Password did not answer in time.",
        "request_failed": "Local Password could not answer this request.",
    ]

    static let spanish: [String: String] = [
        "waiting": "Confirma con Touch ID o en la app Local Password.",
        "cancel": "Cancelar",
        "close": "Cerrar",
        "done": "Listo",
        "configured": "Local Password está activado. Safari y otras apps lo ofrecerán para llaves de acceso y contraseñas. Apruebas cada una en la app Local Password, que debe estar abierta.",
        "app_not_running": "Abre la app Local Password y vuelve a intentarlo.",
        "no_matching_login": "Local Password no tiene un inicio de sesión para este sitio.",
        "no_matching_passkey": "Local Password no tiene una llave de acceso para este sitio.",
        "passkey_exists": "Esta bóveda ya tiene una llave de acceso para esa cuenta.",
        "passkey_refused": "Local Password no puede crear este tipo de llave de acceso.",
        "unlock_failed": "No se pudo desbloquear la bóveda.",
        "busy": "Local Password está respondiendo otra solicitud. Vuelve a intentarlo en un momento.",
        "timed_out": "Local Password no respondió a tiempo.",
        "request_failed": "Local Password no pudo responder a esta solicitud.",
    ]

    static func text(_ key: String, languages: [String] = Locale.preferredLanguages) -> String {
        let table = languages.first?.lowercased().hasPrefix("es") == true ? spanish : english
        return table[key] ?? english[key] ?? english["request_failed"]!
    }

    /// Keys that have no Spanish, or Spanish with no English: both must be empty.
    static var missing: [String] {
        Set(english.keys).symmetricDifference(spanish.keys).sorted()
    }
}
