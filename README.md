# IF P03 · Detección de movimientos articulares atípicos en el MyCobot 280

Investigación formativa · RIA-704 Inteligencia Artificial · 7A
Equipo: Jhojan Vicente Jiménez Armijos (coordinador), Cristian Emmanuel Lara Chacón, Royert Renee Mora Heras y Kristhel Romina Heredia Godoy.

## Estructura

| Carpeta / archivo | Contenido |
|---|---|
| `robot/` | Scripts que se ejecutan **en la Jetson del robot** (Python 3.8 + pymycobot) |
| `robot/cobot_tiempos.py` | Núcleo del interciclo G01, sin cambios: conexión, lectura rápida de ángulos, envío de órdenes, parada y registros |
| `robot/p03_nucleo.py` | Lo nuevo de P03: objetivos de cada clase de movimiento con comprobaciones de seguridad, ejecución de varios segmentos y registro de la trayectoria completa |
| `robot/00_chequeo.py` | Identifica el equipo y comprueba el controlador **sin mover** el brazo |
| `robot/01_posturas.py` | Registro, prueba y validación de P0–P3 (del interciclo) |
| `robot/01b_variantes_p03.py` | Muestra, prueba y valida las variaciones de P03 (video para el docente) |
| `robot/planificar_p03.py` | Plan de la campaña: semilla 303, 104 movimientos, rondas 5–6 como TEST |
| `robot/02_adquisicion_p03.py` | Campaña por rondas, reanudable |
| `robot/mock_mycobot.py` | Réplica **simulada** del robot, solo para probar el código |
| `config/posturas.json` | Posturas P0–P3 y velocidades 20/40 del mismo robot, validadas por el docente en el interciclo (16/11/2026) |
| `config/p03_parametros.json` | Velocidad nominal 30, V− 20, V+ 40, W (J1 rebasa 15°) y D (J5 ±8°); **pendiente de validación** |
| `config/plan_p03.json` | Plan generado antes de adquirir |
| `modelo/03_modelo_p03.ipynb` | Cuaderno de análisis (lee `datos/`, rechaza datos no físicos) |
| `modelo/03_modelo_p03_prueba_simulada.ipynb` | El mismo cuaderno ejecutado con `datos_simulados/`: **solo prueba que el código funciona** |
| `datos_simulados/`, `evidencias_simulados/` | Campaña completa con la réplica. **NO son datos del proyecto** |
| `herramientas/generar_cuaderno_p03.py` | Regenera el cuaderno |
| `GUIA_LABORATORIO_P03.md` | Paso a paso del día de laboratorio |

Cuando se adquieran datos reales, aparecerán `datos/` (p03_movimientos.csv, p03_trayectorias.csv, p03_intentos_fallidos.csv) y `evidencias/` (eventos_p03.jsonl, chequeos).

## Ejecución

**En el robot** (desde `robot/`):

```bash
python3 00_chequeo.py
python3 01_posturas.py                  # probar / validar P0-P3
python3 01b_variantes_p03.py ver        # objetivos calculados de W y D
python3 01b_variantes_p03.py probar P0-P1 W
python3 01b_variantes_p03.py validar
python3 planificar_p03.py
python3 02_adquisicion_p03.py --ronda 0     # ... hasta --ronda 6
```

**Análisis** (Windows, Jupyter o Colab; carpeta `modelo/`):

```bash
pip install -r requirements.txt
jupyter nbconvert --to notebook --execute 03_modelo_p03.ipynb --output 03_modelo_p03.ipynb
```

Para repetir la prueba con la réplica: `PERMITIR_SIMULADO=1` (en PowerShell: `$env:PERMITIR_SIMULADO="1"`).

## Verificación hecha (12/12/2026, sin robot)

- Robot simulado con Python 3.8.20: plan, chequeo, prueba de variantes W y D, campaña completa de 104 movimientos (6281 lecturas), corte con SIGTERM a mitad de una ronda y reanudación sin duplicados, y negativa a mover en modo real sin validación docente.
- Cuaderno con numpy 2.2.6, pandas 2.2.3, scikit-learn 1.6.1 y matplotlib 3.10.3: se ejecuta sin errores; los cálculos a mano coinciden con las funciones.
- Los resultados de la réplica no tienen valor experimental.

## Ensayo en el robot real (15/12/2026, 17:59–18:01, sin validación docente: NO es dato del proyecto)

- 32 de 32 movimientos de las rondas 1 y 2 (`datos_ensayo/`), con 1 repetición: en R2-M07 el controlador dejó de responder unos 2 s.
- Cambios derivados del ensayo, hechos antes de la campaña oficial: reposo de 0,4 s en el punto intermedio de W, hasta 4 repeticiones por movimiento y velocidad pico con ventana de 0,3 s.
- `LABORATORIO_P03.bat` y `robot/menu_p03.py` ejecutan la sesión desde Windows; `robot/00b_home.py` lleva el brazo a ceros.

## Campaña oficial (15/12/2026, 18:32–18:41, con validación docente)

- `datos/`: 104 de 104 movimientos y 3895 lecturas; 2 intentos fallidos repetidos (R4-M12 y R6-M12).
- Resultado en TEST: árbol F1 = 0,909; umbral F1 = 0,800; 2 falsas alarmas de 16 en ambos.
- Seis movimientos tienen llegada imprecisa (más de 1 s sin lecturas útiles). Se conservan en el análisis principal; la sección 8 del cuaderno repite el análisis sin ellos (0,966 y 0,800).

## Segunda campaña (15/12/2026, 18:48–19:11, semilla 304)

- `datos_replica/`: 104 de 104 movimientos y 4230 lecturas. El programa repitió las mediciones con más de 0,5 s de incertidumbre de llegada (3 casos).
- Se interrumpió después de R3-M02 (el controlador dejó de ejecutar órdenes) y continuó desde R3-M03 tras reiniciar el robot.
- Se usa solo como prueba independiente. Árbol F1 = 1,000 y umbral 0,750 con el modelo principal; 0,980 y 0,843 entrenando sin las mediciones imprecisas.
- Si el puerto está ocupado después de encender el robot, revisar `gemelo.service` y `automatic-ager/aging.py` (pedir permiso al técnico).

## Uso de IA generativa

Se usó un asistente de IA generativa (Claude) para adaptar el código del interciclo, diseñar el plan de ensayos y preparar el cuaderno. El equipo debe revisar, ejecutar y poder explicar cada script antes de usarlo en el laboratorio.

## Sobre esta copia

No incluye los informes, la presentación, los videos ni una copia de respaldo anterior de los datos.

## English summary

Detection of atypical joint movements on a physical myCobot 280. Two campaigns of 104 movements each compare a decision tree with a threshold rule. On the held-out test, the tree reached F1 = 0.909 and the threshold 0.800. Team: Jhojan Vicente Jiménez Armijos (coordinator), Cristian Emmanuel Lara Chacón, Royert Renee Mora Heras and Kristhel Romina Heredia Godoy.
