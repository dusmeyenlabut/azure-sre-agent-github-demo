# Build and push SRE demo container images to Docker Hub, then update the Container App and Job.
#
# Images:
#   sre-api     - Python FastAPI Order Management API  (apps/api/)
#   sre-loadgen - Synthetic load generator             (apps/loadgen/)
#
# Usage:
#   .\Deploy-Containers.ps1 -DockerHubUsername <user> -DockerHubToken <token> `
#       -ResourceGroupName <rg> -BackendAppName <ca-name> -LoadGenJobName <job-name>

param (
    [Parameter(Mandatory=$true)]
    [string]$DockerHubUsername,

    [Parameter(Mandatory=$true)]
    [string]$DockerHubToken,

    [Parameter(Mandatory=$true)]
    [string]$ResourceGroupName,

    [Parameter(Mandatory=$true)]
    [string]$BackendAppName,

    [Parameter(Mandatory=$true)]
    [string]$LoadGenJobName,

    [Parameter(Mandatory=$false)]
    [ValidateSet("sre-api", "sre-loadgen")]
    [string[]]$Images = @("sre-api", "sre-loadgen"),

    [Parameter(Mandatory=$false)]
    [string]$Tag = "latest",

    [Parameter(Mandatory=$false)]
    [switch]$SkipContainerUpdate
)

$ErrorActionPreference = "Stop"

Write-Host "`n=== SRE Demo: Build & Push Container Images ===" -ForegroundColor Cyan
Write-Host "  Docker Hub     : $DockerHubUsername" -ForegroundColor White
Write-Host "  Resource Group : $ResourceGroupName" -ForegroundColor White
Write-Host "  Tag            : $Tag"               -ForegroundColor White

$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8      = '1'
if ($IsWindows) { chcp 65001 | Out-Null }
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding          = [System.Text.Encoding]::UTF8

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker CLI not found. Install Docker Desktop and retry."
}

# Login to Docker Hub
Write-Host "`nLogging in to Docker Hub..." -ForegroundColor Yellow
docker login --username $DockerHubUsername --password $DockerHubToken 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Docker Hub login failed" }
Write-Host "  [OK] Docker Hub login successful" -ForegroundColor Green

$repoRoot = (Resolve-Path "$PSScriptRoot\..").Path

$imageConfigs = @{
    "sre-api" = @{
        context    = (Join-Path $repoRoot "apps/api")
        dockerfile = (Join-Path $repoRoot "apps/api/Dockerfile")
        type       = "containerapp"
        name       = $BackendAppName
    }
    "sre-loadgen" = @{
        context    = (Join-Path $repoRoot "apps/loadgen")
        dockerfile = (Join-Path $repoRoot "apps/loadgen/Dockerfile")
        type       = "job"
        name       = $LoadGenJobName
    }
}

$failed = @()

# ── Step 1: Build & push images ──
foreach ($imageName in $Images) {
    $config   = $imageConfigs[$imageName]
    $imageRef = "$DockerHubUsername/${imageName}:${Tag}"

    Write-Host "`nBuilding '$imageRef'..." -ForegroundColor Yellow
    Write-Host "  Context : $($config.context)" -ForegroundColor Gray

    docker build -t $imageRef -f $config.dockerfile $config.context
    if ($LASTEXITCODE -ne 0) {
        Write-Host "FAILED to build '$imageRef'" -ForegroundColor Red
        $failed += $imageName
        continue
    }

    docker push $imageRef
    if ($LASTEXITCODE -ne 0) {
        Write-Host "FAILED to push '$imageRef'" -ForegroundColor Red
        $failed += $imageName
        continue
    }

    Write-Host "[OK] '$imageRef' pushed to Docker Hub" -ForegroundColor Green
}

if ($failed.Count -gt 0) {
    throw "The following images failed: $($failed -join ', ')"
}

# ── Step 2: Update Container App and Job with new images ──
if ($SkipContainerUpdate) {
    Write-Host "`n[OK] Images pushed. Skipping container update (SkipContainerUpdate set)." -ForegroundColor Green
    exit 0
}

Write-Host "`n=== Updating Container App and Job ===" -ForegroundColor Cyan

foreach ($imageName in $Images) {
    $config   = $imageConfigs[$imageName]
    $imageUri = "$DockerHubUsername/${imageName}:${Tag}"

    Write-Host "  Updating $($config.name) -> $imageUri" -ForegroundColor Yellow

    if ($config.type -eq "containerapp") {
        az containerapp update `
            --name           $config.name `
            --resource-group $ResourceGroupName `
            --image          $imageUri `
            --output         none
    } elseif ($config.type -eq "job") {
        az containerapp job update `
            --name           $config.name `
            --resource-group $ResourceGroupName `
            --image          $imageUri `
            --output         none
    }

    if ($LASTEXITCODE -ne 0) {
        throw "Failed to update '$($config.name)'"
    }
    Write-Host "  [OK] $($config.name) updated" -ForegroundColor Green
}

Write-Host "`n[OK] All images built, pushed, and resources updated." -ForegroundColor Green
