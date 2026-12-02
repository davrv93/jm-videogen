# Prepara Python en Windows y lanza el instalador de JM VideoGen. Funciona en Windows 7, 8, 8.1, 10 y 11.
# Si no hay Python 3.8 o más nuevo, baja el Python portátil oficial (unos 11 MB) dentro de la carpeta del estudio:
# no instala nada en el sistema ni pide permisos de administrador.
# Compatible con PowerShell 2 (el de Windows 7): no usa $PSScriptRoot, Invoke-WebRequest ni Expand-Archive.
$ErrorActionPreference = 'Stop'
$raiz = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)

if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64' -and $env:PROCESSOR_ARCHITEW6432 -ne 'AMD64') {
  Write-Host 'JM VideoGen necesita Windows de 64 bits (x64). Esta PC es de 32 bits o ARM.'
  exit 1
}
$v = [Environment]::OSVersion.Version
$moderno = ($v.Major -gt 6) -or ($v.Major -eq 6 -and $v.Minor -ge 3)   # 8.1, 10 u 11
# Python 3.8 es el último que corre en Windows 7 y 8; desde 8.1 se usa 3.12
$pyver = if ($moderno) { '3.12.8' } else { '3.8.10' }
$pyurl = "https://www.python.org/ftp/python/$pyver/python-$pyver-embed-amd64.zip"

function Bajar($url, $dest) {
  # GitHub y python.org exigen TLS 1.2; Windows 7 no lo usa por defecto
  try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]([int][Net.ServicePointManager]::SecurityProtocol -bor 3072) } catch {}
  $error1 = $null
  try { (New-Object Net.WebClient).DownloadFile($url, $dest); return } catch { $error1 = $_.Exception.Message }
  try { & bitsadmin /transfer jmvideogen /download /priority foreground $url $dest | Out-Null } catch {}
  if (Test-Path $dest) { return }
  throw "No se pudo descargar $url ($error1)"
}

function Descomprimir($zip, $dest) {
  New-Item -ItemType Directory -Force -Path $dest | Out-Null
  if (Get-Command Expand-Archive -ErrorAction SilentlyContinue) { Expand-Archive -Force $zip $dest; return }
  $sh = New-Object -ComObject Shell.Application   # Windows 7 y 8: el descompresor del propio Windows
  $sh.Namespace($dest).CopyHere($sh.Namespace($zip).Items(), 0x14)   # 0x04 sin ventana, 0x10 «sí a todo»
  for ($i = 0; $i -lt 120 -and -not (Test-Path (Join-Path $dest 'python.exe')); $i++) { Start-Sleep -Milliseconds 500 }
}

$py = $null
foreach ($c in @('py', 'python')) {
  try {
    $ok = & $c -c "import sys; print(sys.version_info >= (3, 8) and sys.maxsize > 2**32)" 2>$null
    if ($ok -eq 'True') { $py = (Get-Command $c).Definition; break }
  } catch {}
}
if (-not $py) {
  $dest = Join-Path $raiz 'herramientas\python'
  $exe = Join-Path $dest 'python.exe'
  if (-not (Test-Path $exe)) {
    $manual = Join-Path $raiz 'herramientas\python-embed.zip'   # plan C: la persona lo baja con su navegador
    $zip = if (Test-Path $manual) { $manual } else { Join-Path $env:TEMP 'jmvg-python-embed.zip' }
    if (-not (Test-Path $manual)) {
      Write-Host "Descargando Python $pyver portatil (unos 11 MB)..."
      try { Bajar $pyurl $zip } catch {
        Write-Host ''
        Write-Host 'No se pudo descargar Python. Hazlo a mano:'
        Write-Host "  1. Abre en tu navegador:  $pyurl"
        Write-Host "  2. Guarda el archivo como:  $manual"
        Write-Host '  3. Vuelve a abrir "Instalar JM VideoGen.bat".'
        exit 1
      }
    }
    Descomprimir $zip $dest
    if ($zip -ne $manual) { Remove-Item $zip -ErrorAction SilentlyContinue }
  }
  $py = $exe
}
Write-Host 'Abriendo el instalador en tu navegador (deja esta ventana abierta hasta terminar)...'
& $py (Join-Path $raiz 'instalador\instalar.py')
if ($LASTEXITCODE -ne 0 -and -not $moderno) {
  Write-Host 'Si Python no arranca en Windows 7, instala la actualizacion KB2533623 de Microsoft y vuelve a intentar.'
}
