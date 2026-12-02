#!/bin/bash
# Instalador de JM VideoGen para Mac: doble clic. Abre una página con el escaneo de tu Mac y el progreso.
cd "$(dirname "$0")"
PY=/usr/bin/python3
if ! "$PY" -c "import ssl, json, zipfile" >/dev/null 2>&1; then
  echo "Para instalar hace falta Python, que viene con las herramientas de Apple."
  echo "Se abrirá una ventana: elige «Instalar» y, cuando termine, vuelve a abrir este instalador."
  xcode-select --install 2>/dev/null
  read -r -p "Pulsa Enter para cerrar esta ventana."
  exit 1
fi
exec "$PY" instalador/instalar.py
