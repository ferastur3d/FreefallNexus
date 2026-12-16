@echo off
rem Abre el puerto 8790 solo para la red privada (ejecutar como administrador).
netsh advfirewall firewall add rule name="Freefall Nexus 8790" dir=in action=allow protocol=TCP localport=8790 profile=private
pause
