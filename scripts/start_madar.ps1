$ErrorActionPreference = 'Stop'

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$FrontendDir = Join-Path $ProjectRoot 'frontend'
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'

function Test-TcpPort([int]$Port) {
    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $result = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
        $connected = $result.AsyncWaitHandle.WaitOne(250)
        if (-not $connected) { return $false }
        $client.EndConnect($result)
        return $true
    }
    catch { return $false }
    finally { $client.Dispose() }
}

if (-not (Test-Path $FrontendDir -PathType Container)) { throw "Frontend folder not found: $FrontendDir" }
if (-not (Test-Path $Python -PathType Leaf)) {
    throw "Project virtual environment not found. Create it first: py -3.13 -m venv .venv; .\.venv\Scripts\Activate.ps1; pip install -r requirements.txt"
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { throw 'Node.js/npm is required.' }

# Keep the known API origin fixed because the Vite proxy targets port 8000.
if (Test-TcpPort 8000) {
    try {
        $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 3
    }
    catch {
        throw 'Port 8000 is occupied by a service that did not answer the Madar health check. Stop that process before starting Madar.'
    }
    $ExpectedDatabase = Join-Path $ProjectRoot 'storage\SmartArabicGraderDB.sqlite3'
    if ($health.version -ne '1.6.0' -or [IO.Path]::GetFullPath($health.database_path) -ne [IO.Path]::GetFullPath($ExpectedDatabase)) {
        throw 'Port 8000 is serving another or older Madar instance. Stop the old Backend window, then run this script again.'
    }
    Write-Host 'Current Madar 1.6.0 Backend already responds on port 8000; reusing it.' -ForegroundColor Green
}
else {
    $backendCommand = "Set-Location -LiteralPath '$ProjectRoot'; & '$Python' -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000"
    $backendEncoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($backendCommand))
    Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoExit', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', $backendEncoded) -WorkingDirectory $ProjectRoot | Out-Null
    Write-Host 'Started Madar Backend on http://127.0.0.1:8000' -ForegroundColor Green
}

$FrontendPort = 5173
while ((Test-TcpPort $FrontendPort) -and $FrontendPort -lt 5180) { $FrontendPort++ }
if (Test-TcpPort $FrontendPort) { throw 'Ports 5173 through 5180 are all occupied. Close an old Vite server and retry.' }

$frontendCommand = "Set-Location -LiteralPath '$FrontendDir'; if (-not (Test-Path 'node_modules')) { npm ci; if (`$LASTEXITCODE -ne 0) { throw 'npm ci failed.' } }; npm run dev -- --host 127.0.0.1 --port $FrontendPort"
$frontendEncoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($frontendCommand))
Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoExit', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', $frontendEncoded) -WorkingDirectory $FrontendDir | Out-Null

$Url = "http://127.0.0.1:$FrontendPort/"
Write-Host "`nMADAR FRONTEND: $Url" -ForegroundColor Green
Write-Host 'Keep both terminal windows open while using Madar.' -ForegroundColor Yellow
Start-Sleep -Seconds 4
Start-Process $Url
