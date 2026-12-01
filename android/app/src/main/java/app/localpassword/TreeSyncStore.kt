package app.localpassword

import android.content.Context
import android.net.Uri
import android.provider.DocumentsContract
import java.io.IOException

/**
 * A sync folder the user picked with the system file picker. Android grants the app
 * only that folder, through the Storage Access Framework; no storage permission is
 * needed and nothing else on the phone is visible.
 */
internal class TreeSyncStore(private val context: Context, private val tree: Uri) : SyncStore {
    private val resolver get() = context.contentResolver
    private val treeId: String? = try {
        DocumentsContract.getTreeDocumentId(tree)
    } catch (_: IllegalArgumentException) {
        null
    }

    private data class Child(val id: String, val size: Long)

    private fun children(): Map<String, Child> {
        val id = treeId ?: return emptyMap()
        val uri = DocumentsContract.buildChildDocumentsUriUsingTree(tree, id)
        val columns = arrayOf(
            DocumentsContract.Document.COLUMN_DOCUMENT_ID,
            DocumentsContract.Document.COLUMN_DISPLAY_NAME,
            DocumentsContract.Document.COLUMN_SIZE,
        )
        val found = linkedMapOf<String, Child>()
        try {
            resolver.query(uri, columns, null, null, null)?.use { cursor ->
                while (cursor.moveToNext()) {
                    val name = cursor.getString(1) ?: continue
                    val size = if (cursor.isNull(2)) -1L else cursor.getLong(2)
                    found[name] = Child(cursor.getString(0), size)
                }
            }
        } catch (_: SecurityException) {
        } catch (_: IllegalArgumentException) {
        }
        return found
    }

    override val available: Boolean
        get() {
            val id = treeId ?: return false
            return try {
                val uri = DocumentsContract.buildDocumentUriUsingTree(tree, id)
                resolver.query(uri, arrayOf(DocumentsContract.Document.COLUMN_MIME_TYPE), null, null, null)?.use { cursor ->
                    cursor.moveToFirst() && cursor.getString(0) == DocumentsContract.Document.MIME_TYPE_DIR
                } ?: false
            } catch (_: SecurityException) {
                false
            } catch (_: IllegalArgumentException) {
                false
            }
        }

    /** The folder's name as the file picker showed it. */
    fun displayName(): String {
        val id = treeId ?: return ""
        return try {
            val uri = DocumentsContract.buildDocumentUriUsingTree(tree, id)
            resolver.query(uri, arrayOf(DocumentsContract.Document.COLUMN_DISPLAY_NAME), null, null, null)?.use { cursor ->
                if (cursor.moveToFirst()) cursor.getString(0).orEmpty() else ""
            }.orEmpty()
        } catch (_: SecurityException) {
            ""
        } catch (_: IllegalArgumentException) {
            ""
        }
    }

    override fun names(): List<String> = children().keys.toList()

    override fun read(name: String, limit: Int): ByteArray? {
        val child = children()[name] ?: return null
        if (child.size > limit) return null
        return try {
            resolver.openInputStream(DocumentsContract.buildDocumentUriUsingTree(tree, child.id))?.use { stream ->
                val out = java.io.ByteArrayOutputStream()
                val buffer = ByteArray(64 * 1024)
                while (true) {
                    val count = stream.read(buffer)
                    if (count < 0) break
                    out.write(buffer, 0, count)
                    if (out.size() > limit) return null
                }
                out.toByteArray()
            }
        } catch (_: IOException) {
            null
        } catch (_: SecurityException) {
            null
        } catch (_: IllegalArgumentException) {
            null
        }
    }

    /**
     * Document providers cannot replace a file in one step, so the file is rewritten
     * in place. Another device reading it halfway sees a copy that does not verify and
     * skips it until the next sync.
     */
    override fun write(name: String, blob: ByteArray) {
        val parent = treeId ?: throw IOException(tree.toString())
        val existing = children()[name]
        val uri = if (existing != null) {
            DocumentsContract.buildDocumentUriUsingTree(tree, existing.id)
        } else {
            DocumentsContract.createDocument(
                resolver,
                DocumentsContract.buildDocumentUriUsingTree(tree, parent),
                "application/octet-stream",
                name,
            ) ?: throw IOException(name)
        }
        val stream = resolver.openOutputStream(uri, "wt") ?: throw IOException(name)
        stream.use { it.write(blob) }
    }

    override fun delete(name: String) {
        val child = children()[name] ?: return
        try {
            DocumentsContract.deleteDocument(resolver, DocumentsContract.buildDocumentUriUsingTree(tree, child.id))
        } catch (_: Exception) {
        }
    }
}
