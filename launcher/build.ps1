$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$oldTemp = $env:TEMP
$oldTmp = $env:TMP
Push-Location -LiteralPath $root
try {
    $python = (Resolve-Path -LiteralPath (Join-Path $root '.venv\Scripts\python.exe')).ProviderPath
    $work = Join-Path $root 'runtime\build'
    New-Item -ItemType Directory -Force -Path $work | Out-Null
    $env:TEMP = $work
    $env:TMP = $work
    & $python -B -E -c "from PyQt5.QtWidgets import QApplication; from session_manager.design import icon,ACCENT; a=QApplication([]); assert icon('logo',ACCENT,96).pixmap(96,96).save('runtime/build/logo.ico', 'ICO')"
    if ($LASTEXITCODE -ne 0) { throw 'Icon generation failed' }
    $compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    & $compiler /nologo /target:winexe /codepage:65001 /optimize+ /r:System.Windows.Forms.dll /win32icon:runtime\build\logo.ico /out:AgentSessionManager.exe launcher\Launcher.cs
    if ($LASTEXITCODE -ne 0) { throw 'Launcher build failed' }
} finally {
    $env:TEMP = $oldTemp
    $env:TMP = $oldTmp
    Pop-Location
}
