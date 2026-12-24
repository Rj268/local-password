package app.localpassword

import android.content.ContentResolver
import android.graphics.BitmapFactory
import android.net.Uri
import com.google.zxing.BarcodeFormat
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.LuminanceSource
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.ReaderException
import com.google.zxing.common.GlobalHistogramBinarizer
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.multi.qrcode.QRCodeMultiReader
import com.google.zxing.qrcode.QRCodeReader

/** Reads QR codes with the ZXing library, on this phone. Pictures are never kept or sent. */
internal object QrReader {
    /** Pictures are read at most this large; a QR code needs no more. */
    private const val MAX_SIDE = 3000
    private val HINTS = mapOf(
        DecodeHintType.POSSIBLE_FORMATS to listOf(BarcodeFormat.QR_CODE),
        DecodeHintType.TRY_HARDER to true
    )

    /** The text of the QR code in one camera frame, or null. [grey] has one byte per pixel, [stride] per row. */
    fun inFrame(grey: ByteArray, stride: Int, width: Int, height: Int): String? {
        val source = PlanarYUVLuminanceSource(grey, stride, height, 0, 0, width, height, false)
        for (picture in listOf(source, source.invert())) {
            try {
                return QRCodeReader().decode(BinaryBitmap(HybridBinarizer(picture)), HINTS).text
            } catch (_: ReaderException) {
                // Most frames hold no code yet.
            }
        }
        return null
    }

    /** The texts of every QR code in a picture. It is tried at smaller sizes too, which reads large photos better. */
    fun inPicture(grey: ByteArray, width: Int, height: Int): List<String> {
        var pixels = grey
        var across = width
        var down = height
        while (across >= 21 && down >= 21) {
            val source = PlanarYUVLuminanceSource(pixels, across, down, 0, 0, across, down, false)
            for (picture in listOf<LuminanceSource>(source, source.invert())) {
                for (binary in listOf(HybridBinarizer(picture), GlobalHistogramBinarizer(picture))) {
                    try {
                        val found = QRCodeMultiReader().decodeMultiple(BinaryBitmap(binary), HINTS).mapNotNull { it.text }
                        if (found.isNotEmpty()) return found.distinct()
                    } catch (_: ReaderException) {
                        // Try the next way of looking at it.
                    }
                }
            }
            pixels = halved(pixels, across, down)
            across /= 2
            down /= 2
        }
        return emptyList()
    }

    private fun halved(grey: ByteArray, width: Int, height: Int): ByteArray {
        val across = width / 2
        val down = height / 2
        fun at(x: Int, y: Int) = grey[y * width + x].toInt() and 0xff
        return ByteArray(across * down) { index ->
            val x = index % across * 2
            val y = index / across * 2
            ((at(x, y) + at(x + 1, y) + at(x, y + 1) + at(x + 1, y + 1)) / 4).toByte()
        }
    }

    /** The texts of the QR codes in a picture the user chose, or null when it is not a picture. */
    fun inFile(resolver: ContentResolver, uri: Uri): List<String>? {
        val size = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        resolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, size) }
        if (size.outWidth <= 0 || size.outHeight <= 0) return null
        val options = BitmapFactory.Options().apply {
            inSampleSize = 1
            while (maxOf(size.outWidth, size.outHeight) / inSampleSize > MAX_SIDE) inSampleSize *= 2
        }
        val bitmap = resolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, options) } ?: return null
        val width = bitmap.width
        val height = bitmap.height
        val grey = ByteArray(width * height)
        val row = IntArray(width)
        for (y in 0 until height) {
            bitmap.getPixels(row, 0, width, 0, y, width, 1)
            for (x in 0 until width) grey[y * width + x] = brightness(row[x]).toByte()
        }
        bitmap.recycle()
        return inPicture(grey, width, height)
    }

    /** How light a pixel is, on white where it is see-through. */
    internal fun brightness(pixel: Int): Int {
        val opaque = pixel ushr 24
        val light = ((pixel shr 16 and 0xff) * 77 + (pixel shr 8 and 0xff) * 150 + (pixel and 0xff) * 29) shr 8
        return (light * opaque + 255 * (255 - opaque)) / 255
    }
}
