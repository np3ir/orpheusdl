import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.chaquo.python")
}

// Made once with keytool and never uploaded: without it the app cannot be updated.
// Kept elsewhere? ./gradlew assembleRelease -Psigning=/path/to/keystore.properties
val signingFile = rootProject.file(findProperty("signing") ?: "signing/keystore.properties")

android {
    namespace = "com.elvigilante.orpheus"
    compileSdk = 36
    buildToolsVersion = "36.0.0"

    defaultConfig {
        applicationId = "com.elvigilante.orpheus"
        minSdk = 29
        targetSdk = 34  // API 35 limits background downloads to 6 hours a day
        versionCode = 17
        versionName = "2.0.0"
        ndk {
            // -PtestAbi=x86_64 builds for the emulator; the phone build is arm64 only
            abiFilters += (findProperty("testAbi") as String?) ?: "arm64-v8a"
        }
    }

    buildFeatures { compose = true }

    if (signingFile.exists()) {
        val keys = Properties().apply { signingFile.inputStream().use { load(it) } }
        signingConfigs.create("fixed") {
            storeFile = signingFile.resolveSibling(File(keys.getProperty("storeFile")).name)  // beside the properties
            keyAlias = keys.getProperty("keyAlias")
            storePassword = keys.getProperty("password")
            keyPassword = keys.getProperty("password")
        }
        buildTypes.getByName("release") { signingConfig = signingConfigs.getByName("fixed") }
    }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2026.06.01"))  // newer needs compileSdk 37
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.13.1")
}

chaquopy {
    defaultConfig {
        version = "3.12"
        buildPython("py", "-3.12")
        pip {
            options("--find-links", "../wheels")  // gamdl for Android, made by native/gamdl/build_gamdl.sh
            install("-r", "../requirements-android.txt")
        }
    }
}

val requireOrpheus by tasks.registering {
    val zip = file("src/main/assets/orpheus.zip")
    doLast { check(zip.exists()) { "Run tools/fetch_orpheus.py first" } }
}
tasks.named("preBuild") { dependsOn(requireOrpheus) }
