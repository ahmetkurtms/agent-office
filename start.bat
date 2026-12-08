@echo off
rem Starts UltraCU at http://127.0.0.1:8000: the Home page, the VM Dashboard (/vm/) and the Agent Office (/office/).
rem Options are passed on, e.g. start.bat --port 8080. The server is the VM Dashboard backend (vm-dashboard\).
call "%~dp0vm-dashboard\start.bat" %*
