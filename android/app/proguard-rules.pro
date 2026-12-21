# Release builds are shrunk and optimized by R8 but not renamed, so the opt-in
# crash diagnostics keep readable class, file and method names.
-dontobfuscate
-keepattributes SourceFile,LineNumberTable

# BouncyCastle is used only for scrypt, X25519 and the P-256 curve for passkeys,
# called directly (no JCA provider), so R8 keeps those and drops the rest. Its optional LDAP support refers to classes
# Android does not have.
-dontwarn javax.naming.**

# Android's credential transfer (Import from another app, and appearing in other apps'
# import lists) finds Google Play services' part by name at run time: ProviderFactory reads
# the class name from the library's manifest and calls Class.forName(...).getConstructor(Context).
# Nothing in the code refers to it, so without this R8 removes it and every transfer fails
# with "no provider dependencies found". CI checks the class is in the release app.
-keep class androidx.credentials.providerevents.playservices.** { *; }
