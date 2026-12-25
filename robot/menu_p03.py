"""menu_p03.py — Menú de la sesión de laboratorio. Solo llama a los scripts del kit, uno a la vez.

Antes de mover el brazo se pide UN Enter; después el paso corre completo sin más preguntas.
Ctrl+C detiene el paso en curso.
Uso:  python3 menu_p03.py        (--simulado para probar sin robot)
"""
import json
import os
import subprocess
import sys

import cobot_tiempos as ct
import p03_nucleo as pn
from planificar_p03 import PLAN_P03

SIM = ['--simulado'] if '--simulado' in sys.argv[1:] else []
MENU = """
================ P03 · sesión de laboratorio ================
 1  Chequeo (NO mueve)
 2  Home: todas las articulaciones a 0, velocidad 20
 3  Probar las 5 clases en P0-P1 (N, V-, V+, W, D) para el video
 4  Registrar la validación del docente
 5  Campaña: ejecutar la siguiente ronda pendiente
 6  Ver quién usa el puerto del brazo (NO mueve)
 r  REANUDAR el controlador si no obedece (is_paused = 1) y volver a home
 7  AUTOMÁTICO · ensayo: rondas 1 y 2, 32 movimientos (unos 4 min)
 8  AUTOMÁTICO · campaña oficial completa (exige la opción 4; unos 12 min)
    (7, 8 y 9: un Enter, corre todo y al terminar trae los datos)
 9  AUTOMÁTICO · réplica: otra campaña completa con control de lecturas (unos 8 min)
 0  Salir y traer los datos a la laptop
============================================================="""


def iniciar(que):
    """Un solo Enter para empezar. Cualquier texto o Ctrl+C cancela."""
    pn.descartar_teclado()
    print('\n%s\nZona despejada y alguien junto al paro hasta que termine. Ctrl+C detiene.' % que)
    try:
        ok = input('Enter = INICIAR (otra cosa cancela): ').strip() == ''
    except (KeyboardInterrupt, EOFError):
        ok = False
    if not ok:
        print('Cancelado; no se movió el brazo.')
    return ok


def correr(script, *args, confirmado=False):
    """Ejecuta un script del kit y devuelve su código de salida; Ctrl+C lo detiene sin cerrar el menú."""
    orden = [sys.executable, '-u', script] + list(args) + SIM
    entorno = dict(os.environ, PYTHONIOENCODING='utf-8', P03_INICIO_CONFIRMADO='1' if confirmado else '0')
    # Los pasos sin preguntas guardan además todo lo que muestran en evidencias*/consola_p03.log.
    proceso = subprocess.Popen(orden, cwd=str(ct.RAIZ / 'robot'), env=entorno,
                               stdout=subprocess.PIPE if confirmado else None,
                               stderr=subprocess.STDOUT if confirmado else None)
    registro = (pn.rutas_p03(bool(SIM), not SIM)['evidencias'] / 'consola_p03.log').open('ab') if confirmado else None
    if registro:
        registro.write(('\n##### %s  %s\n' % (ct.ahora_iso(), ' '.join(orden[2:]))).encode('utf-8'))
    while True:
        try:
            while confirmado:
                trozo = os.read(proceso.stdout.fileno(), 4096)
                if not trozo:
                    break
                registro.write(trozo)
                registro.flush()
                sys.stdout.buffer.write(trozo)
                sys.stdout.flush()
            codigo = proceso.wait()
            if registro:
                registro.close()
            return codigo
        except KeyboardInterrupt:
            print('\nCtrl+C: esperando a que el script detenga el brazo...')


def probar_clases():
    for tipo in pn.TIPOS:
        print('\n--- Clase %s: %s' % (tipo, pn.DESCRIPCION_TIPO[tipo]))
        if correr('01b_variantes_p03.py', 'probar', 'P0-P1', tipo, confirmado=True) != 0:
            print('La prueba se detuvo en la clase %s.' % tipo)
            return


def siguiente_ronda():
    plan = json.loads(PLAN_P03.read_text(encoding='utf-8'))['movimientos']
    hechos = {f['id'] for f in ct.leer_csv(pn.rutas_p03(bool(SIM))['movimientos'])}
    pendientes = sorted({m['ronda'] for m in plan if m['id'] not in hechos})
    if not pendientes:
        print('Campaña completa: %d movimientos.' % len(hechos))
        return
    print('Siguiente: ronda %d (%d de %d movimientos hechos)' % (pendientes[0], len(hechos), len(plan)))
    correr('02_adquisicion_p03.py', '--ronda', str(pendientes[0]), '--auto', confirmado=True)


def main():
    while True:
        print(MENU)
        try:
            op = input('Opción: ').strip()
        except KeyboardInterrupt:
            print()
            continue
        except EOFError:
            return
        if op == '0':
            return
        elif op == '1':
            correr('00_chequeo.py')
        elif op == '2':
            if iniciar('Home a velocidad 20.'):
                correr('00b_home.py', '--mover', confirmado=True)
        elif op == '3':
            if iniciar('Las 5 clases en P0-P1, seguidas.'):
                probar_clases()
        elif op == '4':
            if SIM:
                print('No disponible en modo simulado.')
            else:
                correr('01b_variantes_p03.py', 'validar')
        elif op == '5':
            if iniciar('Siguiente ronda pendiente.'):
                siguiente_ronda()
        elif op == '7':
            if not iniciar('Ensayo automático: rondas 1 y 2 (32 movimientos).'):
                continue
            correr('02_adquisicion_p03.py', '--ronda', '1', '2', '--auto', *([] if SIM else ['--ensayo']),
                   confirmado=True)
            return
        elif op == '8':
            if iniciar('Campaña oficial automática: todo lo pendiente de los 104 movimientos.'):
                if correr('02_adquisicion_p03.py', '--todas', '--auto', confirmado=True) != 2:
                    return
        elif op == '9':
            if iniciar('Réplica automática: 104 movimientos (semilla 304), en datos_replica/.'):
                if correr('02_adquisicion_p03.py', '--todas', '--auto', '--replica', confirmado=True) != 2:
                    return
        elif op.lower() == 'r':
            if iniciar('Reanudar el controlador: el brazo puede moverse hacia P1 o P2 y después irá a home.'):
                correr('00c_reanudar.py', confirmado=True)
        elif op == '6':
            subprocess.call('fuser -v /dev/ttyTHS1; echo "gemelo.service: $(systemctl is-active gemelo.service)"', shell=True)
        else:
            print('Opción no reconocida.')


if __name__ == '__main__':
    main()
