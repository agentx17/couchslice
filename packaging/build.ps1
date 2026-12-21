# Build dist\PhonePrintHelper\PhonePrintHelper.exe with PyInstaller.
# Uses (and installs build packages into) the project's .venv only.
# -DistPath builds somewhere else (for example while a copy in dist\ is running).
param([string]$DistPath)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
if (-not $DistPath) { $DistPath = Join-Path $Root "dist" }
$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { throw "No .venv: run 'py -3.11 -m venv .venv' in $Root first" }

# Exact versions from the lock file, then the project itself without resolving again.
& $Py -m pip install -r (Join-Path $PSScriptRoot "requirements-build.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install of requirements-build.txt failed" }
& $Py -m pip install --no-deps -e $Root
if ($LASTEXITCODE -ne 0) { throw "pip install of the project failed" }
& $Py -m pip check
if ($LASTEXITCODE -ne 0) { throw "pip check failed: requirements-build.txt is incomplete" }
# Licence texts of everything bundled, shipped next to the exe (see the spec).
& $Py (Join-Path $PSScriptRoot "gen_notices.py")
if ($LASTEXITCODE -ne 0) { throw "gen_notices.py failed" }
& $Py -m PyInstaller --noconfirm --clean `
    --distpath $DistPath `
    --workpath (Join-Path $Root "build\pyinstaller") `
    (Join-Path $PSScriptRoot "phone_print.spec")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

# Nothing derived from Bambu Studio's AGPL source may ship.
$Bad = Get-ChildItem -Recurse (Join-Path $DistPath "PhonePrintHelper") -Include `
    PrintConfig.cpp, Tab.cpp, catalog.json, config.toml -ErrorAction SilentlyContinue
if ($Bad) { throw "Build contains files that must not ship: $($Bad.FullName -join ', ')" }
Write-Host "Built $(Join-Path $DistPath 'PhonePrintHelper\PhonePrintHelper.exe')"
