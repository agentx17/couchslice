# Builds the signed Android release: dist\PhonePrint.apk
# Usage (PowerShell, from anywhere):  powershell -File C:\Development\phone-print\tools\build_release.ps1
# Needs tools\keys\key.properties + tools\keys\phoneprint-release.jks (back these up; see the R1 report).
# Runs in its own process, so env.ps1 does not leak into your shell.
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
if (-not (Test-Path "$PSScriptRoot\keys\key.properties")) {
    throw "Missing tools\keys\key.properties - restore tools\keys\ from backup before building a release."
}
. "$PSScriptRoot\env.ps1"

Push-Location "$root\app"
try {
    flutter build apk --release
    if ($LASTEXITCODE -ne 0) { throw "flutter build apk failed ($LASTEXITCODE)" }
    & .\android\gradlew.bat -p android --stop | Out-Null
} finally { Pop-Location }

$apk = "$root\app\build\app\outputs\flutter-apk\app-release.apk"
New-Item -ItemType Directory -Force "$root\dist" | Out-Null
Copy-Item $apk "$root\dist\PhonePrint.apk" -Force

$bt = Get-ChildItem "$env:ANDROID_HOME\build-tools" | Sort-Object Name | Select-Object -Last 1
& "$($bt.FullName)\apksigner.bat" verify --print-certs "$root\dist\PhonePrint.apk"
if ($LASTEXITCODE -ne 0) { throw "apksigner verify failed" }
Get-Item "$root\dist\PhonePrint.apk" | Select-Object FullName, Length
(Get-FileHash "$root\dist\PhonePrint.apk" -Algorithm SHA256).Hash
