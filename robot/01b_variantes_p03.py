"""01b_variantes_p03.py — Muestra y valida las variaciones de P03 antes de la campaña.

  python3 01b_variantes_p03.py ver                          # parámetros y objetivos calculados
  python3 01b_variantes_p03.py probar P0-P1 W               # ejecuta UNA variación (no es dato)
  python3 01b_variantes_p03.py probar P3-P0 D --signo -1
  python3 01b_variantes_p03.py diagnostico                  # W con y sin pausa en el punto intermedio
  python3 01b_variantes_p03.py validar                      # registra la validación docente
  (añada --simulado para probar sin robot)

Pensado para grabar el video corto que se envía al docente: una vez cada tipo (N, V-, V+, W, D).
"""
import argparse
import sys
import time

import cobot_tiempos as ct
import p03_nucleo as pn
from planificar_p03 import TRANSICIONES


def ver(cfg, par):
    print('Velocidades: nominal=%s  lenta=%s  rápida=%s' % (par['velocidad_nominal'], par['velocidad_lenta'],
                                                           par['velocidad_rapida']))
    print('W: J%d rebasa %s° · D: J%d ±%s°' % (par['punto_intermedio']['articulacion'],
                                              par['punto_intermedio']['rebase_deg'],
                                              par['desviacion_final']['articulacion'],
                                              par['desviacion_final']['magnitud_deg']))
    for a, b in TRANSICIONES:
        qa, qb = cfg['posturas'][a]['angulos_deg'], cfg['posturas'][b]['angulos_deg']
        for tipo in ('W', 'D'):
            try:
                seg = pn.objetivos(tipo, qa, qb, par, cfg, 1)
                print('  %s-%s %s: %s' % (a, b, tipo, ' -> '.join(str(q) for q, _v in seg)))
            except ValueError as exc:
                print('  %s-%s %s: NO VÁLIDO (%s)' % (a, b, tipo, exc))
    problemas = pn.comprobar_parametros(par, cfg)
    print('Estado: ' + ('LISTO' if not problemas else '; '.join(problemas)))


def diagnostico(robot, cfg, par, r):
    """Ejecuta W en P0-P1 enviando la 2.ª orden con el brazo en marcha y con el brazo quieto."""
    q0, q1 = [ct.vector(cfg['posturas'][p]['angulos_deg']) for p in ('P0', 'P1')]
    segmentos = pn.objetivos('W', q0, q1, par, cfg)
    resultado = {}
    for nombre, pausa in (('sin_pausa', False), ('con_pausa', True)):
        pn.ir_a(robot, q0, par['velocidad_lenta'], cfg, r['eventos'])
        time.sleep(cfg['pausa_entre_movimientos_s'])
        try:
            res = pn.ejecutar_segmentos(robot, segmentos, cfg['limites_deg'], cfg['tolerancia_deg'], cfg['plazo_s'],
                                        cfg['confirmaciones_llegada'], pausa_en_paso=pausa,
                                        tolerancia_paso=par['tolerancia_paso_intermedio_deg'])
            resultado[nombre], tray = 'LLEGA en %.3f s' % res['duracion_s'], res['trayectoria']
        except ct.MovimientoError as exc:
            resultado[nombre], tray = 'NO LLEGA. %s' % exc, exc.trayectoria
        marca = 'DIAG-%s-%s' % (nombre, time.strftime('%H%M%S'))
        pn.anexar_filas(r['diagnostico'], pn.filas_trayectoria(marca, tray), pn.CAMPOS_TRAY)
        print('  W %s: %s' % (nombre, resultado[nombre]), flush=True)
        time.sleep(cfg['pausa_entre_movimientos_s'])
    ct.evento(r['eventos'], 'diagnostico_W', resultado=resultado)
    return 0 if resultado['con_pausa'].startswith('LLEGA') else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('accion', choices=['ver', 'probar', 'diagnostico', 'validar'])
    ap.add_argument('transicion', nargs='?')
    ap.add_argument('tipo', nargs='?', choices=pn.TIPOS)
    ap.add_argument('--signo', type=int, choices=[1, -1], default=1)
    ap.add_argument('--simulado', action='store_true')
    args = ap.parse_args()
    cfg, _ = ct.cargar_config(args.simulado)
    par = pn.cargar_parametros()
    r = pn.rutas_p03(args.simulado, ensayo=True)
    if args.accion == 'ver':
        ver(cfg, par)
        return 0
    if args.accion == 'validar':
        ver(cfg, par)
        docente = input('Nombre del docente que valida: ').strip()
        obs = input('Observaciones (opcional): ').strip()
        pn.confirmar('¿El docente revisó las 5 clases de movimiento (video o en vivo)?', 'VALIDADO')
        par['validado_docente'] = True
        par['validacion_docente'] = {'docente': docente, 'fecha_hora': ct.ahora_iso(), 'observaciones': obs}
        ct.guardar_config(par, pn.PARAMETROS)
        ct.evento(r['eventos'], 'validacion_docente_p03', docente=docente, parametros=par)
        print('Validación registrada en', pn.PARAMETROS)
        return 0
    if args.accion == 'diagnostico':
        robot = ct.conectar(cfg, args.simulado)
        try:
            ct.comprobar_listo(robot)
            pn.confirmar('Diagnóstico de W: cuatro movimientos seguidos. Zona despejada y paro accesible.', 'MOVER')
            return diagnostico(robot, cfg, par, r)
        except (KeyboardInterrupt, RuntimeError) as exc:
            ct.detener(robot)
            print('DETENIDO:', exc)
            return 1
        finally:
            robot.close()
    if not args.transicion or not args.tipo:
        ap.error('probar necesita transición (p. ej. P0-P1) y tipo')
    a, b = args.transicion.split('-')
    q_a = ct.vector(cfg['posturas'][a]['angulos_deg'])
    q_b = ct.vector(cfg['posturas'][b]['angulos_deg'])
    segmentos = pn.objetivos(args.tipo, q_a, q_b, par, cfg, args.signo)
    robot = ct.conectar(cfg, args.simulado)
    if args.simulado:
        robot._q = list(q_a)
    try:
        ct.comprobar_listo(robot)
        q = ct.lectura_estable(robot)
        if max(abs(x - y) for x, y in zip(q, q_a)) > cfg['tolerancia_deg'] + 1:
            pn.confirmar('El brazo no está en %s; se llevará allí a velocidad lenta.' % a, 'MOVER')
            pn.ir_a(robot, q_a, par['velocidad_lenta'], cfg, r['eventos'])
        print('Segmentos:', segmentos)
        if not args.simulado:
            pn.confirmar('Prueba supervisada %s %s: zona despejada y paro accesible.' % (args.transicion, args.tipo),
                         'MOVER')
        res = pn.ejecutar_segmentos(robot, segmentos, cfg['limites_deg'], cfg['tolerancia_deg'], cfg['plazo_s'],
                                    cfg['confirmaciones_llegada'],
                                    tolerancia_paso=par['tolerancia_paso_intermedio_deg'])
        ct.evento(r['eventos'], 'prueba_variante', transicion=args.transicion, tipo_mov=args.tipo,
                  duracion_s=res['duracion_s'], lecturas=res['lecturas'])
        print('Llegada confirmada en %.3f s con %d lecturas (no es dato de campaña).' % (res['duracion_s'],
                                                                                      res['lecturas']))
    except KeyboardInterrupt:
        ct.detener(robot)
        print('Cancelado; se solicitó parada.')
        return 1
    except RuntimeError as exc:
        ct.detener(robot)
        print('DETENIDO:', exc)
        return 1
    finally:
        try:
            robot.close()
        except Exception:
            pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
