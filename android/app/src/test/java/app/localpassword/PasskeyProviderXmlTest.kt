package app.localpassword

import androidx.credentials.PublicKeyCredential
import java.io.File
import javax.xml.parsers.DocumentBuilderFactory
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test
import org.w3c.dom.Element

class PasskeyProviderXmlTest {
    @Test
    fun declaresTheTypeCredentialManagerAsksFor() {
        val document = DocumentBuilderFactory.newInstance().newDocumentBuilder()
            .parse(File("src/main/res/xml/credential_provider.xml"))
        val nodes = document.getElementsByTagName("capability")
        val names = (0 until nodes.length).map { (nodes.item(it) as Element).getAttribute("name") }
        assertEquals(listOf(PublicKeyCredential.TYPE_PUBLIC_KEY_CREDENTIAL), names)
    }
}
