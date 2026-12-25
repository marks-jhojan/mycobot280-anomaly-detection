"""00c_reanudar.py — Saca al controlador de la pausa (is_paused = 1) y comprueba que obedece yendo a home.

Al reanudar, el controlador podría ejecutar órdenes que quedaron en cola (fresh_mode = 0): el brazo
puede moverse hacia P1 o P2. El programa vigila ese movimiento y solo después envía home (velocidad 20).

Uso:  python3 00c_reanudar.py        (--simulado para probar sin robot)
"""
import argparse
import sys
import time

import cobot_tiempos as ct
import p03_nucleo as pn


def esperar_quieto(robot, limites, quieto_s=3.0, plazo=60.0):
    """Vigila el brazo hasta que lleva quieto_s sin moverse. Devuelve (ángulos, cambio máximo visto)."""
    q0 = q_ref = ct.lectura_estable(robot)
    t0 = t_ref = time.monotonic()
    recorrido = 0.0
    while time.monotonic() - t_ref < quieto_s:
        if time.monotonic() - t0 > plazo:
            raise ct.MovimientoError('El brazo sigue moviéndose tras %.0f s.' % plazo)
        try:
            q = ct.leer_angulos_rapido(robot)
        except ct.LecturaError:
            continue
        if not ct.dentro_de_limites(q, limites):
            raise ct.MovimientoError('Lectura fuera de límites: %s' % q)
        recorrido = max(recorrido, max(abs(a - b) for a, b in zip(q, q0)))
        if max(abs(a - b) for a, b in zip(q, q_ref)) > pn.ATASCO_DEG:
            q_ref, t_ref = q, time.monotonic()
        time.sleep(0.02)
    return q_ref, recorrido


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--simulado', action='store_true')
    args = ap.parse_args()
    cfg, _ = ct.cargar_config(args.simulado)
    r = pn.rutas_p03(args.simulado)
    robot = ct.conectar(cfg, args.simulado)
    try:
        antes = pn.estado_controlador(robot)
        print('Antes   : is_paused = %s, error = %s' % (antes['is_paused'], antes['get_error_information']))
        ct.comprobar_listo(robot)   # se niega si hay error, falta energía o algún servo está suelto
        pn.confirmar('Se reanudará el controlador; el brazo puede moverse solo.', 'MOVER')
        robot.resume()
        q, recorrido = esperar_quieto(robot, cfg['limites_deg'])
        despues = pn.estado_controlador(robot)
        print('Después : is_paused = %s; movimiento al reanudar: %.1f°' % (despues['is_paused'], recorrido))
        print('Prueba  : home a velocidad 20')
        res = pn.ir_a(robot, [0.0] * 6, 20, cfg, r['eventos'], intentos=2)
        print('OK: el brazo obedece. Está en %s' % [round(a, 1) for a in res['q_fin']])
        ct.evento(r['eventos'], 'reanudado', antes=antes, despues=despues, recorrido_deg=recorrido, home=True)
        return 0
    except (KeyboardInterrupt, RuntimeError) as exc:
        ct.detener(robot)
        ct.evento(r['eventos'], 'reanudacion_fallida', motivo=str(exc), estado=pn.estado_controlador(robot))
        print('NO RESUELTO:', exc)
        return 1
    finally:
        try:
            robot.close()
        except Exception:
            pass


if __name__ == '__main__':
    sys.exit(main())
