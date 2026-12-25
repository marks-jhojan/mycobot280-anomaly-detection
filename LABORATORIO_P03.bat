@echo off
rem Sesion de laboratorio P03 desde Windows. Uso: doble clic, o LABORATORIO_P03.bat IP
setlocal
set "IP=%~1"
if "%IP%"=="" set "IP=192.168.137.19"
set "KIT=%~dp0."
echo Robot: er@%IP%   (se pedira la clave del robot 3 veces: copiar, trabajar, traer datos)
echo.
echo [1/3] Copiando el codigo al robot. No se tocan los datos ni la configuracion que ya tenga.
tar -C "%KIT%" --exclude __pycache__ --exclude respaldos -cf - robot config | ssh er@%IP% "mkdir -p ~/IF_P03_kit && cd ~/IF_P03_kit && rm -rf .in && mkdir .in && tar -xf - -C .in && cp -r .in/robot . && cp -rn .in/config . && rm -rf .in && echo COPIA_OK"
if errorlevel 1 goto error
echo.
echo [2/3] Menu de laboratorio en el robot.
ssh -t er@%IP% "cd ~/IF_P03_kit/robot && python3 -u menu_p03.py"
echo.
echo [3/3] Trayendo datos, evidencias y configuracion a la laptop.
ssh er@%IP% "cd ~/IF_P03_kit && tar -cf - $(ls -d datos* evidencias* config)" | tar -C "%KIT%" -xf -
if errorlevel 1 goto error
echo LISTO: datos en %KIT%
pause
exit /b 0
:error
echo.
echo NO SE COMPLETO este paso. Copia el mensaje de arriba y pasaselo a Claude.
echo Los datos que haya siguen guardados en el robot, en ~/IF_P03_kit
pause
exit /b 1
