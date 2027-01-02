<#
.SYNOPSIS
  Builds the OpenLion MSI: the self-contained app, its own Python with osmium, and the engine.

.DESCRIPTION
  Needs: .NET 10 SDK, the WiX 6 tool (dotnet tool install -g wix --version 6.0.2;
  wix extension add -g WixToolset.UI.wixext/6.0.2), and any Python 3 with pip (only used to
  download the osmium wheel for Python 3.12 / win_amd64).

  Output: dist\OpenLion-<Version>.msi. The staged files are in dist\stage.

.EXAMPLE
  pwsh packaging\build-release.ps1 -Version 1.0.0
#>
param(
    [Parameter(Mandatory)] [string]$Version,
    [string]$BuildPython = "python",
    [string]$Out = (Join-Path $PSScriptRoot "..\dist")
)
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true

# The same Python build as the Mac app's (build-mac.sh). python.org stopped making Windows downloads of
# 3.12 at 3.12.10, so it never gets the security fixes made since.
$PyVersion = "3.12.16"
$PyBuild = "20261124"
# From the release's SHA256SUMS.
$PySha256 = "8152FF5B6C6C044DDBBAA3531DDA59CB9CE5BD6CB670D4C9AC2E3AB91AFA8778"
$Osmium = "4.3.2"
$Requirements = Join-Path $PSScriptRoot "engine-requirements.txt"   # versions + SHA-256 of every wheel

$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
New-Item -ItemType Directory -Force $Out | Out-Null
$Out = (Resolve-Path $Out).Path
$stage = Join-Path $Out "stage"
$cache = Join-Path $Out "cache"
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
New-Item -ItemType Directory -Force $stage, $cache | Out-Null

Write-Host "== App ($Version)"
dotnet publish (Join-Path $repo "app\src\OpenLion\OpenLion.csproj") -c Release -r win-x64 --self-contained `
    -p:Version=$Version -p:DebugType=none -o $stage -nologo -v q

Write-Host "== Python $PyVersion ($PyBuild, python-build-standalone)"
$pyFile = "cpython-$PyVersion+$PyBuild-x86_64-pc-windows-msvc-install_only.tar.gz"
$archive = Join-Path $cache $pyFile
if (-not (Test-Path $archive)) {
    # Checked under another name first, so a broken download is never taken for the real file.
    $part = "$archive.part"
    Invoke-WebRequest ("https://github.com/astral-sh/python-build-standalone/releases/download/$PyBuild/" +
        $pyFile.Replace("+", "%2B")) -OutFile $part
    if ((Get-FileHash $part -Algorithm SHA256).Hash -ne $PySha256) { throw "Python download has the wrong SHA-256: $part" }
    Move-Item $part $archive
}
if ((Get-FileHash $archive -Algorithm SHA256).Hash -ne $PySha256) { throw "Python download has the wrong SHA-256: $archive" }
$runtime = Join-Path $stage "runtime"
New-Item -ItemType Directory -Force $runtime | Out-Null
& "$env:SystemRoot\System32\tar.exe" -xzf $archive -C $runtime       # -> runtime\python\python.exe
$py = Join-Path $runtime "python"
# Debug symbols and what's only for building Python extensions or windows: over half the size.
Get-ChildItem $py -Recurse -Filter *.pdb | Remove-Item -Force
Remove-Item -Recurse -Force (Join-Path $py "include"), (Join-Path $py "libs"), (Join-Path $py "tcl"), (Join-Path $py "Scripts")
# The ._pth file fixes sys.path (PYTHONPATH and the current folder are ignored): stdlib,
# site-packages, and the engine folder two levels up.
Set-Content (Join-Path $py "python312._pth") -Encoding ascii -Value @(
    "Lib", "DLLs", ".", "Lib\site-packages", "..\..\engine", "import site")

Write-Host "== osmium $Osmium"
$site = Join-Path $py "Lib\site-packages"
& $BuildPython -m pip install --disable-pip-version-check --quiet --no-compile --target $site `
    --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp `
    --require-hashes -r $Requirements
# pip's command-line launchers point at the build machine's Python; the app doesn't use them.
Remove-Item -Recurse -Force (Join-Path $site "bin") -ErrorAction SilentlyContinue

Write-Host "== Engine"
$engine = Join-Path $stage "engine"
New-Item -ItemType Directory -Force "$engine\openlion", "$engine\tests", "$engine\docs\reference" | Out-Null
Copy-Item (Join-Path $repo "openlion\*.py") "$engine\openlion"
Copy-Item (Join-Path $repo "tests\*.py") "$engine\tests"
Copy-Item (Join-Path $repo "docs\reference\manifest_sha256.tsv") "$engine\docs\reference"
Copy-Item (Join-Path $repo "LICENSE") (Join-Path $stage "LICENSE.txt")
# The engine's release: its OSM read cache is keyed on it, so another version never loads it
# (make_card.engine_release). Version + commit, so two builds of one version differ too.
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "Not a version: '$Version'" }
$commit = try { (git -C $repo rev-parse --short=12 HEAD).Trim() } catch { "" }
$release = if ($commit -match '^[0-9a-f]+$') { "$Version+$commit" } else { $Version }
Set-Content (Join-Path $engine "openlion\_release.py") -Encoding ascii -Value "RELEASE = `"$release`""

Write-Host "== Smoke test of the bundled engine"
Push-Location $env:TEMP
try {
    & (Join-Path $py "python.exe") -X utf8 -c "import sys, ssl, osmium, sqlite3, zlib, openlion.make_card, openlion.make_disc, openlion.compat; import importlib.metadata as m; v = sys.version.split()[0]; assert v == '$PyVersion', v; r = openlion.make_card.engine_release(); assert r, 'engine release not stamped'; print('engine', r, 'ok, Python', v, 'osmium', m.version('osmium'), osmium.__file__)"
} finally { Pop-Location }

Write-Host "== MSI"
$msi = Join-Path $Out "OpenLion-$Version.msi"
Push-Location $PSScriptRoot
try {
    wix build OpenLion.wxs -arch x64 -ext WixToolset.UI.wixext -d "Version=$Version" -bindpath "stage=$stage" -o $msi
} finally { Pop-Location }
Remove-Item (Join-Path $Out "OpenLion-$Version.wixpdb") -ErrorAction SilentlyContinue

$hash = (Get-FileHash $msi -Algorithm SHA256).Hash.ToLower()
Set-Content "$msi.sha256" -Encoding ascii -Value "$hash  OpenLion-$Version.msi"
Write-Host ("Built {0} ({1:N0} MB), SHA-256 {2}" -f $msi, ((Get-Item $msi).Length / 1MB), $hash)
