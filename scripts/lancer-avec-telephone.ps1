# Lance le simulateur AVEC l'accès téléphone (QR code) via un tunnel Cloudflare temporaire.
# L'adresse trycloudflare change à chaque lancement : ce script la lit et la donne au simulateur
# (PPAI_PUBLIC_URL, prioritaire sur le .env). Ctrl+C arrête le simulateur ET le tunnel.
# Attention : tant que ce script tourne, le simulateur est joignable depuis Internet.
$ErrorActionPreference = 'Stop'
$racine = Split-Path -Parent $PSScriptRoot
$cloudflared = @(
  "${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe",
  "$env:ProgramFiles\cloudflared\cloudflared.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $cloudflared) { throw "cloudflared introuvable. Installez-le : winget install --id Cloudflare.cloudflared -e" }

$journal = Join-Path $env:TEMP "pose-parquet-tunnel.log"
Remove-Item $journal -ErrorAction SilentlyContinue
$tunnel = Start-Process -FilePath $cloudflared -ArgumentList @('tunnel', '--no-autoupdate', '--url', 'http://127.0.0.1:8000') `
  -RedirectStandardError $journal -WindowStyle Hidden -PassThru
try {
  $adresse = $null
  for ($i = 0; $i -lt 60 -and -not $adresse; $i++) {
    Start-Sleep -Seconds 1
    if (Test-Path $journal) {
      $m = Select-String -Path $journal -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' | Select-Object -First 1
      if ($m) { $adresse = $m.Matches[0].Value }
    }
  }
  if (-not $adresse) { throw "Le tunnel n'a pas donné d'adresse (voir $journal)." }
  Write-Host "Accès téléphone : $adresse" -ForegroundColor Green
  $env:PPAI_PUBLIC_URL = $adresse
  # Tout arrive du tunnel (127.0.0.1) : la vraie adresse du visiteur, pour la limite par personne.
  if (-not $env:PPAI_RATE_LIMIT_CLIENT_HEADER) { $env:PPAI_RATE_LIMIT_CLIENT_HEADER = 'cf-connecting-ip' }
  Set-Location $racine
  & "$racine\.venv\Scripts\python.exe" -m scripts.product_dev @args
} finally {
  if ($tunnel -and -not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force }
}
