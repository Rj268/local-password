package app.localpassword

import java.io.File
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Test

/** The camera and picture reader, with the same codes as the computer's own reader (tests/test_qr_reader.py). */
class QrReaderTest {
    private class Code(val text: String, val rows: List<String>, val size: Int) {
        fun dark(row: Int, column: Int): Boolean = rows[row].toBigInteger(16).testBit(size - 1 - column)
    }

    private val codes = File("../../tests/fixtures/qr_codes.json").readText().split("\"version\":").drop(1).map { part ->
        val size = part.trim().takeWhile { it.isDigit() }.toInt() * 4 + 17
        val text = Regex("\"text\": \"([^\"]*)\"").find(part)!!.groupValues[1]
        Code(text, Regex("\"([0-9a-f]+)\"").findAll(part.substringAfter("\"rows\"")).map { it.groupValues[1] }.toList(), size)
    }
    private val link = codes.first { it.text.startsWith("otpauth://") }

    private fun picture(code: Code, scale: Int, inverted: Boolean = false, padding: Int = 0): Triple<ByteArray, Int, Int> {
        val side = (code.size + 8) * scale
        val stride = side + padding
        val grey = ByteArray(stride * side)
        for (y in 0 until side) {
            for (x in 0 until side) {
                val row = y / scale - 4
                val column = x / scale - 4
                val dark = row in 0 until code.size && column in 0 until code.size && code.dark(row, column)
                grey[y * stride + x] = (if (dark != inverted) 20 else 235).toByte()
            }
        }
        return Triple(grey, stride, side)
    }

    @Test
    fun readsEveryFixtureFromAPicture() {
        assertEquals(10, codes.size)
        for (code in codes) {
            val (grey, _, side) = picture(code, 4)
            assertEquals(listOf(code.text), QrReader.inPicture(grey, side, side))
        }
    }

    @Test
    fun readsACameraFrameWithPaddedRows() {
        for (inverted in listOf(false, true)) {
            val (grey, stride, side) = picture(link, 5, inverted, padding = 17)
            assertEquals(link.text, QrReader.inFrame(grey, stride, side, side))
        }
    }

    @Test
    fun readsALargePhotoOfACode() {
        val (grey, _, side) = picture(link, 24)
        assertEquals(listOf(link.text), QrReader.inPicture(grey, side, side))
    }

    @Test
    fun aPictureWithoutACodeGivesNothing() {
        val blank = ByteArray(200 * 200) { -1 }
        assertNull(QrReader.inFrame(blank, 200, 200, 200))
        assertEquals(emptyList<String>(), QrReader.inPicture(blank, 200, 200))
        assertEquals(emptyList<String>(), QrReader.inPicture(ByteArray(0), 0, 0))
    }

    @Test
    fun seeThroughPixelsCountAsWhite() {
        assertEquals(255, QrReader.brightness(0x00000000))
        assertEquals(0, QrReader.brightness(0xff000000.toInt()))
        assertEquals(255, QrReader.brightness(0xffffffff.toInt()))
    }
}
