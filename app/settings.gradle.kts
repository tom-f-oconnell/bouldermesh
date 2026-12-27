pluginManagement {
    repositories { google(); mavenCentral(); gradlePluginPortal() }
}
dependencyResolutionManagement {
    repositories { google(); mavenCentral() }
}
rootProject.name = "bouldermesh-app"
include(":shared", ":ios")
// the Android app only where there's an Android SDK to build it with: a Mac building the iPhone app needn't have one
if (System.getenv("ANDROID_HOME") != null || System.getenv("ANDROID_SDK_ROOT") != null || file("local.properties").exists()) {
    include(":android")
    // the app that flies a DJI drone (flyer/README.md), apart so that DJI's SDK stays out of the main app. Nothing of
    // :android's depends on it; BM_FLYER=0 leaves it out altogether (a build that mustn't even look at it).
    if (System.getenv("BM_FLYER") != "0") include(":flyer")
}
