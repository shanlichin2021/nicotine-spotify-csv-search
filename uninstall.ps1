[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$DestinationRoot
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$PluginId = "spotify_csv_search"
$PluginName = "Spotify CSV Search"

if (-not $DestinationRoot) {
    if (-not $env:APPDATA) {
        throw "APPDATA is not set. Pass -DestinationRoot explicitly."
    }

    $DestinationRoot = Join-Path $env:APPDATA "nicotine\plugins"
}

$DestinationRoot = [System.IO.Path]::GetFullPath($DestinationRoot)
$DestinationPath = Join-Path $DestinationRoot $PluginId
$BackupRoot = Join-Path (Split-Path $DestinationRoot -Parent) "plugin-backups"

function Test-ExpectedPlugin {
    param([Parameter(Mandatory)][string]$Path)

    $InfoPath = Join-Path $Path "PLUGININFO"
    if (-not (Test-Path -LiteralPath $InfoPath -PathType Leaf)) {
        return $false
    }

    $Info = Get-Content -LiteralPath $InfoPath -Raw
    return (
        $Info -match '(?m)^\s*PluginId\s*=\s*["'']spotify_csv_search["'']\s*$' -and
        $Info -match '(?m)^\s*Name\s*=\s*["'']Spotify CSV Search["'']\s*$'
    )
}

if (-not (Test-Path -LiteralPath $DestinationPath)) {
    Write-Host "$PluginName is not installed at: $DestinationPath"
    return
}

if (-not (Test-Path -LiteralPath $DestinationPath -PathType Container)) {
    throw "Refusing to remove a non-folder install target: $DestinationPath"
}

if (-not (Test-ExpectedPlugin -Path $DestinationPath)) {
    throw "Refusing to remove the folder because it does not identify as '$PluginId' ('$PluginName'): $DestinationPath"
}

if (-not $PSCmdlet.ShouldProcess($DestinationPath, "Uninstall and back up $PluginName")) {
    return
}

New-Item -ItemType Directory -Path $BackupRoot -Force | Out-Null
$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$BackupPath = Join-Path $BackupRoot "$($PluginId)_uninstalled_$Timestamp"
if (Test-Path -LiteralPath $BackupPath) {
    $BackupPath = "$BackupPath.$([guid]::NewGuid().ToString('N').Substring(0, 8))"
}

Move-Item -LiteralPath $DestinationPath -Destination $BackupPath

Write-Host "Uninstalled $PluginName from: $DestinationPath" -ForegroundColor Green
Write-Host "A safety backup was retained at: $BackupPath"
Write-Host "Disable or reload the plugin in Nicotine+, or restart Nicotine+ if it was open."
