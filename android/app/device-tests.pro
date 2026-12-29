# Only for the device tests (device-tests.init.gradle), never for the app people get.
# They run on a shrunk app and call its code directly, so R8 must keep what they call.
-keep class app.localpassword.** { *; }
-keep class kotlin.** { *; }
-keep class kotlinx.coroutines.** { *; }
-keep class androidx.biometric.BiometricPrompt** { *; }
-keep class androidx.concurrent.futures.CallbackToFutureAdapter { *; }
-keep class androidx.core.content.ContextCompat { *; }
-keep class androidx.lifecycle.ViewModelProvider { *; }
-keep class androidx.tracing.Trace { *; }
