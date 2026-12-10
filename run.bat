@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
rem 平时双击「AI Token 浮窗.lnk」打开。这个 bat 只在第一次安装依赖时需要。
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"

rem Python lookup: user Python 3.12, then py -3.12, then other user installs,
rem then py -3, then PATH python.exe. Skip the WindowsApps store stub.
set "PYTHON="
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYTHON=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PYTHON call :from_py -3.12
if not defined PYTHON if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PYTHON=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PYTHON if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" set "PYTHON=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not defined PYTHON if exist "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" set "PYTHON=%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
if not defined PYTHON call :from_py -3
if not defined PYTHON call :from_where
if not defined PYTHON goto :no_python
if not exist "%PYTHON%" goto :no_python

"%PYTHON%" -c "import sys; raise SystemExit(0 if sys.version_info>=(3,10) else 1)"
if errorlevel 1 goto :old_python

"%PYTHON%" -c "import webview" >nul 2>&1
if errorlevel 1 goto :need_deps

:launch
set "PYTHONW=%PYTHON%"
if /I "%PYTHON:~-10%"=="python.exe" set "PYTHONW=%PYTHON:python.exe=pythonw.exe%"
if not exist "%PYTHONW%" set "PYTHONW=%PYTHON%"

if not exist "%~dp0data" mkdir "%~dp0data"
set "FLOAT_EXE=%PYTHONW%"
set "FLOAT_APP=%~dp0app.py"
set "FLOAT_WD=%~dp0"
set "FLOAT_CAP=%TEMP%\ai-token-float-%RANDOM%-%RANDOM%.err"

"%PYTHON%" -c "import os; print('\u4f7f\u7528 Python: '+os.environ.get('FLOAT_EXE',''))"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; try { $exe=$env:FLOAT_EXE; $app=$env:FLOAT_APP; $wd=$env:FLOAT_WD.TrimEnd('\'); $err=$env:FLOAT_CAP; $out=$err+'.out'; $p=Start-Process -FilePath $exe -ArgumentList @('-u',$app) -WorkingDirectory $wd -RedirectStandardError $err -RedirectStandardOutput $out -PassThru; $deadline=(Get-Date).AddSeconds(4); while (-not $p.HasExited -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 200 }; if (-not $p.HasExited) { exit 0 }; if ($null -eq $p.ExitCode -or [int]$p.ExitCode -ne 0) { exit 1 }; exit 0 } catch { try { Set-Content -LiteralPath $env:FLOAT_CAP -Value $_.Exception.Message -Encoding UTF8 } catch {} ; exit 1 }"
if errorlevel 1 goto :fail
exit /b 0

:need_deps
"%PYTHON%" -c "print('\u6b63\u5728\u5b89\u88c5\u4f9d\u8d56...')"
"%PYTHON%" -m pip install --disable-pip-version-check -r "%~dp0requirements.txt"
if errorlevel 1 goto :pip_fail
"%PYTHON%" -c "import webview" >nul 2>&1
if errorlevel 1 goto :import_fail
goto :launch

:no_python
powershell -NoProfile -Command "$dir=Join-Path (Get-Location) 'data'; New-Item -ItemType Directory -Force -Path $dir | Out-Null; $t=[string]::Concat([char]0x672A,[char]0x68C0,[char]0x6D4B,[char]0x5230,' Python 3.10+',[char]0x3002); $u=[string]::Concat([char]0x8BF7,[char]0x5B89,[char]0x88C5,' Python 3.12',[char]0xFF08,'winget install Python.Python.3.12',[char]0xFF09,[char]0x3002,[char]0x0A,[char]0x5373,[char]0x4F7F,[char]0x6CA1,[char]0x6709,[char]0x52A0,[char]0x5165,' PATH',[char]0xFF0C,[char]0x4E5F,[char]0x4F1A,[char]0x67E5,[char]0x627E,[char]0x0A,$env:LOCALAPPDATA,'\Programs\Python\Python312\python.exe'); $msg=$t+[char]0x0A+$u; Set-Content -LiteralPath (Join-Path $dir 'startup.log') -Value $msg -Encoding UTF8; Write-Host $msg; Add-Type -AssemblyName System.Windows.Forms; [void][System.Windows.Forms.MessageBox]::Show($msg,'AI Token',[System.Windows.Forms.MessageBoxButtons]::OK,[System.Windows.Forms.MessageBoxIcon]::Error)"
echo.
pause
exit /b 1

:old_python
"%PYTHON%" -c "import pathlib; root=pathlib.Path(r'%CD%'); log=root/'data'/'startup.log'; log.parent.mkdir(parents=True, exist_ok=True); text='\u627e\u5230\u7684 Python \u7248\u672c\u8fc7\u4f4e\uff0c\u9700\u8981 3.10 \u6216\u66f4\u9ad8\u3002\n'+r'%PYTHON%'; log.write_text(text+'\n', encoding='utf-8'); print(text)"
echo.
pause
exit /b 1

:pip_fail
"%PYTHON%" -c "import pathlib; root=pathlib.Path(r'%CD%'); log=root/'data'/'startup.log'; log.parent.mkdir(parents=True, exist_ok=True); text='\u4f9d\u8d56\u5b89\u88c5\u5931\u8d25\u3002\u8bf7\u68c0\u67e5\u7f51\u7edc\u540e\u91cd\u65b0\u53cc\u51fb run.bat\u3002'; log.write_text(text+'\n', encoding='utf-8'); print(text)"
echo.
pause
exit /b 1

:import_fail
"%PYTHON%" -c "import pathlib; root=pathlib.Path(r'%CD%'); log=root/'data'/'startup.log'; log.parent.mkdir(parents=True, exist_ok=True); text='\u4f9d\u8d56\u5b89\u88c5\u540e\u4ecd\u65e0\u6cd5\u5bfc\u5165 pywebview\u3002'; log.write_text(text+'\n', encoding='utf-8'); print(text)"
echo.
pause
exit /b 1

:fail
"%PYTHON%" -c "import os,pathlib,ctypes; root=pathlib.Path(os.environ['FLOAT_WD']); log=root/'data'/'startup.log'; cap_err=pathlib.Path(os.environ.get('FLOAT_CAP','') or 'missing'); cap_out=pathlib.Path(str(cap_err)+'.out'); log.parent.mkdir(parents=True, exist_ok=True); text=log.read_text(encoding='utf-8', errors='replace').strip() if log.exists() else ''; raw=cap_err.read_text(encoding='utf-8', errors='replace').strip() if cap_err.exists() else ''; raw2=cap_out.read_text(encoding='utf-8', errors='replace').strip() if cap_out.exists() else ''; chunks=[x for x in (raw, raw2) if x]; text=text if text else ('Python: '+os.environ.get('FLOAT_EXE','')+'\n\n'+'\n'.join(chunks) if chunks else '\u8fdb\u7a0b\u5df2\u9000\u51fa\uff0c\u6ca1\u6709\u5199\u5165\u8be6\u7ec6\u539f\u56e0\u3002\nPython: '+os.environ.get('FLOAT_EXE','')); blank=not log.exists() or not log.read_text(encoding='utf-8', errors='replace').strip(); blank and log.write_text(text+'\n', encoding='utf-8'); print('\u542f\u52a8\u5931\u8d25\u3002\u539f\u56e0\u5df2\u5199\u5165 data\\startup.log'); print(text); ctypes.windll.user32.MessageBoxW(0, ('\u542f\u52a8\u5931\u8d25\u3002\u8be6\u60c5\u89c1 data\\startup.log\n\n'+text)[:1500], 'AI Token \u6d6e\u7a97', 0x00050010); print('\u8bf7\u6309\u4efb\u610f\u952e\u5173\u95ed\u6b64\u7a97\u53e3\u3002')"
echo.
pause
exit /b 1

:from_py
set "PYARG=%~1"
set "PYEXE="
if exist "%LOCALAPPDATA%\Programs\Python\Launcher\py.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Launcher\py.exe"
if not defined PYEXE for /f "delims=" %%I in ('where py 2^>nul') do if not defined PYEXE set "PYEXE=%%I"
if not defined PYEXE exit /b 0
set "PYOUT=%TEMP%\ai-token-pyexe.txt"
del "%PYOUT%" >nul 2>&1
"%PYEXE%" %PYARG% -c "import sys; print(sys.executable)" > "%PYOUT%" 2>nul
if errorlevel 1 (
  del "%PYOUT%" >nul 2>&1
  exit /b 0
)
set /p PYTHON=<"%PYOUT%"
del "%PYOUT%" >nul 2>&1
if not exist "%PYTHON%" set "PYTHON="
exit /b 0

:from_where
for /f "delims=" %%I in ('where python 2^>nul') do (
  echo %%I | find /I "WindowsApps" >nul
  if errorlevel 1 if not defined PYTHON set "PYTHON=%%I"
)
exit /b 0
