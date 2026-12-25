"""p03_nucleo.py — P03: ejecución de movimientos nominales y atípicos con registro de trayectoria.

Reutiliza de cobot_tiempos.py (interciclo G01, probado en el robot real el 16/11/2026):
conexión, lectura rápida de ángulos, envío de SEND_ANGLES sin esperar respuesta, parada y
registros. Este módulo añade:
  - el registro de TODA la trayectoria (instante y seis ángulos de cada lectura),
  - movimientos de varios segmentos (punto intermedio),
  - la construcción de los objetivos de cada tipo de movimiento, con comprobaciones de seguridad.

Compatible con Python 3.8 (Jetson Nano del myCobot 280). Solo biblioteca estándar + pymycobot.
"""
import json
import os
import statistics
import sys
import time

import cobot_tiempos as ct

PARAMETROS = ct.RAIZ / 'config' / 'p03_parametros.json'
TIPOS = ['N', 'V-', 'V+', 'W', 'D']   # nominal, más lento, más rápido, punto intermedio, desviación final
DESCRIPCION_TIPO = {
    'N': 'nominal',
    'V-': 'velocidad menor que la nominal',
    'V+': 'velocidad mayor que la nominal',
    'W': 'punto intermedio añadido (rebase en una articulación)',
    'D': 'desviación final en una articulación',
}

CAMPOS_MOV = (['id', 'ronda', 'orden', 'fecha_hora', 'postura_origen', 'postura_destino', 'transicion',
               'tipo', 'atipico', 'velocidad_api']
              + ct.Q_INI + ['q%d_dest' % j for j in range(1, 7)]
              + ['q%d_cmd' % j for j in range(1, 7)] + ct.Q_FIN
              + ['n_segmentos', 'duracion_s', 't_confirmacion_s', 'error_cmd_max_deg', 'lecturas',
                 'lecturas_fallidas', 'periodo_lectura_medio_s', 'estado', 'observaciones', 'modo', 'host'])
CAMPOS_TRAY = ['id', 'k', 't_s', 'segmento'] + ['q%d' % j for j in range(1, 7)]
ATASCO_S = 2.0        # brazo quieto y lejos del objetivo durante este tiempo = orden no ejecutada
PAUSA_PASO_S = 0.4      # reposo exigido en el punto intermedio antes de la orden siguiente
PAUSA_PASO_DEG = 0.5   # cambio máximo durante ese reposo
INCERT_MAX_S = 0.5    # réplica: incertidumbre máxima admitida en el instante de llegada
ATASCO_DEG = 1.0      # cambio mínimo que cuenta como movimiento


class OrdenNoEjecutada(ct.MovimientoError):
    """El brazo quedó quieto lejos del objetivo: el controlador no ejecutó la orden."""


class LlegadaImprecisa(ct.LecturaError):
    """El controlador dejó de responder cerca de la llegada: la duración no se pudo medir bien."""


def incertidumbre_llegada(trayectoria, duracion_s, objetivo, tolerancia):
    """Tiempo entre la última lectura aún lejos del objetivo y la lectura que fijó la duración."""
    lejos = [t for t, _s, q in trayectoria if max(abs(a - b) for a, b in zip(q, objetivo)) > tolerancia]
    return duracion_s - (lejos[-1] if lejos else 0.0)


def descartar_teclado():
    """Olvida lo tecleado durante el movimiento anterior, para que no cuente como confirmación."""
    if sys.stdin.isatty():
        try:
            import termios
            termios.tcflush(sys.stdin, termios.TCIFLUSH)
        except ImportError:
            pass


def confirmar(texto, palabra, entrada=input):
    """ct.confirmar, sin repetir la pregunta MOVER si el operador ya dio Enter en menu_p03.py."""
    if palabra == 'MOVER' and os.environ.get('P03_INICIO_CONFIRMADO') == '1':
        return
    descartar_teclado()
    ct.confirmar(texto, palabra, entrada)


def rutas_p03(simulado, ensayo=False, replica=False):
    sufijo = ('_replica' if replica else '') + ('_simulados' if simulado else ('_ensayo' if ensayo else ''))
    datos = ct.RAIZ / ('datos' + sufijo)
    evid = ct.RAIZ / ('evidencias' + sufijo)
    datos.mkdir(parents=True, exist_ok=True)
    evid.mkdir(parents=True, exist_ok=True)
    return {'datos': datos, 'evidencias': evid,
            'movimientos': datos / 'p03_movimientos.csv',
            'trayectorias': datos / 'p03_trayectorias.csv',
            'fallidos': datos / 'p03_intentos_fallidos.csv',
            'tray_fallidas': datos / 'p03_trayectorias_fallidas.csv',
            'diagnostico': datos / 'p03_diagnostico.csv',
            'eventos': evid / 'eventos_p03.jsonl'}


def cargar_parametros():
    return json.loads(PARAMETROS.read_text(encoding='utf-8'))


def comprobar_parametros(par, cfg, exigir_validacion=True):
    """Problemas que impiden mover el robot con estos parámetros (lista vacía = listo)."""
    problemas = []
    vel = [par.get('velocidad_nominal'), par.get('velocidad_lenta'), par.get('velocidad_rapida')]
    if not all(isinstance(v, int) and 1 <= v <= par.get('velocidad_maxima_permitida', 40) for v in vel):
        problemas.append('Velocidades fuera de 1..%s' % par.get('velocidad_maxima_permitida', 40))
    elif not vel[1] < vel[0] < vel[2]:
        problemas.append('Debe cumplirse lenta < nominal < rápida')
    w, d = par['punto_intermedio'], par['desviacion_final']
    for nombre, valor in (('rebase W', w['rebase_deg']), ('desviación D', d['magnitud_deg'])):
        if not 0 < valor <= par['max_variacion_deg']:
            problemas.append('%s debe estar entre 0 y %s°' % (nombre, par['max_variacion_deg']))
    for p in ct.NOMBRES_POSTURAS:
        if (cfg['posturas'].get(p) or {}).get('angulos_deg') is None:
            problemas.append('Postura %s sin registrar' % p)
    if exigir_validacion and not par.get('validado_docente'):
        problemas.append('Parámetros P03 (velocidad nominal y variaciones) sin validación docente')
    return problemas


def _dentro_con_margen(q, limites, margen):
    return all(lo + margen <= a <= hi - margen for a, (lo, hi) in zip(q, limites))


def objetivos(tipo, q_origen, q_destino, par, cfg, signo=1):
    """Devuelve la lista de segmentos [(q_objetivo, velocidad), ...] de un movimiento.

    N, V-, V+: un segmento al destino con la velocidad correspondiente.
    W: primero un punto intermedio (articulaciones en el punto medio, salvo la articulación
       elegida, que rebasa en `rebase_deg` el intervalo origen-destino) y luego el destino.
    D: un segmento a un destino desplazado `magnitud_deg` en una articulación (signo ±1).
    Lanza ValueError si algún objetivo queda fuera de los límites con margen.
    """
    limites, margen = cfg['limites_deg'], par['margen_limites_deg']
    v_nom = par['velocidad_nominal']
    if tipo == 'N':
        seg = [(list(q_destino), v_nom)]
    elif tipo == 'V-':
        seg = [(list(q_destino), par['velocidad_lenta'])]
    elif tipo == 'V+':
        seg = [(list(q_destino), par['velocidad_rapida'])]
    elif tipo == 'W':
        j = par['punto_intermedio']['articulacion'] - 1
        rebase = par['punto_intermedio']['rebase_deg']
        w = [(a + b) / 2.0 for a, b in zip(q_origen, q_destino)]
        alto = max(q_origen[j], q_destino[j]) + rebase
        bajo = min(q_origen[j], q_destino[j]) - rebase
        lo, hi = limites[j]
        # Se rebasa hacia el lado con más holgura respecto al límite articular.
        w[j] = alto if (hi - alto) >= (bajo - lo) else bajo
        seg = [(w, v_nom), (list(q_destino), v_nom)]
    elif tipo == 'D':
        j = par['desviacion_final']['articulacion'] - 1
        q = list(q_destino)
        q[j] += signo * par['desviacion_final']['magnitud_deg']
        seg = [(q, v_nom)]
    else:
        raise ValueError('Tipo desconocido: %s' % tipo)
    for q, _v in seg:
        if not _dentro_con_margen(q, limites, margen):
            raise ValueError('Objetivo %s fuera de límites con margen de %s°' % ([round(a, 1) for a in q], margen))
    return [([round(a, 2) for a in q], v) for q, v in seg]


def ejecutar_segmentos(robot, segmentos, limites, tolerancia=3.0, plazo=60.0, confirmaciones=3,
                       quietud=0.3, tolerancia_paso=5.0, pausa_en_paso=True):
    """Ejecuta los segmentos y registra la trayectoria completa.

    Cronómetro: time.monotonic() justo antes de escribir la primera orden.
    Segmentos intermedios: se pasa al siguiente cuando el brazo lleva PAUSA_PASO_S quieto a
    <= tolerancia_paso grados del punto intermedio. Con pausa_en_paso=False se envía la orden
    siguiente con el brazo aún en marcha: así falló la clase W el 15/12/2026 (solo diagnóstico).
    Si el brazo queda quieto lejos del objetivo ATASCO_S segundos, se lanza OrdenNoEjecutada.
    Ante cualquier fallo, la excepción lleva en .trayectoria las lecturas hechas hasta entonces.
    Segmento final: misma regla de llegada que el interciclo: `confirmaciones` lecturas seguidas a
    <= tolerancia del objetivo y sin cambios mayores que `quietud` entre lecturas. duracion_s es el
    instante de la PRIMERA lectura de esa secuencia.
    """
    trayectoria = []   # (t_s, segmento, q)
    fallidas = fallidas_seguidas = 0
    t0 = time.monotonic()
    ultimo = len(segmentos) - 1
    q = previo = None
    primera_ok = None
    try:
        for s, (objetivo, velocidad) in enumerate(segmentos):
            objetivo = ct.vector(objetivo)
            if not ct.dentro_de_limites(objetivo, limites):
                raise ct.MovimientoError('Objetivo fuera de límites; no se envía.')
            ct.enviar_angulos(robot, objetivo, velocidad)
            seguidas, primera_ok, previo = 0, None, None
            q_ref, t_ref = None, time.monotonic() - t0
            q_paso, t_paso = None, None
            while True:
                if time.monotonic() - t0 > plazo:
                    raise ct.MovimientoError('Sin llegada confirmada en %.0f s; se solicitó parada.' % plazo)
                try:
                    q = ct.leer_angulos_rapido(robot)
                except ct.LecturaError:
                    fallidas += 1
                    fallidas_seguidas += 1
                    if fallidas_seguidas > 25:   # ~2 s sin ninguna respuesta del controlador
                        raise
                    continue
                fallidas_seguidas = 0
                t = time.monotonic() - t0
                trayectoria.append((t, s, q))
                if not ct.dentro_de_limites(q, limites):
                    raise ct.MovimientoError('Lectura fuera de límites durante el movimiento.')
                dist = max(abs(a - b) for a, b in zip(q, objetivo))
                quieto = previo is not None and max(abs(a - b) for a, b in zip(q, previo)) <= quietud
                if q_ref is None or max(abs(a - b) for a, b in zip(q, q_ref)) > ATASCO_DEG:
                    q_ref, t_ref = q, t
                elif t - t_ref > ATASCO_S and dist > (tolerancia_paso if s < ultimo else tolerancia):
                    raise OrdenNoEjecutada('Segmento %d de %d: brazo quieto en %s, a %.1f° del objetivo.' % (
                        s + 1, len(segmentos), [round(a, 1) for a in q], dist))
                if s < ultimo:
                    if dist <= tolerancia_paso:
                        if not pausa_en_paso:
                            break
                        if q_paso is None or max(abs(a - b) for a, b in zip(q, q_paso)) > PAUSA_PASO_DEG:
                            q_paso, t_paso = q, t
                        elif t - t_paso >= PAUSA_PASO_S:
                            break
                else:
                    if dist <= tolerancia and quieto:
                        if primera_ok is None:
                            primera_ok = t
                        seguidas += 1
                        if seguidas >= confirmaciones:
                            break
                    else:
                        primera_ok, seguidas = None, 0
                previo = q
                time.sleep(0.005)
    except BaseException as exc:
        ct.detener(robot)
        exc.trayectoria = trayectoria
        raise
    instantes = [t for t, _s, _q in trayectoria]
    periodos = [b - a for a, b in zip(instantes, instantes[1:])]
    final = ct.vector(segmentos[-1][0])
    return {
        'duracion_s': primera_ok,
        't_confirmacion_s': instantes[-1],
        'q_fin': q,
        'error_cmd_max_deg': max(abs(a - b) for a, b in zip(q, final)),
        'lecturas': len(trayectoria),
        'lecturas_fallidas': fallidas,
        'periodo_lectura_medio_s': statistics.mean(periodos) if periodos else float('nan'),
        'trayectoria': trayectoria,
    }


def estado_controlador(robot):
    """Lecturas de diagnóstico (no mueve ni borra errores). Error 1-6: límite articular; 16-19: protección de colisión."""
    estado = {}
    for nombre in ('get_error_information', 'is_power_on', 'is_all_servo_enable', 'is_paused', 'is_moving',
                   'get_fresh_mode', 'get_servo_status', 'get_servo_temps', 'get_servo_voltages'):
        try:
            estado[nombre] = getattr(robot, nombre)()
        except Exception as exc:
            estado[nombre] = 'no disponible: %s' % type(exc).__name__
    return estado


def ir_a(robot, q_objetivo, velocidad, cfg, eventos=None, intentos=5):
    """Movimiento auxiliar de un segmento (posicionamiento, retorno); no es dato.

    El controlador ignora a veces una orden (la propia pymycobot la reenvía hasta 3 veces); aquí se
    repite la misma orden y cada repetición queda en el registro de eventos.
    """
    for n in range(1, intentos + 1):
        try:
            return ejecutar_segmentos(robot, [(ct.vector(q_objetivo), velocidad)], cfg['limites_deg'],
                                      cfg['tolerancia_deg'], cfg['plazo_s'], cfg['confirmaciones_llegada'])
        except (OrdenNoEjecutada, ct.LecturaError) as exc:
            print('   [auxiliar] %s Intento %d de %d.' % (exc, n, intentos), flush=True)
            if eventos is not None:
                ct.evento(eventos, 'auxiliar_no_ejecutado', intento=n, motivo='%s: %s' % (type(exc).__name__, exc),
                          destino=list(q_objetivo), lecturas=len(getattr(exc, 'trayectoria', [])))
            if n == intentos:
                raise
            time.sleep(1.0)


def filas_trayectoria(id_mov, trayectoria):
    filas = []
    for k, (t, s, q) in enumerate(trayectoria):
        fila = {'id': id_mov, 'k': k, 't_s': round(t, 4), 'segmento': s}
        for j in range(6):
            fila['q%d' % (j + 1)] = round(q[j], 2)
        filas.append(fila)
    return filas


def anexar_filas(path, filas, campos):
    """Anexa varias filas en una sola escritura (una trayectoria completa por movimiento)."""
    import csv
    import os
    nuevo = not path.exists()
    with path.open('a', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=campos, extrasaction='ignore')
        if nuevo:
            w.writeheader()
        for fila in filas:
            w.writerow(fila)
        f.flush()
        os.fsync(f.fileno())
