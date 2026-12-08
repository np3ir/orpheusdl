# Launcher checks (Windows). Run: pwsh -File docker/aio/tests/test_launcher.ps1
# 1) a music folder with spaces, accents, ＂, $ and ' survives .env + docker compose (Review Focus 2)
#    (compose runs where Docker is: here WSL, else the local docker)
# 2) without a working Docker, Iniciar.bat explains it in plain words and exits non-zero (Review Focus 5)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $PSScriptRoot
$fail = 0
function Ok($m) { Write-Host "ok   $m" }
function Bad($m) { Write-Host "FAIL $m"; $script:fail = 1 }

$env:AIO_LAUNCHER_LIB = '1'
. (Join-Path $here 'iniciar.ps1')
Remove-Item Env:AIO_LAUNCHER_LIB

# --- 1: .env quoting -------------------------------------------------------
$tricky = 'C:\Música\Mis ＂Favoritas＂\Bad Bunny $$ y D''Angelo'
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("aio-launcher-" + [guid]::NewGuid())
New-Item -ItemType Directory $tmp | Out-Null
Copy-Item (Join-Path $here 'compose.yaml') $tmp
Write-EnvFile -Dir $tmp -MusicDir $tricky
# compose config prints its result as compose again, where a literal $ is written $$
$expected = ($tricky -replace '\\', '/') -replace '\$', '$$$$'
$dockerCmd = if (Get-Command docker -ErrorAction SilentlyContinue) { @('docker') } else { @('wsl', '-d', 'Ubuntu-22.04', '-u', 'root', '--', 'docker') }
$dir = if ($dockerCmd[0] -eq 'wsl') { (& wsl -d Ubuntu-22.04 -u root -- wslpath -a ($tmp -replace '\\', '/')).Trim() } else { $tmp }
Push-Location $env:SystemRoot
$json = & $dockerCmd[0] $dockerCmd[1..($dockerCmd.Count - 1)] compose --project-directory $dir -f "$dir/compose.yaml" config --format json 2>$null
Pop-Location
try {
  $src = (($json -join "`n") | ConvertFrom-Json).services.aio.volumes | Where-Object { $_.target -eq '/music' } | ForEach-Object { $_.source }
  if ($src.EndsWith($expected)) { Ok "music folder path survives .env + compose" } else { Bad "path: got '$src', want ...'$expected'" }
} catch { Bad "compose config failed: $json" }
Remove-Item -Recurse -Force $tmp

# --- 2: Docker missing -----------------------------------------------------
$bat = Join-Path $here 'Iniciar.bat'
$env:AIO_NO_PAUSE = '1'
$oldPath = $env:PATH
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot;$env:SystemRoot\System32\WindowsPowerShell\v1.0"
$out = & cmd /c "`"$bat`"" 2>&1 | Out-String
$code = $LASTEXITCODE
$env:PATH = $oldPath
Remove-Item Env:AIO_NO_PAUSE
if ($code -ne 0 -and $out -match 'Docker Desktop') { Ok "no Docker: plain message, exit $code" } else { Bad "no Docker: exit $code, output: $out" }

exit $fail
