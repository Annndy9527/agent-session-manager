$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$lab = Join-Path $root ('runtime\tests-' + [Guid]::NewGuid().ToString('N'))
$oldQt = $env:QT_QPA_PLATFORM
$oldPlugins = $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD
Push-Location -LiteralPath $root
try {
    New-Item -ItemType Directory -Path (Join-Path $root 'runtime') -Force | Out-Null
    $env:QT_QPA_PLATFORM = 'offscreen'
    $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
    $python = Join-Path $root '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) { $python = (Get-Command python.exe).Source }
    & $python -B -X utf8 -m pytest -q -p no:cacheprovider --tb=short --basetemp $lab tests
    if ($LASTEXITCODE -ne 0) { throw 'Test run failed' }
} finally {
    $env:QT_QPA_PLATFORM = $oldQt
    $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = $oldPlugins
    Pop-Location
}
