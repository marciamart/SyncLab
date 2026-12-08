@echo off
REM Teste da IA (E1 do protocolo de avaliacao do TCC).
REM Uso: de dois cliques neste arquivo, ou rode no terminal:
REM      evaluation\teste_llm.bat            (teste completo)
REM      evaluation\teste_llm.bat --dry-run  (ensaio rapido, 8 consultas)
REM Obs.: nao usar "chcp" aqui: ele quebra caminhos com acento (ex.: "Marcia").
cd /d "%~dp0scripts"
set PYTHONIOENCODING=utf-8
py -3 e1_resolver.py %*
echo.
pause
