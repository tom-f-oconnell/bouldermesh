import java.util.Properties

plugins {
    id("com.android.application")
    kotlin("android")
}

// The app that rides in the carrier (README.md). DJI's app key is bound to the package name, so it needs one of its own:
// app/local.properties' dji.carrier.key, or the environment's BM_DJI_CARRIER_KEY. Never committed.
val djiKey: String = (rootProject.file("local.properties").takeIf { it.isFile }
    ?.let { f -> Properties().apply { f.inputStream().use { load(it) } }.getProperty("dji.carrier.key") }
    ?: System.getenv("BM_DJI_CARRIER_KEY") ?: "").trim()

android {
    namespace = "sh.boulderme.carrier"
    compileSdk = 35
    defaultConfig {
        applicationId = "sh.boulderme.carrier"
        minSdk = 26
        targetSdk = 34
        versionCode = System.getenv("BM_VERSION_CODE")?.toIntOrNull() ?: 1
        versionName = "0.1.0"
        manifestPlaceholders["djiKey"] = djiKey
        buildConfigField("boolean", "DJI_KEY_SET", "${djiKey.isNotEmpty()}")
        ndk { abiFilters += "arm64-v8a" }       // all that DJI's SDK 5 has
    }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { buildConfig = true }
    sourceSets["main"].java.srcDirs("src/main/kotlin")
    packaging {
        jniLibs { useLegacyPackaging = true; pickFirsts += "**/libc++_shared.so"; keepDebugSymbols += "**/*.so" }     // DJI's are packed, and OpenCV has the C++ library too
        resources { excludes += listOf("META-INF/rxjava.properties", "META-INF/*.kotlin_module", "META-INF/DEPENDENCIES", "META-INF/LICENSE*", "META-INF/NOTICE*") }
    }
}

dependencies {
    implementation(project(":shared"))
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.7.3")
    implementation("com.dji:dji-sdk-v5-aircraft:5.21.0")
    compileOnly("com.dji:dji-sdk-v5-aircraft-provided:5.21.0")
    runtimeOnly("com.dji:dji-sdk-v5-networkImp:5.21.0")
    implementation("org.opencv:opencv:4.12.0")          // finds the marks on the tray (Apache 2.0)
}
