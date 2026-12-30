[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$From,
    [string]$Prefix = (Join-Path $env:LOCALAPPDATA "PgChangeProof\bin"),
    [Parameter(Mandatory = $true)][string]$PubKey,
    [Parameter(Mandatory = $true)][string]$Verifier
)
$ErrorActionPreference = "Stop"
& python.exe -I (Join-Path $PSScriptRoot 'install.py') --from $From --prefix $Prefix --pubkey $PubKey --verifier $Verifier
if ($LASTEXITCODE -ne 0) { throw "Verified installation failed ($LASTEXITCODE)" }
