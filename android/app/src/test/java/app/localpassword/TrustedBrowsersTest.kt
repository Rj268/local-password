package app.localpassword

import java.io.File
import javax.xml.parsers.DocumentBuilderFactory
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.w3c.dom.Element

class TrustedBrowsersTest {
    @Test
    fun everyTrustedBrowserIsVisibleToTheSignatureCheck() {
        val asset = File("src/main/assets/trusted_browsers.json").readText()
        val browsers = Regex("\"([A-Za-z0-9_.]+)\": \\[").findAll(asset).map { it.groupValues[1] }.toSet()
        assertTrue(browsers.size > 20)
        val manifest = DocumentBuilderFactory.newInstance().apply { isNamespaceAware = true }
            .newDocumentBuilder().parse(File("src/main/AndroidManifest.xml"))
        val queries = manifest.getElementsByTagName("queries").item(0) as Element
        val packages = queries.getElementsByTagName("package")
        val visible = (0 until packages.length).map {
            (packages.item(it) as Element).getAttributeNS("http://schemas.android.com/apk/res/android", "name")
        }.toSet()
        assertEquals(browsers, visible)
    }
}
