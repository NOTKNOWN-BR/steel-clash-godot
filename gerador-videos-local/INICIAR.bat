@echo off
REM ============================================================
REM  GERADOR DE VIDEOS LOCAL - INICIAR - 1 clique
REM  Abre o instalador numa janela que NAO fecha sozinha.
REM  Se der erro, a janela fica aberta mostrando o erro.
REM  E tudo que acontece e gravado em DIAGNOSTICO.txt,
REM  na mesma pasta, pra voce me mandar se travar.
REM ============================================================
start "" cmd /k call "%~dp0RODAR.bat"
