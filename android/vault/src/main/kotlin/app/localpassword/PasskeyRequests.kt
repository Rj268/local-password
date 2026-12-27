package app.localpassword

import java.util.Base64
import org.json.JSONArray
import org.json.JSONObject

/**
 * What a website asks for when it creates or uses a passkey, as Android's Credential
 * Manager passes it on (WebAuthn options as JSON), and where a new passkey is saved.
 * The Android passkey provider uses these; they need no Android classes, so they are
 * tested here (see docs/PASSKEYS.md).
 */
object PasskeyRequests {
    private const val MAX_TEXT_LENGTH = 200

    /** A website asking to create a passkey. */
    class Create(
        val rpId: String,
        val rpName: String,
        val userHandle: ByteArray,
        val userName: String,
        val userDisplayName: String,
        val challenge: ByteArray,
        val excluded: Set<String>
    )

    /** A website asking to sign in with a passkey. [allowed] is empty when any of the site's passkeys will do. */
    class Get(val rpId: String, val challenge: ByteArray, val allowed: Set<String>)

    /** A saved passkey that can answer a sign-in, and the login it belongs to. */
    class Match(val itemName: String, val passkey: JSONObject)

    /**
     * Bytes of a base64url field from a website. Sites differ: some pad with "=" or use
     * plain base64, so both are accepted here, unlike the strict vault format.
     */
    fun decode(text: String): ByteArray {
        val cleaned = text.trim().trimEnd('=').replace('+', '-').replace('/', '_')
        if (cleaned.isEmpty() || cleaned.any { !(it.isLetterOrDigit() && it.code < 128) && it != '-' && it != '_' }) {
            throw PasskeyException("the website sent a value that is not base64url")
        }
        return try {
            Base64.getUrlDecoder().decode(cleaned)
        } catch (exc: IllegalArgumentException) {
            throw PasskeyException("the website sent a value that is not base64url", exc)
        }
    }

    /** The origin a browser reported, without a trailing slash. */
    fun cleanOrigin(origin: String): String = origin.trim().trimEnd('/')

    private fun parse(json: String): JSONObject = try {
        JSONObject(json)
    } catch (exc: Exception) {
        throw PasskeyException("the website's request could not be read", exc)
    }

    private fun text(value: Any?): String = (value as? String).orEmpty().take(MAX_TEXT_LENGTH * 2)

    private fun credentialIds(list: JSONArray?): Set<String> {
        if (list == null) return emptySet()
        val ids = LinkedHashSet<String>()
        for (index in 0 until list.length()) {
            val entry = list.optJSONObject(index) ?: continue
            if (entry.optString("type", "public-key") != "public-key") continue
            val id = entry.opt("id") as? String ?: continue
            try {
                ids += PasskeySigning.b64url(decode(id))
            } catch (_: PasskeyException) {
                // An unreadable ID cannot match a saved passkey.
            }
        }
        return ids
    }

    /** The site's rp_id ([given], or the origin's own host), checked against [origin]. */
    private fun checkedRpId(given: Any?, origin: String, rules: PasskeySites.SuffixRules): String {
        val rpId = (given as? String)?.takeIf { it.isNotEmpty() }
            ?: PasskeySites.defaultRpId(origin)
            ?: throw PasskeyException("passkeys work only on secure (https) websites")
        if (!PasskeySites.rpIdAllowed(rpId, origin, rules)) {
            throw PasskeyException("this page may not use passkeys for $rpId")
        }
        return rpId
    }

    /** A create request from [origin]; throws [PasskeyException] when it can't be answered. */
    fun parseCreate(json: String, origin: String, rules: PasskeySites.SuffixRules): Create {
        val options = parse(json)
        val rp = options.optJSONObject("rp") ?: throw PasskeyException("the website did not name itself")
        val user = options.optJSONObject("user") ?: throw PasskeyException("the website did not name the account")
        val params = options.optJSONArray("pubKeyCredParams")
        val es256 = params == null || params.length() == 0 ||
            (0 until params.length()).any {
                val param = params.optJSONObject(it)
                param != null && param.optString("type", "public-key") == "public-key" && param.opt("alg").let { alg ->
                    (alg is Int && alg == Passkeys.ES256) || (alg is Long && alg == Passkeys.ES256.toLong())
                }
            }
        if (!es256) throw PasskeyException("the website asked for a kind of passkey Local Password can't make")
        val rpId = checkedRpId(rp.opt("id"), origin, rules)
        val handle = decode(user.opt("id") as? String ?: throw PasskeyException("the website did not give an account ID"))
        if (handle.size > PasskeySigning.MAX_USER_HANDLE_BYTES) throw PasskeyException("the user handle must be 1 to 64 bytes")
        val challenge = decode(options.opt("challenge") as? String ?: throw PasskeyException("the request has no challenge"))
        return Create(
            rpId = rpId,
            rpName = text(rp.opt("name")),
            userHandle = handle,
            userName = text(user.opt("name")),
            userDisplayName = text(user.opt("displayName")),
            challenge = challenge,
            excluded = credentialIds(options.optJSONArray("excludeCredentials"))
        )
    }

    /** A sign-in request from [origin]; throws [PasskeyException] when it can't be answered. */
    fun parseGet(json: String, origin: String, rules: PasskeySites.SuffixRules): Get {
        val options = parse(json)
        val rpId = checkedRpId(options.opt("rpId"), origin, rules)
        val challenge = decode(options.opt("challenge") as? String ?: throw PasskeyException("the request has no challenge"))
        return Get(rpId, challenge, credentialIds(options.optJSONArray("allowCredentials")))
    }

    private fun active(items: List<SavedPassword>) = items.filter { !it.archived }

    /** Saved passkeys that can answer [request], newest login first in vault order. */
    fun matches(items: List<SavedPassword>, request: Get): List<Match> = active(items).flatMap { item ->
        Passkeys.passkeysOf(item.extras)
            .filter { it.getString("rp_id") == request.rpId }
            .filter { request.allowed.isEmpty() || it.getString("credential_id") in request.allowed }
            .map { Match(item.name, it) }
    }

    /** The passkey [credentialId] for [rpId], if it is still saved. */
    fun find(items: List<SavedPassword>, rpId: String, credentialId: String): Match? =
        matches(items, Get(rpId, ByteArray(0), setOf(credentialId))).firstOrNull()

    /** True when the vault already has a passkey for this website that the website listed as one it knows. */
    fun alreadySaved(items: List<SavedPassword>, request: Create): Boolean = active(items).any { item ->
        Passkeys.passkeysOf(item.extras)
            .any { it.getString("rp_id") == request.rpId && it.getString("credential_id") in request.excluded }
    }

    /**
     * Items with [passkey] saved, and the name of the login it went into: the login for the
     * same site and user name when there is one, otherwise a new login with only the passkey.
     */
    fun withPasskey(items: List<SavedPassword>, passkey: JSONObject, now: String = Vault.utcNow()): Pair<List<SavedPassword>, String> {
        val rpId = passkey.getString("rp_id")
        val userName = passkey.optString("user_name").trim()
        val existing = active(items).firstOrNull { item ->
            SiteMatch.siteHost(item.url)?.let { it == SiteMatch.siteHost(rpId) } == true &&
                item.username.trim().equals(userName, ignoreCase = true)
        }
        if (existing != null) {
            val saved = Passkeys.passkeysOf(existing.extras)
            if (saved.size >= Passkeys.MAX_PASSKEYS) throw PasskeyException("this login already has the most passkeys it can keep")
            val extras = existing.extras + (Passkeys.PASSKEYS_KEY to JSONArray(saved + passkey))
            val changed = existing.copy(extras = extras, modified = now)
            return items.map { if (it.name == existing.name) changed else it } to existing.name
        }
        val name = AutofillTrust.freeName(items, SiteMatch.siteHost(rpId) ?: rpId)
        val entry = SavedPassword(
            name = Vault.cleanName(name),
            password = "",
            username = userName,
            url = "https://$rpId",
            created = now,
            modified = now,
            extras = mapOf(Passkeys.PASSKEYS_KEY to JSONArray().put(passkey))
        )
        return Vault.addEntry(items, entry) to entry.name
    }

    /**
     * Items with each passkey in [uses] (credential ID to time) marked as last used then, and
     * its login too; a later time already saved is kept. Nothing else changes, not even the
     * modified time, as on the computer.
     */
    fun withLastUsed(items: List<SavedPassword>, uses: Map<String, String>): List<SavedPassword> = items.map { item ->
        val saved = Passkeys.passkeysOf(item.extras)
        var latest = ""
        val updated = saved.map { passkey ->
            val stamp = uses[passkey.optString("credential_id")]
            if (stamp != null && stamp > passkey.optString("last_used", "")) {
                if (stamp > latest) latest = stamp
                JSONObject(passkey.toString()).put("last_used", stamp)
            } else {
                passkey
            }
        }
        if (latest.isEmpty()) {
            item
        } else {
            item.copy(
                extras = item.extras + (Passkeys.PASSKEYS_KEY to JSONArray(updated)),
                lastUsed = maxOf(item.lastUsed, latest)
            )
        }
    }

    /** The JSON answer to a create request: the new [passkey] for [request], sent from [origin]. */
    fun registration(passkey: JSONObject, request: Create, origin: String): JSONObject = PasskeySigning.registrationResponse(
        passkey,
        PasskeySigning.clientDataJson(PasskeySigning.CREATE, request.challenge, origin),
        userVerified = true
    )

    /**
     * The JSON answer to a sign-in. A browser that sends [clientDataHash] makes the client
     * data itself and only needs it signed; the client data in the answer is then only a
     * copy for completeness. Without it, the client data is made here from [origin].
     */
    fun signIn(passkey: JSONObject, request: Get, origin: String, clientDataHash: ByteArray?): JSONObject {
        val clientData = PasskeySigning.clientDataJson(PasskeySigning.GET, request.challenge, origin)
        if (clientDataHash == null) return PasskeySigning.authenticationResponse(passkey, clientData, userVerified = true)
        val (authData, signature) = PasskeySigning.assertion(passkey, clientDataHash, userVerified = true)
        val response = JSONObject()
            .put("clientDataJSON", PasskeySigning.b64url(clientData))
            .put("authenticatorData", PasskeySigning.b64url(authData))
            .put("signature", PasskeySigning.b64url(signature))
        val handle = passkey.optString("user_handle", "")
        if (handle.isNotEmpty()) response.put("userHandle", handle)
        val credential = passkey.getString("credential_id")
        return JSONObject()
            .put("id", credential)
            .put("rawId", credential)
            .put("type", "public-key")
            .put("authenticatorAttachment", "platform")
            .put("response", response)
            .put("clientExtensionResults", JSONObject())
    }

    /**
     * The browsers allowlist in the format Credential Manager reads
     * (CallingAppInfo.getOrigin), from the bundled trusted_browsers.json.
     */
    fun privilegedAllowlist(browsers: Map<String, Set<String>>): String {
        val apps = JSONArray()
        for ((name, prints) in browsers.toSortedMap()) {
            val signatures = JSONArray()
            for (print in prints.sorted()) {
                signatures.put(JSONObject().put("build", "release").put("cert_fingerprint_sha256", print))
            }
            apps.put(
                JSONObject()
                    .put("type", "android")
                    .put("info", JSONObject().put("package_name", name).put("signatures", signatures))
            )
        }
        return JSONObject().put("apps", apps).toString()
    }
}
