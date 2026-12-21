# Dot-source before building:  . .\tools\env.ps1
# Changes this PowerShell process only. Every SDK, cache and setting stays under tools\.
# Use a separate shell for git commit/push: this one hides your user profile.
$tools = $PSScriptRoot
$userHome = "$tools\home"

$env:JAVA_HOME = "$tools\jdk17\jdk-17.0.21.1+2"
$env:ANDROID_HOME = "$tools\android-sdk"
$env:ANDROID_SDK_ROOT = "$tools\android-sdk"
$env:ANDROID_USER_HOME = "$userHome\.android"
$env:GRADLE_USER_HOME = "$tools\gradle"
$env:PUB_CACHE = "$tools\pub-cache"

# Flutter, Dart, Gradle and Java otherwise write settings into the user profile.
$env:USERPROFILE = $userHome
$env:HOME = $userHome
$env:APPDATA = "$userHome\AppData\Roaming"
$env:LOCALAPPDATA = "$userHome\AppData\Local"
$env:TEMP = "$tools\tmp"
$env:TMP = "$tools\tmp"
$env:JAVA_TOOL_OPTIONS = "`"-Duser.home=$userHome`" `"-Djava.io.tmpdir=$tools\tmp`""

$env:FLUTTER_SUPPRESS_ANALYTICS = "true"
$env:DART_SUPPRESS_ANALYTICS = "true"

foreach ($d in $env:APPDATA, $env:LOCALAPPDATA, $env:ANDROID_USER_HOME, $env:TEMP) {
    New-Item -ItemType Directory -Force $d | Out-Null
}

$env:PATH = "$tools\flutter-sdk\flutter\bin;$env:JAVA_HOME\bin;$tools\android-sdk\platform-tools;$env:PATH"
