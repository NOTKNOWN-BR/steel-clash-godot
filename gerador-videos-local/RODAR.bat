@echo off
REM ============================================================
REM  GERADOR DE VIDEOS LOCAL - RODAR
REM  Aberto pelo INICIAR.bat numa janela que nao fecha sozinha.
REM  Instala sozinho o que falta - Python, ffmpeg e as
REM  bibliotecas - e abre o app no navegador. Tudo gratis.
REM  Na primeira vez demora alguns minutos por causa dos downloads.
REM  Depois, e so clicar no INICIAR de novo que abre direto.
REM  IMPORTANTE: extraia o zip numa pasta antes de clicar.
REM  Nao rode o arquivo de dentro do zip.
REM  Tudo que acontece aqui e gravado em DIAGNOSTICO.txt,
REM  na mesma pasta. Se travar, manda esse arquivo pra mim.
REM  Nao apague o arquivo baixar-ffmpeg.ps1, ele faz parte
REM  da instalacao do ffmpeg.
REM  Parenteses so dentro dos comandos do PowerShell, entre aspas.
REM  Correcao 13/12/2026: busca do Python refeita. Antes, mesmo
REM  com o Python 3.12 instalado e reinstalado com exito pelo
REM  winget, a busca nao achava o arquivo: PATH velho na janela
REM  ja aberta, registro lido via PowerShell com encoding que o
REM  set /p nao lia direito e poucos caminhos testados, sem log.
REM  Agora: PATH atualizado na hora, launcher py, registro via
REM  reg query, caminhos padrao, varredura Python3* e ate perfil
REM  de outro usuario do Windows. Cada candidato testado e o
REM  motivo da falha vao para o DIAGNOSTICO.txt. So instala se
REM  realmente nao achar nenhum Python 3.11/3.12/3.13 valido.
REM  Estrategia 13/12/2026 (2a falha no PC dele): Python oficial
REM  EMBUTIDO na pasta python\ ao lado do app, usado PRIMEIRO.
REM  Zero busca no sistema, zero winget, zero PATH/registro.
REM  A busca antiga so entra se o embutido faltar ou nao rodar.
REM  Causa provavel do Python do sistema nao ser achado/executado:
REM  PATH/registro/perfil ou antivirus bloqueando - registrado no
REM  DIAGNOSTICO; o embutido contorna tudo isso.
REM ============================================================
title Gerador de Videos Local
cd /d "%~dp0"
echo %date% %time% - RODAR iniciado >> "%~dp0DIAGNOSTICO.txt"
set "PF86=%ProgramFiles(x86)%"

echo.
echo  GERADOR DE VIDEOS LOCAL - tudo gratis
echo  Esta janela vai ficar aberta, e normal. Nao fecha ela.
echo.

REM ---------- 1. ACHAR UM PYTHON DE VERDADE ----------
set "PY="
set "PASSO=1"
set "PATH_ATUALIZADO="
echo Procurando o Python...
echo Procurando o Python... >> "%~dp0DIAGNOSTICO.txt"

REM ---------- 0. PYTHON EMBUTIDO (primeiro, sempre) ----------
set "APP_PY="
set "USANDO_EMBUTIDO="
if not exist "%~dp0python\python.exe" goto sem_embutido
echo Python embutido encontrado na pasta do app. Testando... >> "%~dp0DIAGNOSTICO.txt"
"%~dp0python\python.exe" --version > "%TEMP%\ver-embutido.txt" 2>&1
set "RC=%ERRORLEVEL%"
echo   embutido --version retornou %RC%: >> "%~dp0DIAGNOSTICO.txt"
type "%TEMP%\ver-embutido.txt" >> "%~dp0DIAGNOSTICO.txt"
if not "%RC%"=="0" goto embutido_falhou
findstr /B /C:"Python 3.12" "%TEMP%\ver-embutido.txt" >nul 2>&1
if errorlevel 1 goto embutido_falhou
set PY="%~dp0python\python.exe"
set APP_PY="%~dp0python\python.exe"
set "USANDO_EMBUTIDO=1"
echo [OK] Usando o Python embutido do pacote - sem depender do sistema.
echo Usando Python embutido: %PY% >> "%~dp0DIAGNOSTICO.txt"
goto tem_python
:embutido_falhou
echo O Python embutido nao rodou. Caindo para a busca no sistema. >> "%~dp0DIAGNOSTICO.txt"
goto procura_sistema
:sem_embutido
echo Pasta python\ nao encontrada. Caindo para a busca no sistema. >> "%~dp0DIAGNOSTICO.txt"
:procura_sistema

:procura_python
set "PY="
if defined PATH_ATUALIZADO goto procura_sem_path
set "PATH_ATUALIZADO=1"
set "PATH=%LOCALAPPDATA%\Programs\Python\Launcher;%LOCALAPPDATA%\Programs\Python\Python312;%LOCALAPPDATA%\Programs\Python\Python313;%LOCALAPPDATA%\Programs\Python\Python311;%PATH%"
echo PATH da janela atualizado com as pastas padrao do Python >> "%~dp0DIAGNOSTICO.txt"

:procura_sem_path
echo Busca de Python, passo %PASSO% de 4 >> "%~dp0DIAGNOSTICO.txt"
REM --- 1a. Launcher py no PATH ---
where py > "%TEMP%\where-py.txt" 2>&1
set "RC=%ERRORLEVEL%"
echo where py retornou %RC%: >> "%~dp0DIAGNOSTICO.txt"
type "%TEMP%\where-py.txt" >> "%~dp0DIAGNOSTICO.txt"
if not "%RC%"=="0" goto tenta_launcher_arquivo
py --list-paths >> "%~dp0DIAGNOSTICO.txt" 2>&1
for /f "usebackq delims=" %%P in ("%TEMP%\where-py.txt") do if not defined PY call :tenta_launcher "%%P"
if defined PY goto tem_python
call :tenta_comando "py -3.12"
if defined PY goto tem_python
call :tenta_comando "py -3.13"
if defined PY goto tem_python
call :tenta_comando "py -3.11"
if defined PY goto tem_python

:tenta_launcher_arquivo
REM --- 1b. Launcher py.exe nos lugares padrao ---
call :tenta_launcher "%SystemRoot%\py.exe"
if defined PY goto tem_python
call :tenta_launcher "%LOCALAPPDATA%\Programs\Python\Launcher\py.exe"
if defined PY goto tem_python
call :tenta_launcher "%ProgramFiles%\Python\Launcher\py.exe"
if defined PY goto tem_python

REM --- 1c. python no PATH ---
where python > "%TEMP%\where-python.txt" 2>&1
set "RC=%ERRORLEVEL%"
echo where python retornou %RC%: >> "%~dp0DIAGNOSTICO.txt"
type "%TEMP%\where-python.txt" >> "%~dp0DIAGNOSTICO.txt"
if not "%RC%"=="0" goto tenta_registro
for /f "usebackq delims=" %%P in ("%TEMP%\where-python.txt") do if not defined PY call :tenta_arquivo "%%P"
if defined PY goto tem_python
call :tenta_comando "python"
if defined PY goto tem_python

:tenta_registro
REM --- 1d. Registro do Windows, via reg query ---
REM reg query nao tem o problema de encoding da saida do
REM PowerShell redirecionada, que o set /p lia torto.
call :tenta_registro_chave "HKCU\Software\Python\PythonCore"
if defined PY goto tem_python
call :tenta_registro_chave "HKLM\Software\Python\PythonCore"
if defined PY goto tem_python
call :tenta_registro_chave "HKLM\Software\WOW6432Node\Python\PythonCore"
if defined PY goto tem_python

REM --- 1e. Caminhos padrao de instalacao ---
call :tenta_arquivo "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if defined PY goto tem_python
call :tenta_arquivo "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if defined PY goto tem_python
call :tenta_arquivo "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if defined PY goto tem_python
call :tenta_arquivo "%ProgramFiles%\Python312\python.exe"
if defined PY goto tem_python
call :tenta_arquivo "%ProgramFiles%\Python313\python.exe"
if defined PY goto tem_python
call :tenta_arquivo "%ProgramFiles%\Python311\python.exe"
if defined PY goto tem_python
call :tenta_arquivo "%PF86%\Python312\python.exe"
if defined PY goto tem_python
call :tenta_arquivo "C:\Python312\python.exe"
if defined PY goto tem_python
call :tenta_arquivo "C:\Python313\python.exe"
if defined PY goto tem_python
call :tenta_arquivo "C:\Python311\python.exe"
if defined PY goto tem_python

REM --- 1f. Varredura: qualquer Python3* nas pastas padrao ---
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if not defined PY call :tenta_arquivo "%%D\python.exe"
if defined PY goto tem_python
for /d %%D in ("%ProgramFiles%\Python3*") do if not defined PY call :tenta_arquivo "%%D\python.exe"
if defined PY goto tem_python
for /d %%D in ("C:\Python3*") do if not defined PY call :tenta_arquivo "%%D\python.exe"
if defined PY goto tem_python

REM --- 1g. Perfil de outro usuario do Windows ---
REM Se o winget/instalador rodou elevado com outra conta, o
REM Python pode ter ido para o perfil dela, nao para o seu.
for /d %%U in ("C:\Users\*") do for /d %%D in ("%%U\AppData\Local\Programs\Python\Python3*") do if not defined PY call :tenta_arquivo "%%D\python.exe"
if defined PY goto tem_python

echo Nenhum candidato de Python passou no teste. >> "%~dp0DIAGNOSTICO.txt"
goto nao_achou_python

REM ---------- SUB-ROTINAS DA BUSCA ----------
:tenta_comando
set "PY=%~1"
call :testa_py
goto :eof

:tenta_launcher
echo "Candidato launcher: %~1" >> "%~dp0DIAGNOSTICO.txt"
if exist "%~1" goto tenta_launcher_existe
echo   nao existe >> "%~dp0DIAGNOSTICO.txt"
goto :eof
:tenta_launcher_existe
set "PY="%~1" -3.12"
call :testa_py
if defined PY goto :eof
set "PY="%~1" -3.13"
call :testa_py
if defined PY goto :eof
set "PY="%~1" -3.11"
call :testa_py
goto :eof

:tenta_arquivo
echo "Candidato: %~1" >> "%~dp0DIAGNOSTICO.txt"
if exist "%~1" goto tenta_arquivo_existe
echo   nao existe >> "%~dp0DIAGNOSTICO.txt"
goto :eof
:tenta_arquivo_existe
set "PY="%~1""
call :testa_py
goto :eof

:tenta_registro_chave
echo "Registro: %~1" >> "%~dp0DIAGNOSTICO.txt"
reg query "%~1" /s /v ExecutablePath > "%TEMP%\reg-python.txt" 2>nul
set "RC=%ERRORLEVEL%"
echo   reg query retornou %RC% >> "%~dp0DIAGNOSTICO.txt"
type "%TEMP%\reg-python.txt" >> "%~dp0DIAGNOSTICO.txt"
if not "%RC%"=="0" goto :eof
for /f "tokens=2,*" %%A in ('findstr /C:"ExecutablePath" "%TEMP%\reg-python.txt"') do if not defined PY call :tenta_arquivo "%%B"
goto :eof

:testa_py
echo "Testando: %PY%" >> "%~dp0DIAGNOSTICO.txt"
%PY% --version > "%TEMP%\ver-python.txt" 2>&1
set "RC=%ERRORLEVEL%"
echo   --version retornou %RC%: >> "%~dp0DIAGNOSTICO.txt"
type "%TEMP%\ver-python.txt" >> "%~dp0DIAGNOSTICO.txt"
findstr /B /C:"Python 3.12" "%TEMP%\ver-python.txt" >nul 2>&1
if not errorlevel 1 goto testa_py_ok
findstr /B /C:"Python 3.13" "%TEMP%\ver-python.txt" >nul 2>&1
if not errorlevel 1 goto testa_py_ok
findstr /B /C:"Python 3.11" "%TEMP%\ver-python.txt" >nul 2>&1
if not errorlevel 1 goto testa_py_ok
echo   invalido, falso ou versao sem suporte - ignorando >> "%~dp0DIAGNOSTICO.txt"
set "PY="
goto :eof
:testa_py_ok
echo   OK, Python valido >> "%~dp0DIAGNOSTICO.txt"
goto :eof

:nao_achou_python
if "%PASSO%"=="1" goto instalar_python
if "%PASSO%"=="2" goto reinstalar_python
if "%PASSO%"=="3" goto baixar_python_oficial
echo Nao consegui achar nem instalar o Python 3.12.
echo Python nao achado depois de todas as tentativas >> "%~dp0DIAGNOSTICO.txt"
goto fim_erro

:instalar_python
set "PASSO=2"
echo Python nao encontrado. Tentando instalar sozinho...
echo Python nao encontrado, instalando via winget >> "%~dp0DIAGNOSTICO.txt"
where winget >nul 2>&1
if errorlevel 1 goto baixar_python_oficial
winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements
set "RC=%ERRORLEVEL%"
echo winget install retornou %RC% >> "%~dp0DIAGNOSTICO.txt"
goto procura_python

:reinstalar_python
set "PASSO=3"
echo O Python consta instalado, mas o arquivo dele nao apareceu.
echo Reinstalando o Python 3.12 de verdade, espera um pouco...
echo Python registrado mas nao achado, reinstalando com --force >> "%~dp0DIAGNOSTICO.txt"
where winget >nul 2>&1
if errorlevel 1 goto baixar_python_oficial
winget install -e --id Python.Python.3.12 --force --scope user --accept-source-agreements --accept-package-agreements
set "RC=%ERRORLEVEL%"
echo winget install --force retornou %RC% >> "%~dp0DIAGNOSTICO.txt"
goto procura_python

:baixar_python_oficial
if "%PASSO%"=="4" goto nao_achou_python
set "PASSO=4"
echo Baixando o Python 3.12 do site oficial python.org...
echo Baixando Python oficial do python.org >> "%~dp0DIAGNOSTICO.txt"
powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue';[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12;Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe' -OutFile '%TEMP%\python-3.12.10-amd64.exe'"
set "RC=%ERRORLEVEL%"
echo Download do instalador oficial retornou %RC% >> "%~dp0DIAGNOSTICO.txt"
if exist "%TEMP%\python-3.12.10-amd64.exe" goto instalador_baixado
echo Instalador oficial nao foi baixado. >> "%~dp0DIAGNOSTICO.txt"
goto nao_achou_python
:instalador_baixado
set "TAM_INSTALADOR=0"
for %%F in ("%TEMP%\python-3.12.10-amd64.exe") do set "TAM_INSTALADOR=%%~zF"
echo Instalador oficial baixado, tamanho: %TAM_INSTALADOR% bytes >> "%~dp0DIAGNOSTICO.txt"
if %TAM_INSTALADOR% LSS 10000000 goto instalador_cortado
echo Instalando o Python 3.12, espera um pouco...
start /wait "" "%TEMP%\python-3.12.10-amd64.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 Include_pip=1
set "RC=%ERRORLEVEL%"
echo Instalador oficial terminou com codigo %RC% >> "%~dp0DIAGNOSTICO.txt"
timeout /t 3 /nobreak >nul
goto procura_python
:instalador_cortado
echo Instalador oficial veio cortado ou vazio, nao vou rodar. >> "%~dp0DIAGNOSTICO.txt"
goto nao_achou_python

:tem_python
echo [OK] Python: %PY%
%PY% --version
%PY% --version >> "%~dp0DIAGNOSTICO.txt" 2>&1

REM ---------- 2. FFMPEG ----------
where ffmpeg >nul 2>&1
if not errorlevel 1 goto tem_ffmpeg
if exist "%~dp0ffmpeg\bin\ffmpeg.exe" goto ffmpeg_local
echo.
echo ffmpeg nao encontrado. Baixando sozinho - uns 80 MB...
echo Baixando ffmpeg >> "%~dp0DIAGNOSTICO.txt"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0baixar-ffmpeg.ps1"
if exist "%~dp0ffmpeg\bin\ffmpeg.exe" goto ffmpeg_local
echo Tentando instalar o ffmpeg pelo winget...
where winget >nul 2>&1
if errorlevel 1 goto sem_ffmpeg
winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements
set "RC=%ERRORLEVEL%"
echo winget ffmpeg retornou %RC% >> "%~dp0DIAGNOSTICO.txt"
if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe" set "PATH=%LOCALAPPDATA%\Microsoft\WinGet\Links;%PATH%"
where ffmpeg >nul 2>&1
if not errorlevel 1 goto tem_ffmpeg
for /d %%D in ("%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*") do if exist "%%D\ffmpeg.exe" set "PATH=%%D;%PATH%"
where ffmpeg >nul 2>&1
if not errorlevel 1 goto tem_ffmpeg
goto sem_ffmpeg

:ffmpeg_local
set "PATH=%~dp0ffmpeg\bin;%PATH%"

:tem_ffmpeg
echo [OK] ffmpeg pronto.
echo ffmpeg pronto >> "%~dp0DIAGNOSTICO.txt"
goto ffmpeg_ok

:sem_ffmpeg
echo.
echo Nao consegui instalar o ffmpeg sozinho.
echo Instala manual: https://www.gyan.dev/ffmpeg/builds/
echo Baixa o release essentials, extrai e coloca a pasta bin no PATH,
echo ou roda no terminal: winget install ffmpeg
echo Depois clica no INICIAR outra vez.
echo ffmpeg nao instalado >> "%~dp0DIAGNOSTICO.txt"
goto fim_erro

:ffmpeg_ok
if defined USANDO_EMBUTIDO goto deps_embutido

REM ---------- 3. AMBIENTE VIRTUAL + DEPENDENCIAS ----------
if exist "venv\Scripts\python.exe" venv\Scripts\python.exe --version > "%TEMP%\ver-venv.txt" 2>&1
if exist "venv\Scripts\python.exe" findstr /C:"Python 3.12" "%TEMP%\ver-venv.txt" >nul 2>&1
if exist "venv\Scripts\python.exe" if not errorlevel 1 goto venv_pronto
if exist "venv\Scripts\python.exe" findstr /C:"Python 3.13" "%TEMP%\ver-venv.txt" >nul 2>&1
if exist "venv\Scripts\python.exe" if not errorlevel 1 goto venv_pronto
if exist "venv\Scripts\python.exe" findstr /C:"Python 3.11" "%TEMP%\ver-venv.txt" >nul 2>&1
if exist "venv\Scripts\python.exe" if not errorlevel 1 goto venv_pronto
if exist "venv\Scripts\python.exe" echo O ambiente do app esta com um Python sem suporte a voz clonada. Recriando com o Python escolhido acima...
REM Fecha o app se ele estiver aberto com o ambiente velho,
REM senao o Windows nao deixa apagar a pasta venv.
if exist "venv\Scripts\python.exe" powershell -NoProfile -Command "Get-Process python -ErrorAction SilentlyContinue | Where-Object Path -like '%~dp0*' | Stop-Process -Force -ErrorAction SilentlyContinue"
if exist "venv\Scripts\python.exe" timeout /t 3 /nobreak >nul
if exist "venv\Scripts\python.exe" rmdir /s /q venv
echo.
echo Criando o ambiente do app - primeira vez...
echo Criando venv >> "%~dp0DIAGNOSTICO.txt"
%PY% -m venv venv
if errorlevel 1 goto erro_venv
echo Instalando as bibliotecas - pode demorar alguns minutos...
echo Instalando dependencias >> "%~dp0DIAGNOSTICO.txt"
venv\Scripts\python.exe -m pip install --upgrade pip
venv\Scripts\python.exe -m pip install -r requirements.txt
if not errorlevel 1 goto deps_ok
echo A instalacao completa falhou. Tentando so com o essencial...
echo pip completo falhou, tentando essencial >> "%~dp0DIAGNOSTICO.txt"
venv\Scripts\python.exe -m pip install "gradio>=4.0" "edge-tts>=6.1" "pillow>=10.0" "numpy>=1.26" "yt-dlp>=2024.1.1"
if errorlevel 1 goto erro_deps
echo [OK] Bibliotecas essenciais instaladas.
goto venv_pronto

:erro_venv
echo.
echo Falhou ao criar o ambiente. Tenta rodar como administrador.
echo Botao direito no INICIAR - Executar como administrador.
echo Erro ao criar venv >> "%~dp0DIAGNOSTICO.txt"
goto fim_erro

:erro_deps
echo.
echo Falhou ao instalar as bibliotecas. Confere a internet
echo e roda o INICIAR de novo.
echo Erro ao instalar dependencias >> "%~dp0DIAGNOSTICO.txt"
goto fim_erro

:deps_ok
echo [OK] Bibliotecas instaladas.
echo Dependencias instaladas >> "%~dp0DIAGNOSTICO.txt"


REM ---------- 3B. DEPENDENCIAS NO PYTHON EMBUTIDO ----------
REM Embed nao tem venv nem ensurepip: pip via get-pip.py e
REM bibliotecas direto em python\Lib\site-packages.
:deps_embutido
call :testa_imports
if not errorlevel 1 goto deps_embutido_ok
echo.
echo Primeira vez: instalando as bibliotecas no Python embutido.
echo Pode demorar alguns minutos - e so na primeira vez.
echo Instalando dependencias no embutido >> "%~dp0DIAGNOSTICO.txt"
%APP_PY% -m pip --version >nul 2>&1
if not errorlevel 1 goto pip_pronto
echo Instalando o pip no Python embutido...
%APP_PY% "%~dp0python\get-pip.py" --no-warn-script-location
set "RC=%ERRORLEVEL%"
echo get-pip retornou %RC% >> "%~dp0DIAGNOSTICO.txt"
if not "%RC%"=="0" goto erro_deps
:pip_pronto
%APP_PY% -m pip install --upgrade pip --no-warn-script-location
%APP_PY% -m pip install -r "%~dp0requirements.txt" --no-warn-script-location
set "RC=%ERRORLEVEL%"
echo pip install requirements retornou %RC% >> "%~dp0DIAGNOSTICO.txt"
if "%RC%"=="0" goto confere_imports
echo A instalacao completa falhou. Tentando so com o essencial...
echo pip completo falhou, tentando essencial >> "%~dp0DIAGNOSTICO.txt"
%APP_PY% -m pip install "gradio>=4.0" "edge-tts>=6.1" "pillow>=10.0" "numpy>=1.26" "yt-dlp>=2024.1.1" --no-warn-script-location
set "RC=%ERRORLEVEL%"
echo pip essencial retornou %RC% >> "%~dp0DIAGNOSTICO.txt"
if not "%RC%"=="0" goto erro_deps
:confere_imports
call :testa_imports
if errorlevel 1 goto erro_deps
:deps_embutido_ok
echo [OK] Bibliotecas prontas no Python embutido.
echo Dependencias do embutido OK >> "%~dp0DIAGNOSTICO.txt"
goto abre_app

:testa_imports
%APP_PY% -c "import gradio, edge_tts, PIL, numpy, yt_dlp; print('imports ok')" > "%TEMP%\imports.txt" 2>&1
set "RC=%ERRORLEVEL%"
echo Teste de imports retornou %RC%: >> "%~dp0DIAGNOSTICO.txt"
type "%TEMP%\imports.txt" >> "%~dp0DIAGNOSTICO.txt"
exit /b %RC%

:venv_pronto
echo [OK] Ambiente pronto.
set APP_PY=venv\Scripts\python.exe

REM ---------- 4. ABRIR O APP ----------
echo.
echo Abrindo o app no navegador...
echo Endereco: http://127.0.0.1:7860
echo Nao fecha esta janela enquanto estiver usando o app.
echo.
:abre_app
if "%GERADOR_SEM_NAVEGADOR%"=="1" goto roda_app
start "" /min cmd /c "timeout /t 15 /nobreak >nul & start http://127.0.0.1:7860"
:roda_app
echo Rodando app.py com %APP_PY% >> "%~dp0DIAGNOSTICO.txt"
%APP_PY% "%~dp0app.py"
echo.
echo O app foi fechado. Pode fechar esta janela.
echo App encerrado >> "%~dp0DIAGNOSTICO.txt"
goto fim

:fim_erro
echo.
echo Se travou aqui, manda o arquivo DIAGNOSTICO.txt pra mim
echo que eu vejo onde parou. A janela vai ficar aberta.
if "%GERADOR_TESTE%"=="1" exit /b 1
pause
exit /b 1

:fim
if "%GERADOR_TESTE%"=="1" exit /b 0
pause
