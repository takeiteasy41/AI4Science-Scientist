param(
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [string]$ImageTag = "ai4s-codex-executor:latest",
    [string]$BaseImage = "pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime",
    [string]$CodexBinaryPath = "",
    [switch]$NoCache
)

$ErrorActionPreference = "Stop"

function Resolve-CodexBinaryPath {
    param(
        [string]$ExplicitPath
    )

    if ($ExplicitPath) {
        $resolvedExplicit = Resolve-Path -LiteralPath $ExplicitPath -ErrorAction Stop
        return $resolvedExplicit.Path
    }

    $candidates = @()
    try {
        $candidates = @(where.exe codex 2>$null | Where-Object { $_ -and $_.Trim() })
    } catch {
        $candidates = @()
    }

    if (-not $candidates -or $candidates.Count -eq 0) {
        throw "Unable to locate a host codex binary. Pass -CodexBinaryPath explicitly."
    }

    return $candidates[0].Trim()
}

$resolvedRepoRoot = (Resolve-Path -LiteralPath $RepoRoot).Path
$dockerfilePath = Join-Path $resolvedRepoRoot "docker\ai4s-codex-executor.Dockerfile"
if (-not (Test-Path -LiteralPath $dockerfilePath)) {
    throw "Dockerfile not found: $dockerfilePath"
}

$resolvedCodexBinary = Resolve-CodexBinaryPath -ExplicitPath $CodexBinaryPath
$stagingRoot = Join-Path $resolvedRepoRoot ".agent_tmp\ai4s_codex_executor_image_build"
if (Test-Path -LiteralPath $stagingRoot) {
    Remove-Item -LiteralPath $stagingRoot -Recurse -Force
}
New-Item -ItemType Directory -Path $stagingRoot | Out-Null

try {
    $stagedCodexPath = Join-Path $stagingRoot "codex"
    $codexBytes = [System.IO.File]::ReadAllBytes($resolvedCodexBinary)
    [System.IO.File]::WriteAllBytes($stagedCodexPath, $codexBytes)

    $dockerArgs = @(
        "build",
        "-f", $dockerfilePath,
        "-t", $ImageTag,
        "--build-arg", "BASE_IMAGE=$BaseImage"
    )
    if ($NoCache) {
        $dockerArgs += "--no-cache"
    }
    $dockerArgs += $stagingRoot

    Write-Host "Building $ImageTag from $dockerfilePath" -ForegroundColor Cyan
    Write-Host "Base image: $BaseImage" -ForegroundColor Cyan
    Write-Host "Using host codex binary: $resolvedCodexBinary" -ForegroundColor Cyan
    & docker @dockerArgs
}
finally {
    if (Test-Path -LiteralPath $stagingRoot) {
        Remove-Item -LiteralPath $stagingRoot -Recurse -Force
    }
}
