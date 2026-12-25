package app.localpassword

import android.content.Context
import android.util.Size
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageProxy
import androidx.camera.core.resolutionselector.ResolutionSelector
import androidx.camera.core.resolutionselector.ResolutionStrategy
import androidx.camera.view.CameraController
import androidx.camera.view.LifecycleCameraController
import androidx.camera.view.PreviewView
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LocalLifecycleOwner
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

/** The camera's picture, and the text of each QR code it sees. Frames are looked at and dropped, never kept. */
@Composable
internal fun CodeCamera(modifier: Modifier = Modifier, onText: (String) -> Unit) {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val found by rememberUpdatedState(onText)
    val reader = remember { Executors.newSingleThreadExecutor() }
    val controller = remember { qrController(context, reader) { found(it) } }
    DisposableEffect(owner) {
        controller.bindToLifecycle(owner)
        onDispose { controller.unbind() }
    }
    DisposableEffect(Unit) {
        onDispose {
            controller.clearImageAnalysisAnalyzer()
            reader.shutdown()
        }
    }
    AndroidView(
        modifier = modifier,
        factory = {
            PreviewView(it).apply {
                // Drawn with the rest of the window, so its rounded corners and position are right in a dialog.
                implementationMode = PreviewView.ImplementationMode.COMPATIBLE
                this.controller = controller
            }
        }
    )
}

private fun qrController(context: Context, reader: ExecutorService, found: (String) -> Unit): LifecycleCameraController {
    val main = ContextCompat.getMainExecutor(context)
    return LifecycleCameraController(context).apply {
        setEnabledUseCases(CameraController.IMAGE_ANALYSIS)
        // Google Authenticator's QR codes are dense: the usual 640 by 480 frames would blur them.
        imageAnalysisResolutionSelector = ResolutionSelector.Builder()
            .setResolutionStrategy(ResolutionStrategy(Size(1280, 960), ResolutionStrategy.FALLBACK_RULE_CLOSEST_HIGHER_THEN_LOWER))
            .build()
        setImageAnalysisAnalyzer(reader) { image -> image.use(::textIn)?.let { text -> main.execute { found(text) } } }
        initializationFuture.addListener({
            // Some tablets and Chromebooks have only a camera on the front.
            if (!hasCamera(CameraSelector.DEFAULT_BACK_CAMERA) && hasCamera(CameraSelector.DEFAULT_FRONT_CAMERA)) {
                cameraSelector = CameraSelector.DEFAULT_FRONT_CAMERA
            }
        }, main)
    }
}

/** The first plane of a frame is its brightness, which is all a QR code needs. */
private fun textIn(image: ImageProxy): String? {
    val plane = image.planes.firstOrNull() ?: return null
    val stride = plane.rowStride
    val grey = ByteArray(stride * image.height)
    plane.buffer.run {
        rewind()
        get(grey, 0, minOf(remaining(), grey.size))
    }
    return QrReader.inFrame(grey, stride, image.width, image.height)
}
