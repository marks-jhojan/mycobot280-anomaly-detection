"""00_chequeo.py — Identificación del equipo y chequeo previo. NO envía movimientos.

Registra lo que pide la Fase A: versión del cobot y de la computadora, sistema operativo,
forma de conexión, versión de Python y de pymycobot, y el estado del controlador.
Guarda un JSON en evidencias/chequeo_<fecha>.json.

Uso:  python3 00_chequeo.py            (robot real)
      python3 00_chequeo.py --simulado
"""
import argparse
import json
import os
import shutil
import sys
import time

import cobot_tiempos as ct


def paso(nombre, funcion, resultado):
    try:
        valor = funcion()
        resultado[nombre] = valor
        print('  OK   %-28s %s' % (nombre, valor))
        return valor
    except Exception as exc:
        resultado[nombre] = 'ERROR: %s' % exc
        print('  FALLA %-27s %s' % (nombre, exc))
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--simulado', action='store_true')
    args = ap.parse_args()
    cfg, cfg_path = ct.cargar_config(args.simulado)
    r = ct.rutas(args.simulado)
    res = {'fecha_hora': ct.ahora_iso(), 'modo': 'simulado' if args.simulado else 'fisico'}
    print('Equipo')
    for k, v in ct.info_equipo().items():
        res[k] = v
        print('  %-10s %s' % (k, v))
    res['conexion'] = 'UART %s a %s baudios (Jetson interna del myCobot280)' % (cfg['puerto'], cfg['baudrate'])
    print('  conexion   %s' % res['conexion'])
    print('  puerto existe: %s | ocupado: %s' % (os.path.exists(cfg['puerto']), ct.puerto_ocupado(cfg['puerto'])))
    total, usado, libre = shutil.disk_usage(str(ct.RAIZ))
    res['disco_libre_gb'] = round(libre / 1e9, 2)

    robot = None
    try:
        robot = ct.conectar(cfg, args.simulado)
        print('Controlador (solo lecturas)')
        paso('get_angles', lambda: ct.leer_angulos(robot), res)
        paso('lectura_estable', lambda: [round(v, 2) for v in ct.lectura_estable(robot)], res)
        paso('is_power_on', robot.is_power_on, res)
        paso('is_all_servo_enable', robot.is_all_servo_enable, res)
        paso('get_error_information', robot.get_error_information, res)
        paso('is_moving', robot.is_moving, res)
        import p03_nucleo as pn
        res['estado_controlador'] = pn.estado_controlador(robot)
        print('Diagnóstico del controlador (error 1-6: límite articular; 16-19: protección de colisión)')
        for nombre, valor in res['estado_controlador'].items():
            print('       %-28s %s' % (nombre, valor))
        t0 = time.monotonic()
        for _ in range(10):
            ct.leer_angulos(robot)
        res['latencia_get_angles_s'] = round((time.monotonic() - t0) / 10, 4)
        print('  latencia media de get_angles: %.4f s (resolución temporal de la medición)' % res['latencia_get_angles_s'])
    except Exception as exc:
        res['conexion_error'] = str(exc)
        print('NO SE PUDO CONECTAR:', exc)
    finally:
        if robot is not None:
            try:
                robot.close()
            except Exception:
                pass

    problemas = ct.comprobar_config_para_mover(cfg)
    res['config'] = str(cfg_path)
    res['config_problemas'] = problemas
    print('Configuración %s' % cfg_path.name)
    print('  ' + ('lista para la campaña' if not problemas else '\n  '.join('- ' + p for p in problemas)))
    salida = r['evidencias'] / ('chequeo_%s.json' % time.strftime('%Y%m%d_%H%M%S'))
    salida.write_text(json.dumps(res, ensure_ascii=False, indent=2, default=str) + '\n', encoding='utf-8')
    print('Guardado:', salida)
    return 0 if 'conexion_error' not in res else 1


if __name__ == '__main__':
    sys.exit(main())
