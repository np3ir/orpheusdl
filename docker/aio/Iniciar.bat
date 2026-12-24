@echo off
rem elvigilante-aio: doble clic para abrir / double-click to open
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0iniciar.ps1"
set AIO_RC=%ERRORLEVEL%
if not "%AIO_RC%"=="0" if not defined AIO_NO_PAUSE pause
exit /b %AIO_RC%
