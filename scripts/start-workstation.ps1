# Run from a normal PowerShell session with Docker Desktop running.
$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '../docker')
try {
    docker --context desktop-linux info --format '{{.ServerVersion}}'
    if ($LASTEXITCODE) { throw 'Docker Desktop is unavailable.' }
    if (!(Test-Path -LiteralPath '.env')) { Copy-Item .env.example .env }
    foreach ($template in Get-ChildItem env -Force -Filter '.env.example.*') {
        $target = Join-Path $template.DirectoryName $template.Name.Replace('.env.example.', '.env.')
        if (!(Test-Path -LiteralPath $target)) { Copy-Item -LiteralPath $template.FullName -Destination $target }
    }
    $compose = @('--context','desktop-linux','compose','-p','orionintel','-f','docker-compose.yml','-f','compose.workstation.yml')
    docker @compose up -d --build fastapi celery_worker prometheus grafana
    if ($LASTEXITCODE) { throw 'Compose startup failed. Review the Docker output above.' }
    $ready = $false
    foreach ($attempt in 1..45) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri http://127.0.0.1:18080/openapi.json -TimeoutSec 3
            if ($response.StatusCode -eq 200) { $ready = $true; break }
        } catch { Start-Sleep -Seconds 2 }
    }
    docker @compose ps
    if (!$ready) { throw 'API readiness timed out. Inspect the fastapi logs in Docker Desktop.' }
    Write-Host 'OrionIntel API: http://127.0.0.1:18080/docs'
    Write-Host 'Prometheus: http://127.0.0.1:19090'
    Write-Host 'Grafana: http://127.0.0.1:13000'
    Write-Host 'Protected routes require your identity provider. Configure model credentials in docker/env/.env.app.'
} finally {
    Pop-Location
}
