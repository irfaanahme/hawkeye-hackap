@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
set "PYTHON=.venv\Scripts\python.exe"
if exist "%PYTHON%" (
    "%PYTHON%" -c "import cv2, imageio_ffmpeg, fastapi, uvicorn" >nul 2>&1
    if not errorlevel 1 goto launch
)
set "TARGET=x86_64-pc-windows-msvc"
set "UV_HASH=297b3881fe1adfb922becc2c1613202abb41dc83ea5ff43d472aa087ca1f8683"
set "UV=.runtime\uv.exe"
if not exist "%UV%" (
    if not exist ".runtime" mkdir ".runtime"
    echo First launch: downloading the Python setup tool.
    curl.exe -fsSL --retry 2 "https://releases.astral.sh/github/uv/releases/download/0.13.10/uv-%TARGET%.zip" -o ".runtime\uv-setup.zip"
    if errorlevel 1 goto failed
    powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $zip=[IO.Path]::GetFullPath('.runtime\uv-setup.zip'); $staged=[IO.Path]::GetFullPath('.runtime\uv.new'); $sha=[Security.Cryptography.SHA256]::Create(); $stream=[IO.File]::OpenRead($zip); try { $hash=[BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','') } finally { $stream.Dispose(); $sha.Dispose() }; if ($hash -ne $env:UV_HASH) { throw 'uv download checksum mismatch' }; Add-Type -AssemblyName System.IO.Compression.FileSystem; $archive=[IO.Compression.ZipFile]::OpenRead($zip); try { [IO.Compression.ZipFileExtensions]::ExtractToFile($archive.GetEntry('uv.exe'),$staged,$true) } finally { $archive.Dispose() }; [IO.File]::Move($staged,[IO.Path]::GetFullPath('.runtime\uv.exe')); [IO.File]::Delete($zip)"
    if errorlevel 1 goto failed
)
if not exist "%UV%" goto failed
set "UV_PYTHON_INSTALL_DIR=%CD%\.runtime\python"
set "UV_CACHE_DIR=%CD%\.runtime\cache"
set "UV_SYSTEM_CERTS=true"
echo Setting up HawkEye in this folder.
"%UV%" venv --clear --python 3.12 .venv
if errorlevel 1 goto failed
"%UV%" pip install --python "%PYTHON%" --only-binary :all: --require-hashes -r portable\requirements-core.txt
if errorlevel 1 goto failed

:launch
"%PYTHON%" -m portable.launch %*
if errorlevel 1 goto failed
exit /b 0

:failed
echo HawkEye could not start. Follow the troubleshooting steps in START HERE.txt.
pause
exit /b 1
