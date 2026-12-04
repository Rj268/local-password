# Release builds are shrunk and optimized by R8 but not renamed, so the opt-in
# crash diagnostics keep readable class, file and method names.
-dontobfuscate
-keepattributes SourceFile,LineNumberTable

# BouncyCastle is used only for scrypt, called directly (no JCA provider), so R8
# keeps that and drops the rest. Its optional LDAP support refers to classes
# Android does not have.
-dontwarn javax.naming.**
