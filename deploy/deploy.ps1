<#
.SYNOPSIS
    Deploy from this machine: check the branch is pushed, then run
    deploy/deploy.sh on the server over SSH.

.EXAMPLE
    .\deploy\deploy.ps1 -SshHost ubuntu@ose-builder.dungeoncrawl.quest -KeyFile D:\key.ppk

.EXAMPLE
    $env:AOSE_DEPLOY_HOST = "foundry"   # an alias from ~/.ssh/config
    .\deploy\deploy.ps1
#>
param(
    [string]$SshHost = $env:AOSE_DEPLOY_HOST,
    [string]$KeyFile = $env:AOSE_DEPLOY_KEY,   # .ppk uses plink; anything else OpenSSH
    [string]$Branch = "main",
    [string]$RemoteDir = "/srv/aose/aose-builder",
    [switch]$SkipBackup,
    [switch]$Force   # deploy even with uncommitted or unpushed local work
)

$ErrorActionPreference = "Stop"

function Stop-Deploy([string]$Message) {
    Write-Host "[deploy] $Message" -ForegroundColor Red
    exit 1
}

if (-not $SshHost) {
    Stop-Deploy "no host: pass -SshHost user@host or set AOSE_DEPLOY_HOST"
}

$repo = Split-Path -Parent $PSScriptRoot
Push-Location $repo
try {
    if (-not $Force) {
        if (git status --porcelain) {
            Stop-Deploy "working tree has uncommitted changes (commit them, or pass -Force)"
        }
        git fetch --quiet origin $Branch
        if ($LASTEXITCODE -ne 0) { Stop-Deploy "git fetch origin $Branch failed" }
        $local = git rev-parse $Branch
        $remote = git rev-parse "origin/$Branch"
        if ($local -ne $remote) {
            Stop-Deploy "$Branch is not in sync with origin/$Branch; push first (or pass -Force)"
        }
        Write-Host "[deploy] deploying $(git log -1 --format='%h %s' $Branch) to $SshHost" -ForegroundColor Cyan
    }
} finally {
    Pop-Location
}

$envPrefix = if ($SkipBackup) { "AOSE_DEPLOY_SKIP_BACKUP=1 " } else { "" }
$remoteCommand = "cd '$RemoteDir' && git pull --ff-only --quiet origin '$Branch' && ${envPrefix}bash deploy/deploy.sh '$Branch'"

if ($KeyFile -and $KeyFile.EndsWith(".ppk")) {
    # PuTTY keys only work with plink; OpenSSH cannot read them.
    $plink = (Get-Command plink -ErrorAction SilentlyContinue).Source
    if (-not $plink) { $plink = "C:\Program Files\PuTTY\plink.exe" }
    if (-not (Test-Path $plink)) { Stop-Deploy "a .ppk key needs PuTTY's plink.exe" }
    & $plink -batch -i $KeyFile $SshHost $remoteCommand
} elseif ($KeyFile) {
    ssh -t -i $KeyFile $SshHost $remoteCommand
} else {
    ssh -t $SshHost $remoteCommand
}
exit $LASTEXITCODE
