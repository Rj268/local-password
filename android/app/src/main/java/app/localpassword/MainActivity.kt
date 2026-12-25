package app.localpassword

import android.content.Intent
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.fragment.app.FragmentActivity

class MainActivity : FragmentActivity() {
    private val model: PasswordModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        CrashDiagnostics.install(this)
        window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        enableEdgeToEdge()
        // Only a fresh start: after a rotation the same link would be opened again.
        if (savedInstanceState == null) openLink(intent)
        setContent {
            LocalPasswordApp(model)
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        openLink(intent)
    }

    private fun openLink(intent: Intent?) {
        if (intent?.action == SetupLinkActivity.ACTION_OPEN_CODE) {
            intent.getStringExtra(SetupLinkActivity.EXTRA_LINK)?.let(model::openCodeLink)
        }
    }
}
