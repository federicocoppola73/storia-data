# Rilancia estrai_storia.py finche' tutte le categorie sono complete (QLever risponde 429 a ondate).
# Uso (in background, dalla cartella storia-data):
#   Start-Process pwsh -ArgumentList '-NoProfile','-File','tools/estrai_loop.ps1' -WindowStyle Minimized
# (con Windows PowerShell al posto di pwsh: powershell). Il log e' estrai.log; per fermarlo: Stop-Process -Id <numero> (vedi estrai.pid).
Set-Location (Split-Path $PSScriptRoot -Parent)
$PID | Out-File estrai.pid
$py = if (Get-Command python -ErrorAction SilentlyContinue) { 'python' } else { 'py' }
do {
    $out = & $py tools/estrai_storia.py --pausa 90 2>&1 | Tee-Object -FilePath estrai.log -Append
    $incompleto = [bool]($out -match 'NON COMPLETATA')
    if ($incompleto) { Start-Sleep 900 }
} while ($incompleto)
"FINITO $(Get-Date)" | Out-File estrai.log -Append
