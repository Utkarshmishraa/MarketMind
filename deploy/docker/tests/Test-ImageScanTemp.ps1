#Requires -Version 5.1
# T-2345: the weekly image scan deletes its own temp folder (where Docker Scout's indexer unpacks trivy-* folders), also
# when a scan fails, and the day-old trivy-* folders earlier runs left behind. Stubbed docker and wsl.exe (functions
# win over programs): no image is scanned for real.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-ImageScanTemp.ps1
$scan = Join-Path (Split-Path $PSScriptRoot -Parent) 'Scan-Images.ps1'
$work = Join-Path ([System.IO.Path]::GetTempPath()) "mm-t2345-$PID"
$fakeTemp = Join-Path $work 'temp'
$global:ScoutFails = $false
$global:ScoutTemps = New-Object System.Collections.Generic.List[string]
function wsl.exe { }   # no release gate running
function docker {
    $global:LASTEXITCODE = 0
    if ($args[0] -eq 'images') { return @('marketmind/web:prod|sha256:aaa', 'marketmind/ideas:prod|sha256:bbb') }
    if ($args[0] -eq 'scout') {
        # what scout does: unpack the image into a trivy-* folder under the temp folder it inherited, never removed
        $t = Join-Path $env:TEMP ('trivy-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
        New-Item -ItemType Directory -Force -Path $t | Out-Null
        Set-Content -LiteralPath (Join-Path $t 'layer.tar') -Value 'x'
        $global:ScoutTemps.Add($t)
        if ($global:ScoutFails) { $global:LASTEXITCODE = 1; return 'ERROR: index failed' }
        $i = [array]::IndexOf($args, '--output')
        if ($i -ge 0) { Set-Content -LiteralPath $args[$i + 1] -Value '{"vulnerabilities":[{"severity":"high"}]}' }
        return 'ok'
    }
}
$bad = 0
function Check([string]$name, [bool]$ok) { if (-not $ok) { $script:bad++ }; Write-Output ("{0} {1}" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $name) }
function Trivy { @(Get-ChildItem -LiteralPath $fakeTemp -Directory -Filter 'trivy-*' -ErrorAction SilentlyContinue | ForEach-Object Name) }

$savedTmp = $env:TMP; $savedTemp = $env:TEMP
try {
    foreach ($case in 'ok', 'fails') {
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
        New-Item -ItemType Directory -Force -Path $fakeTemp | Out-Null
        $old = New-Item -ItemType Directory -Force -Path (Join-Path $fakeTemp 'trivy-old1')
        $old.LastWriteTime = (Get-Date).AddDays(-3)
        New-Item -ItemType Directory -Force -Path (Join-Path $fakeTemp 'trivy-new1') | Out-Null
        $env:TMP = $fakeTemp; $env:TEMP = $fakeTemp
        $global:ScoutTemps.Clear(); $global:ScoutFails = ($case -eq 'fails')
        $out = @(& $scan -Force -OutRoot (Join-Path $work 'out') 2>&1 | ForEach-Object { "$_" })
        $code = $LASTEXITCODE
        Check "${case}: scout ran with its own temp folder" ($global:ScoutTemps.Count -ge 2 -and @($global:ScoutTemps | Where-Object { $_ -notlike "$fakeTemp*mm-image-scan-*" }).Count -eq 0)
        Check "${case}: every trivy folder the scan made is gone" (@($global:ScoutTemps | Where-Object { Test-Path -LiteralPath $_ }).Count -eq 0)
        Check "${case}: the scan's own folder is gone" (@(Get-ChildItem -LiteralPath $fakeTemp -Directory -Filter 'mm-image-scan-*').Count -eq 0)
        Check "${case}: a day-old trivy folder is removed, a newer one kept" (((Trivy) -join ',') -eq 'trivy-new1')
        Check "${case}: TMP and TEMP are restored" ($env:TMP -eq $fakeTemp -and $env:TEMP -eq $fakeTemp)
        Check "${case}: the run says what it removed" (($out -join "`n") -like '*temp: scan folder removed; 1 old trivy-* folder(s) removed, 1 newer one(s) kept*')
        if ($case -eq 'ok') { Check 'ok: exit 0 with the reports written' ($code -eq 0 -and (Test-Path (Join-Path $work 'out\scans.jsonl'))) }
        else { Check 'fails: exit 1 (SCAN FAILED)' ($code -eq 1 -and ($out -join "`n") -like '*SCAN FAILED for 2 image(s)*') }
    }
} finally {
    $env:TMP = $savedTmp; $env:TEMP = $savedTemp
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
if ($bad) { Write-Output "FAILED: $bad check(s)"; exit 1 }
Write-Output 'PASSED'
exit 0
