# Safety regression checks for the RimWorldForge installer.
# It must never delete another profile's plugins or rewrite another Forge's config.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$source = [IO.File]::ReadAllText((Join-Path $repo 'Install.ps1'))
function Assert($ok, [string]$why) { if (-not $ok) { throw $why } }

Assert ($source -notmatch 'Remove-Item\s+\$profPlugins') 'installer still deletes an unowned plugins directory'
Assert ($source -notmatch 'Remove-Item\s+\$profSkills') 'installer still deletes the RimWorld skill directory'
Assert ($source -notmatch 'profiles\\skyrim|profiles\\roblox') 'installer still borrows another Forge profile'
Assert ($source -notmatch 'claude mcp remove') 'installer removes an MCP registration before validating a replacement'
Assert ($source -notmatch 'Set-Content\s+-Path\s+\$cfg') 'installer still rewrites Hermes YAML by text mutation'
Assert ($source -match '\[switch\]\$DryRun') 'installer has no dry-run switch'
Assert ($source -match '\[switch\]\$NoAgentIntegration') 'installer has no opt-out for agent integration'
Assert ($source -match '\[switch\]\$ClaudeMcp') 'installer has no -ClaudeMcp opt-in switch'
Assert (([regex]::Matches($source, '& claude mcp add')).Count -eq 1) 'installer registers the Claude MCP in more than one place'
Assert ($source -match '(?s)if \(\$ClaudeMcp\) \{[^}]*& claude mcp add') 'installer registers the Claude MCP without -ClaudeMcp'
Assert ($source -notmatch 'mcp add rimworldforge --command \$vpy --connect-timeout') 'installer passes --connect-timeout without probing hermes mcp add --help'
Assert ($source -match "\`$after -notmatch 'rimworldforge'") 'installer trusts the hermes mcp add exit code instead of checking mcp list'
Assert ($source -notmatch 'Remove-Item')'installer deletes files; skill refresh must only add or overwrite its own files'

# Dry run in a path with spaces and non-ASCII characters must not touch user state.
$temp = Join-Path ([IO.Path]::GetTempPath()) ('Rim World ü ' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path (Join-Path $temp 'hermes\profiles\rimworld\plugins') | Out-Null
$sentinel = Join-Path $temp 'hermes\profiles\rimworld\plugins\user-plugin.txt'
Set-Content -LiteralPath $sentinel -Value 'keep me'
$sentinelHash = (Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash
Copy-Item -LiteralPath (Join-Path $repo 'Install.ps1') -Destination (Join-Path $temp 'Install.ps1')
$oldLocal = $env:LOCALAPPDATA
# A Windows PowerShell 5.1 child started from pwsh 7 inherits PSModulePath and
# loses its own modules (Get-FileHash). Clearing it is not enough when the
# user-scope value lists PowerShell 7 folders, so name the 5.1 folders.
$oldModulePath = $env:PSModulePath
try {
    $env:LOCALAPPDATA = $temp
    $env:PSModulePath = @(
        (Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'WindowsPowerShell\Modules'),
        (Join-Path $env:ProgramFiles 'WindowsPowerShell\Modules'),
        (Join-Path $env:SystemRoot 'system32\WindowsPowerShell\v1.0\Modules')
    ) -join ';'
    $output = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $temp 'Install.ps1') -DryRun 2>&1 | Out-String
    Assert ($LASTEXITCODE -eq 0) ('dry run failed: ' + $output)
    Assert ($output -match 'Dry run') 'dry run did not report its plan'
    Assert ($output -match 'claude mcp: not registered \(opt in with -ClaudeMcp\)') 'dry run does not say the Claude MCP is opt-in'
    $optIn = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $temp 'Install.ps1') -DryRun -ClaudeMcp 2>&1 | Out-String
    Assert ($LASTEXITCODE -eq 0) ('dry run with -ClaudeMcp failed: ' + $optIn)
    Assert ($optIn -match 'claude mcp: register rimworldforge at user scope') 'dry run ignores -ClaudeMcp'
    Assert (Test-Path -LiteralPath $sentinel) 'dry run removed an existing profile plugin file'
    Assert (([IO.File]::ReadAllText($sentinel)).Contains('keep me')) 'dry run changed a user plugin file'
    Assert ((Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash -eq $sentinelHash) 'dry run modified a user plugin file'
    Assert (-not (Test-Path -LiteralPath (Join-Path $temp 'hermes\profiles\rimworld\config.yaml'))) 'dry run created profile configuration'
    Assert (-not (Test-Path -LiteralPath (Join-Path $temp 'RimWorldForge\bin\rwforge.cmd'))) 'dry run created a launcher'
} finally {
    $env:LOCALAPPDATA = $oldLocal
    $env:PSModulePath = $oldModulePath
    Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue
}
Write-Output 'rimworldforge installer safety checks ok'
exit 0
