param([string]$Bash, [switch]$SkipChecks)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
if (-not $Bash) {
    $git = Get-Command git -ErrorAction Stop
    $execPath = & $git.Source --exec-path
    if ($LASTEXITCODE -ne 0) { throw 'Cannot locate the Git installation. Use Git Bash directly.' }
    $gitRoot = Split-Path (Split-Path (Split-Path $execPath -Parent) -Parent) -Parent
    $Bash = Join-Path $gitRoot 'usr\bin\bash.exe'
}
if (-not (Test-Path -LiteralPath $Bash -PathType Leaf)) {
    throw 'Git Bash not found. Use Git Bash: bash ./ai-agent setup; or pass -Bash with its executable path.'
}
Push-Location $root
try {
    $arguments = @('--noprofile', '--norc', './ai-agent', 'setup')
    if ($SkipChecks) { $arguments += '--skip-checks' }
    & $Bash @arguments
    if ($LASTEXITCODE -ne 0) { throw "Setup failed with exit code $LASTEXITCODE" }
} finally {
    Pop-Location
}
