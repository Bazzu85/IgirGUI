$ErrorActionPreference = 'Stop'

uv sync --group build
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

uv run pyinstaller `
    --clean `
    --noconfirm `
    --onefile `
    --windowed `
    --name IgirGUI `
    --distpath dist `
    --workpath build\pyinstaller `
    --specpath build `
    --add-data "..\static;static" `
    --add-data "..\resources;resources" `
    --icon ..\resources\igir-gui.ico `
    --hidden-import webview.platforms.winforms `
    --hidden-import webview.platforms.edgechromium `
    --hidden-import clr `
    --collect-all pythonnet `
    --collect-all clr_loader `
    app.py
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host "Executable creato: dist\IgirGUI.exe"
