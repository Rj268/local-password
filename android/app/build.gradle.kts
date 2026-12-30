import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
    id("org.jetbrains.kotlinx.kover")
}

val keystorePropertiesFile = rootProject.file("keystore.properties")
val keystoreProperties = Properties()
if (keystorePropertiesFile.exists()) {
    keystorePropertiesFile.inputStream().use { keystoreProperties.load(it) }
}
// A release build without keystore.properties would be unsigned. Stop it unless
// -PallowUnsigned is given, for example to inspect the release build locally.
val releaseSigningAvailable = keystorePropertiesFile.exists()
val unsignedReleaseAllowed = providers.gradleProperty("allowUnsigned").isPresent

android {
    namespace = "app.localpassword"
    // Compose 1.13 needs Android API 37.1 to compile against.
    compileSdk {
        version = release(37) {
            minorApiLevel = 1
        }
    }

    defaultConfig {
        applicationId = "app.localpassword"
        minSdk = 26
        targetSdk = 36
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        versionCode = 13118
        versionName = "1.40.1"
    }

    // Lists English and Spanish to Android 13+, so App languages in system settings can pick one.
    androidResources {
        generateLocaleConfig = true
    }

    signingConfigs {
        if (keystorePropertiesFile.exists()) {
            create("release") {
                val storePath = keystoreProperties.getProperty("storeFile")
                    ?: error("keystore.properties missing storeFile")
                storeFile = rootProject.file(storePath)
                storePassword = keystoreProperties.getProperty("storePassword")
                    ?: error("keystore.properties missing storePassword")
                keyAlias = keystoreProperties.getProperty("keyAlias")
                    ?: error("keystore.properties missing keyAlias")
                keyPassword = keystoreProperties.getProperty("keyPassword")
                    ?: error("keystore.properties missing keyPassword")
            }
        }
    }

    buildTypes {
        debug {
            isPseudoLocalesEnabled = true
        }
        release {
            // R8 drops unused code (most of BouncyCastle and Compose) and resources; see proguard-rules.pro.
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            if (keystorePropertiesFile.exists()) {
                signingConfig = signingConfigs.getByName("release")
            }
        }
        // A test copy each pull request builds: "Local Password (test)", installed next to the
        // real app (its own app ID and empty vault) and signed with the build machine's debug key.
        // Otherwise it is the release, so that what works in it also works in the app people get.
        create("preview") {
            initWith(getByName("release"))
            signingConfig = signingConfigs.getByName("debug")
            applicationIdSuffix = ".preview"
            versionNameSuffix = "-preview"
            matchingFallbacks += listOf("release")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
    }

    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
            excludes += "/META-INF/versions/9/OSGI-INF/MANIFEST.MF"
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

dependencies {
    implementation(project(":vault"))
    implementation(platform("androidx.compose:compose-bom:2026.12.00"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.13.0")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.11.0")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.11.0")
    implementation("androidx.biometric:biometric:1.4.0")
    implementation("androidx.fragment:fragment-ktx:1.9.2")
    implementation("androidx.credentials:credentials:1.6.0")
    // Moving logins and passkeys between password managers on the phone. The second line is the
    // part that talks to Google Play services (its identity-credentials library); providerevents
    // only names it as a version, so it must be listed here. No permissions; see
    // docs/CREDENTIAL_EXCHANGE.md. proguard-rules.pro keeps it, and CI checks it is in the app.
    implementation("androidx.credentials.providerevents:providerevents:1.0.0-beta01")
    implementation("androidx.credentials.providerevents:providerevents-play-services:1.0.0-beta01")
    // Scanning a website's QR code for two-factor sign-in (CodeScanner.kt): the camera picture and
    // the reader both work on the phone, without Play services.
    implementation("androidx.camera:camera-camera2:1.7.0")
    implementation("androidx.camera:camera-lifecycle:1.7.0")
    implementation("androidx.camera:camera-view:1.7.0")
    implementation("com.google.zxing:core:3.6.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.11.0")
    // Android's own org.json is empty in tests on a computer, so they bring this one (see vault/build.gradle.kts).
    testImplementation("org.json:json:20261213")
    testImplementation("org.junit.jupiter:junit-jupiter:6.1.3")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
    androidTestImplementation("androidx.test.uiautomator:uiautomator:2.4.1")
}

tasks.withType<Test>().configureEach { useJUnitPlatform() }

tasks.matching { it.name in setOf("assembleRelease", "bundleRelease", "packageRelease", "signReleaseBundle") }.configureEach {
    val signed = releaseSigningAvailable
    val allowed = unsignedReleaseAllowed
    doFirst {
        if (!signed && !allowed) {
            throw GradleException(
                "No android/keystore.properties, so this release build would be unsigned. " +
                    "Run scripts/create-release-keystore.sh, or pass -PallowUnsigned for an unsigned local build."
            )
        }
    }
}
