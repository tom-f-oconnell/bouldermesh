import java.util.Properties

plugins {
    id("com.android.application")
    kotlin("android")
}

// The app that flies approved plans on a DJI Mini 2. Its own module and its own app (sh.boulderme.flyer), so that
// DJI's SDK (60 MB, packed, with its own permissions) never gets into the main app.
//
// DJI's app key, which is bound to the package name sh.boulderme.flyer (flyer/README.md says how to get one): from
// app/local.properties' dji.key, or the environment's BM_DJI_KEY. Never committed. With none the build still works,
// and the app opens to say what to do instead of loading DJI's SDK.
val djiKey: String = (rootProject.file("local.properties").takeIf { it.isFile }
    ?.let { f -> Properties().apply { f.inputStream().use { load(it) } }.getProperty("dji.key") }
    ?: System.getenv("BM_DJI_KEY") ?: "").trim()

// signed with the apps' one key where it's given, so that each build installs over the last (android/build.gradle.kts)
val signingKeystore = System.getenv("BM_SIGNING_KEYSTORE")?.takeIf { it.isNotBlank() && file(it).isFile }
val signingPassword = System.getenv("BM_SIGNING_PASSWORD")?.takeIf { it.isNotBlank() }
    ?: System.getenv("BM_SIGNING_PASSWORD_FILE")?.let { file(it).takeIf { f -> f.isFile }?.readText()?.trim() }

android {
    namespace = "sh.boulderme.flyer"
    compileSdk = 35
    defaultConfig {
        applicationId = "sh.boulderme.flyer"
        minSdk = 26             // DJI's SDK itself asks for 21
        // DJI's SDK 4.18 was built for 33 and is no longer developed: 34 and up change what its services and
        // receivers must declare. The app isn't for Play, where a target this old wouldn't be let in.
        targetSdk = 33
        versionCode = System.getenv("BM_VERSION_CODE")?.toIntOrNull() ?: 1
        versionName = "0.1.0"
        manifestPlaceholders["djiKey"] = djiKey
        buildConfigField("boolean", "DJI_KEY_SET", "${djiKey.isNotEmpty()}")
        ndk { abiFilters += listOf("arm64-v8a", "armeabi-v7a") }    // DJI's x86 libraries left out: no emulator has a drone
    }
    signingConfigs {
        if (signingKeystore != null && signingPassword != null) create("shared") {
            storeFile = file(signingKeystore); storePassword = signingPassword
            keyAlias = "bouldermesh"; keyPassword = signingPassword
        }
    }
    buildTypes.getByName("debug") { signingConfigs.findByName("shared")?.let { signingConfig = it } }
    buildTypes { release { isMinifyEnabled = false } }      // DJI's packed classes don't survive shrinking without its rules
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { buildConfig = true }
    sourceSets["main"].java.srcDirs("src/main/kotlin")
    sourceSets["test"].java.srcDirs("src/test/kotlin")
    packaging {
        jniLibs {
            useLegacyPackaging = true       // DJI's packed libraries are loaded from files, so they're unpacked at install
            // DJI: these mustn't be stripped (its integration guide's doNotStrip list)
            keepDebugSymbols += listOf("libdjivideo.so", "libSDKRelativeJNI.so", "libFlyForbid.so", "libduml_vision_bokeh.so", "libyuv2.so",
                "libGroudStation.so", "libFRCorkscrew.so", "libUpgradeVerify.so", "libFR.so", "libDJIFlySafeCore.so", "libdjifs_jni.so",
                "libsfjni.so", "libDJICommonJNI.so", "libDJICSDKCommon.so", "libDJIUpgradeCore.so", "libDJIUpgradeJNI.so").map { "*/*/$it" }
        }
        resources { excludes += listOf("META-INF/rxjava.properties", "META-INF/*.kotlin_module", "META-INF/DEPENDENCIES", "META-INF/LICENSE*", "META-INF/NOTICE*") }
    }
}

dependencies {
    implementation(project(":shared"))
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.7.3")
    implementation("com.dji:dji-sdk:4.18") {
        exclude(module = "library-anti-distortion")     // as DJI's own sample app leaves out
    }
    compileOnly("com.dji:dji-sdk-provided:4.18")        // "its provided part": the classes to compile against, which the SDK unpacks on the phone
    // what DJI's own screens are laid out with, which its pom doesn't say
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.constraintlayout:constraintlayout:2.2.0")
    implementation("androidx.documentfile:documentfile:1.0.1")      // named by its classes
    implementation("com.microsoft.onnxruntime:onnxruntime-android:1.22.0")    // finds the climber (People.kt; MIT)
    testImplementation(kotlin("test"))
    testImplementation("junit:junit:4.13.2")
}
