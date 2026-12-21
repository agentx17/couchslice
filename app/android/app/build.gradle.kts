import java.util.Properties

plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// Release key lives outside git in tools/keys/ (see tools/build_release.ps1).
// Override the location with -PphonePrintKeyProps=<path to key.properties>.
val keyPropsFile: File = (findProperty("phonePrintKeyProps") as String?)?.let { file(it) }
    ?: rootProject.file("../../tools/keys/key.properties")
val keyProps = Properties().apply {
    if (keyPropsFile.isFile) keyPropsFile.inputStream().use { load(it) }
}

android {
    namespace = "com.tielgen.phoneprint"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        // TODO: Specify your own unique Application ID (https://developer.android.com/studio/build/application-id.html).
        applicationId = "com.tielgen.phoneprint"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = 26
        targetSdk = flutter.targetSdkVersion
        // Uses the version code from pubspec.yaml. When using split APKs, 1000 * ABI_VERSION
        // is added automatically by Flutter. (https://developer.android.com/studio/build/configure-apk-splits#configure-APK-versions)
        // You can force using the value of versionCode by specifying the `-P force-version-code-ignoring-abi=true`
        // flag during build.
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        create("release") {
            if (keyPropsFile.isFile) {
                storeFile = keyPropsFile.parentFile.resolve(keyProps.getProperty("storeFile"))
                storePassword = keyProps.getProperty("storePassword")
                keyAlias = keyProps.getProperty("keyAlias")
                keyPassword = keyProps.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.getByName("release")
        }
    }
}

// Fail clearly instead of producing an unsigned or debug-signed release.
gradle.taskGraph.whenReady {
    val wantsRelease = allTasks.any { it.project == project && it.name.contains("Release") }
    if (wantsRelease && !keyPropsFile.isFile) {
        throw GradleException(
            "Release signing key not found: ${keyPropsFile.absolutePath}\n" +
                "Restore tools/keys/ from your backup (key.properties + phoneprint-release.jks). " +
                "Creating a new key means phones must uninstall the old app first."
        )
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}
