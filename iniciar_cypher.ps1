# Arranca Cypher desde PowerShell.
#  - Si se pide reiniciar desde la pagina (Cypher sale con el codigo 3), se abre solo otra vez.
#  - Si te despides, basta con darle Enter para volver a abrirlo.
$Host.UI.RawUI.WindowTitle = "Cypher"
Set-Location $PSScriptRoot   # la carpeta donde esta este archivo

while ($true) {
    & ".\venv312\Scripts\python.exe" asistente_avatar.py
    $codigo = $LASTEXITCODE

    if ($codigo -eq 3) {
        Write-Host ""
        Write-Host "==== Reiniciando Cypher ====" -ForegroundColor Cyan
        Write-Host ""
        continue
    }

    Write-Host ""
    Write-Host "Cypher se cerro." -ForegroundColor DarkGray
    $respuesta = Read-Host "Enter = abrir Cypher otra vez  |  escribe s + Enter para salir"
    if ($respuesta -match '^\s*s') { break }
    Write-Host ""
}
