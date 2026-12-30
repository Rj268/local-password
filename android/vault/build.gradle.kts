plugins {
    kotlin("jvm")
    id("org.jetbrains.kotlinx.kover")
}

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

dependencies {
    implementation("org.bouncycastle:bcprov-jdk18on:1.87")
    // Only to compile and test on a computer. Android has its own org.json and always uses that one, so
    // the app must not bring a copy: R8 then takes the class for the app's own and changes the calls to
    // it, and saving anything crashes (1.36.0 to 1.40.0). tools/check_android_app.py looks for this.
    compileOnly("org.json:json:20261213")
    testImplementation("org.json:json:20261213")
    testImplementation("org.junit.jupiter:junit-jupiter:6.1.3")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
}

tasks.test {
    useJUnitPlatform()
}

// The vault format and crypto core: CI fails if line coverage drops below this
// (92.7% when it was set). Raise it as tests grow.
kover {
    reports {
        verify {
            rule {
                minBound(90)
            }
        }
    }
}
