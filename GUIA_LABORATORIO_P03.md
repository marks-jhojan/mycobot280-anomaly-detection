# Guía del día de laboratorio · P03

> **Vía rápida desde Windows (probada el 15/12/2026):** doble clic en `LABORATORIO_P03.bat` (admite la IP como argumento; por defecto `192.168.137.19`). Copia el código, abre el menú y al salir trae los datos. Orden: **1** chequeo → **2** home → **7** ensayo automático → **4** validación del docente → **8** campaña oficial. Las opciones 7 y 8 piden un solo Enter. La IP cambia entre sesiones: se busca con `arp -a -N 192.168.137.1` (MAC `00-04-4b-ec-9c-dc`). En Windows se comparte el **Wi-Fi hacia Ethernet**, no al revés. El resto de la guía describe el procedimiento manual.

Objetivo de la sesión: validar con el docente posturas y variaciones, y adquirir las rondas 0–6 (104 movimientos, unos 15 min de movimiento efectivo). Si falta tiempo, cada ronda queda guardada y se continúa otro día.

## Antes de ir

- [ ] Turno coordinado con el docente y el técnico (el protocolo lo exige).
- [ ] Laptop cargada, cable Ethernet y este kit (`IF_P03_kit/`) en la laptop.
- [ ] Robot: el mismo myCobot del interciclo (usuario `er`). Por Wi-Fi su IP termina en **.22** (confirmar la subred); por cable con el «uso compartido de Internet» de Windows fue `192.168.137.251` (se busca con `arp -a -N 192.168.137.1`).
- [ ] Quién hace qué: una persona **junto al robot con el paro** (nunca se mueve), una en la terminal, una graba con el celular y otra anota en la bitácora (hora, ronda, incidencias).

## 1. Conexión y chequeo (sin mover)

```bash
ssh er@<IP_ROBOT> 'hostname; python3 --version; python3 -c "import pymycobot;print(pymycobot.__version__)"'
scp -r IF_P03_kit er@<IP_ROBOT>:~/IF_P03_kit
ssh er@<IP_ROBOT>
cd ~/IF_P03_kit/robot && python3 00_chequeo.py
```

- Si el chequeo dice que el puerto `/dev/ttyTHS1` está **ocupado**, es el servicio del laboratorio (`gemelo.service`) o `aging.py`. Pedir permiso al técnico antes de detenerlos (`sudo systemctl stop gemelo.service`) y **reactivarlos al final** (`sudo systemctl start gemelo.service` o reiniciar el robot).
- Tras arrancar el robot, el puerto puede tardar unos 5 min en tener permisos.

## 2. Posturas (P0–P3)

```bash
python3 01_posturas.py
posturas> ver
posturas> probar P1 V1      # lento; repetir para P2, P3 y P0
```

Las posturas de `config/posturas.json` son las que el docente validó el 16/11/2026 en este mismo robot (ya figuran como validadas). Basta un `probar` lento de cada una para comprobar que el montaje no cambió. Solo si alguna ya no es segura se registra otra (`soltar` → mover a mano → `guardar Px` → `fijar`) y se vuelve a validar; después, ejecutar `python3 01b_variantes_p03.py ver` para comprobar que W y D siguen dentro de límites.

## 3. Video de validación y validación docente

Grabar un movimiento de cada clase en la transición P0→P1 (unos 30 s):

```bash
python3 01b_variantes_p03.py probar P0-P1 N
python3 01b_variantes_p03.py probar P0-P1 V-
python3 01b_variantes_p03.py probar P0-P1 V+
python3 01b_variantes_p03.py probar P0-P1 W
python3 01b_variantes_p03.py probar P0-P1 D
```

(Antes de cada `probar` el brazo debe estar en P0; el script lo lleva si no lo está, con confirmación.)

Con el visto bueno del docente a la velocidad nominal 30 y a las variaciones:

```bash
python3 01b_variantes_p03.py validar
```

Sin esa validación, `02_adquisicion_p03.py` se niega a iniciar la campaña oficial (las posturas y las velocidades 20/40 ya están validadas desde el interciclo).

## 4. Campaña

```bash
python3 planificar_p03.py          # debe mostrar semilla 303 y 104 movimientos
python3 02_adquisicion_p03.py --ronda 0
python3 02_adquisicion_p03.py --ronda 1
...
python3 02_adquisicion_p03.py --ronda 6
```

- Antes de cada ronda, el script pide escribir `MOVER`: solo cuando la persona del paro confirma que la zona está despejada.
- Una ronda de 16 movimientos dura unos 1,5–2 min. Si se ejecuta desde una herramienta con límite de tiempo, lanzarla con la confirmación por tubería: `printf 'MOVER\nMOVER\n' | python3 02_adquisicion_p03.py --ronda N` (la persona junto al robot confirma de viva voz antes).
- Si algo falla o se pulsa Ctrl+C: el robot se detiene, el intento queda en `datos/p03_intentos_fallidos.csv` y basta repetir el mismo comando: continúa con los pendientes.
- **No editar** nunca los CSV de `datos/`.
- Grabar en video al menos una ronda completa (evidencia del hardware para el ZIP final).

## 5. Al terminar

```bash
exit
scp -r er@<IP_ROBOT>:~/IF_P03_kit/datos er@<IP_ROBOT>:~/IF_P03_kit/evidencias .
```

- [ ] Reactivar los servicios del robot si se detuvieron.
- [ ] Copiar `datos/` y `evidencias/` dentro de `IF_P03_kit/` en la laptop y avisar a Claude para ejecutar el cuaderno con los datos reales (hito del 15/01: descripción del dataset y diccionario de variables).
- [ ] Anotar en la bitácora: robot, IP, fecha, hora de inicio y fin, incidencias y quién estuvo en cada rol.
