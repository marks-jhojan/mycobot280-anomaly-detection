"""00b_home.py — Lee el estado del brazo y, si se confirma, lo lleva a HOME (ceros articulares).

  python3 00b_home.py              # SOLO lee: ángulos actuales, recorrido previsto y estado
  python3 00b_home.py --mover      # pide escribir MOVER y va a home a velocidad lenta (20)
  python3 00b_home.py --destino P0 --mover     # a la postura P0 validada en lugar de ceros
  (añada --simulado para probar sin robot)

No es dato de campaña: se registra solo en evidencias/eventos_p03.jsonl.
"""
import argparse
import sys

import cobot_tiempos as ct
import p03_nucleo as pn


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--destino', choices=['ceros'] + ct.NOMBRES_POSTURAS, default='ceros')
    ap.add_argument('--mover', action='store_true')
    ap.add_argument('--simulado', action='store_true')
    args = ap.parse_args()
    cfg, _ = ct.cargar_config(args.simulado)
    par = pn.cargar_parametros()
    r = pn.rutas_p03(args.simulado)
    objetivo = [0.0] * 6 if args.destino == 'ceros' else ct.vector(cfg['posturas'][args.destino]['angulos_deg'])
    velocidad = par['velocidad_lenta']
    robot = ct.conectar(cfg, args.simulado)
    try:
        q = ct.lectura_estable(robot)
        print('Actual  :', [round(v, 2) for v in q])
        print('Destino :', objetivo, '(%s)' % args.destino)
        print('Cambio  :', [round(b - a, 1) for a, b in zip(q, objetivo)], 'a velocidad', velocidad)
        ct.comprobar_listo(robot)
        print('Estado  : alimentado, servos habilitados, sin error y en reposo')
        if not args.mover:
            print('Solo lectura; no se movió el brazo.')
            return 0
        pn.confirmar('Zona despejada y una persona junto al paro.', 'MOVER')
        res = pn.ir_a(robot, objetivo, velocidad, cfg, r['eventos'])
        ct.evento(r['eventos'], 'home', destino=args.destino, q_ini=q, q_fin=res['q_fin'], velocidad=velocidad)
        print('En destino: %s (error máximo %.2f°, %.2f s)' % (
            [round(v, 2) for v in res['q_fin']], res['error_cmd_max_deg'], res['duracion_s']))
        return 0
    except (KeyboardInterrupt, ct.MovimientoError, ct.LecturaError, RuntimeError) as exc:
        # ir_a ya solicita la parada si falla durante el movimiento.
        print('NO COMPLETADO:', exc)
        return 1
    finally:
        try:
            robot.close()
        except Exception:
            pass


if __name__ == '__main__':
    sys.exit(main())
