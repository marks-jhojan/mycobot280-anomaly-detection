"""Núcleo común del Grupo 01: conexión, lectura articular, ejecución validada y medición.

Compatible con Python 3.8 (Jetson Nano del laboratorio). Solo usa la biblioteca estándar
y pymycobot. En modo simulado usa mock_mycobot.py, cuyos datos nunca forman parte de la entrega.
"""
import csv
import datetime
import json
import math
import os
from pathlib import Path
import platform
import shutil
import socket
import statistics
import struct
import subprocess
import threading
import time

_AQUI = Path(__file__).resolve().parent
# Kit de trabajo: robot/ y config/ son hermanas. Entrega final (plana): config/ junto al script.
RAIZ = _AQUI if (_AQUI / 'config').is_dir() else _AQUI.parent
CONFIG_REAL = RAIZ / 'config' / 'posturas.json'
CONFIG_SIMULADA = RAIZ / 'config' / 'posturas_simulacion.json'
PLAN = RAIZ / 'config' / 'plan_campana.json'
NOMBRES_POSTURAS = ['P0', 'P1', 'P2', 'P3']
ETIQUETAS_VELOCIDAD = ['V1', 'V2']

Q_INI = ['q%d_ini' % j for j in range(1, 7)]
Q_OBJ = ['q%d_obj' % j for j in range(1, 7)]
Q_FIN = ['q%d_fin' % j for j in range(1, 7)]
# Campos exigidos por el enunciado, en su orden; después, campos auxiliares de trazabilidad.
CAMPOS_EXIGIDOS = (['id', 'ronda', 'fecha_hora', 'postura_origen', 'postura_destino']
                   + Q_INI + Q_OBJ + ['velocidad_api', 'duracion_real_s', 'estado', 'observaciones'])
CAMPOS_AUXILIARES = (['etiqueta_velocidad'] + Q_FIN
                     + ['error_max_final_deg', 't_confirmacion_s', 'lecturas_durante_movimiento',
                        'periodo_lectura_medio_s', 'lecturas_fallidas', 'is_moving_final',
                        'is_in_position_final', 'tolerancia_deg',
                        'modo', 'validacion_docente_al_ejecutar', 'host'])
CAMPOS = CAMPOS_EXIGIDOS + CAMPOS_AUXILIARES


class LecturaError(RuntimeError):
    """No se obtuvieron seis ángulos válidos."""


class MovimientoError(RuntimeError):
    """El movimiento no pudo confirmarse; se solicitó parada."""


# ---------------------------------------------------------------- rutas y configuración

def rutas(simulado, ensayo=False):
    """Directorios de datos y evidencias. Lo simulado y los ensayos quedan siempre separados."""
    sufijo = '_simulados' if simulado else ('_ensayo' if ensayo else '')
    datos = RAIZ / ('datos' + sufijo)
    evid = RAIZ / ('evidencias' + sufijo)
    datos.mkdir(parents=True, exist_ok=True)
    evid.mkdir(parents=True, exist_ok=True)
    return {
        'datos': datos,
        'validos': datos / '01_datos_originales.csv',
        'fallidos': datos / '01b_intentos_fallidos.csv',
        'evidencias': evid,
        'eventos': evid / 'eventos.jsonl',
        'demo': evid / 'demo_registro.csv',
    }


def cargar_config(simulado=False):
    path = CONFIG_SIMULADA if simulado else CONFIG_REAL
    return json.loads(path.read_text(encoding='utf-8')), path


def guardar_config(cfg, path):
    carpeta = path.parent / 'respaldos'
    carpeta.mkdir(exist_ok=True)
    respaldo = carpeta / ('%s_%s.json' % (path.stem, time.strftime('%Y%m%d_%H%M%S_') + str(time.time_ns() % 10**6)))
    if path.exists():
        shutil.copy2(str(path), str(respaldo))
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(path)


def vector(valor):
    """Convierte una respuesta de get_angles() en seis floats finitos o lanza LecturaError."""
    if not isinstance(valor, (list, tuple)) or len(valor) != 6:
        raise LecturaError('No se recibieron seis ángulos: %r' % (valor,))
    salida = []
    for v in valor:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise LecturaError('Lectura articular inválida: %r' % (valor,))
        salida.append(float(v))
    return salida


def dentro_de_limites(q, limites):
    return all(lo <= a <= hi for a, (lo, hi) in zip(q, limites))


def comprobar_config_para_mover(cfg, exigir_validacion=True):
    """Comprueba posturas, velocidades y separación mínima. Devuelve la lista de problemas."""
    problemas = []
    posturas = cfg.get('posturas', {})
    for nombre in NOMBRES_POSTURAS:
        p = posturas.get(nombre) or {}
        q = p.get('angulos_deg')
        if q is None:
            problemas.append('%s sin ángulos registrados' % nombre)
            continue
        try:
            q = vector(q)
        except LecturaError as exc:
            problemas.append('%s: %s' % (nombre, exc))
            continue
        if not dentro_de_limites(q, cfg['limites_deg']):
            problemas.append('%s fuera de límites articulares' % nombre)
        if exigir_validacion and not p.get('validada_docente'):
            problemas.append('%s sin validación docente' % nombre)
    registradas = [(n, posturas[n]['angulos_deg']) for n in NOMBRES_POSTURAS
                   if (posturas.get(n) or {}).get('angulos_deg') is not None]
    minimo = cfg.get('separacion_minima_deg', 10)
    for i in range(len(registradas)):
        for k in range(i + 1, len(registradas)):
            (na, qa), (nb, qb) = registradas[i], registradas[k]
            if max(abs(a - b) for a, b in zip(qa, qb)) < minimo:
                problemas.append('%s y %s difieren menos de %s° en todas las articulaciones' % (na, nb, minimo))
    vel = cfg.get('velocidades_api', {})
    for etiqueta in ETIQUETAS_VELOCIDAD:
        v = vel.get(etiqueta)
        if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= 100:
            problemas.append('Velocidad %s no definida (entero 1-100)' % etiqueta)
    if vel.get('V1') is not None and vel.get('V1') == vel.get('V2'):
        problemas.append('V1 y V2 deben ser distintas')
    if exigir_validacion and not cfg.get('velocidades_validadas_docente'):
        problemas.append('Velocidades sin validación docente')
    return problemas


# ---------------------------------------------------------------- conexión y estado

def puerto_ocupado(puerto):
    if not shutil.which('fuser') or not os.path.exists(puerto):
        return False
    return subprocess.run(['fuser', puerto], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode == 0


def conectar(cfg, simulado=False):
    """Devuelve un objeto con la API de pymycobot (real o simulada)."""
    if simulado:
        from mock_mycobot import MockMyCobot280
        return MockMyCobot280()
    puerto, baud = cfg['puerto'], int(cfg['baudrate'])
    if not os.path.exists(puerto):
        raise RuntimeError('No existe el puerto %s. ¿Se ejecuta en la Jetson del robot?' % puerto)
    if puerto_ocupado(puerto):
        raise RuntimeError('El puerto %s está ocupado por otro proceso; ciérrelo antes.' % puerto)
    try:
        from pymycobot.mycobot280 import MyCobot280  # import verificado en el Bloque I
    except ImportError:
        from pymycobot.mycobot import MyCobot as MyCobot280
    robot = MyCobot280(puerto, baud)
    time.sleep(0.5)
    return robot


def version_pymycobot():
    try:
        import pymycobot
        return getattr(pymycobot, '__version__', 'desconocida')
    except ImportError:
        return 'no instalada'


def leer_angulos(robot, intentos=5, espera=0.1):
    """get_angles() con reintentos; el Bloque I registró un fallo inicial de lectura."""
    ultimo = None
    for _ in range(intentos):
        try:
            return vector(robot.get_angles())
        except LecturaError as exc:
            ultimo = exc
            time.sleep(espera)
    raise LecturaError('Sin lectura válida tras %d intentos (%s)' % (intentos, ultimo))


def _leer_con_reintento(robot, intentos=5):
    ultimo = None
    for _ in range(intentos):
        try:
            return leer_angulos_rapido(robot)
        except LecturaError as exc:
            ultimo = exc
            time.sleep(0.05)
    raise LecturaError('Sin lectura válida tras %d intentos (%s)' % (intentos, ultimo))


def lectura_estable(robot, muestras=4, dispersion_max=1.0, pausa=0.15):
    lecturas = []
    for _ in range(muestras):
        lecturas.append(_leer_con_reintento(robot))
        time.sleep(pausa)
    for j in range(6):
        valores = [q[j] for q in lecturas]
        if max(valores) - min(valores) > dispersion_max:
            raise LecturaError('El brazo no está quieto (J%d varía %.2f°)' % (j + 1, max(valores) - min(valores)))
    return [statistics.median(q[j] for q in lecturas) for j in range(6)]


def comprobar_listo(robot):
    """Alimentación, servos habilitados, sin error y en reposo. No envía movimiento."""
    if robot.is_power_on() != 1:
        raise RuntimeError('El controlador no confirma alimentación (is_power_on != 1).')
    if robot.is_all_servo_enable() != 1:
        raise RuntimeError('No todos los servos están habilitados. Sujete el brazo y use 01_posturas.py -> fijar.')
    error = robot.get_error_information()
    if error not in (0, None):
        raise RuntimeError('El controlador informa error: %r' % (error,))
    if robot.is_moving() == 1:
        raise RuntimeError('El brazo informa que está en movimiento.')


def detener(robot):
    try:
        robot.stop()
    except Exception:
        pass


# ---------------------------------------------------------------- características y medición

def caracteristicas(q_ini, q_obj):
    """D_total = Σ|q_obj,j − q_ini,j| y D_max = max|q_obj,j − q_ini,j| (grados)."""
    diferencias = [abs(b - a) for a, b in zip(q_ini, q_obj)]
    return sum(diferencias), max(diferencias), diferencias


# Hallazgo en el robot (16/11/2026, pymycobot 3.7.0, myCobot280 Jetson):
#  1) send_angles() espera una respuesta que este firmware no envía: reintenta 3 veces (reenviando la
#     orden) y bloquea ~1,5 s. Por eso la orden se escribe UNA vez, sin esperar respuesta.
#  2) Durante el movimiento, el controlador retransmite por el mismo UART los puntos de la trayectoria
#     (~cada 30 ms). Esas tramas desordenan la lectura de pymycobot y causan pausas de ~0,5 s.
#     Por eso get_angles se lee con un analizador propio que vacía el búfer y busca solo la respuesta
#     fe fe 0e 20 ... fa (mismo protocolo y misma escala /100 que get_angles; verificado en reposo).

def _es_pymycobot(robot):
    return hasattr(robot, '_serial_port') and hasattr(robot, '_flatten') and hasattr(robot, '_write')


def _candado(robot):
    return getattr(robot, 'lock', None) or threading.Lock()


def enviar_angulos(robot, q, velocidad):
    """Envía SEND_ANGLES una sola vez, sin esperar respuesta (ver hallazgo 1)."""
    if not _es_pymycobot(robot):
        return robot.send_angles(q, int(velocidad))
    from pymycobot.common import ProtocolCode
    robot.calibration_parameters(class_name=robot.__class__.__name__, angles=q, speed=int(velocidad))
    enteros = [robot._angle2int(a) for a in q]
    comando, _ = super(type(robot), robot)._mesg(ProtocolCode.SEND_ANGLES, enteros, int(velocidad))
    with _candado(robot):
        robot._write(robot._flatten(comando))
    return None


def leer_angulos_rapido(robot, espera=0.08):
    """get_angles() con analizador propio (ver hallazgo 2). Devuelve 6 ángulos o lanza LecturaError."""
    if not _es_pymycobot(robot):
        return vector(robot.get_angles())
    from pymycobot.common import ProtocolCode
    sp = robot._serial_port
    cabecera = bytes([0xFE, 0xFE, 0x0E, ProtocolCode.GET_ANGLES])
    with _candado(robot):
        sp.reset_input_buffer()
        sp.write(bytes([0xFE, 0xFE, 0x02, ProtocolCode.GET_ANGLES, 0xFA]))
        sp.flush()
        t = time.monotonic()
        buf = b''
        while time.monotonic() - t < espera:
            n = sp.in_waiting
            if n:
                buf += sp.read(n)
                i = buf.find(cabecera)
                if i >= 0 and len(buf) >= i + 17 and buf[i + 16] == 0xFA:
                    return vector([v / 100.0 for v in struct.unpack('>6h', buf[i + 4:i + 16])])
            time.sleep(0.001)
    raise LecturaError('Sin respuesta de GET_ANGLES en %.0f ms' % (espera * 1000))


def mover_y_medir(robot, objetivo, velocidad, limites, tolerancia=2.0, plazo=60.0,
                  confirmaciones=3, quietud=0.3):
    """Envía la orden y mide la duración con reloj monotónico.

    duracion_real_s: desde justo antes de escribir la orden hasta la PRIMERA lectura de la secuencia
    que confirma la llegada: `confirmaciones` lecturas consecutivas de get_angles con las seis
    articulaciones a <= `tolerancia` grados del destino y sin cambio mayor que `quietud` grados entre
    lecturas (brazo detenido). t_confirmacion_s es el instante en que se completa la confirmación.
    Después se registran is_moving() e is_in_position() como comprobación adicional de la API.
    No se espera un tiempo fijo.
    """
    objetivo = vector(objetivo)
    if not dentro_de_limites(objetivo, limites):
        raise MovimientoError('Destino fuera de límites articulares; no se envía.')
    lecturas = fallidas = seguidas = 0
    instantes = []
    primera_ok = None
    q = previo = None
    t_orden = time.monotonic()
    respuesta = enviar_angulos(robot, objetivo, velocidad)
    try:
        while True:
            if time.monotonic() - t_orden > plazo:
                raise MovimientoError('Sin llegada confirmada en %.0f s; se solicitó parada.' % plazo)
            try:
                q = leer_angulos_rapido(robot)
            except LecturaError:
                fallidas += 1
                if fallidas > 50:
                    raise
                continue
            t_lectura = time.monotonic()
            lecturas += 1
            instantes.append(t_lectura)
            if not dentro_de_limites(q, limites):
                raise MovimientoError('Lectura fuera de límites durante el movimiento.')
            cerca = all(abs(a - b) <= tolerancia for a, b in zip(q, objetivo))
            quieto = previo is not None and max(abs(a - b) for a, b in zip(q, previo)) <= quietud
            previo = q
            if cerca and quieto:
                if primera_ok is None:
                    primera_ok = t_lectura
                seguidas += 1
                if seguidas >= confirmaciones:
                    break
            else:
                primera_ok, seguidas = None, 0
            time.sleep(0.005)
    except BaseException:
        detener(robot)
        raise
    t_fin = time.monotonic()
    try:
        moviendo = robot.is_moving()
    except Exception as exc:
        moviendo = 'error: %s' % exc
    try:
        en_posicion = robot.is_in_position(objetivo, 0)
    except Exception as exc:
        en_posicion = 'error: %s' % exc
    periodos = [b - a for a, b in zip(instantes, instantes[1:])]
    return {
        'duracion_real_s': primera_ok - t_orden,
        't_confirmacion_s': t_fin - t_orden,
        'q_fin': q,
        'error_max_final_deg': max(abs(a - b) for a, b in zip(q, objetivo)),
        'lecturas': lecturas,
        'lecturas_fallidas': fallidas,
        'periodo_lectura_medio_s': statistics.mean(periodos) if periodos else float('nan'),
        'is_moving_final': moviendo,
        'is_in_position_final': en_posicion,
        'respuesta_send_angles': respuesta,
    }


# ---------------------------------------------------------------- registros

def ahora_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def anexar_csv(path, fila, campos=CAMPOS):
    nuevo = not path.exists()
    with path.open('a', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=campos, extrasaction='ignore')
        if nuevo:
            w.writeheader()
        w.writerow(fila)
        f.flush()
        os.fsync(f.fileno())


def leer_csv(path):
    if not path.exists():
        return []
    with path.open(newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def evento(path, tipo, **datos):
    registro = {'timestamp': time.time(), 'fecha_hora': ahora_iso(), 'evento': tipo}
    registro.update(datos)
    with path.open('a', encoding='utf-8') as f:
        f.write(json.dumps(registro, ensure_ascii=False, default=str) + '\n')


def host():
    return socket.gethostname()


def info_equipo():
    os_txt = platform.platform()
    try:
        for linea in Path('/etc/os-release').read_text().splitlines():
            if linea.startswith('PRETTY_NAME='):
                os_txt = linea.split('=', 1)[1].strip('"')
    except OSError:
        pass
    return {'host': host(), 'sistema': os_txt, 'python': platform.python_version(),
            'pymycobot': version_pymycobot(), 'maquina': platform.machine()}


def confirmar(texto, palabra, entrada=input):
    respuesta = entrada('%s\nEscriba %s para continuar (otra cosa cancela): ' % (texto, palabra)).strip()
    if respuesta != palabra:
        raise KeyboardInterrupt('Cancelado por el operador')


def r2(x, nd=3):
    return round(float(x), nd)
