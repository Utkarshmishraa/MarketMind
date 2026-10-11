[CmdletBinding()]
param(
    [ValidateSet('up', 'down', 'build', 'ps', 'logs')]
    [string]$Action = 'up',
    [ValidateRange(1, 65535)]
    [int]$Port = 3300,
    [string]$BindAddress = '127.0.0.1',
    [string]$KiteRedirectUrl = '',
    [ValidateSet('', 'live', 'dev')]
    [string]$MachineRole = ''
)

$ErrorActionPreference = 'Stop'
$parsedBindAddress = $null
try {
    $parsedBindAddress = [System.Net.IPAddress]::Parse($BindAddress)
} catch {
    throw 'BindAddress must be an IPv4 address assigned to this Windows PC.'
}
if ($parsedBindAddress.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork -or
    $parsedBindAddress.Equals([System.Net.IPAddress]::Any)) {
    throw 'BindAddress must be a specific IPv4 address; wildcard binding is not allowed.'
}
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$sha = (& git -C $repoRoot rev-parse --verify HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $sha -notmatch '^[0-9a-f]{40}$') {
    throw 'Could not identify the committed source revision. Commit the Docker setup before building.'
}

$trackedPaths = @(& git -C $repoRoot ls-tree -r --name-only $sha -- mia)
if ($LASTEXITCODE -ne 0) { throw 'Could not inspect committed source paths' }
$unsafePath = $trackedPaths | Where-Object {
    (($_ -match '(^|/)\.env($|\.)') -and ($_ -notmatch '(^|/)\.env\.example$')) -or
    ($_ -match '\.(sqlite|sqlite3|db|pem|key)$')
} | Select-Object -First 1
if ($unsafePath) { throw 'Refusing to build: committed MIA source contains a credential or runtime-state file path.' }

$contextBase = Join-Path $PSScriptRoot '.docker-context'
$contextRoot = Join-Path $contextBase $sha
$miaContext = Join-Path $contextRoot 'mia'
if (-not (Test-Path -LiteralPath $miaContext)) {
    New-Item -ItemType Directory -Path $contextRoot -Force | Out-Null
    $archivePath = Join-Path $contextRoot 'source.tar'
    try {
        & git -C $repoRoot archive --format=tar "--output=$archivePath" $sha -- mia
        if ($LASTEXITCODE -ne 0) { throw 'git archive failed' }
        & tar.exe -xf $archivePath -C $contextRoot
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $miaContext)) {
            throw 'Could not unpack the committed MIA build context'
        }
        Set-Content -LiteralPath (Join-Path $contextRoot '.source-sha') -Value $sha -NoNewline
    } finally {
        if (Test-Path -LiteralPath $archivePath) { Remove-Item -LiteralPath $archivePath }
    }
}
if (-not (Test-Path -LiteralPath (Join-Path $contextRoot '.source-sha'))) {
    throw "Docker context is incomplete at $contextRoot; preserve it for inspection and choose a new source commit."
}
$contextSha = (Get-Content -LiteralPath (Join-Path $contextRoot '.source-sha') -Raw).Trim()
if ($contextSha -ne $sha) { throw 'Docker context source SHA does not match HEAD' }

$env:MARKETMIND_DOCKER_CONTEXT = "./.docker-context/$sha"
$env:MARKETMIND_BUILD_SHA = $sha.Substring(0, 8)
$env:MARKETMIND_DOCKER_PORT = [string]$Port
$env:MARKETMIND_DOCKER_BIND = $parsedBindAddress.ToString()
$env:MARKETMIND_ROLE = $MachineRole
$selectedKiteRedirectUrl = $KiteRedirectUrl.Trim()
if (-not $selectedKiteRedirectUrl) {
    $selectedKiteRedirectUrl = "http://localhost:$Port/kite-callback"
}
$parsedKiteRedirectUrl = [System.Uri]::new('http://localhost/')
if (-not [System.Uri]::TryCreate($selectedKiteRedirectUrl, [System.UriKind]::Absolute, [ref]$parsedKiteRedirectUrl) -or
    $parsedKiteRedirectUrl.Scheme -notin @('http', 'https') -or
    $parsedKiteRedirectUrl.AbsolutePath -ne '/kite-callback' -or
    $parsedKiteRedirectUrl.Query -or $parsedKiteRedirectUrl.Fragment -or
    $parsedKiteRedirectUrl.UserInfo) {
    throw 'KiteRedirectUrl must be an absolute http(s) URL ending exactly in /kite-callback, with no query or fragment.'
}
$env:MIA_KITE_REDIRECT_URL = $parsedKiteRedirectUrl.AbsoluteUri
$secretDir = Join-Path $PSScriptRoot '.docker-secrets'
$passcodeFile = Join-Path $secretDir 'web-access.json'
$sessionSecretFile = Join-Path $secretDir 'session-secret'
$env:MARKETMIND_WEB_ACCESS_FILE = './.docker-secrets/web-access.json'

function Set-PrivateAcl([string]$Path) {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent().User
    if (Test-Path -LiteralPath $Path -PathType Container) {
        $ace = "*$($identity.Value):(OI)(CI)F"
    } else {
        $ace = "*$($identity.Value):F"
    }
    & icacls.exe $Path /inheritance:r /grant:r $ace | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not restrict access to $Path" }
}

function Save-PhoneAccessRecord {
    if (-not (Test-Path -LiteralPath $secretDir)) { New-Item -ItemType Directory -Path $secretDir | Out-Null }
    Set-PrivateAcl $secretDir
    $securePasscode = $null
    $plainPasscode = $null
    if ($parsedBindAddress.Equals([System.Net.IPAddress]::Loopback)) {
        $random = [byte[]]::new(24)
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($random) } finally { $rng.Dispose() }
        $plainPasscode = [Convert]::ToBase64String($random).TrimEnd('=').Replace('+', '-').Replace('/', '_')
        [Array]::Clear($random, 0, $random.Length)
    } else {
        $securePasscode = Read-Host 'Create the phone-only read-only passcode (6–128 characters)' -AsSecureString
        $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePasscode)
        try { $plainPasscode = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer) }
        finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    }
    try {
        $record = $plainPasscode | & docker run --rm -i --entrypoint node marketmind-local/client:dev scripts/web-access-passcode.mjs
        if ($LASTEXITCODE -ne 0 -or -not $record) { throw 'Could not create the phone access passcode hash.' }
        [IO.File]::WriteAllText($passcodeFile, ($record -join "`n") + "`n", [Text.UTF8Encoding]::new($false))
        Set-PrivateAcl $passcodeFile
        if (-not (Test-Path -LiteralPath $sessionSecretFile)) {
            $bytes = [byte[]]::new(32)
            $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
            try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
            $hex = [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
            [IO.File]::WriteAllText($sessionSecretFile, $hex, [Text.UTF8Encoding]::new($false))
            [Array]::Clear($bytes, 0, $bytes.Length)
            Set-PrivateAcl $sessionSecretFile
        }
        $env:MARKETMIND_WEB_SESSION_SECRET = [IO.File]::ReadAllText($sessionSecretFile).Trim()
        if ($parsedBindAddress.Equals([System.Net.IPAddress]::Loopback)) {
            $env:MARKETMIND_WEB_ACCESS = 'off'
            $env:MARKETMIND_WEB_ALLOWED_HOSTS = ''
        } else {
            $env:MARKETMIND_WEB_ACCESS = 'on'
            $env:MARKETMIND_WEB_ALLOWED_HOSTS = $parsedBindAddress.ToString()
        }
    } finally {
        $plainPasscode = $null
        if ($securePasscode) { $securePasscode.Dispose() }
    }
}

if (-not (Test-Path -LiteralPath $secretDir)) { New-Item -ItemType Directory -Path $secretDir | Out-Null }
if (-not (Test-Path -LiteralPath $passcodeFile)) {
    [IO.File]::WriteAllText($passcodeFile, "{}`n", [Text.UTF8Encoding]::new($false))
}
Set-PrivateAcl $secretDir
Set-PrivateAcl $passcodeFile
Push-Location $PSScriptRoot
try {
    $dockerArgs = @('compose', '--project-name', 'marketmind-local', '--file', 'compose.yaml')
    switch ($Action) {
        'up' {
            & docker @dockerArgs build
            if ($LASTEXITCODE -ne 0) { throw 'docker compose build failed' }
            Save-PhoneAccessRecord
            if (-not $parsedBindAddress.Equals([System.Net.IPAddress]::Loopback)) { $dockerArgs += @('--profile', 'lan') }
            $dockerArgs += @('up', '--detach', '--no-build')
        }
        'down' { $dockerArgs += @('down') }
        'build' { $dockerArgs += @('build') }
        'ps' { $dockerArgs += @('ps') }
        'logs' { $dockerArgs += @('logs', '--follow') }
    }
    & docker @dockerArgs
    if ($LASTEXITCODE -ne 0) { throw "docker compose $Action failed with exit code $LASTEXITCODE" }
} finally {
    Pop-Location
}
