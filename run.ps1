# Run the project on Windows: .\run.ps1 <command>
#   setup     create .venv, install the package and the web dependencies
#   test      lint and unit tests
#   daily     the daily run (ingest, collocate, verify, correct, publish to data/published/site)
#   weekly    retrain, promotion decision, drift report, publish
#   backfill  replay a period: .\run.ps1 backfill 2026-11-01 2026-11-20
#   api       start the API on http://localhost:8000 (docs at /docs)
#   web       build the site and preview it with the local data on http://localhost:4173
param(
    [Parameter(Position = 0)][string]$Command = "help",
    [Parameter(Position = 1)][string]$Start = "",
    [Parameter(Position = 2)][string]$End = ""
)
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
$Py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

function Write-Log([string]$Name) {
    $dir = Join-Path $PSScriptRoot "data\work\logs\scheduled"
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    return Join-Path $dir ("{0}_{1}.log" -f $Name, (Get-Date).ToUniversalTime().ToString("yyyy-MM-dd"))
}

switch ($Command) {
    "setup" {
        if (-not (Test-Path $Py)) { py -3.12 -m venv .venv }
        & $Py -m pip install --upgrade pip
        & $Py -m pip install -e ".[dev]"
        Push-Location web; npm ci; Pop-Location
    }
    "test" {
        & $Py -m ruff check src tests
        & $Py -m pytest -q -m "not network"
    }
    "daily" {
        $log = Write-Log "daily"
        # cmd does the redirection: Windows PowerShell 5.1 would turn the first line
        # a program writes to stderr into a terminating error.
        cmd /c "`"$Py`" -m mfv.cli daily >> `"$log`" 2>&1"
        exit $LASTEXITCODE
    }
    "weekly" {
        $log = Write-Log "weekly"
        # cmd does the redirection: Windows PowerShell 5.1 would turn the first line
        # a program writes to stderr into a terminating error.
        cmd /c "`"$Py`" -m mfv.cli weekly >> `"$log`" 2>&1"
        exit $LASTEXITCODE
    }
    "backfill" {
        & $Py -m mfv.cli backfill --start $Start --end $End
    }
    "api" {
        $env:MFV_DATA_SOURCE = Join-Path $PSScriptRoot "data\published\site"
        & $Py -m uvicorn mfv.api.app:app --port 8000
    }
    "web" {
        Push-Location web
        npm run build
        New-Item -ItemType Directory -Force -Path .preview | Out-Null
        Copy-Item -Recurse -Force dist\* .preview\
        if (-not (Test-Path .preview\data)) {
            New-Item -ItemType Junction -Path .preview\data -Target ..\data\published\site\data | Out-Null
        }
        npx vite preview --outDir .preview --port 4173
        Pop-Location
    }
    default {
        Get-Content $PSCommandPath | Select-Object -Skip 1 -First 8
    }
}
