@echo off
setlocal EnableExtensions
set "HERE=%~dp0"
set "GUI=%HERE%osmo_adb_persist_gui.py"

if defined OSMO_PYTHON goto try_env

where pyw >nul 2>nul
if errorlevel 1 goto try_python
for %%V in (3.12 3.13 3.11 3.10) do (
  py -%%V -c "import sys, tkinter; assert sys.version_info >= (3, 10)" >nul 2>nul
  if not errorlevel 1 (
    pyw -%%V "%GUI%" %*
    goto end
  )
)

:try_python
for %%P in (pythonw python) do (
  where %%P >nul 2>nul
  if not errorlevel 1 (
    %%P -c "import sys, tkinter; assert sys.version_info >= (3, 10)" >nul 2>nul
    if not errorlevel 1 (
      %%P "%GUI%" %*
      goto end
    )
  )
)
goto notfound

:try_env
"%OSMO_PYTHON%" -c "import sys, tkinter; assert sys.version_info >= (3, 10)" >nul 2>nul
if not errorlevel 1 (
  "%OSMO_PYTHON%" "%GUI%" %*
  goto end
)

:notfound
echo Python 3.10+ with tkinter was not found.
echo Install Python 3.12 from https://www.python.org/downloads/ and enable "tcl/tk and IDLE".
echo Or set OSMO_PYTHON to a suitable pythonw.exe / python.exe.
echo For diagnostics run: python "%GUI%"
pause
exit /b 1

:end
endlocal
