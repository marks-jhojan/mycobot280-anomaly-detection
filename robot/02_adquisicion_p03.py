"""02_adquisicion_p03.py — P03: campaña de movimientos nominales y atípicos con trayectoria completa.

Ejecuta, ronda por ronda, los movimientos de config/plan_p03.json entre las posturas validadas.
De cada movimiento guarda una fila resumen y todas las lecturas de ángulos con su instante.

Uso en la Jetson del myCobot 280 (desde la carpeta robot/):
  python3 planificar_p03.py                       # muestra el plan (semilla 303)
  python3 02_adquisicion_p03.py --ronda 0         # ejecuta lo pendiente de la ronda 0
  python3 02_adquisicion_p03.py --ronda 1 --confirmar-cada
  python3 02_adquisicion_p03.py --todas --auto          # una sola confirmación al inicio
  python3 02_adquisicion_p03.py --ensayo --ronda 0      # robot real SIN validación: datos_ensayo/
  python3 02_adquisicion_p03.py --simulado --todas --si # prueba del código SIN robot: datos_simulados/

Salidas (datos/): p03_movimientos.csv (un movimiento válido por fila), p03_trayectorias.csv
(una lectura por fila), p03_intentos_fallidos.csv; evidencias/eventos_p03.jsonl.
Una fila nunca se edita: si un movimiento falla, se registra el fallo y se repite como intento nuevo.
Tras un movimiento D, el brazo vuelve a la postura nominal de destino; ese retorno NO es un dato.
"""
import argparse
import json
import signal
import sys
import time

import cobot_tiempos as ct
import p03_nucleo as pn
from planificar_p03 import PLAN_P03, PLAN_REPLICA

MAX_REINTENTOS = 4   # solo en --auto: repeticiones de un movimiento cuya orden no se ejecutó


def fila_base(mov, q_ini, q_dest, q_cmd, velocidad, modo):
    fila = {'id': mov['id'], 'ronda': mov['ronda'], 'orden': mov['orden_global'], 'fecha_hora': ct.ahora_iso(),
            'postura_origen': mov['origen'], 'postura_destino': mov['destino'],
            'transicion': mov['transicion'], 'tipo': mov['tipo'], 'atipico': int(mov['tipo'] != 'N'),
            'velocidad_api': velocidad, 'modo': modo, 'host': ct.host()}
    for j in range(6):
        fila[ct.Q_INI[j]] = round(q_ini[j], 2)
        fila['q%d_dest' % (j + 1)] = round(q_dest[j], 2)
        fila['q%d_cmd' % (j + 1)] = round(q_cmd[j], 2)
    return fila


def mover_simple(robot, cfg, q_obj, velocidad, r, motivo):
    """Movimiento auxiliar (posicionamiento o retorno). Se registra solo en eventos."""
    ct.evento(r['eventos'], motivo + '_solicitado', destino=q_obj, velocidad=velocidad)
    res = pn.ir_a(robot, q_obj, velocidad, cfg, r['eventos'])
    ct.evento(r['eventos'], motivo + '_confirmado', lectura=res['q_fin'])


def posicionar(robot, cfg, postura, velocidad, r, entrada):
    q_obj = cfg['posturas'][postura]['angulos_deg']
    q = ct.lectura_estable(robot)
    if max(abs(a - b) for a, b in zip(q, q_obj)) <= cfg['tolerancia_deg'] + 1:
        return
    print('\nEl brazo no está en %s. Posicionamiento previo (no se registra como dato).' % postura)
    print('  actual  :', [round(v, 1) for v in q])
    print('  destino :', q_obj)
    pn.confirmar('Revise que el recorrido esté despejado y el paro accesible.', 'MOVER', entrada)
    mover_simple(robot, cfg, q_obj, velocidad, r, 'posicionamiento')


def ejecutar_movimiento(robot, cfg, par, mov, r, modo, incert_max=None):
    q_origen = ct.vector(cfg['posturas'][mov['origen']]['angulos_deg'])
    q_dest = ct.vector(cfg['posturas'][mov['destino']]['angulos_deg'])
    segmentos = pn.objetivos(mov['tipo'], q_origen, q_dest, par, cfg, mov.get('signo') or 1)
    velocidad = segmentos[-1][1]
    q_cmd = segmentos[-1][0]
    try:
        q_ini = ct.lectura_estable(robot)
        if max(abs(a - b) for a, b in zip(q_ini, q_origen)) > cfg['tolerancia_deg'] + 1:
            raise ct.MovimientoError('El brazo no está en la postura de origen %s.' % mov['origen'])
    except BaseException as exc:
        fila = fila_base(mov, [float('nan')] * 6, q_dest, q_cmd, velocidad, modo)
        fila.update(estado='fallido', observaciones='antes de mover: %s: %s' % (type(exc).__name__, exc))
        ct.anexar_csv(r['fallidos'], fila, pn.CAMPOS_MOV)
        ct.evento(r['eventos'], 'movimiento_fallido', id=mov['id'], motivo=fila['observaciones'])
        raise
    fila = fila_base(mov, q_ini, q_dest, q_cmd, velocidad, modo)
    print('%s  %s  %-4s v=%s ...' % (mov['id'], mov['transicion'], mov['tipo'], velocidad), end=' ', flush=True)
    ct.evento(r['eventos'], 'movimiento_solicitado', id=mov['id'], tipo_mov=mov['tipo'], q_ini=q_ini,
              segmentos=segmentos)
    try:
        res = pn.ejecutar_segmentos(robot, segmentos, cfg['limites_deg'], cfg['tolerancia_deg'], cfg['plazo_s'],
                                    cfg['confirmaciones_llegada'],
                                    tolerancia_paso=par['tolerancia_paso_intermedio_deg'])
        incert = pn.incertidumbre_llegada(res['trayectoria'], res['duracion_s'], q_cmd, cfg['tolerancia_deg'])
        if incert_max is not None and incert > incert_max:
            exc = pn.LlegadaImprecisa('Llegada imprecisa: %.2f s sin lecturas útiles (máximo %.1f s).' % (incert, incert_max))
            exc.trayectoria = res['trayectoria']
            raise exc
    except BaseException as exc:
        fila.update(estado='fallido', observaciones='%s: %s' % (type(exc).__name__, exc))
        ct.anexar_csv(r['fallidos'], fila, pn.CAMPOS_MOV)
        pn.anexar_filas(r['tray_fallidas'], pn.filas_trayectoria(mov['id'], getattr(exc, 'trayectoria', [])),
                        pn.CAMPOS_TRAY)
        ct.evento(r['eventos'], 'movimiento_fallido', id=mov['id'], motivo=str(exc))
        print('FALLIDO')
        raise
    fila.update({'n_segmentos': len(segmentos), 'duracion_s': round(res['duracion_s'], 3),
                 't_confirmacion_s': round(res['t_confirmacion_s'], 3),
                 'error_cmd_max_deg': round(res['error_cmd_max_deg'], 2), 'lecturas': res['lecturas'],
                 'lecturas_fallidas': res['lecturas_fallidas'],
                 'periodo_lectura_medio_s': round(res['periodo_lectura_medio_s'], 4),
                 'estado': 'completado', 'observaciones': ''})
    for j in range(6):
        fila[ct.Q_FIN[j]] = round(res['q_fin'][j], 2)
    # Primero la trayectoria y después el resumen: un id en movimientos.csv implica trayectoria completa.
    pn.anexar_filas(r['trayectorias'], pn.filas_trayectoria(mov['id'], res['trayectoria']), pn.CAMPOS_TRAY)
    ct.anexar_csv(r['movimientos'], fila, pn.CAMPOS_MOV)
    ct.evento(r['eventos'], 'movimiento_completado', id=mov['id'], duracion_s=res['duracion_s'],
              lecturas=res['lecturas'])
    print('%.3f s  (%d lecturas)' % (res['duracion_s'], res['lecturas']))
    if mov['tipo'] == 'D':
        time.sleep(cfg['pausa_entre_movimientos_s'])
        try:
            mover_simple(robot, cfg, list(q_dest), par['velocidad_nominal'], r, 'retorno_tras_D')
        except (pn.OrdenNoEjecutada, ct.LecturaError) as exc:
            # El dato de D ya está guardado: no debe repetirse, solo detener la campaña.
            raise ct.MovimientoError('%s quedó guardado, pero falló el retorno: %s' % (mov['id'], exc)) from exc
    return fila


def ejecutar_con_reintentos(robot, cfg, par, mov, r, modo, entrada, reintentos, incert_max=None):
    """Repite el movimiento solo si el controlador no ejecutó la orden o dejó de responder.

    Cada intento fallido queda en p03_intentos_fallidos.csv; los demás errores detienen la campaña.
    """
    for intento in range(reintentos + 1):
        try:
            return ejecutar_movimiento(robot, cfg, par, mov, r, modo, incert_max)
        except (pn.OrdenNoEjecutada, ct.LecturaError) as exc:
            if intento == reintentos:
                raise
            print('   %s Reintento %d de %d.' % (exc, intento + 1, reintentos))
            time.sleep(cfg['pausa_entre_movimientos_s'])
            posicionar(robot, cfg, mov['origen'], par['velocidad_lenta'], r, entrada)
            time.sleep(cfg['pausa_entre_movimientos_s'])


def _sigterm(_signum, _frame):
    raise KeyboardInterrupt('Proceso terminado por SIGTERM (límite de tiempo)')


def main():
    signal.signal(signal.SIGTERM, _sigterm)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--ronda', type=int, nargs='+', choices=range(0, 7), help='Una o varias rondas')
    g.add_argument('--todas', action='store_true', help='Rondas 0-6 seguidas (confirmación por ronda)')
    ap.add_argument('--simulado', action='store_true', help='Réplica falsa del robot; datos en datos_simulados/')
    ap.add_argument('--ensayo', action='store_true', help='Robot real SIN validación docente; datos_ensayo/')
    ap.add_argument('--auto', action='store_true', help='Una sola confirmación al inicio y reintentos')
    ap.add_argument('--replica', action='store_true',
                    help='Segunda campaña (semilla 304, datos_replica/): repite si la llegada es imprecisa')
    ap.add_argument('--confirmar-cada', action='store_true')
    ap.add_argument('--si', action='store_true', help='Solo con --simulado: no pide confirmaciones')
    args = ap.parse_args()
    if args.si and not args.simulado:
        ap.error('--si solo se admite en modo simulado')
    if args.ensayo and args.simulado:
        ap.error('--ensayo y --simulado son excluyentes')
    if args.auto and args.confirmar_cada:
        ap.error('--auto y --confirmar-cada son excluyentes')
    entrada = (lambda _texto: 'MOVER') if args.si or args.auto else input

    plan = json.loads((PLAN_REPLICA if args.replica else PLAN_P03).read_text(encoding='utf-8'))
    cfg, cfg_path = ct.cargar_config(args.simulado)
    par = pn.cargar_parametros()
    r = pn.rutas_p03(args.simulado, args.ensayo, args.replica)
    exigir = not (args.ensayo or args.simulado)
    problemas = ct.comprobar_config_para_mover(cfg, exigir_validacion=exigir) + \
        pn.comprobar_parametros(par, cfg, exigir_validacion=exigir)
    if problemas:
        print('NO SE PUEDE INICIAR:')
        for p in problemas:
            print('  -', p)
        return 2
    modo = 'simulado' if args.simulado else ('ensayo_sin_validacion' if args.ensayo else 'fisico')
    if args.auto and not args.si:
        try:
            pn.confirmar('MODO AUTOMÁTICO: el brazo se moverá varios minutos sin volver a preguntar.\n'
                         'Zona despejada y una persona junto al paro durante TODA la ejecución. Ctrl+C detiene.', 'MOVER')
        except KeyboardInterrupt as exc:
            print(exc)
            return 1
    rondas = list(range(0, 7)) if args.todas else args.ronda
    robot = ct.conectar(cfg, args.simulado)
    try:
        modo_ordenes = robot.get_fresh_mode()   # 0 = cola, 1 = última orden; solo lectura
    except Exception as exc:
        modo_ordenes = 'no disponible: %s' % exc
    ct.evento(r['eventos'], 'sesion_iniciada', modo=modo, rondas=rondas, equipo=ct.info_equipo(),
              parametros=par, semilla_plan=plan['semilla'], fresh_mode=modo_ordenes)
    if args.simulado:
        robot._q = list(cfg['posturas']['P0']['angulos_deg'])
        print('*** MODO SIMULADO: trayectorias inventadas por la réplica; NO son datos del robot ***')
    if args.ensayo:
        print('*** ENSAYO: robot real sin validación docente; datos_ensayo/ NO es entregable ***')
    try:
        ct.comprobar_listo(robot)
        for ronda in rondas:
            hechos = {f['id'] for f in ct.leer_csv(r['movimientos'])}
            lista = [m for m in plan['movimientos'] if m['ronda'] == ronda and m['id'] not in hechos]
            if not lista:
                print('Ronda %d ya completa.' % ronda)
                continue
            print('\n=== Ronda %d (%s): %d movimientos pendientes ===' % (ronda, lista[0]['conjunto'], len(lista)))
            posicionar(robot, cfg, lista[0]['origen'], par['velocidad_lenta'], r, entrada)
            pn.confirmar('Ronda %d: zona despejada, nadie en el volumen de trabajo, paro accesible.' % ronda,
                         'MOVER', entrada)
            for m in lista:
                if args.confirmar_cada:
                    pn.confirmar('Siguiente: %s %s %s' % (m['id'], m['transicion'], m['tipo']), 'MOVER', entrada)
                time.sleep(cfg['pausa_entre_movimientos_s'])
                ejecutar_con_reintentos(robot, cfg, par, m, r, modo, entrada, MAX_REINTENTOS if args.auto else 0,
                                        pn.INCERT_MAX_S if args.replica else None)
            n = sum(1 for f in ct.leer_csv(r['movimientos']) if f['ronda'] == str(ronda))
            print('Ronda %d completa: %d movimientos válidos.' % (ronda, n))
    except KeyboardInterrupt as exc:
        ct.detener(robot)
        ct.evento(r['eventos'], 'sesion_cancelada', motivo=str(exc))
        print('\nCancelado. Se solicitó parada. Repita la ronda para continuar donde quedó.')
        return 1
    except (ct.MovimientoError, ct.LecturaError, RuntimeError, ValueError) as exc:
        ct.detener(robot)
        ct.evento(r['eventos'], 'sesion_detenida', motivo=str(exc), estado=pn.estado_controlador(robot))
        print('\nDETENIDO: %s\nEl intento quedó en %s. Al repetir la ronda se reposiciona y continúa.'
              % (exc, r['fallidos'].name))
        return 1
    finally:
        try:
            robot.close()
        except Exception:
            pass
    total = len(ct.leer_csv(r['movimientos']))
    print('\nMovimientos válidos acumulados: %d / %d. Archivo: %s' % (total, len(plan['movimientos']), r['movimientos']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
