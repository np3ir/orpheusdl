# elvigilante-aio launcher for Windows (started by Iniciar.bat). Windows PowerShell 5.1 compatible.
# 1) checks Docker  2) asks for the music folder the first time (.env)  3) gets the latest
# version and starts it  4) opens the page. Accounts are kept: never "down -v".
$ErrorActionPreference = 'Stop'
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Guide = 'https://djelvigilante.com/aio'

function Write-EnvFile([string]$Dir, [string]$MusicDir) {
  # compose .env: double quotes, forward slashes (no backslash escapes) and $ doubled
  $value = ($MusicDir -replace '\\', '/') -replace '\$', '$$$$'
  $lines = @()
  $envFile = Join-Path $Dir '.env'
  if (Test-Path $envFile) {
    $lines = @(Get-Content -LiteralPath $envFile -Encoding UTF8 | Where-Object { $_ -notmatch '^\s*MUSIC_DIR\s*=' })
  }
  $lines += 'MUSIC_DIR="' + $value + '"'
  [IO.File]::WriteAllText($envFile, (($lines -join "`n") + "`n"), (New-Object Text.UTF8Encoding $false))
}

function Get-EnvValue([string]$Dir, [string]$Name) {
  $envFile = Join-Path $Dir '.env'
  if (-not (Test-Path $envFile)) { return $null }
  foreach ($l in Get-Content -LiteralPath $envFile -Encoding UTF8) {
    if ($l -match ('^\s*' + $Name + '\s*=\s*"?([^"]*)"?\s*$')) { return $Matches[1] }
  }
  return $null
}

function Select-MusicFolder {
  Add-Type -AssemblyName System.Windows.Forms
  $d = New-Object System.Windows.Forms.FolderBrowserDialog
  $d.Description = 'Elige la carpeta donde se guarda tu musica / Choose your music folder'
  $d.ShowNewFolderButton = $true
  if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { return $d.SelectedPath }
  return $null
}

function Stop-WithMessage([string]$Text, [int]$Code) {
  Write-Host ''
  Write-Host $Text -ForegroundColor Yellow
  Write-Host ("Guia / Guide: " + $Guide)
  exit $Code
}

function Test-Docker {
  if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { return 'missing' }
  & docker info *> $null
  if ($LASTEXITCODE -eq 0) { return 'ok' }
  return 'stopped'
}

if ($env:AIO_LAUNCHER_LIB) { return }   # tests load only the functions above

Set-Location -LiteralPath $Here
Write-Host 'El Vigilante - Descargas'

$state = Test-Docker
if ($state -eq 'missing') {
  Stop-WithMessage ("No encuentro Docker. Instala Docker Desktop y vuelve a abrir Iniciar.`n" +
                    "Docker is not installed. Install Docker Desktop and open Iniciar again.") 2
}
if ($state -eq 'stopped') {
  $exe = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
  if (Test-Path $exe) {
    Write-Host 'Abriendo Docker Desktop... / Starting Docker Desktop...'
    Start-Process -FilePath $exe
    for ($i = 0; $i -lt 60 -and $state -ne 'ok'; $i++) { Start-Sleep -Seconds 3; $state = Test-Docker }
  }
  if ($state -ne 'ok') {
    Stop-WithMessage ("Docker Desktop no esta funcionando. Abrelo y espera a que diga 'Running'. Si no arranca, " +
                      "activa la virtualizacion en la BIOS (ver la guia).`n" +
                      "Docker Desktop is not running. Open it and wait for 'Running'. If it does not start, " +
                      "turn on virtualization in the BIOS (see the guide).") 3
  }
}

if (-not (Get-EnvValue $Here 'MUSIC_DIR')) {
  Write-Host 'Elige la carpeta de tu musica... / Choose your music folder...'
  $folder = Select-MusicFolder
  if (-not $folder) { Stop-WithMessage 'No elegiste carpeta. / No folder chosen.' 4 }
  Write-EnvFile -Dir $Here -MusicDir $folder
}

Write-Host 'Buscando la version nueva... / Checking for a new version...'
& docker compose pull
if ($LASTEXITCODE -ne 0) { Write-Host '(sin conexion: uso la version que ya tienes / offline: using the version you have)' }
& docker compose up -d
if ($LASTEXITCODE -ne 0) { Stop-WithMessage 'No se pudo arrancar. / Could not start.' 5 }

$port = Get-EnvValue $Here 'AIO_PORT'
if (-not $port) { $port = '8765' }
$url = "http://localhost:$port"
for ($i = 0; $i -lt 45; $i++) {
  try {
    $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 "$url/health"
    if ($r.StatusCode -eq 200) { Start-Process $url; Write-Host "Listo: $url / Ready: $url"; exit 0 }
  } catch { }
  Start-Sleep -Seconds 2
}
& docker compose logs --tail 30
Stop-WithMessage 'La pagina no respondio. / The page did not answer.' 6
