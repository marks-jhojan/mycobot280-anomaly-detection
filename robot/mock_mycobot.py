"""Réplica SIMULADA de la API de pymycobot (MyCobot280) para probar el código sin robot.

Sus duraciones y trayectorias salen de una fórmula inventada: NO son mediciones y NUNCA deben
entregarse. MOCK_LATENCIA (s) imita el periodo de lectura del robot real (~0,044 s con 0,035).
Todo lo que se ejecuta con --simulado se guarda en datos_simulados/ y evidencias_simulados/.
"""
import math
import os
import random
import threading
import time


class MockMyCobot280:
    def __init__(self, port=None, baudrate=None):
        semilla = os.environ.get('MOCK_SEMILLA')
        self._rng = random.Random(int(semilla) if semilla else None)
        self._q = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        self._inicio = None
        self._origen = list(self._q)
        self._objetivo = list(self._q)
        self._duracion = 0.0
        self._lock = threading.Lock()
        self._fallo_lectura = float(os.environ.get('MOCK_FALLO_LECTURA', '0.02'))
        self._latencia = float(os.environ.get('MOCK_LATENCIA', '0.012'))
        self.servos = 1
        self.pausado = 1 if os.environ.get('MOCK_PAUSADO') else 0

    # Movimiento simulado: perfil suave con duración ~ D_max / velocidad + sobrecarga.
    def _actualizar(self):
        if self._inicio is None:
            return
        s = (time.monotonic() - self._inicio) / self._duracion
        if s >= 1:
            self._q = list(self._objetivo)
            self._inicio = None
            return
        f = 0.5 - 0.5 * math.cos(math.pi * s)
        self._q = [a + (b - a) * f for a, b in zip(self._origen, self._objetivo)]

    def get_angles(self):
        time.sleep(self._latencia)
        with self._lock:
            self._actualizar()
            if self._rng.random() < self._fallo_lectura:
                return -1
            return [round(a + self._rng.gauss(0, 0.08), 2) for a in self._q]

    def send_angles(self, angles, speed):
        time.sleep(self._latencia)
        with self._lock:
            self._actualizar()
            if self.pausado:
                return None
            if self._inicio is not None and os.environ.get('MOCK_IGNORA_EN_MOVIMIENTO') == '1':
                return None   # imita un controlador que descarta la orden si el brazo aún se mueve
            if self._rng.random() < float(os.environ.get('MOCK_PIERDE_ORDEN', '0')):
                return None   # orden perdida al azar, como en el robot real el 15/12
            self._origen = list(self._q)
            self._objetivo = [float(a) for a in angles]
            d_max = max(abs(b - a) for a, b in zip(self._origen, self._objetivo))
            base = 0.35 + d_max / (0.9 * speed + 4.0)
            self._duracion = max(0.2, base * (1 + self._rng.gauss(0, 0.04)))
            self._inicio = time.monotonic()
        return None

    def is_moving(self):
        time.sleep(self._latencia)
        with self._lock:
            self._actualizar()
            return 1 if self._inicio is not None else 0

    def is_in_position(self, data, id=0):
        with self._lock:
            self._actualizar()
            return 1 if all(abs(a - b) < 1 for a, b in zip(self._q, data)) else 0

    def stop(self):
        with self._lock:
            self._actualizar()
            self._inicio = None
            self._objetivo = list(self._q)

    def is_paused(self):
        return self.pausado

    def resume(self):
        if os.environ.get('MOCK_PAUSADO') != 'fijo':
            self.pausado = 0

    def is_power_on(self):
        return 1

    def power_on(self):
        return None

    def is_all_servo_enable(self):
        return self.servos

    def release_all_servos(self, data=None):
        self.servos = 0

    def focus_all_servos(self):
        self.servos = 1

    def get_error_information(self):
        return 0

    def close(self):
        pass
