package app.localpassword

import java.math.BigInteger
import java.time.DateTimeException
import java.time.Instant
import java.time.temporal.ChronoUnit
import java.util.Locale
import org.json.JSONArray
import org.json.JSONObject

/**
 * When the fields of one login last changed.
 *
 * [known] has the time of every change a device saw, by field name. "name" is when the login
 * got its name, and "created" when it was put back, or kept, after a device had removed it.
 * No other field changed later than [others]. When "password" is not in there, nobody knows
 * whether it changed after another device's.
 */
data class FieldTimes(val others: String = "", val known: Map<String, String> = emptyMap()) {
    fun at(name: String): String = known[name] ?: others

    fun latest(): String = known.values.fold(others, ::maxOf)

    fun edited(): String = known.filterKeys { it != "created" }.values.fold(others, ::maxOf)
}

/**
 * A login in a device's copy. [changed] is the one time 1.39.0 and earlier go by. In a row
 * they wrote, [times] is null. [ids] is empty when the login has only the id that its name
 * and creation time give; it has several when devices had saved it separately.
 */
data class StampedEntry(val entry: JSONObject, val changed: String, val times: FieldTimes? = null, val ids: List<String> = emptyList())

/** Which login a [Removal] is about: its name, and when it was made ("" in rows from 1.39.0 and earlier). */
data class RemovedLogin(val name: String, val created: String = "")

/**
 * A login that is gone from a name since [time]: removed, or [renamed]. [seen] has the times
 * of the version the removing device had. It is null in a row from 1.39.0 or earlier, which
 * has only the name and the time.
 */
data class Removal(val time: String, val seen: FieldTimes? = null, val ids: List<String> = emptyList(), val renamed: Boolean = false)

/**
 * The merge behind [FolderSync.merge]. It follows folder_sync.py function by function, whose
 * description at the top explains the rules; sync_vectors.json and sync_random_vectors.json
 * pin them for every app.
 */
internal object LoginMerge {
    private const val MAX_HISTORY = 5

    /** These parts of a login are combined from every version, each by its own rule. All others take their newest value. */
    private val COMBINED =
        setOf("name", "created", "modified", "last_used", "history", Passkeys.PASSKEYS_KEY, Passkeys.DELETED_KEY)

    /** Stored only when true, so a missing one says "no". */
    private val FLAGS = setOf("favorite", "archived")

    /** What a login is signed in with. A removal never takes a newer one of these along unseen. */
    private val PASSWORDLESS = listOf(Totp.KEY, Passkeys.PASSKEYS_KEY)
    private val SIGN_IN = setOf("password") + PASSWORDLESS

    fun ceiling(now: String): String = Instant.parse(now).plus(FolderSync.MAX_CLOCK_SKEW_MINUTES, ChronoUnit.MINUTES).toString()

    fun floor(now: String): String = Instant.parse(now).minus(FolderSync.DELETION_DAYS, ChronoUnit.DAYS).toString()

    /** A stored value as text, the same on every platform. Empty means nothing is set. */
    private fun text(value: Any?): String = when (value) {
        is String -> value

        is Boolean, is Int, is Long, is BigInteger -> value.toString()

        is Number -> String.format(Locale.ROOT, "%.6f", value.toDouble())

        is JSONArray -> (0 until value.length()).joinToString("\u0001") { text(value.opt(it)) }

        is JSONObject -> value.keys().asSequence().sortedWith(Vault::compareCodePoints)
            .joinToString("\u0002") { "$it=${text(value.opt(it))}" }

        else -> ""
    }

    /** Whether two JSON values are equal; the classes for numbers differ between platforms. */
    private fun equal(left: Any?, right: Any?): Boolean = when {
        left is JSONObject && right is JSONObject ->
            left.length() == right.length() && left.keys().asSequence().all { right.has(it) && equal(left.opt(it), right.opt(it)) }

        left is JSONArray && right is JSONArray ->
            left.length() == right.length() && (0 until left.length()).all { equal(left.opt(it), right.opt(it)) }

        left is Number && right is Number -> text(left) == text(right)

        left == null || left == JSONObject.NULL -> right == null || right == JSONObject.NULL

        else -> left == right
    }

    /** A second later. Text that is not a time stays as it is. */
    private fun after(stamp: String): String = try {
        val time = Instant.parse(stamp)
        if (stamp.length == 20 && time.toString() == stamp) time.plusSeconds(1).toString() else stamp
    } catch (_: DateTimeException) {
        stamp
    }

    private fun nameOf(entry: JSONObject): String = entry.getString("name")

    private fun passwordOf(entry: JSONObject): String = entry.getString("password")

    private fun createdOf(entry: JSONObject): String = entry.optString("created")

    /** The earlier passwords, each with when it was replaced. */
    private fun historyOf(entry: JSONObject): List<Pair<String, String>> {
        val rows = entry.optJSONArray("history") ?: return emptyList()
        return (0 until rows.length()).map { rows.getJSONObject(it) }.map { it.getString("password") to it.optString("replaced_at") }
    }

    private fun fieldsOf(entry: JSONObject): Set<String> = entry.keys().asSequence().filterTo(mutableSetOf()) { it !in COMBINED }

    private fun withoutUse(passkeys: Any?): Any? = if (passkeys !is JSONArray) {
        passkeys
    } else {
        JSONArray((0 until passkeys.length()).map { index -> without(passkeys.opt(index), "last_used") })
    }

    private fun without(value: Any?, vararg names: String): Any? = if (value !is JSONObject) {
        value
    } else {
        JSONObject().also { rest -> value.keys().forEach { if (it !in names) rest.put(it, value.opt(it)) } }
    }

    /** Equal apart from the history, and when the login or a passkey in it was last used. */
    private fun alike(left: JSONObject, right: JSONObject): Boolean {
        fun plain(entry: JSONObject): Any? = without(entry, "last_used", "history", Passkeys.PASSKEYS_KEY)
        return equal(plain(left), plain(right)) &&
            equal(withoutUse(left.opt(Passkeys.PASSKEYS_KEY)), withoutUse(right.opt(Passkeys.PASSKEYS_KEY)))
    }

    /** Whether two entries have a password, now or earlier, a code or a passkey in common. */
    private fun linked(left: JSONObject, right: JSONObject): Boolean {
        fun secrets(entry: JSONObject): Set<String> {
            val found = mutableSetOf(passwordOf(entry), text(entry.opt(Totp.KEY)))
            historyOf(entry).mapTo(found) { it.first }
            Passkeys.passkeysOf(Passkeys.extrasOf(entry)).mapTo(found) { it.getString("credential_id") }
            return found - ""
        }
        val theirs = secrets(right)
        return secrets(left).any { it in theirs }
    }

    /** When the login got its password: when it replaced the one before, or else when the login was made. */
    private fun passwordTime(entry: JSONObject): String =
        historyOf(entry).fold(if (passwordOf(entry).isEmpty()) "" else createdOf(entry)) { latest, row -> maxOf(latest, row.second) }

    /**
     * The times of a row that has only one, and whether the password's is certain.
     *
     * That one time stands for every other field. The history tells the password's, but not
     * once 1.39.0 has merged the login: it dates the passwords that lose like the whole login,
     * later than its last edit. The password can then be as new as that edit.
     */
    private fun guessedTimes(entry: JSONObject, changed: String): Pair<FieldTimes, Boolean> {
        val modified = entry.optString("modified")
        val history = historyOf(entry)
        val recorded = history.isNotEmpty() || modified <= createdOf(entry)
        val certain = recorded && history.all { it.second <= modified }
        val time = minOf(if (certain) passwordTime(entry) else modified, changed)
        return FieldTimes(changed, if (time.isEmpty()) emptyMap() else mapOf("password" to time)) to certain
    }

    private fun timesOf(row: StampedEntry): Pair<FieldTimes, Boolean> =
        if (row.times == null) guessedTimes(row.entry, row.changed) else row.times to ("password" in row.times.known)

    fun defaultId(name: String, created: String): String = "$created $name"

    private fun idsOf(stored: List<String>, entry: JSONObject): Set<String> =
        stored.ifEmpty { listOf(defaultId(nameOf(entry), createdOf(entry))) }.toSet()

    fun sortedIds(ids: Iterable<String>): List<String> = ids.toSet().sortedWith(Vault::compareCodePoints)

    private fun compareLists(left: List<String>, right: List<String>): Int {
        for (index in 0 until minOf(left.size, right.size)) {
            val order = Vault.compareCodePoints(left[index], right[index])
            if (order != 0) return order
        }
        return left.size.compareTo(right.size)
    }

    /** One device's version of a login while merging. */
    private class Version(
        val entry: JSONObject,
        val changed: String,
        var times: FieldTimes,
        /** Empty until [identify] finds them. */
        var ids: Set<String>,
        /** The name and time it has in its device's copy. */
        val filedName: String,
        val filedTime: String,
        /** Written by 1.39.0 or earlier. */
        val old: Boolean = false,
        /** Whether the times were kept as the fields changed, not guessed from the entry. */
        var exact: Boolean = true,
        /** Whether the password's time is when it was set, not just the latest it can have been. */
        var certain: Boolean = true,
        /** The name this device has it under; null for another device's version. */
        val ownName: String? = null
    ) {
        /**
         * Whether its value of a field counts when it is empty: only when a device saw it being
         * cleared. Otherwise its version may just never have had the value, and must not remove
         * it. A row from 1.39.0 cannot tell, and is believed except about a password or website
         * code.
         */
        fun sure(name: String): Boolean = name in times.known || (old && !exact && name !in SIGN_IN) ||
            name in FLAGS || text(entry.opt(name)).isNotEmpty()
    }

    /** Orders the versions of one field: the largest is its value. */
    private fun says(name: String): Comparator<Version> = Comparator { left, right ->
        var order = left.sure(name).compareTo(right.sure(name))
        if (order == 0) order = left.times.at(name).compareTo(right.times.at(name))
        if (order == 0) order = Vault.compareCodePoints(text(left.entry.opt(name)), text(right.entry.opt(name)))
        if (order == 0) order = (name in left.times.known).compareTo(name in right.times.known)
        order
    }

    /** A login while merging: every device's version of it. */
    private class Login(
        /** Where it goes in the list. */
        var place: Int
    ) {
        val versions = mutableListOf<Version>()
        val ids = mutableSetOf<String>()
        var name = ""

        /** When it got that name, and when it was put back or kept after a removal; "" when no device saw that. */
        var named = ""
        var returned = ""

        fun newest(field: String): Version {
            var candidates: List<Version> = versions
            if (field == "password") {
                // 1.39.0 may have kept an older password in a merge. It loses to one that is known to have replaced it.
                candidates = versions.filter { one -> one.certain || versions.none { replaced(one, it) } }.ifEmpty { versions }
            }
            return candidates.maxWith(says(field))
        }

        private fun replaced(one: Version, other: Version): Boolean {
            val password = passwordOf(one.entry)
            return other.certain && passwordOf(other.entry) != password && historyOf(other.entry).any { it.first == password }
        }

        /** Works out its name, and when it got it. */
        fun settle() {
            val latest = versions.maxWith { left, right ->
                val order = left.times.known["name"].orEmpty().compareTo(right.times.known["name"].orEmpty())
                if (order != 0) order else Vault.compareCodePoints(nameOf(left.entry), nameOf(right.entry))
            }
            named = latest.times.known["name"].orEmpty()
            name = nameOf(latest.entry)
            returned = versions.maxOf { it.times.known["created"].orEmpty() }
        }

        fun here(): Boolean = versions.any { it.ownName != null }

        fun join(other: Login) {
            versions += other.versions
            ids += other.ids
        }
    }

    /**
     * For the logins here, the name each has in the copy this device wrote last.
     *
     * A login that is not there under its own name was renamed when exactly one login that is
     * gone was made at the same second and has a password, code or passkey in common. When
     * several could be it, none counts: the merge then sees a removal and a new login, which
     * loses nothing.
     */
    private fun filedAs(own: Map<String, JSONObject>, before: Map<String, StampedEntry>): Map<String, String> {
        val names = mutableMapOf<String, String>()
        for ((name, entry) in own) {
            val was = before[name]?.entry ?: continue
            val sameTime = createdOf(was).isEmpty() || createdOf(entry).isEmpty() || createdOf(was) == createdOf(entry)
            if (sameTime || linked(was, entry)) names[name] = name
        }
        val gone = before.filter { (name, row) -> name !in names && createdOf(row.entry).isNotEmpty() }
            .entries.groupBy({ createdOf(it.value.entry) }, { it.key })
        val pairs = own.filterKeys { it !in names }.flatMap { (fresh, entry) ->
            gone[createdOf(entry)].orEmpty().filter { linked(before.getValue(it).entry, entry) }.map { it to fresh }
        }
        val olds = pairs.groupingBy { it.first }.eachCount()
        val news = pairs.groupingBy { it.second }.eachCount()
        for ((old, fresh) in pairs) if (olds[old] == 1 && news[fresh] == 1) names[fresh] = old
        return names
    }

    /** This device's version of a login in its last copy, and the fields changed here since. */
    private fun editedHere(entry: JSONObject, filed: String, row: StampedEntry, now: String): Pair<Version, Set<String>> {
        val was = row.entry
        val (stored, certain) = timesOf(row)
        var times = stored
        val changes = (fieldsOf(was) + fieldsOf(entry)).filterTo(mutableSetOf()) { !equal(was.opt(it), entry.opt(it)) }
        if (!equal(withoutUse(was.opt(Passkeys.PASSKEYS_KEY)), withoutUse(entry.opt(Passkeys.PASSKEYS_KEY)))) {
            changes += Passkeys.PASSKEYS_KEY
        }
        if (nameOf(entry) != filed) changes += "name"
        var changed = row.changed
        if (changes.isNotEmpty()) {
            var modified = entry.optString("modified")
            if (modified <= was.optString("modified") || modified > now || after(modified) == modified) modified = now
            val known = times.known.toMutableMap()
            for (key in changes) {
                // Another field may have been edited after the password.
                val time = if (key == "password") minOf(passwordTime(entry), modified) else modified
                // Always later than the value it replaces, whatever the clocks say.
                known[key] = maxOf(if (time > times.at(key)) time else modified, after(times.at(key)))
            }
            times = FieldTimes(times.others, known)
            changed = maxOf(times.latest(), after(changed))
        }
        val version = Version(
            entry,
            changed,
            times,
            idsOf(row.ids, was),
            filed,
            row.changed,
            certain = certain || "password" in changes,
            ownName = nameOf(entry)
        )
        return version to changes
    }

    fun newerRemoval(left: Removal?, right: Removal): Removal {
        if (left == null) return right
        val order = compareBy<Removal>({ it.time }, { it.seen != null }, { !it.renamed }).thenComparing({ it.ids }, ::compareLists)
        val (older, newer) = listOf(left, right).sortedWith(order)
        val first = newer.seen ?: return newer
        val second = older.seen ?: return newer
        val known = (first.known.keys + second.known.keys).associateWith { maxOf(first.at(it), second.at(it)) }
        return newer.copy(seen = FieldTimes(maxOf(first.others, second.others), known), ids = sortedIds(newer.ids + older.ids))
    }

    /**
     * Whether this version of a removed login was changed later, or has what the removing device
     * had not seen: a password, code or passkey, or another device's login of the same name.
     */
    private fun changedSince(removal: Removal, version: Version): Boolean {
        val times = version.times
        if (times.edited() > removal.time) return true
        val seen = removal.seen ?: return false
        if (!removal.ids.containsAll(version.ids)) return true
        if (times.at("password") > seen.at("password") && (version.certain || version.changed > seen.latest())) return true
        return PASSWORDLESS.any { times.known[it].orEmpty() > seen.at(it) && text(version.entry.opt(it)).isNotEmpty() }
    }

    /**
     * Finds the ids of the versions without: rows from 1.39.0, and logins that are not in this
     * device's last copy.
     *
     * Such a login is the one that has its name and creation time in another copy, or had them
     * before it was removed or renamed. When 1.39.0 renames a login, its copy has a removal of
     * the old name, and the same password under the new one.
     *
     * Two logins here are never one: an older copy of a renamed login that was put back or
     * imported stays a login of its own.
     */
    private fun identify(versions: List<Version>, removals: Map<RemovedLogin, Removal>) {
        val named = mutableMapOf<RemovedLogin, MutableList<Version>>()
        val moved = mutableMapOf<String, MutableList<Version>>()
        val here = mutableSetOf<String>()
        for (version in versions) {
            if (version.ids.isEmpty()) continue
            val created = createdOf(version.entry)
            for (name in setOf(nameOf(version.entry), version.filedName)) {
                named.getOrPut(RemovedLogin(name, created)) { mutableListOf() } += version
                val removal = removals[RemovedLogin(name)]
                if (created.isNotEmpty() && removal != null && removal.seen == null) {
                    moved.getOrPut(created) { mutableListOf() } += version
                }
            }
            if (version.ownName != null) here += version.ids
        }
        for (version in versions) {
            if (version.ids.isNotEmpty()) continue
            val name = nameOf(version.entry)
            val created = createdOf(version.entry)
            fun linkedIds(found: List<Version>?): Set<List<String>> =
                found.orEmpty().filter { linked(it.entry, version.entry) }.mapTo(mutableSetOf()) { sortedIds(it.ids) }
            val same = linkedIds(named[RemovedLogin(name, created)])
            val renamed = linkedIds(moved[created])
            val removal = removals[RemovedLogin(name, created)]
            if (same.isNotEmpty()) {
                version.ids = same.minWith(::compareLists).toSet()
            } else if (removal != null) {
                version.ids = idsOf(removal.ids, version.entry)
            } else if (version.old && renamed.size == 1) {
                version.ids = renamed.single().toSet()
                version.times = version.times.copy(known = version.times.known + ("name" to version.changed))
            } else {
                version.ids = idsOf(emptyList(), version.entry)
            }
            if (version.ownName != null) {
                if (version.ids.any { it in here }) version.ids = setOf(defaultId(name, created) + "+")
                here += version.ids
            }
        }
    }

    /** The logins that [versions] are of, in the order they first appear. */
    private fun grouped(versions: List<Version>): List<Login> {
        val logins = linkedMapOf<Int, Login>()
        val holder = mutableMapOf<String, Int>()
        versions.forEachIndexed { index, version ->
            val numbers = version.ids.mapNotNull { holder[it] }.toSortedSet().ifEmpty { setOf(index) }.toList()
            val login = logins.getOrPut(numbers.first()) { Login(numbers.first()) }
            for (other in numbers.drop(1)) login.join(logins.remove(other)!!)
            login.versions += version
            login.ids += version.ids
            for (id in login.ids) holder[id] = numbers.first()
        }
        return logins.values.toList()
    }

    /**
     * Joins logins that are one account saved on two devices, and gives two accounts under one
     * name a name each.
     *
     * Logins of one name are two accounts when both have a username and the usernames differ.
     * The name that sorts first stays, or else the older account's; names are the same when only
     * letter case differs, but such logins are never joined.
     */
    private fun onePerName(logins: List<Login>, now: String): List<Login> {
        fun made(login: Login): String = login.versions.map { createdOf(it.entry) }.filter { it.isNotEmpty() }.minOrNull().orEmpty()

        fun user(login: Login): String = Vault.nameKey(text(login.newest("username").entry.opt("username")))

        val named = logins.groupBy { Vault.nameKey(it.name) }
        val taken = named.keys.toMutableSet()
        val result = named.values.filter { it.size == 1 }.mapTo(mutableListOf()) { it.first() }
        val order = Comparator<Login> { left, right -> Vault.compareCodePoints(left.name, right.name) }
            .thenBy { made(it) }
            .thenComparing({ sortedIds(it.ids) }, ::compareLists)
        for (key in named.filterValues { it.size > 1 }.keys.sortedWith(Vault::compareCodePoints)) {
            val accounts = mutableListOf<Login>()
            for (login in named.getValue(key).sortedWith(order)) {
                val same = accounts.firstOrNull { one ->
                    one.name == login.name &&
                        (made(one) == made(login) || user(one) == user(login) || user(one).isEmpty() || user(login).isEmpty())
                }
                if (same == null) {
                    accounts += login
                    continue
                }
                same.join(login)
                same.settle()
                same.place = minOf(same.place, login.place)
            }
            for (login in accounts.drop(1)) {
                login.name = Vault.numberedName(login.name, taken)
                login.named = now
                taken += Vault.nameKey(login.name)
            }
            result += accounts
        }
        return result.sortedBy { it.place }
    }

    /** Every earlier password, the latest replaced first; at most [MAX_HISTORY]. */
    private fun mergedHistory(versions: List<Version>, password: String, replacedAt: String): JSONArray {
        val histories = versions.map { historyOf(it.entry) }
        val past = mutableMapOf<String, String>()
        for ((other, time) in histories.flatten()) past[other] = maxOf(past[other].orEmpty(), time)
        val lost = versions.map { passwordOf(it.entry) }.toSet() - past.keys - setOf(password, "")
        var rows = histories.first()
        if (lost.isNotEmpty() || password in past || histories.any { it != histories.first() }) {
            for (other in lost) past[other] = replacedAt
            past -= password
            rows = past.toList().sortedWith { left, right ->
                val order = right.second.compareTo(left.second)
                if (order != 0) order else Vault.compareCodePoints(right.first, left.first)
            }.take(MAX_HISTORY)
        }
        return JSONArray(rows.map { (other, time) -> JSONObject().put("password", other).put("replaced_at", time) })
    }

    /** One login from every version of it, or null when nothing is left to sign in with. */
    private fun combined(login: Login): StampedEntry? {
        val versions = login.versions
        val first = versions.first()
        val ids = sortedIds(login.ids)
        val settled = nameOf(first.entry) == login.name && first.times.known["name"].orEmpty() == login.named &&
            first.times.known["created"].orEmpty() == login.returned
        if (settled && versions.all { it.changed == first.changed && it.times == first.times && equal(it.entry, first.entry) }) {
            return StampedEntry(first.entry, first.changed, first.times, ids)
        }

        val others = versions.maxOf { it.times.others }
        val known = mapOf("name" to login.named, "created" to login.returned).filterValues { it.isNotEmpty() }.toMutableMap()
        val fields = linkedMapOf<String, Any?>()
        for (key in versions.flatMapTo(sortedSetOf()) { fieldsOf(it.entry) + it.times.known.keys } - COMBINED) {
            val newest = login.newest(key)
            if (newest.entry.has(key)) fields[key] = newest.entry.opt(key)
            if (key == "password" && !newest.certain) continue
            val time = newest.times.at(key)
            val cleared = key !in FLAGS && newest.sure(key) && text(newest.entry.opt(key)).isEmpty()
            if (key in newest.times.known || time != others || cleared) known[key] = time
        }
        val passkeyChange = versions.maxOf { it.times.known[Passkeys.PASSKEYS_KEY].orEmpty() }
        if (passkeyChange.isNotEmpty()) known[Passkeys.PASSKEYS_KEY] = passkeyChange
        val texts = versions.associateWith { text(it.entry) }
        val ranked = versions.sortedWith { left, right ->
            val order = right.times.latest().compareTo(left.times.latest())
            if (order != 0) order else Vault.compareCodePoints(texts.getValue(right), texts.getValue(left))
        }
        val merged = Passkeys.withMerged(fields, ranked.map { Passkeys.extrasOf(it.entry) }).toMutableMap()
        if (merged["password"] == "" && !SignIn.needsNoPassword(merged)) {
            // Cleared on one device, while the passkeys or code that replaced it went on another.
            val kept = versions.filter { passwordOf(it.entry).isNotEmpty() }
            if (kept.isEmpty()) return null
            merged["password"] = passwordOf(kept.maxWith(says("password")).entry)
            known["password"] = after(versions.maxOf { it.times.at("password") })
        }
        merged["name"] = login.name
        for (key in listOf("created", "modified", "last_used")) {
            val found = versions.map { it.entry.optString(key) }.filter { it.isNotEmpty() }
            val pick = if (key == "created") found.minOrNull() else found.maxOrNull()
            if (pick != null) merged[key] = pick
        }
        merged["history"] = mergedHistory(versions, merged["password"] as String, known["password"] ?: others)
        val json = JSONObject().also { obj -> merged.forEach { (key, value) -> if (value != null) obj.put(key, value) } }
        val entry = Vault.entryJson(Vault.entryOf(json))

        val times = FieldTimes(others, known)
        var changed = versions.fold(times.latest()) { latest, version -> maxOf(latest, version.changed) }
        val different = versions.filterNot { alike(it.entry, entry) }
        if (different.any { it.old } && different.maxOf { it.changed } >= changed) {
            // 1.39.0 takes the login with the latest time whole, so this one has to be later.
            changed = after(changed)
        }
        return StampedEntry(entry, changed, times, ids)
    }

    /** Reads times later than this device's clock plus the limit as that bound, and counts such rows. */
    private class Bounds(now: String) {
        private val ceiling = ceiling(now)
        var lowered = 0
            private set

        private fun times(times: FieldTimes?): FieldTimes? =
            times?.let { FieldTimes(minOf(it.others, ceiling), it.known.mapValues { (_, time) -> minOf(time, ceiling) }) }

        fun row(row: StampedEntry): StampedEntry {
            val bounded = row.copy(changed = minOf(row.changed, ceiling), times = times(row.times))
            if (bounded.changed != row.changed || bounded.times != row.times) lowered += 1
            return bounded
        }

        fun removal(removal: Removal): Removal {
            val bounded = removal.copy(time = minOf(removal.time, ceiling), seen = times(removal.seen))
            if (bounded != removal) lowered += 1
            return bounded
        }
    }

    /** The removals of a merge, one for each login and name. */
    private class Removals {
        var rows = linkedMapOf<RemovedLogin, Removal>()
            private set

        operator fun get(name: String, created: String = ""): Removal? = rows[RemovedLogin(name, created)]

        fun add(name: String, created: String, removal: Removal) {
            val login = RemovedLogin(name, created)
            rows[login] = newerRemoval(rows[login], removal)
        }

        /** 1.39.0 passes removals on without their details, at the same time. */
        fun dropRepeats() {
            val described = mutableMapOf<String, String>()
            for ((login, removal) in rows) {
                if (removal.seen != null) described[login.name] = maxOf(described[login.name].orEmpty(), removal.time)
            }
            rows = rows.filterTo(linkedMapOf()) { (login, removal) ->
                removal.seen != null || removal.time > described[login.name].orEmpty()
            }
        }
    }

    fun merge(
        local: List<SavedPassword>,
        base: DeviceCopy?,
        peers: List<DeviceCopy>,
        device: String,
        now: String,
        kind: String,
        forgotten: Map<String, String>
    ): SyncMerge {
        val bounds = Bounds(now)
        val before = base?.entries.orEmpty().mapValues { bounds.row(it.value) }
        val removals = Removals()
        for ((login, removal) in base?.deleted.orEmpty()) removals.rows[login] = bounds.removal(removal)
        val own = linkedMapOf<String, JSONObject>()
        for (item in local) Vault.entryJson(item).let { own[nameOf(it)] = it }

        // This device's logins, dated by what changed since its last copy, and the ones that are gone since.
        val filedNames = filedAs(own, before)
        val versions = mutableListOf<Version>()
        val edited = mutableMapOf<String, Set<String>>()
        for ((name, entry) in own) {
            val filed = filedNames[name]
            if (filed != null) {
                val (version, changes) = editedHere(entry, filed, before.getValue(filed), now)
                versions += version
                edited[name] = changes
                continue
            }
            val row = bounds.row(StampedEntry(entry, entry.optString("modified").ifEmpty { createdOf(entry) }))
            val (guessed, certain) = guessedTimes(entry, row.changed)
            var times = guessed
            val removal = removals[name, createdOf(entry)] ?: removals[name]
            if (removal != null && !removal.renamed && removal.time >= row.changed) {
                // Put back after it was removed, for example with Undo.
                times = times.copy(known = times.known + ("created" to maxOf(now, after(removal.time))))
            }
            versions += Version(
                entry,
                times.latest(),
                times,
                emptySet(),
                name,
                row.changed,
                exact = false,
                certain = certain,
                ownName = name
            )
            edited[name] = fieldsOf(entry).filterTo(mutableSetOf()) { text(entry.opt(it)).isNotEmpty() }
        }
        for (name in before.keys - filedNames.values.toSet()) {
            val row = before.getValue(name)
            val removal = Removal(maxOf(now, row.changed), timesOf(row).first, sortedIds(idsOf(row.ids, row.entry)))
            removals.add(name, createdOf(row.entry), removal)
        }

        // The other devices'.
        for (peer in peers) {
            for ((name, stored) in peer.entries) {
                val row = bounds.row(stored)
                val (times, certain) = timesOf(row)
                val old = row.times == null
                val ids = if (old) emptySet() else idsOf(row.ids, row.entry)
                versions += Version(row.entry, row.changed, times, ids, name, row.changed, old, exact = !old, certain = certain)
            }
            for ((login, removal) in peer.deleted) removals.add(login.name, login.created, bounds.removal(removal))
        }
        removals.dropRepeats()

        identify(versions, removals.rows)
        val removedIds = mutableMapOf<String, MutableList<Removal>>()
        for (removal in removals.rows.values) {
            if (!removal.renamed) for (id in removal.ids) removedIds.getOrPut(id) { mutableListOf() } += removal
        }
        var kept = 0
        val staying = mutableListOf<Login>()
        for (login in grouped(versions)) {
            for (version in login.versions) {
                if (version.exact || "created" in version.times.known) continue
                val twin = login.versions.firstOrNull { it.exact && alike(it.entry, version.entry) } ?: continue
                // This row only passes the login on: the other one knows the times.
                version.times = twin.times
                version.exact = true
                version.certain = twin.certain
            }
            login.settle()
            val unnamed = removals[login.name]
            if (unnamed != null && unnamed.seen == null && login.versions.all { it.times.latest() <= unnamed.time }) {
                val fresh = login.versions.any { version -> edited[version.ownName].orEmpty().any { it in SIGN_IN } }
                if (base == null || !fresh) continue
                // No other device can have seen the password, code or passkey that is new here since the last sync.
                login.returned = after(unnamed.time)
                kept += 1
            }
            val removal = login.ids.flatMap { removedIds[it].orEmpty() }.reduceOrNull(::newerRemoval)
            if (removal != null) {
                val changed = login.versions.any { changedSince(removal, it) }
                if (!changed && login.returned <= removal.time) {
                    for (version in login.versions) removals.add(version.filedName, createdOf(version.entry), removal)
                    continue
                }
                if (changed && (login.returned <= removal.time || !login.here())) kept += 1
                login.returned = maxOf(login.returned, after(removal.time))
            }
            staying += login
        }

        val logins = onePerName(staying, now)
        val rows = linkedMapOf<String, StampedEntry>()
        for (login in logins) {
            val combined = combined(login) ?: continue
            rows[login.name] = combined
            for (version in login.versions) {
                if (version.filedName == login.name) continue
                val moved = Removal(maxOf(login.named, version.filedTime), FieldTimes(), combined.ids, renamed = true)
                removals.add(version.filedName, createdOf(version.entry), moved)
            }
        }
        for ((login, removal) in removals.rows) {
            // 1.39.0 goes by these two times alone.
            val row = rows[login.name] ?: continue
            if (row.changed <= removal.time) rows[login.name] = row.copy(changed = after(removal.time))
        }

        // What became of the logins this device had.
        val came = mutableMapOf<String, JSONObject>()
        for (login in logins) {
            val row = rows[login.name] ?: continue
            for (version in login.versions) if (version.ownName != null) came[version.ownName] = row.entry
        }
        var updated = 0
        var gone = 0
        var conflicts = 0
        for ((name, entry) in own) {
            val changes = edited.getValue(name)
            val result = came[name]
            if (result == null) {
                gone += 1
                if (changes.isNotEmpty()) conflicts += 1
                continue
            }
            if (!equal(result, entry)) updated += 1
            val fields = changes - "name" - Passkeys.PASSKEYS_KEY
            if (fields.any { text(result.opt(it)) != text(entry.opt(it)) }) conflicts += 1
        }
        val added = logins.count { it.name in rows && !it.here() }

        val floor = floor(now)
        val present = rows.mapTo(mutableSetOf()) { (name, row) -> RemovedLogin(name, createdOf(row.entry)) }
        val deleted = removals.rows.toList()
            .filter { (login, removal) ->
                removal.time >= floor && login !in present && (removal.seen != null || login.name !in rows)
            }
            .sortedWith { left, right ->
                var order = right.second.time.compareTo(left.second.time)
                if (order == 0) order = Vault.compareCodePoints(right.first.name, left.first.name)
                if (order == 0) order = right.first.created.compareTo(left.first.created)
                order
            }
            .take(FolderSync.MAX_DELETIONS)
            .toMap()
        val copy = DeviceCopy(device, now, rows, deleted, kind, forgotten)
        val items = rows.values.map { Vault.entryOf(it.entry) }
        return SyncMerge(items, copy, added, updated, gone, conflicts, bounds.lowered, kept)
    }
}
