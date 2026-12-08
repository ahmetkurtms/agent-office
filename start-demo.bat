@echo off
rem UltraCU with demo data: a simulated VM fleet, no clusters needed.
call "%~dp0vm-dashboard\start.bat" --demo %*
