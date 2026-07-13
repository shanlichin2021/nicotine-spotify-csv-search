[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$DestinationRoot
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$PluginId = "spotify_csv_search"
$PluginName = "Spotify CSV Search"
$RequiredFiles = @("PLUGININFO", "__init__.py")
$SourcePath = Join-Path $PSScriptRoot "plugin\$PluginId"

if (-not $DestinationRoot) {
    if (-not $env:APPDATA) {
        throw "APPDATA is not set. Pass -DestinationRoot explicitly."
    }

    $DestinationRoot = Join-Path $env:APPDATA "nicotine\plugins"
}

$DestinationRoot = [System.IO.Path]::GetFullPath($DestinationRoot)
$DestinationPath = Join-Path $DestinationRoot $PluginId
$NicotineDataPath = Split-Path $DestinationRoot -Parent
$BackupRoot = Join-Path $NicotineDataPath "plugin-backups"

function Assert-RequiredFiles {
    param([Parameter(Mandatory)][string]$Path)

    if (-not (Test-Path -LiteralPath $Path -PathType Container)) {
        throw "Plugin folder does not exist: $Path"
    }

    foreach ($RequiredFile in $RequiredFiles) {
        $RequiredPath = Join-Path $Path $RequiredFile
        if (-not (Test-Path -LiteralPath $RequiredPath -PathType Leaf)) {
            throw "Plugin package is incomplete; missing: $RequiredPath"
        }
    }
}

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

Assert-RequiredFiles -Path $SourcePath
if (-not (Test-ExpectedPlugin -Path $SourcePath)) {
    throw "Source PLUGININFO does not identify '$PluginId' ('$PluginName')."
}

if (Test-Path -LiteralPath $DestinationPath) {
    if (-not (Test-Path -LiteralPath $DestinationPath -PathType Container)) {
        throw "Install target exists but is not a folder: $DestinationPath"
    }

    if (-not (Test-ExpectedPlugin -Path $DestinationPath)) {
        throw "Refusing to overwrite an unexpected folder at $DestinationPath. Move or rename it manually, then retry."
    }
}

if (-not $PSCmdlet.ShouldProcess($DestinationPath, "Install $PluginName")) {
    return
}

New-Item -ItemType Directory -Path $DestinationRoot -Force | Out-Null
$StagingPath = Join-Path $DestinationRoot "$PluginId.installing.$([guid]::NewGuid().ToString('N'))"
$BackupPath = $null

try {
    Copy-Item -LiteralPath $SourcePath -Destination $StagingPath -Recurse
    Assert-RequiredFiles -Path $StagingPath

    if (-not (Test-ExpectedPlugin -Path $StagingPath)) {
        throw "Staged plugin failed its identity check."
    }

    if (Test-Path -LiteralPath $DestinationPath) {
        New-Item -ItemType Directory -Path $BackupRoot -Force | Out-Null
        $Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
        $BackupPath = Join-Path $BackupRoot "$($PluginId)_$Timestamp"

        if (Test-Path -LiteralPath $BackupPath) {
            $BackupPath = "$BackupPath.$([guid]::NewGuid().ToString('N').Substring(0, 8))"
        }

        Move-Item -LiteralPath $DestinationPath -Destination $BackupPath
    }

    Move-Item -LiteralPath $StagingPath -Destination $DestinationPath
}
catch {
    if (Test-Path -LiteralPath $StagingPath) {
        Remove-Item -LiteralPath $StagingPath -Recurse -Force
    }

    if ($BackupPath -and (Test-Path -LiteralPath $BackupPath) -and -not (Test-Path -LiteralPath $DestinationPath)) {
        Move-Item -LiteralPath $BackupPath -Destination $DestinationPath
    }

    throw
}

Write-Host "Installed $PluginName to: $DestinationPath" -ForegroundColor Green
if ($BackupPath) {
    Write-Host "Previous version backed up to: $BackupPath"
}

Write-Host "In Nicotine+, open Preferences > Plugins, enable '$PluginName', then use /spotme."
Write-Host "If Nicotine+ was open during installation, reload the plugin or restart Nicotine+."
