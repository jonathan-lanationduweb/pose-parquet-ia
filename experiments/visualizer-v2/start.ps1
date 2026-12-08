$ErrorActionPreference = 'Stop'
$prototypeRoot = $PSScriptRoot
$repositoryRoot = (Resolve-Path (Join-Path $prototypeRoot '..\..')).Path
$pythonPath = Join-Path $repositoryRoot '.venv\Scripts\python.exe'
$analysisReady = $false
try {
    $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 2
    $analysisReady = $health.service -eq 'pose-parquet-ai'
} catch {}
if (-not $analysisReady) {
    # Reuse only the configured, already installed analysis stack. No download.
    $savedFloor = $env:PPAI_EXPERIMENTAL_FLOOR
    $savedHub = $env:HF_HUB_OFFLINE
    $savedTransformers = $env:TRANSFORMERS_OFFLINE
    try {
        $env:PPAI_EXPERIMENTAL_FLOOR = '1'
        $env:HF_HUB_OFFLINE = '1'
        $env:TRANSFORMERS_OFFLINE = '1'
        Start-Process -FilePath $pythonPath -ArgumentList @('-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8000') -WorkingDirectory $repositoryRoot -WindowStyle Hidden
    } finally {
        $env:PPAI_EXPERIMENTAL_FLOOR = $savedFloor
        $env:HF_HUB_OFFLINE = $savedHub
        $env:TRANSFORMERS_OFFLINE = $savedTransformers
    }
}
$existing = Get-NetTCPConnection -LocalPort 8896 -State Listen -ErrorAction SilentlyContinue
if (-not $existing) {
    Start-Process -FilePath $pythonPath -ArgumentList @('experiments/visualizer-v2/server.py') -WorkingDirectory $repositoryRoot -WindowStyle Hidden
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        Start-Sleep -Milliseconds 200
        try {
            $response = Invoke-WebRequest -Uri 'http://127.0.0.1:8896/experiments/visualizer-v2/data/manifest.json' -UseBasicParsing
            if ($response.StatusCode -eq 200) { break }
        } catch {}
    }
}
Start-Process 'http://127.0.0.1:8896/tools/visualizer-v2.html'
