# Prepara Python en Windows y lanza el instalador de JM VideoGen.
# Si no hay Python 3.10 o más nuevo, baja el Python portátil oficial (unos 11 MB) dentro de la carpeta del estudio:
# no instala nada en el sistema ni pide permisos de administrador.
$ErrorActionPreference = 'Stop'
$raiz = Split-Path -Parent $PSScriptRoot
$py = $null
foreach ($c in @('py', 'python')) {
  try {
    $ok = & $c -c "import sys; print(sys.version_info >= (3, 10))" 2>$null
    if ($ok -eq 'True') { $py = (Get-Command $c).Source; break }
  } catch {}
}
if (-not $py) {
  $dest = Join-Path $raiz 'herramientas\python'
  $exe = Join-Path $dest 'python.exe'
  if (-not (Test-Path $exe)) {
    Write-Host 'Descargando Python portatil (unos 11 MB)...'
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    $zip = Join-Path $env:TEMP 'jmvg-python-embed.zip'
    Invoke-WebRequest -UseBasicParsing 'https://www.python.org/ftp/python/3.12.8/python-3.12.8-embed-amd64.zip' -OutFile $zip
    Expand-Archive -Force $zip $dest
    Remove-Item $zip
  }
  $py = $exe
}
Write-Host "Abriendo el instalador en tu navegador (deja esta ventana abierta hasta terminar)..."
& $py (Join-Path $raiz 'instalador\instalar.py')
