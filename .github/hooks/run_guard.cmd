@echo off
rem Launches the data guard with the job_assistant conda env if present, else python on PATH.
rem Override with the JAA_PYTHON environment variable.
if defined JAA_PYTHON (
  "%JAA_PYTHON%" "%~dp0data_guard.py"
  exit /b %errorlevel%
)
if exist "%USERPROFILE%\anaconda3\envs\job_assistant\python.exe" (
  "%USERPROFILE%\anaconda3\envs\job_assistant\python.exe" "%~dp0data_guard.py"
  exit /b %errorlevel%
)
if exist "%USERPROFILE%\miniconda3\envs\job_assistant\python.exe" (
  "%USERPROFILE%\miniconda3\envs\job_assistant\python.exe" "%~dp0data_guard.py"
  exit /b %errorlevel%
)
python "%~dp0data_guard.py"
exit /b %errorlevel%
