# Builds MangaDS.3dsx and MangaDS.cia using local MSYS2 devkitARM if available, otherwise Docker.
param(
    [string]$Lang = $env:MANGADS_LANG,
    [string]$StorePassword = $env:MANGADS_STORE_PASSWORD,
    [string]$StoreUrl = $env:MANGADS_STORE_URL,
    [string]$ExtraPin = $env:MANGADS_EXTRA_PIN,
    [string]$UsePwTxt = $env:MANGADS_USE_PW_TXT
)
$root = Split-Path $PSScriptRoot
$lang = if ($Lang) { $Lang.Trim().ToLowerInvariant() } else { "it" }
if ($lang -notin @("it", "en", "fr")) { $lang = "it" }

function Find-PythonRunner {
    if ($env:LOCALAPPDATA) {
        $py312 = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
        if (Test-Path $py312) { return @{ Bin = $py312; Args = @() } }
    }
    if (Get-Command py -ErrorAction SilentlyContinue) {
        return @{ Bin = "py"; Args = @("-3") }
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        return @{ Bin = "python"; Args = @() }
    }
    return $null
}

# Fallback automatico da pw.txt (repo root o store_server/) tramite store_common.read_pw_txt
if ($UsePwTxt -ne "0") {
    $pyRunner = Find-PythonRunner
    if ($pyRunner) {
        $storeDir = Join-Path $root "store_server"
        $pyCode = "import json, sys; sys.path.insert(0, sys.argv[1]); import store_common; print(json.dumps(store_common.read_pw_txt()))"
        $pwJson = & $pyRunner.Bin @($pyRunner.Args) -c $pyCode $storeDir 2>$null
        if ($LASTEXITCODE -eq 0 -and $pwJson) {
            try {
                $pwInfo = $pwJson | ConvertFrom-Json
                if (-not $StorePassword -and $pwInfo.password) { $StorePassword = [string]$pwInfo.password }
                if (-not $ExtraPin -and $pwInfo.extra_pin) { $ExtraPin = [string]$pwInfo.extra_pin }
                if (-not $StoreUrl -and $pwInfo.url) { $StoreUrl = [string]$pwInfo.url }
            } catch {
                Write-Warning "[BUILD] Impossibile interpretare output JSON da store_common.read_pw_txt."
            }
        }
    } else {
        Write-Warning "[BUILD] Python non trovato: lettura automatica di pw.txt saltata."
    }
}

$pwHex = ""
if ($StorePassword) {
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($StorePassword)
    $pwHex = ([System.BitConverter]::ToString($bytes)).Replace("-", "").ToLowerInvariant()
}
$urlHex = ""
if ($StoreUrl -and $StoreUrl.Trim()) {
    $ubytes = [System.Text.Encoding]::UTF8.GetBytes($StoreUrl.Trim())
    $urlHex = ([System.BitConverter]::ToString($ubytes)).Replace("-", "").ToLowerInvariant()
}
$pinHex = ""
$pinClean = if ($ExtraPin) { $ExtraPin.Trim() } else { "" }
if ($pinClean -match '^\d{6}$') {
    $pbytes = [System.Text.Encoding]::UTF8.GetBytes($pinClean)
    $pinHex = ([System.BitConverter]::ToString($pbytes)).Replace("-", "").ToLowerInvariant()
}

$commonBuildSh = @'
set -e
mkdir -p build release
PREV_LANG=$(cat build/.build_lang 2>/dev/null || true)
if [ "$PREV_LANG" != "$MANGADS_LANG" ]; then
    rm -f build/*.o build/*.d release/MangaDS.elf release/MangaDS.3dsx release/MangaDS.cia
fi
printf "%s" "$MANGADS_LANG" > build/.build_lang
PREV_PW=$(cat build/.build_pw 2>/dev/null || true)
PREV_URL=$(cat build/.build_url 2>/dev/null || true)
PREV_PIN=$(cat build/.build_pin 2>/dev/null || true)
if [ "$PREV_PW" != "$MANGADS_STORE_PW_HEX" ] || [ "$PREV_URL" != "$MANGADS_STORE_URL_HEX" ] || [ "$PREV_PIN" != "$MANGADS_EXTRA_PIN_HEX" ]; then
    rm -f build/store_proto.o build/store_proto.d build/store_screen.o build/store_screen.d build/home_screen.o build/home_screen.d release/MangaDS.elf release/MangaDS.3dsx release/MangaDS.cia
fi
printf "%s" "$MANGADS_STORE_PW_HEX" > build/.build_pw
printf "%s" "$MANGADS_STORE_URL_HEX" > build/.build_url
printf "%s" "$MANGADS_EXTRA_PIN_HEX" > build/.build_pin
make -j4 MANGADS_LANG="$MANGADS_LANG" MANGADS_STORE_PW_HEX="$MANGADS_STORE_PW_HEX" MANGADS_STORE_URL_HEX="$MANGADS_STORE_URL_HEX" MANGADS_EXTRA_PIN_HEX="$MANGADS_EXTRA_PIN_HEX"
bash tools/make_cia.sh
'@

function Write-BuildScriptFile {
    param([string]$ScriptText)
    $tmpSh = Join-Path ([IO.Path]::GetTempPath()) ("mangads_build_" + [Guid]::NewGuid().ToString("N") + ".sh")
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [IO.File]::WriteAllText($tmpSh, $ScriptText.Replace("`r`n", "`n"), $utf8NoBom)
    return $tmpSh
}

$msysBash = "C:\msys64\usr\bin\bash.exe"
$devkitGxx = "C:\msys64\opt\devkitpro\devkitARM\bin\arm-none-eabi-g++.exe"

if ((Test-Path $msysBash) -and (Test-Path $devkitGxx)) {
    $drive = $root.Substring(0, 1).ToLowerInvariant()
    $rest = $root.Substring(2).Replace('\', '/')
    $msysRoot = "/$drive$rest"
    $msysHeader = @"
export DEVKITPRO="/opt/devkitpro"
export DEVKITARM="/opt/devkitpro/devkitARM"
export PATH="/opt/devkitpro/devkitARM/bin:/opt/devkitpro/tools/bin:/usr/local/bin:/usr/bin:/bin"
export MANGADS_LANG="$lang"
export MANGADS_STORE_PW_HEX="$pwHex"
export MANGADS_STORE_URL_HEX="$urlHex"
export MANGADS_EXTRA_PIN_HEX="$pinHex"
cd "$msysRoot"
"@
    Write-Output "[BUILD] Compilazione locale via MSYS2 devkitARM (MANGADS_LANG=$lang)..."
    $tmpSh = Write-BuildScriptFile ($msysHeader + "`n" + $commonBuildSh)
    $rc = 1
    try {
        & $msysBash $tmpSh
        $rc = $LASTEXITCODE
    } finally {
        Remove-Item -Force -ErrorAction SilentlyContinue $tmpSh
    }
    exit $rc
}

if (Get-Command docker -ErrorAction SilentlyContinue) {
    Write-Output "[BUILD] Compilazione via Docker devkitARM (MANGADS_LANG=$lang)..."
    docker build -q -t mangads-build $PSScriptRoot
    if (-not $? -or $LASTEXITCODE -ne 0) { exit 1 }
    $tmpSh = Write-BuildScriptFile $commonBuildSh
    $rc = 1
    try {
        docker run --rm `
            -e "MANGADS_LANG=$lang" `
            -e "MANGADS_STORE_PW_HEX=$pwHex" `
            -e "MANGADS_STORE_URL_HEX=$urlHex" `
            -e "MANGADS_EXTRA_PIN_HEX=$pinHex" `
            -v "${root}:/work" `
            -v "${tmpSh}:/tmp/mangads_build.sh:ro" `
            -w /work `
            mangads-build bash /tmp/mangads_build.sh
        $rc = $LASTEXITCODE
    } finally {
        Remove-Item -Force -ErrorAction SilentlyContinue $tmpSh
    }
    exit $rc
}

Write-Error "[BUILD] Nessun toolchain trovato: installa MSYS2 devkitARM (C:\msys64\opt\devkitpro\devkitARM) oppure Docker Desktop."
exit 1
