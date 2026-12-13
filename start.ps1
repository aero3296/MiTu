$ErrorActionPreference = "Stop"

docker compose up -d --build --wait
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host ""
Write-Host "觅途已启动" -ForegroundColor Green
Write-Host "  Frontend: http://127.0.0.1:8088"
Write-Host "  Health: http://127.0.0.1:8088/health"
Write-Host "  API base: http://127.0.0.1:8088/api"
