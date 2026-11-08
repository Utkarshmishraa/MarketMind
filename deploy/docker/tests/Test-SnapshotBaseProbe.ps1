# T-3240: the nightly snapshot failed on 7 and 8 Nov 2026 at 04:30 in 3-8 s, before any copy. T-3028's probe
# "docker run ... snapshot --help 2>$null" ran under ErrorActionPreference 'Stop'; docker compose wrote a warning on stderr
# (volume "marketmind-prod-jobs-state" already exists but was not created by Docker Compose) and Windows PowerShell 5.1
# turned it into a terminating NativeCommandError. Test-MmSnapshotHasBase (deploy/docker/DataVolumes.ps1) must answer from
# stdout alone: true when the help names --base, false when it does not, never a throw, even with a stderr warning.
# Stub docker.cmd on PATH, temp folders only.
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-SnapshotBaseProbe.ps1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\DataVolumes.ps1')
Set-Location -LiteralPath $env:TEMP   # cmd.exe warns on stderr about a UNC current folder (the gate starts from WSL)
$work = Join-Path ([IO.Path]::GetTempPath()) ("snapshot-base-probe-" + [guid]::NewGuid().ToString('N'))
$failures = 0
function Check($ok, $what) { if ($ok) { Write-Host "ok   $what" } else { Write-Host "FAIL $what"; $script:failures++ } }
function New-Stub([string]$Dir, [string]$HelpLine) {
    New-Item -ItemType Directory -Force -Path $Dir | Out-Null
    Set-Content -LiteralPath (Join-Path $Dir 'docker.cmd') -Encoding ascii -Value @(
        '@echo off'
        'echo time="2026-11-08T04:30:08+05:30" level=warning msg="volume marketmind-prod-jobs-state already exists but was not created by Docker Compose" 1>&2'
        "echo $HelpLine"
        'exit /b 0')
}
try {
    $cases = @(
        @{Name = 'with-base'; Help = 'usage: snapshot [--compress] [--base BASE] --source SRC --dest DEST'; Want = $true},
        @{Name = 'no-base'; Help = 'usage: snapshot --source SRC --dest DEST'; Want = $false})
    foreach ($c in $cases) {
        $stubs = Join-Path $work $c.Name
        New-Stub -Dir $stubs -HelpLine $c.Help
        $savedPath = $env:PATH; $env:PATH = "$stubs;$env:PATH"
        try {
            $got = $null; $err = $null
            try { $got = Test-MmSnapshotHasBase -DockerArgs @('compose', '-p', 't3240') } catch { $err = $_.Exception.Message }
            Check ($null -eq $err) "$($c.Name): a docker warning on stderr does not throw ($err)"
            Check ($got -eq $c.Want) "$($c.Name): answers $($c.Want) from the help text (got $got)"
            Check ($ErrorActionPreference -eq 'Stop') "$($c.Name): the caller's ErrorActionPreference is put back"
        } finally { $env:PATH = $savedPath }
    }
} finally {
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }   # this test's own temp folder
}
if ($failures) { Write-Host "FAIL: $failures check(s)"; exit 1 }
Write-Host 'PASS: the snapshot --base probe answers from stdout and a docker stderr warning no longer stops the snapshot'
