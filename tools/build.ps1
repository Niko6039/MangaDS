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

# Fallback automatico da pw.txt (repo root o store_server/) solo se abilitato (MANGADS_USE_PW_TXT != "0")
if ($UsePwTxt -ne "0") {
foreach ($pwFile in @((Join-Path $root "pw.txt"), (Join-Path $root "store_server\pw.txt"))) {
    if (Test-Path $pwFile) {
        $rawLines = Get-Content -Path $pwFile -Encoding UTF8 -ErrorAction SilentlyContinue
        $posPw = $null; $posPin = $null; $posUrl = $null
        foreach ($rline in $rawLines) {
            $ln = ([string]$rline).Trim().TrimStart([char]0xFEFF)
            if (-not $ln -or $ln.StartsWith("#") -or $ln.StartsWith(";")) { continue }
            if ($ln -match '^(?i)(pw|password|store_password|pin|extra_pin|url|server)\s*[=:]\s*(.+)$') {
                $k = $Matches[1].ToLowerInvariant()
                $v = $Matches[2].Trim()
                if ($k -in @("pw", "password", "store_password") -and $v) { $posPw = $v }
                elseif ($k -in @("pin", "extra_pin") -and $v -match '^\d{6}$') { $posPin = $v }
                elseif ($k -in @("url", "server") -and $v -like "*://*") { $posUrl = $v }
            } elseif ($ln -match '^(?i)https?://') {
                if (-not $posUrl) { $posUrl = $ln }
            } elseif ($null -eq $posPw) {
                $posPw = $ln
            } elseif ($ln -match '^\d{6}$' -and $null -eq $posPin) {
                $posPin = $ln
            }
        }
        if (-not $StorePassword -and $posPw) { $StorePassword = $posPw }
        if (-not $ExtraPin -and $posPin) { $ExtraPin = $posPin }
        if (-not $StoreUrl -and $posUrl) { $StoreUrl = $posUrl }
        if ($posPw -or $posPin -or $posUrl) { break }
    }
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

$msysBash = "C:\msys64\usr\bin\bash.exe"
$devkitGxx = "C:\msys64\opt\devkitpro\devkitARM\bin\arm-none-eabi-g++.exe"

if ((Test-Path $msysBash) -and (Test-Path $devkitGxx)) {
    $drive = $root.Substring(0, 1).ToLowerInvariant()
    $rest = $root.Substring(2).Replace('\', '/')
    $msysRoot = "/$drive$rest"
    $script = @"
set -e
export DEVKITPRO="/opt/devkitpro"
export DEVKITARM="/opt/devkitpro/devkitARM"
export PATH="/opt/devkitpro/devkitARM/bin:/opt/devkitpro/tools/bin:/usr/local/bin:/usr/bin:/bin"
cd "$msysRoot"
mkdir -p build release
PREV_LANG=`$(cat build/.build_lang 2>/dev/null || true)
if [ "`$PREV_LANG" != "$lang" ]; then
    rm -f build/*.o build/*.d release/MangaDS.elf release/MangaDS.3dsx release/MangaDS.cia
fi
printf "%s" "$lang" > build/.build_lang
PREV_PW=`$(cat build/.build_pw 2>/dev/null || true)
PREV_URL=`$(cat build/.build_url 2>/dev/null || true)
PREV_PIN=`$(cat build/.build_pin 2>/dev/null || true)
if [ "`$PREV_PW" != "$pwHex" ] || [ "`$PREV_URL" != "$urlHex" ] || [ "`$PREV_PIN" != "$pinHex" ]; then
    rm -f build/store_proto.o build/store_proto.d build/store_screen.o build/store_screen.d build/home_screen.o build/home_screen.d release/MangaDS.elf release/MangaDS.3dsx release/MangaDS.cia
fi
printf "%s" "$pwHex" > build/.build_pw
printf "%s" "$urlHex" > build/.build_url
printf "%s" "$pinHex" > build/.build_pin
make -j4 MANGADS_LANG="$lang" MANGADS_STORE_PW_HEX="$pwHex" MANGADS_STORE_URL_HEX="$urlHex" MANGADS_EXTRA_PIN_HEX="$pinHex"
/usr/bin/bash tools/make_cia.sh
"@
    $tmpSh = Join-Path ([IO.Path]::GetTempPath()) ("mangads_build_" + [Guid]::NewGuid().ToString("N") + ".sh")
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [IO.File]::WriteAllText($tmpSh, $script.Replace("`r`n", "`n"), $utf8NoBom)
    Write-Output "[BUILD] Compilazione locale via MSYS2 devkitARM (MANGADS_LANG=$lang)..."
    try {
        & $msysBash $tmpSh
        exit $LASTEXITCODE
    } finally {
        Remove-Item -Force -ErrorAction SilentlyContinue $tmpSh
    }
}

if (Get-Command docker -ErrorAction SilentlyContinue) {
    Write-Output "[BUILD] Compilazione via Docker devkitARM (MANGADS_LANG=$lang)..."
    docker build -q -t mangads-build $PSScriptRoot
    if (-not $? -or $LASTEXITCODE -ne 0) { exit 1 }
    $dockerCmd = "mkdir -p build release && PREV_LANG=`$(cat build/.build_lang 2>/dev/null || true) && if [ `"`$PREV_LANG`" != `"$lang`" ]; then rm -f build/*.o build/*.d release/MangaDS.elf release/MangaDS.3dsx release/MangaDS.cia; fi && printf `"%s`" `"$lang`" > build/.build_lang && PREV_PW=`$(cat build/.build_pw 2>/dev/null || true) && PREV_URL=`$(cat build/.build_url 2>/dev/null || true) && PREV_PIN=`$(cat build/.build_pin 2>/dev/null || true) && if [ `"`$PREV_PW`" != `"$pwHex`" ] || [ `"`$PREV_URL`" != `"$urlHex`" ] || [ `"`$PREV_PIN`" != `"$pinHex`" ]; then rm -f build/store_proto.o build/store_proto.d build/store_screen.o build/store_screen.d build/home_screen.o build/home_screen.d release/MangaDS.elf release/MangaDS.3dsx release/MangaDS.cia; fi && printf `"%s`" `"$pwHex`" > build/.build_pw && printf `"%s`" `"$urlHex`" > build/.build_url && printf `"%s`" `"$pinHex`" > build/.build_pin && make -j4 MANGADS_LANG=$lang MANGADS_STORE_PW_HEX=$pwHex MANGADS_STORE_URL_HEX=$urlHex MANGADS_EXTRA_PIN_HEX=$pinHex && bash tools/make_cia.sh"
    docker run --rm -v "${root}:/work" -w /work mangads-build bash -c $dockerCmd
    if (-not $? -or $LASTEXITCODE -ne 0) { exit 1 }
    exit 0
}

Write-Error "[BUILD] Nessun toolchain trovato: installa MSYS2 devkitARM (C:\msys64\opt\devkitpro\devkitARM) oppure Docker Desktop."
exit 1
