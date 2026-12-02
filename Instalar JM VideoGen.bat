@echo off
rem Instalador de JM VideoGen para Windows: doble clic. Abre una pagina con el escaneo de tu PC y el progreso.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "instalador\preparar-windows.ps1"
if errorlevel 1 pause
