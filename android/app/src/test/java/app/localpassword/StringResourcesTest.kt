package app.localpassword

import java.io.File
import javax.xml.parsers.DocumentBuilderFactory
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.w3c.dom.Element

class StringResourcesTest {
    private val appSources = File("src/main/java/app/localpassword")
    private val vaultSources = File("../vault/src/main/kotlin/app/localpassword")
    private val stringsXml = File("src/main/res/values/strings.xml")
    private val spanishXml = File("src/main/res/values-es/strings.xml")

    // Literals that are keys or identifiers compared in code, not text shown as written.
    private val untranslatedLiterals = setOf(
        "Copy URL",
        "Wi-Fi transfer",
        "Weak",
        "Strong",
        "Chrome",
        "Microsoft Edge",
        "Firefox",
        "Bitwarden",
        "1Password",
        "LastPass",
        "KeePassXC",
        "DEPRECATION",
        "AndroidKeyStore",
        "AES/GCM/NoPadding",
        // Internal diagnostics: callers catch these and show their own resource text.
        "Vault commit verification failed",
        "Could not save biometric setup.",
        "Enable biometric unlock again.",
        "Could not clear biometric setup."
    )

    private fun kotlinStrings(source: String): List<String> =
        Regex("\"((?:\\\\.|[^\"\\\\])*)\"").findAll(source.lines().filterNot { it.trimStart().startsWith("//") }.joinToString("\n"))
            .map { it.groupValues[1] }
            .toList()

    private fun looksLikeProse(text: String): Boolean {
        val plain = text.replace(Regex("\\$\\{[^}]*\\}|\\$\\w+"), "")
        return Regex("[A-Za-z]{2,} [A-Za-z]").containsMatchIn(plain) || Regex("^[A-Z][a-z]+[.!?:]?$").matches(plain.trim())
    }

    @Test
    fun appCodeReadsOnScreenTextFromResources() {
        // VaultStrings.kt holds the vault module's English message ids.
        val files = appSources.listFiles { file -> file.extension == "kt" && file.name != "VaultStrings.kt" }!!.sortedBy { it.name }
        assertTrue(files.size > 10)
        val routed = Regex("VaultText\\.text\\(\\s*\"((?:\\\\.|[^\"\\\\])*)\"")
        val hardCoded = files.flatMap { file ->
            val source = file.readText()
            routed.findAll(source).forEach { match ->
                assertTrue(kotlinText(match.groupValues[1]) in VAULT_TEXT, "${file.name}: ${match.value} has no resource")
            }
            kotlinStrings(source.replace(routed, "VaultText.text("))
                .filter { looksLikeProse(it) && it !in untranslatedLiterals }
                .map { "${file.name}: \"$it\"" }
        }
        assertEquals(emptyList<String>(), hardCoded)
    }

    private fun resourceValues(file: File = stringsXml, translatableOnly: Boolean = false): Map<String, String> {
        val document = DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(file)
        val strings = document.getElementsByTagName("string")
        return (0 until strings.length)
            .map { strings.item(it) as Element }
            .filterNot { translatableOnly && it.getAttribute("translatable") == "false" }
            .associate { element -> element.getAttribute("name") to androidText(element.textContent) }
    }

    private fun pluralValues(file: File = stringsXml): Map<String, Map<String, String>> {
        val document = DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(file)
        val plurals = document.getElementsByTagName("plurals")
        return (0 until plurals.length).associate { index ->
            val element = plurals.item(index) as Element
            val items = element.getElementsByTagName("item")
            element.getAttribute("name") to (0 until items.length).associate { item ->
                val child = items.item(item) as Element
                child.getAttribute("quantity") to androidText(child.textContent)
            }
        }
    }

    private fun androidText(raw: String): String {
        val unquoted = if (raw.length >= 2 && raw.startsWith("\"") && raw.endsWith("\"")) raw.substring(1, raw.length - 1) else raw
        return Regex("\\\\(.)").replace(unquoted) { match ->
            when (val escaped = match.groupValues[1]) {
                "n" -> "\n"
                "t" -> "\t"
                else -> escaped
            }
        }
    }

    private fun nameOf(type: Class<*>, id: Int): String = type.fields.first { it.getInt(null) == id }.name

    private fun vaultMessages(): Pair<Set<String>, Set<Pair<String, String>>> {
        val texts = mutableSetOf<String>()
        val plurals = mutableSetOf<Pair<String, String>>()
        val literal = "\"((?:\\\\.|[^\"\\\\])*)\""
        vaultSources.listFiles { file -> file.extension == "kt" && file.name != "VaultText.kt" }!!.forEach { file ->
            val source = file.readText()
            Regex("VaultText\\.text\\(\\s*$literal").findAll(source).forEach { texts += kotlinText(it.groupValues[1]) }
            Regex("VaultText\\.plural\\(\\s*$literal\\s*,\\s*$literal").findAll(source).forEach {
                plurals += kotlinText(it.groupValues[1]) to kotlinText(it.groupValues[2])
            }
            assertTrue(Regex("VaultText\\.(text|plural)\\(\\s*[^\"\\s]").find(source) == null, "${file.name}: VaultText needs literal text")
        }
        return texts to plurals
    }

    private fun kotlinText(source: String): String = Regex("\\\\(.)").replace(source) { it.groupValues[1] }

    @Test
    fun everyVaultMessageHasAResourceWithTheSameEnglish() {
        val (texts, plurals) = vaultMessages()
        assertTrue(texts.size > 50)
        assertEquals(texts, VAULT_TEXT.keys)
        assertEquals(plurals.map { it.first }.toSet(), VAULT_PLURALS.keys)
        val values = resourceValues()
        VAULT_TEXT.forEach { (english, id) ->
            assertEquals(english, values[nameOf(R.string::class.java, id)], english)
        }
        val pluralResources = pluralValues()
        plurals.forEach { (one, other) ->
            val forms = pluralResources.getValue(nameOf(R.plurals::class.java, VAULT_PLURALS.getValue(one)))
            assertEquals(mapOf("one" to one, "other" to other), forms)
        }
    }

    @Test
    fun vaultModuleShowsNoUnroutedText() {
        val unrouted = vaultSources.listFiles { file -> file.extension == "kt" }!!.flatMap { file ->
            Regex("(VaultException\\(|error = )\"[^\"]*\"").findAll(file.readText()).map { "${file.name}: ${it.value}" }.toList()
        }
        assertEquals(emptyList<String>(), unrouted)
    }

    /** Arguments after the resource id in each `fn(R.string.name, ...)` call, counted at the top level. */
    private fun callArguments(source: String): List<Triple<String, String, Int>> {
        val calls =
            Regex("\\b(stringResource|getString|text|pluralStringResource|plural|getQuantityString)\\(R\\.(string|plurals)\\.(\\w+)")
        return calls.findAll(source).map { match ->
            var depth = 0
            var commas = 0
            var index = match.range.last + 1
            var inString = false
            while (true) {
                val c = source[index]
                if (inString) {
                    if (c == '\\') {
                        index++
                    } else if (c == '"') {
                        inString = false
                    }
                } else {
                    when (c) {
                        '"' -> inString = true
                        '(', '[', '{' -> depth++
                        ')', ']', '}' -> if (depth == 0) break else depth--
                        ',' -> if (depth == 0) commas++
                    }
                }
                index++
            }
            val trailingComma = source.substring(match.range.last + 1, index).trimEnd().endsWith(",")
            val count = commas - if (trailingComma) 1 else 0
            Triple(match.groupValues[1], match.groupValues[3], count)
        }.toList()
    }

    @Test
    fun everyCallPassesOneArgumentPerPlaceholder() {
        val placeholder = Regex("%(\\d+)\\$[sd]")
        fun highest(text: String) = placeholder.findAll(text).maxOfOrNull { it.groupValues[1].toInt() } ?: 0
        val strings = resourceValues()
        val plurals = pluralValues()
        val calls = appSources.listFiles { file -> file.extension == "kt" }!!.flatMap { file ->
            callArguments(file.readText()).map { (function, name, count) ->
                Triple("${file.name} $function($name)", name, count) to function
            }
        }
        assertTrue(calls.size > 300)
        val wrong = calls.mapNotNull { (call, function) ->
            val (where, name, count) = call
            val expected = when (function) {
                // plural() passes its count as %1$d; the Android calls take the count once to pick the form.
                "plural" -> highest(plurals.getValue(name).getValue("other"))

                "pluralStringResource", "getQuantityString" -> highest(plurals.getValue(name).getValue("other")) + 1

                else -> highest(strings[name] ?: error("$where: no string resource $name"))
            }
            if (count != expected) "$where passes $count, resource needs $expected" else null
        }
        assertEquals(emptyList<String>(), wrong)
    }

    @Test
    fun placeholdersAreNumberedAndPluralFormsAgree() {
        val placeholder = Regex("%(\\d+\\$)?[sd]")
        resourceValues().forEach { (name, text) ->
            placeholder.findAll(text).forEach { assertTrue(it.groupValues[1].isNotEmpty(), "$name uses an unnumbered placeholder") }
        }
        pluralValues().forEach { (name, forms) ->
            assertEquals(setOf("one", "other"), forms.keys, name)
            assertEquals(
                placeholder.findAll(forms.getValue("one")).map { it.value }.toSet(),
                placeholder.findAll(forms.getValue("other")).map { it.value }.toSet(),
                name
            )
        }
    }

    @Test
    fun spanishTranslatesEveryStringWithTheSamePlaceholders() {
        val placeholder = Regex("%\\d+\\$[sd]")
        fun placeholders(text: String) = placeholder.findAll(text).map { it.value }.sorted().toList()
        val english = resourceValues(translatableOnly = true)
        val spanish = resourceValues(spanishXml)
        assertEquals(english.keys, spanish.keys)
        english.forEach { (name, text) ->
            assertEquals(placeholders(text), placeholders(spanish.getValue(name)), name)
            assertTrue(text.isBlank() || spanish.getValue(name).isNotBlank(), "$name is empty in Spanish")
        }
        val spanishPlurals = pluralValues(spanishXml)
        assertEquals(pluralValues().keys, spanishPlurals.keys)
        pluralValues().forEach { (name, forms) ->
            val translated = spanishPlurals.getValue(name)
            // Android's Spanish rules also pick "many" for round millions.
            assertEquals(setOf("one", "many", "other"), translated.keys, name)
            translated.values.forEach { form ->
                assertEquals(placeholders(forms.getValue("other")), placeholders(form), name)
            }
        }
    }
}
