# Allure <-> RETINA Sync Dashboard - PowerShell launcher.
# Usage: .\run.ps1 [-Port 8765] [-PipelineFilter e2e] [-NoBrowser]
# Credentials are entered in the browser and kept in memory only.
param(
	[int]$Port = 8765,
	[string]$PipelineFilter = "",
	[switch]$NoBrowser
)

$ErrorActionPreference = "Stop"

$python = $null
foreach ($candidate in @(@("py", "-3"), @("python"))) {
	if (Get-Command $candidate[0] -ErrorAction SilentlyContinue) {
		& $candidate[0] @($candidate[1..9] | Where-Object { $_ }) -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
		if ($LASTEXITCODE -eq 0) { $python = $candidate; break }
	}
}
if (-not $python) {
	Write-Error "Python 3.10 or newer was not found. Install it from https://www.python.org/downloads/"
}

if ($PipelineFilter) { $env:DASHBOARD_PIPELINE_FILTER = $PipelineFilter }
$arguments = @($python[1..9] | Where-Object { $_ }) + @("-m", "retina_sync_dashboard", "--port", $Port)
if (-not $NoBrowser) { $arguments += "--open" }

Push-Location (Split-Path $PSScriptRoot -Parent)
try {
	& $python[0] @arguments
}
finally {
	Pop-Location
}
