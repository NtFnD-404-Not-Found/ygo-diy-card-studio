# One-shot release build: PyInstaller -> merge into dist\ygo-backend -> Inno Setup installer
# NOTE: keep this file ASCII-only. Windows PowerShell 5.1 reads .ps1 as ANSI unless it has a BOM,
# and Chinese characters then break string parsing (learned the hard way).
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build_release.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { throw "python not found: $py" }

# Both installer scripts carry their own MyAppVersion define; a stale one ships
# a setup named 3.3.8 next to an update named 3.3.7 (happened once). Fail fast.
function Get-IssVersion($path) {
    $m = Select-String -Path $path -Pattern '#define\s+MyAppVersion\s+"([^"]+)"' | Select-Object -First 1
    if (-not $m) { throw "MyAppVersion not found in $path" }
    return $m.Matches[0].Groups[1].Value
}
$vFull = Get-IssVersion (Join-Path $root 'installer.iss')
$vUpd = Get-IssVersion (Join-Path $root 'installer_update.iss')
if ($vFull -ne $vUpd) { throw "version mismatch: installer.iss=$vFull installer_update.iss=$vUpd" }
Write-Host "[0/6] version $vFull"

Write-Host "[1/5] PyInstaller build (~1 min) ..."
# do not wipe dist_release: --noconfirm overwrites existing output itself
& $py -m PyInstaller ygo-backend.spec --noconfirm --clean --distpath dist_release --workpath build_release
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed, see out\build_release.log" }

Write-Host "[2/5] Merge into dist\ygo-backend (keep models/refs/cards.cdb/ygo_cards_standard.db) ..."
robocopy dist_release\ygo-backend\_internal dist\ygo-backend\_internal /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
Copy-Item dist_release\ygo-backend\ygo-backend.exe dist\ygo-backend\ -Force
Copy-Item packaging\start.bat dist\ygo-backend\start.bat -Force
# names.json: config.ROOT in the frozen app is the exe directory, so copy it there too,
# otherwise the card-name alias expansion of /api/normalize silently does nothing.
Copy-Item names.json dist\ygo-backend\names.json -Force
# 520.cdb: only the card-name/id table is read (luaforge._card_code) so DIY card names
# such as "Ailisi de fengkuang guodu" can resolve to a card id. Its card text is never read.
New-Item -ItemType Directory dist\ygo-backend\ypk520 -Force | Out-Null
Copy-Item ypk520\520.cdb dist\ygo-backend\ypk520\520.cdb -Force
# docs/: the in-app "使用指南" reads docs\user_guide.md at runtime through /api/guide.
# Keep the folder next to the exe so the guide can be edited without rebuilding the exe.
New-Item -ItemType Directory dist\ygo-backend\docs -Force | Out-Null
Copy-Item docs\* dist\ygo-backend\docs -Force
# eff_nw.gguf: the LoRA adapter (NW-trained, official OCG simplified Chinese corpus)
# converted to GGUF (35MB). It lets the app predict effect headers with llama.cpp only -
# no torch/transformers needed.
if (Test-Path models\eff_nw.gguf) {
    New-Item -ItemType Directory dist\ygo-backend\models -Force | Out-Null
    Copy-Item models\eff_nw.gguf dist\ygo-backend\models\eff_nw.gguf -Force
    Remove-Item dist\ygo-backend\models\eff_v4b.gguf, dist\ygo-backend\models\eff_v7.gguf -Force -ErrorAction SilentlyContinue
    Write-Host "      lora adapter: models\eff_nw.gguf"
} else {
    Write-Host "      WARNING: models\eff_nw.gguf missing - release will fall back to rules-only"
}
Remove-Item dist\ygo-backend\run.log, dist\ygo-backend\run.err.log -Force -ErrorAction SilentlyContinue

$internal = (Get-ChildItem dist\ygo-backend\_internal -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
$exe = (Get-Item dist\ygo-backend\ygo-backend.exe).Length / 1MB
Write-Host ("      backend = exe {0:N1} MB + _internal {1:N1} MB" -f $exe, $internal)
if ($internal -gt 400) { throw "_internal > 400MB, torch probably leaked in again - check excludes in ygo-backend.spec" }

Write-Host "[3/5] Smoke checks ..."
& $py -c "import luaforge,lua_sandbox,fields,fieldmap; print('      modules OK')"
# Run unittest through cmd.exe: python writes the expected [字数] warning to stderr, and with
# PowerShell's own redirection that becomes a NativeCommandError (and a non-zero script exit)
# even when all tests pass. cmd /c keeps the real exit code.
& cmd /c "`"$py`" -m unittest discover -s tests > out\_release_tests.log 2>&1"
$testExit = $LASTEXITCODE
Get-Content out\_release_tests.log -Tail 3
if ($testExit -ne 0) { throw "unit tests failed (exit $testExit), see out\_release_tests.log" }

Write-Host "[4/6] Inno Setup installer (1.1GB model, takes a few minutes) ..."
$iscc = Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'
if (-not (Test-Path $iscc)) { $iscc = 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe' }
if (-not (Test-Path $iscc)) { throw "ISCC.exe not found, please install Inno Setup 6" }
if (-not (Test-Path dist\installer)) { New-Item -ItemType Directory dist\installer | Out-Null }
& $iscc installer.iss
if ($LASTEXITCODE -ne 0) { throw "ISCC failed" }

# Update package: program only (exe + _internal + docs), same AppId so it upgrades
# an existing install in place and keeps models/refs/cards.cdb. ~45MB instead of 1.1GB.
Write-Host "[5/6] Inno update package (~45MB) ..."
& $iscc installer_update.iss
if ($LASTEXITCODE -ne 0) { throw "ISCC update package failed" }

Write-Host "[6/6] Done:"
Get-ChildItem dist\installer\*.exe | Sort-Object LastWriteTime -Descending |
    Select-Object -First 3 | ForEach-Object { Write-Host ("      {0}  {1:N1} MB" -f $_.FullName, ($_.Length / 1MB)) }

# Make the script's own exit code unambiguous: $LASTEXITCODE is still robocopy's (1 = one or more
# files copied, which is success), so an implicit exit would look like a failure to callers.
exit 0
