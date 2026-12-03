package app.localpassword

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PersistableBundle
import java.util.UUID

/**
 * Copies secrets and clears them again after the chosen delay, and when saved
 * passwords lock. The timer belongs to the app process, not to a screen, so it
 * still runs after the user switches to another app to paste.
 *
 * Android 10 and later do not let an app in the background read the clipboard.
 * When the timer fires there, the app cannot tell whether the user copied
 * something else since, and clears anyway. In the foreground it can tell, and
 * leaves other text alone, as the desktop app does.
 */
object ClipboardGuard {
    const val DEFAULT_SECONDS = 30

    /** The same choices as the desktop app's clipboard setting. */
    val OPTIONS = listOf(0, 15, 30, 60)

    private const val TOKEN_KEY = "app.localpassword.clipboard.token"
    private const val SENSITIVE_KEY = "android.content.extra.IS_SENSITIVE"

    private val handler by lazy { Handler(Looper.getMainLooper()) }
    private var token: String? = null
    private var pending: Runnable? = null

    fun seconds(stored: Int?): Int = if (stored != null && stored in OPTIONS) stored else DEFAULT_SECONDS

    /** Whether to clear: the clipboard still holds this copy, or it cannot be read to check. */
    internal fun shouldClear(clipReadable: Boolean, clipToken: String?, expected: String): Boolean =
        !clipReadable || clipToken == expected

    fun copy(context: Context, text: String, clearAfterSeconds: Int) {
        val app = context.applicationContext
        val clipboard = app.getSystemService(ClipboardManager::class.java) ?: return
        val copyToken = UUID.randomUUID().toString()
        val clip = ClipData.newPlainText("password", text)
        clip.description.extras = PersistableBundle().apply {
            putString(TOKEN_KEY, copyToken)
            putBoolean(SENSITIVE_KEY, true)
        }
        cancelTimer()
        clipboard.setPrimaryClip(clip)
        if (clearAfterSeconds <= 0 || text.isEmpty()) {
            token = null
            return
        }
        token = copyToken
        val task = Runnable { clearNow(app) }
        pending = task
        handler.postDelayed(task, clearAfterSeconds * 1000L)
    }

    /** Clears a copy that is still waiting for its timer, at once. Does nothing otherwise. */
    fun clearNow(context: Context) {
        val expected = token ?: return
        cancelTimer()
        token = null
        val clipboard = context.applicationContext.getSystemService(ClipboardManager::class.java) ?: return
        val clip = try {
            clipboard.primaryClip
        } catch (_: SecurityException) {
            null
        }
        val clipToken = clip?.description?.extras?.getString(TOKEN_KEY)
        if (!shouldClear(clipReadable = clip != null, clipToken = clipToken, expected = expected)) return
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            clipboard.clearPrimaryClip()
        } else {
            clipboard.setPrimaryClip(ClipData.newPlainText("", ""))
        }
    }

    private fun cancelTimer() {
        pending?.let(handler::removeCallbacks)
        pending = null
    }
}
