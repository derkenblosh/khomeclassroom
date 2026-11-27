import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val localProps = Properties()
val localFile = rootProject.file("local.properties")
if (localFile.exists()) {
    localFile.inputStream().use { localProps.load(it) }
}

fun prop(key: String, default: String): String {
    val v = localProps.getProperty(key) ?: default
    return v.replace("\\", "\\\\").replace("\"", "\\\"")
}

android {
    namespace = "org.khome.classroom.watch"
    compileSdk = 35

    defaultConfig {
        applicationId = "org.khome.classroom.watch"
        minSdk = 30
        targetSdk = 34
        versionCode = 22
        versionName = "0.9.4"
        // Play / public builds: leave empty so first-run setup collects host + token.
        // Private sideload: set watch.host / watch.token in local.properties (see build-apk.sh).
        buildConfigField("String", "REPORT_HOST", "\"${prop("watch.host", "")}\"")
        buildConfigField("String", "WATCH_TOKEN", "\"${prop("watch.token", "")}\"")
        buildConfigField("String", "WATCH_DEVICE", "\"${prop("watch.device", "Classroom-Watch")}\"")
        ndk {
            abiFilters += "armeabi-v7a"
        }
    }

    signingConfigs {
        getByName("debug") {
            storeFile = rootProject.file("debug.keystore")
            storePassword = "android"
            keyAlias = "androiddebugkey"
            keyPassword = "android"
        }
        // Optional Play upload key: copy play-release.keystore + set play.* in local.properties
        val playStore = rootProject.file("play-release.keystore")
        if (playStore.exists()) {
            create("release") {
                storeFile = playStore
                storePassword = prop("play.storePassword", "")
                keyAlias = prop("play.keyAlias", "upload")
                keyPassword = prop("play.keyPassword", "")
            }
        }
    }

    buildTypes {
        debug {
            signingConfig = signingConfigs.getByName("debug")
        }
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
            if (signingConfigs.findByName("release") != null) {
                signingConfig = signingConfigs.getByName("release")
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures {
        buildConfig = true
        viewBinding = true
    }
    packaging {
        jniLibs {
            useLegacyPackaging = true
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.wear:wear:1.3.0")
    implementation("androidx.constraintlayout:constraintlayout:2.2.0")
    implementation("androidx.work:work-runtime-ktx:2.10.0")
    implementation("com.google.android.material:material:1.12.0")
    // Same Gecko engine WebLibre ships; ABI-specific so Pixel Watch stays 32-bit.
    implementation("org.mozilla.geckoview:geckoview-armeabi-v7a:140.0.20250707120347")
}
