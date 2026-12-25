"""Genera modelo/03_modelo_p03.ipynb (cuaderno del proyecto P03) con nbformat.

python3 herramientas/generar_cuaderno_p03.py
El cuaderno lee ../datos/ (datos reales). Para probar el código con la réplica:
PERMITIR_SIMULADO=1 jupyter nbconvert --execute ... (lee ../datos_simulados/ y lo anuncia).
"""
from pathlib import Path

import nbformat as nbf

RAIZ = Path(__file__).resolve().parent.parent
celdas = []


def md(texto):
    celdas.append(nbf.v4.new_markdown_cell(texto.strip('\n')))


def code(texto):
    celdas.append(nbf.v4.new_code_cell(texto.strip('\n')))


md(r"""
# P03 · Detección de movimientos articulares atípicos en el MyCobot 280

**RIA-704 Inteligencia Artificial · 7A · Investigación formativa**
Equipo: Jhojan Vicente Jiménez Armijos (coordinador), Cristian Emmanuel Lara Chacón, Royert Renee Mora Heras y Kristhel Romina Heredia Godoy.

**Pregunta.** ¿Un árbol de decisión que combina variables de tiempo y de posición articular detecta los movimientos atípicos con más aciertos y menos falsas alarmas que una regla de umbral sobre la duración, en rondas no usadas para entrenar?

Orden del cuaderno:
1. Carga y auditoría de los datos (CSV originales sin modificar).
2. Partición por rondas (TRAIN = 0–4, TEST = 5–6), fijada en el plan antes de adquirir.
3. Medidas por movimiento a partir de la trayectoria y variables relativas a la operación nominal.
4. Selección de `k` (umbral) y de la complejidad del árbol con validación cruzada dejando una ronda fuera, solo en TRAIN.
5. Evaluación única en TEST, análisis de errores e interpretación.
""")

code(r"""
import hashlib
import json
import os
import platform
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import sklearn
from scipy.stats import binomtest
from sklearn.inspection import permutation_importance
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_score, recall_score
from sklearn.tree import DecisionTreeClassifier, export_text, plot_tree

SEMILLA = 42
RONDAS_TRAIN = [0, 1, 2, 3, 4]
RONDAS_TEST = [5, 6]
VARIABLES = ['dur_rel', 'vel_pico_rel', 'rebase_deg', 'error_final_deg']
print('Python', platform.python_version(), '| numpy', np.__version__, '| pandas', pd.__version__,
      '| scikit-learn', sklearn.__version__)
""")

md(r"""
## 1. Carga y auditoría

Leemos dos archivos generados por `02_adquisicion_p03.py` en la Jetson del robot:

- `p03_movimientos.csv`: una fila por movimiento válido (ronda, transición, tipo, ángulos inicial, destino nominal, comandado y final, duración medida).
- `p03_trayectorias.csv`: todas las lecturas de `get_angles()` de cada movimiento, con su instante `t_s` desde la orden.

Por defecto el cuaderno **rechaza datos que no sean físicos**. Solo con la variable de entorno `PERMITIR_SIMULADO=1` lee `datos_simulados/` (prueba del código con la réplica del robot), y lo anuncia.
""")

code(r"""
PERMITIR_SIMULADO = os.environ.get('PERMITIR_SIMULADO', '0') == '1'
nombre = 'datos_simulados' if PERMITIR_SIMULADO else 'datos'
CARPETA = next((p for p in [Path(nombre), Path('..') / nombre] if (p / 'p03_movimientos.csv').exists()), None)
assert CARPETA is not None, f'No se encontró {nombre}/p03_movimientos.csv junto al cuaderno ni en la carpeta superior'

mov = pd.read_csv(CARPETA / 'p03_movimientos.csv')
tray = pd.read_csv(CARPETA / 'p03_trayectorias.csv')

def sha256(ruta):
    return hashlib.sha256(Path(ruta).read_bytes()).hexdigest()

HUELLAS = {f: sha256(CARPETA / f) for f in ['p03_movimientos.csv', 'p03_trayectorias.csv']}
modos = set(mov['modo'])
if PERMITIR_SIMULADO:
    print('*' * 78)
    print('*** DATOS SIMULADOS: solo comprueban que el código funciona. NO son resultados del proyecto. ***')
    print('*' * 78)
else:
    assert modos == {'fisico'}, f'Hay filas que no son del robot validado: {modos}'
print('Carpeta:', CARPETA.as_posix())
print('Movimientos:', len(mov), '| lecturas de trayectoria:', len(tray), '| modo:', modos)
for f, h in HUELLAS.items():
    print(f'SHA-256 {f}: {h[:16]}...')
""")

code(r"""
# Comprobaciones de integridad: si alguna falla, el cuaderno se detiene.
assert mov['id'].is_unique, 'Hay movimientos repetidos'
assert (mov['estado'] == 'completado').all()
assert set(mov['id']) == set(tray['id']), 'Hay movimientos sin trayectoria o trayectorias sin movimiento'
assert (mov['atipico'] == (mov['tipo'] != 'N').astype(int)).all(), 'Etiqueta incoherente con el tipo'
lecturas = tray.groupby('id').size()
assert (lecturas.loc[mov['id']].to_numpy() == mov['lecturas'].to_numpy()).all()
assert (tray.groupby('id')['t_s'].apply(lambda t: t.is_monotonic_increasing)).all()

plan_path = next((p for p in [Path('config/plan_p03.json'), Path('../config/plan_p03.json')] if p.exists()), None)
if plan_path is not None:
    plan = pd.DataFrame(json.loads(plan_path.read_text(encoding='utf-8'))['movimientos'])
    faltan = sorted(set(plan['id']) - set(mov['id']))
    print('Movimientos del plan sin ejecutar:', faltan if faltan else 'ninguno')
    unido = mov.merge(plan[['id', 'tipo', 'transicion']], on='id', suffixes=('', '_plan'))
    assert (unido['tipo'] == unido['tipo_plan']).all() and (unido['transicion'] == unido['transicion_plan']).all()

pd.crosstab(mov['ronda'], mov['tipo'], margins=True, margins_name='total')
""")

md(r"""
### Calidad de la medición de la duración

La duración termina en la primera lectura que confirma la llegada. Si el controlador deja de responder justo entonces, esa lectura llega tarde y la duración sale inflada. Medimos esa **incertidumbre**: el tiempo entre la última lectura con el brazo todavía a más de 3° del objetivo y la lectura que fijó la duración. Este control no usa la etiqueta ni el tipo de movimiento.

El criterio (0,5 s) se definió **después** de ver los datos, porque el plan no lo preveía. Por eso no eliminamos nada del análisis principal: los movimientos afectados se conservan y la sección 8 repite el análisis sin ellos.
""")

code(r"""
INCERT_MAX_S = 0.5   # criterio posterior a la adquisición: solo para el análisis de sensibilidad

def incertidumbre_llegada(fila, t):
    # Segundos entre la última lectura a más de 3° del objetivo comandado y la lectura que fijó la duración.
    objetivo = fila[[f'q{j}_cmd' for j in range(1, 7)]].to_numpy(dtype=float)
    distancia = np.abs(t[[f'q{j}' for j in range(1, 7)]].to_numpy(dtype=float) - objetivo).max(axis=1)
    lejos = t['t_s'].to_numpy(dtype=float)[distancia > 3.0]
    return fila['duracion_s'] - (lejos[-1] if len(lejos) else 0.0)

grupos = {i: g.sort_values('k') for i, g in tray.groupby('id')}
mov['incert_s'] = [incertidumbre_llegada(f, grupos[f['id']]) for _, f in mov.iterrows()]
print('Incertidumbre mediana:', round(mov['incert_s'].median(), 3), 's')
print('Mayor valor por debajo del límite:', round(mov.loc[mov['incert_s'] <= INCERT_MAX_S, 'incert_s'].max(), 3), 's')
IMPRECISOS = set(mov.loc[mov['incert_s'] > INCERT_MAX_S, 'id'])
mov.loc[mov['id'].isin(IMPRECISOS), ['id', 'transicion', 'tipo', 'duracion_s', 'lecturas', 'incert_s']].round(3)
""")

md(r"""
## 2. Partición por rondas

La unidad independiente es la **ronda**: movimientos consecutivos del mismo bloque de tiempo comparten condiciones (temperatura, estado del controlador). Por eso no mezclamos movimientos sueltos al azar: TRAIN son las rondas 0–4 y TEST las rondas 5–6, fijadas en el plan (semilla 303) antes de adquirir. Las rondas 5 y 6 contienen cada combinación transición × variación exactamente una vez.
""")

code(r"""
mov['conjunto'] = np.where(mov['ronda'].isin(RONDAS_TEST), 'TEST', 'TRAIN')
assert set(mov['ronda']) <= set(RONDAS_TRAIN + RONDAS_TEST)
assert not set(mov.loc[mov['conjunto'] == 'TRAIN', 'id']) & set(mov.loc[mov['conjunto'] == 'TEST', 'id'])
pd.crosstab(mov['conjunto'], mov['atipico'].map({0: 'nominal', 1: 'atípico'}), margins=True, margins_name='total')
""")

md(r"""
## 3. Medidas por movimiento y variables del modelo

**Medidas que dependen solo del propio movimiento** (se calculan una vez):

| Medida | Cálculo | Qué detecta |
|---|---|---|
| `duracion_s` | Desde la orden hasta la primera lectura que confirma la llegada (medida en el robot) | Cambios de velocidad, rodeos |
| `vel_pico_dps` | Mayor velocidad media de la articulación dominante $d$ (la de mayor recorrido) en ventanas de al menos 0,3 s | Cambios de velocidad |
| `rebase_deg` | Cuánto sale cualquier articulación del intervalo entre su ángulo inicial y su ángulo final | Puntos intermedios fuera del camino |
| `error_final_deg` | $\max_j |q_{j,\text{fin}} - q_{j,\text{destino nominal}}|$ | Desviaciones del destino |

**Por qué una ventana de 0,3 s.** El controlador entrega las lecturas en ráfagas (huecos de hasta ~0,3 s seguidos de lecturas cada 16 ms), así que el cociente entre lecturas contiguas da picos falsos. En el ensayo previo del 15/12/2026, la velocidad de movimientos nominales iguales variaba entre 13 % y 41 % con lecturas contiguas, y entre 4 % y 12 % con la ventana. Ese ensayo no se usa para entrenar ni para evaluar.

**Variables relativas a la operación nominal**: la duración y la velocidad dependen de la transición (P0→P1 no dura lo mismo que P2→P3). Las dividimos por la media de los movimientos **nominales de entrenamiento** de esa transición:
$\text{dur\_rel} = T/\mu_T - 1$ y $\text{vel\_pico\_rel} = v/\mu_v - 1$. Esa referencia se recalcula en cada pliegue de la validación cruzada para no usar información de la ronda de validación.
""")

code(r"""
Q = [f'q{j}' for j in range(1, 7)]
VENTANA_V = 0.3   # s; fijada con el ensayo del 15/12/2026, antes de la campaña oficial

def vector_fila(fila, sufijo):
    return fila[[f'q{j}_{sufijo}' for j in range(1, 7)]].to_numpy(dtype=float)

def medidas_movimiento(fila, t):
    # Recibe la fila resumen y las lecturas de UN movimiento; devuelve sus cuatro medidas.
    q_ini, q_dest, q_fin = vector_fila(fila, 'ini'), vector_fila(fila, 'dest'), vector_fila(fila, 'fin')
    angulos = t[Q].to_numpy(dtype=float)
    tiempos = t['t_s'].to_numpy(dtype=float)
    d = int(np.argmax(np.abs(q_dest - q_ini)))            # articulación dominante (0..5)
    # Velocidad media desde cada lectura hasta la primera que está al menos VENTANA_V segundos después.
    b = np.searchsorted(tiempos, tiempos + VENTANA_V)
    a = np.flatnonzero(b < len(tiempos))
    velocidad = np.abs(angulos[b[a], d] - angulos[a, d]) / (tiempos[b[a]] - tiempos[a])
    bajo, alto = np.minimum(q_ini, q_fin), np.maximum(q_ini, q_fin)
    fuera = np.maximum(0.0, np.maximum(angulos - alto, bajo - angulos))
    return {'duracion_s': float(fila['duracion_s']),
            'vel_pico_dps': float(velocidad.max()),
            'rebase_deg': float(fuera.max()),
            'error_final_deg': float(np.abs(q_fin - q_dest).max()),
            'art_dominante': d + 1}

por_id = {i: g.sort_values('k') for i, g in tray.groupby('id')}
medidas = pd.DataFrame([medidas_movimiento(f, por_id[f['id']]) for _, f in mov.iterrows()], index=mov.index)
med = pd.concat([mov[['id', 'ronda', 'conjunto', 'transicion', 'tipo', 'atipico']], medidas], axis=1)
med.groupby('tipo')[['duracion_s', 'vel_pico_dps', 'rebase_deg', 'error_final_deg']].median().round(3)
""")

code(r"""
def referencia_nominal(datos):
    # Media y desviación de la duración, y media de la velocidad pico, de los NOMINALES de `datos`.
    nominales = datos[datos['atipico'] == 0]
    ref = nominales.groupby('transicion').agg(mu_T=('duracion_s', 'mean'), sd_T=('duracion_s', 'std'),
                                              mu_v=('vel_pico_dps', 'mean'), n=('duracion_s', 'size'))
    assert (ref['n'] >= 2).all() and (ref['sd_T'] > 0).all(), 'Pocos nominales por transición'
    return ref

def caracteristicas(datos, ref):
    # Devuelve X (4 variables del árbol) y z (puntuación de la duración para la regla de umbral).
    r = ref.loc[datos['transicion']].set_index(datos.index)
    X = pd.DataFrame({'dur_rel': datos['duracion_s'] / r['mu_T'] - 1,
                      'vel_pico_rel': datos['vel_pico_dps'] / r['mu_v'] - 1,
                      'rebase_deg': datos['rebase_deg'],
                      'error_final_deg': datos['error_final_deg']}, index=datos.index)[VARIABLES]
    z = (datos['duracion_s'] - r['mu_T']) / r['sd_T']
    return X, z

def regla_umbral(z, k):
    # Referencia: atípico si la duración se aleja más de k desviaciones de la media nominal (bilateral).
    return (z.abs() > k).astype(int)

train = med[med['conjunto'] == 'TRAIN']
test = med[med['conjunto'] == 'TEST']
referencia_nominal(train).round(3)
""")

md(r"""
**Comprobación a mano.** Recalculamos para un movimiento de TEST con punto intermedio (W) el rebase con un bucle explícito, y su puntuación $z$, y los comparamos con las funciones.
""")

code(r"""
ejemplo = test[test['tipo'] == 'W'].iloc[0] if (test['tipo'] == 'W').any() else test.iloc[0]
fila = mov.loc[ejemplo.name]
t = por_id[fila['id']]
q_ini, q_fin = vector_fila(fila, 'ini'), vector_fila(fila, 'fin')
rebase_mano = 0.0
for _, lectura in t.iterrows():
    for j in range(6):
        a = lectura[Q[j]]
        lo, hi = min(q_ini[j], q_fin[j]), max(q_ini[j], q_fin[j])
        rebase_mano = max(rebase_mano, a - hi, lo - a)
ref_train = referencia_nominal(train)
mu, sd = ref_train.loc[fila['transicion'], ['mu_T', 'sd_T']]
z_mano = (fila['duracion_s'] - mu) / sd
_, z_fun = caracteristicas(test, ref_train)
print(f"{fila['id']} ({fila['tipo']}, {fila['transicion']}): rebase a mano = {rebase_mano:.3f}°, función = {ejemplo['rebase_deg']:.3f}°")
print(f'z a mano = {z_mano:.4f}, función = {z_fun.loc[ejemplo.name]:.4f}')
assert abs(rebase_mano - ejemplo['rebase_deg']) < 1e-9 and abs(z_mano - z_fun.loc[ejemplo.name]) < 1e-9
""")

md(r"""
## 4. Selección en TRAIN: validación cruzada dejando una ronda fuera

- Pliegues: cada una de las rondas 1–4 se usa una vez como validación; la ronda 0 (solo nominales) queda siempre en entrenamiento.
- En cada pliegue se recalcula la referencia nominal con el entrenamiento del pliegue.
- Regla de umbral: probamos $k \in \{4; 3{,}5; 3; 2{,}5; 2; 1{,}5\}$.
- Árbol: `max_depth` ∈ {1, 2, 3, 4} y `min_samples_leaf` ∈ {5, 3, 1}, `random_state=42`.
- Criterio: **F1 de la clase atípica** (media de los 4 pliegues). Ante un empate elegimos la opción más conservadora: el mayor $k$ y el árbol más simple.
""")

code(r"""
K_GRID = [4.0, 3.5, 3.0, 2.5, 2.0, 1.5]
ARBOL_GRID = [(d, h) for d in [1, 2, 3, 4] for h in [5, 3, 1]]
filas = []
for r_val in [1, 2, 3, 4]:
    tr, va = train[train['ronda'] != r_val], train[train['ronda'] == r_val]
    ref = referencia_nominal(tr)
    X_tr, _ = caracteristicas(tr, ref)
    X_va, z_va = caracteristicas(va, ref)
    for k in K_GRID:
        filas.append({'ronda_val': r_val, 'metodo': 'umbral', 'config': f'k={k}',
                      'f1': f1_score(va['atipico'], regla_umbral(z_va, k), zero_division=0)})
    for d, h in ARBOL_GRID:
        arbol_cv = DecisionTreeClassifier(max_depth=d, min_samples_leaf=h, random_state=SEMILLA)
        arbol_cv.fit(X_tr, tr['atipico'])
        filas.append({'ronda_val': r_val, 'metodo': 'arbol', 'config': f'depth={d},leaf={h}',
                      'f1': f1_score(va['atipico'], arbol_cv.predict(X_va), zero_division=0)})
cv = pd.DataFrame(filas)
assert len(cv) == 4 * (len(K_GRID) + len(ARBOL_GRID))
resumen_cv = cv.groupby(['metodo', 'config'], sort=False)['f1'].agg(['mean', 'std']).reset_index()
mejor = {m: g.loc[g['mean'].idxmax()] for m, g in resumen_cv.groupby('metodo', sort=False)}
K_FINAL = float(mejor['umbral']['config'].split('=')[1])
D_FINAL, H_FINAL = [int(x.split('=')[1]) for x in mejor['arbol']['config'].split(',')]
print(f"Umbral elegido: k = {K_FINAL}  (F1 CV = {mejor['umbral']['mean']:.3f} ± {mejor['umbral']['std']:.3f})")
print(f"Árbol elegido: max_depth = {D_FINAL}, min_samples_leaf = {H_FINAL}  (F1 CV = {mejor['arbol']['mean']:.3f} ± {mejor['arbol']['std']:.3f})")
resumen_cv.round(3)
""")

md(r"""
## 5. Evaluación única en TEST (rondas 5–6)

Congelamos ambos métodos: la referencia nominal, $k$ y el árbol se ajustan con **todo TRAIN** y se aplican una sola vez a TEST. La clase positiva es **atípico**.

- **Sensibilidad** = TP/(TP+FN): proporción de atípicos detectados.
- **Tasa de falsas alarmas** = FP/(FP+TN): proporción de nominales marcados como atípicos.
- Precisión, F1 y exactitud. La precisión depende de la proporción de atípicos del diseño (50 %); en operación real los atípicos serían menos y la precisión bajaría con la misma tasa de falsas alarmas.
""")

code(r"""
ref_final = referencia_nominal(train)
X_train, z_train = caracteristicas(train, ref_final)
X_test, z_test = caracteristicas(test, ref_final)
y_train, y_test = train['atipico'], test['atipico']

arbol = DecisionTreeClassifier(max_depth=D_FINAL, min_samples_leaf=H_FINAL, random_state=SEMILLA).fit(X_train, y_train)
pred = {'Umbral de duración': regla_umbral(z_test, K_FINAL).to_numpy(),
        'Árbol de decisión': arbol.predict(X_test)}

def metricas(y, p):
    tn, fp, fn, tp = confusion_matrix(y, p, labels=[0, 1]).ravel()
    m = {'TP': tp, 'FN': fn, 'FP': fp, 'TN': tn,
         'sensibilidad': tp / (tp + fn), 'falsas_alarmas': fp / (fp + tn),
         'precision': tp / (tp + fp) if tp + fp else float('nan'),
         'f1': f1_score(y, p, zero_division=0), 'exactitud': accuracy_score(y, p)}
    # Contraste con scikit-learn de las fórmulas escritas a mano
    assert np.isclose(m['sensibilidad'], recall_score(y, p, zero_division=0))
    if tp + fp:
        assert np.isclose(m['precision'], precision_score(y, p))
    assert np.isclose(m['f1'], 2 * tp / (2 * tp + fp + fn))
    return m

tabla_test = pd.DataFrame({n: metricas(y_test, p) for n, p in pred.items()}).T
tabla_test.round(3)
""")

code(r"""
fig, ejes = plt.subplots(1, 2, figsize=(9, 3.8))
for eje, (nombre, p) in zip(ejes, pred.items()):
    cm = confusion_matrix(y_test, p, labels=[0, 1])
    eje.imshow(cm, cmap='Blues')
    for (i, j), v in np.ndenumerate(cm):
        eje.text(j, i, v, ha='center', va='center', fontsize=13, color='white' if v > cm.max() / 2 else 'black')
    eje.set_xticks([0, 1], ['nominal', 'atípico']); eje.set_yticks([0, 1], ['nominal', 'atípico'])
    eje.set_xlabel('Predicción'); eje.set_ylabel('Real'); eje.set_title(nombre)
plt.suptitle('Matrices de confusión en TEST (rondas 5–6)')
plt.tight_layout(); plt.show()
""")

md(r"""
**Detección por tipo de variación.** Para cada tipo atípico, la fila es la proporción detectada; para el nominal (N), la proporción marcada por error (falsas alarmas). Esta tabla responde a la hipótesis: se esperaba un empate en V−, V+ y W y una ventaja del árbol en D.
""")

code(r"""
por_tipo = test[['tipo']].copy()
for nombre, p in pred.items():
    por_tipo[nombre] = p
orden_tipos = [t for t in ['N', 'V-', 'V+', 'W', 'D'] if t in set(por_tipo['tipo'])]
deteccion = por_tipo.groupby('tipo')[list(pred)].agg(['mean', 'sum']).reindex(orden_tipos)
deteccion.insert(0, ('n', ''), por_tipo.groupby('tipo').size().reindex(orden_tipos))
deteccion.round(3)
""")

code(r"""
# Comparación pareada (McNemar exacta): solo cuentan los movimientos en que los métodos discrepan.
acierto_u = pred['Umbral de duración'] == y_test.to_numpy()
acierto_a = pred['Árbol de decisión'] == y_test.to_numpy()
b = int((acierto_a & ~acierto_u).sum())   # acierta el árbol, falla el umbral
c = int((~acierto_a & acierto_u).sum())   # acierta el umbral, falla el árbol
p_mcnemar = binomtest(min(b, c), b + c, 0.5).pvalue if b + c else 1.0
print(f'Discrepancias: árbol mejor = {b}, umbral mejor = {c}, p (McNemar exacta) = {p_mcnemar:.4f}')
print('Con', len(y_test), 'movimientos de TEST la prueba tiene poca potencia: se informa como apoyo, no como prueba concluyente.')
""")

md(r"""
## 6. Interpretación del árbol

Las reglas del árbol se comparan directamente con la regla de umbral: si el árbol solo usa `dur_rel`, no aporta información nueva; si usa `error_final_deg` o `rebase_deg`, está viendo desviaciones que la duración no refleja. La importancia mide **asociación** con la etiqueta en estos datos, no causalidad: las variaciones fueron programadas por nosotros, y cada variable refleja el efecto de esa programación.
""")

code(r"""
print(export_text(arbol, feature_names=VARIABLES, decimals=3))
importancias = pd.DataFrame({'impureza (Gini)': arbol.feature_importances_}, index=VARIABLES)
perm = permutation_importance(arbol, X_test, y_test, scoring='f1', n_repeats=30, random_state=SEMILLA)
importancias['permutación en TEST (ΔF1)'] = perm.importances_mean
importancias.round(3)
""")

code(r"""
fig, eje = plt.subplots(figsize=(10, 4.5))
plot_tree(arbol, feature_names=VARIABLES, class_names=['nominal', 'atípico'], filled=True, rounded=True,
          impurity=True, fontsize=9, ax=eje)
plt.title(f'Árbol final (max_depth={D_FINAL}, min_samples_leaf={H_FINAL})')
plt.tight_layout(); plt.show()
""")

code(r"""
colores = {'N': 'tab:gray', 'V-': 'tab:blue', 'V+': 'tab:cyan', 'W': 'tab:orange', 'D': 'tab:red'}
fig, ejes = plt.subplots(1, 2, figsize=(11, 4))
rng = np.random.default_rng(SEMILLA)
for i, tipo in enumerate(orden_tipos):
    m = test['tipo'] == tipo
    ejes[0].scatter(i + rng.uniform(-0.15, 0.15, m.sum()), z_test[m], color=colores[tipo], s=28)
ejes[0].axhline(K_FINAL, ls='--', color='k'); ejes[0].axhline(-K_FINAL, ls='--', color='k')
ejes[0].set_xticks(range(len(orden_tipos)), orden_tipos)
ejes[0].set_ylabel('z de la duración'); ejes[0].set_title(f'Regla de umbral en TEST (|z| > {K_FINAL})')
for tipo in orden_tipos:
    m = test['tipo'] == tipo
    ejes[1].scatter(X_test.loc[m, 'dur_rel'], X_test.loc[m, 'error_final_deg'], color=colores[tipo], label=tipo, s=28)
ejes[1].set_xlabel('dur_rel'); ejes[1].set_ylabel('error_final_deg (°)'); ejes[1].legend(title='tipo')
ejes[1].set_title('Lo que ve el árbol y no ve el umbral')
plt.tight_layout(); plt.show()
""")

md(r"""
## 7. Análisis de errores en TEST

Revisamos uno por uno los movimientos mal clasificados: tipo, transición y valores de las variables. Las falsas alarmas (nominales marcados como atípicos) se analizan aparte, porque son el coste operativo de cualquier detector.
""")

code(r"""
errores = test[['id', 'transicion', 'tipo']].copy()
errores['z'] = z_test.round(2)
errores = errores.join(X_test.round(3))
errores['umbral'] = pred['Umbral de duración']
errores['arbol'] = pred['Árbol de decisión']
errores['real'] = y_test
fallo = (errores['umbral'] != errores['real']) | (errores['arbol'] != errores['real'])
errores[fallo]
""")

code(r"""
resultados = {
    'datos_simulados': PERMITIR_SIMULADO,
    'sha256': HUELLAS,
    'n': {'train': int(len(train)), 'test': int(len(test))},
    'seleccion': {'k': K_FINAL, 'max_depth': D_FINAL, 'min_samples_leaf': H_FINAL,
                  'f1_cv_umbral': float(mejor['umbral']['mean']), 'f1_cv_arbol': float(mejor['arbol']['mean'])},
    'test': {n: {k: float(v) for k, v in fila.items()} for n, fila in tabla_test.iterrows()},
    'mcnemar': {'arbol_mejor': b, 'umbral_mejor': c, 'p': float(p_mcnemar)},
    'reglas_arbol': export_text(arbol, feature_names=VARIABLES, decimals=3),
    'versiones': {'python': platform.python_version(), 'numpy': np.__version__, 'pandas': pd.__version__,
                  'scikit-learn': sklearn.__version__},
}
salida = Path('resultados_p03_simulados.json' if PERMITIR_SIMULADO else 'resultados_p03.json')
salida.write_text(json.dumps(resultados, ensure_ascii=False, indent=2), encoding='utf-8')
print('Guardado:', salida.as_posix())
""")

md(r"""
## 8. Sensibilidad: ¿cambia la conclusión sin los movimientos mal medidos?

Repetimos **todo** el procedimiento (referencia nominal, selección en TRAIN y evaluación en TEST) sin los movimientos con incertidumbre mayor que 0,5 s. Es un análisis complementario definido después de ver los datos; el resultado principal sigue siendo el de la sección 5.
""")

code(r"""
def seleccionar_y_evaluar(datos):
    # Mismos pasos de las secciones 4 y 5 aplicados a `datos`. Devuelve la tabla de TEST y la configuración elegida.
    tr_total, te = datos[datos['conjunto'] == 'TRAIN'], datos[datos['conjunto'] == 'TEST']
    f1_k = {k: [] for k in K_GRID}
    f1_a = {cfg: [] for cfg in ARBOL_GRID}
    for r_val in [1, 2, 3, 4]:
        tr, va = tr_total[tr_total['ronda'] != r_val], tr_total[tr_total['ronda'] == r_val]
        ref = referencia_nominal(tr)
        X_tr, _ = caracteristicas(tr, ref)
        X_va, z_va = caracteristicas(va, ref)
        for k in K_GRID:
            f1_k[k].append(f1_score(va['atipico'], regla_umbral(z_va, k), zero_division=0))
        for d, h in ARBOL_GRID:
            m = DecisionTreeClassifier(max_depth=d, min_samples_leaf=h, random_state=SEMILLA).fit(X_tr, tr['atipico'])
            f1_a[(d, h)].append(f1_score(va['atipico'], m.predict(X_va), zero_division=0))
    # max() devuelve el primero en caso de empate: mayor k y árbol más simple, como en la sección 4.
    k = max(K_GRID, key=lambda c: np.mean(f1_k[c]))
    d, h = max(ARBOL_GRID, key=lambda c: np.mean(f1_a[c]))
    ref = referencia_nominal(tr_total)
    X_tr, _ = caracteristicas(tr_total, ref)
    X_te, z_te = caracteristicas(te, ref)
    m = DecisionTreeClassifier(max_depth=d, min_samples_leaf=h, random_state=SEMILLA).fit(X_tr, tr_total['atipico'])
    p = {'Umbral de duración': regla_umbral(z_te, k).to_numpy(), 'Árbol de decisión': m.predict(X_te)}
    tabla = pd.DataFrame({n: metricas(te['atipico'], v) for n, v in p.items()}).T
    tipos = pd.DataFrame(p, index=te.index).groupby(te['tipo']).sum().astype(int)
    tipos.insert(0, 'n', te.groupby('tipo').size())
    return tabla, tipos, {'k': k, 'max_depth': d, 'min_samples_leaf': h}, export_text(m, feature_names=VARIABLES, decimals=3)

# Comprobación: con todos los datos, la función reproduce exactamente el análisis principal.
tabla_0, _, cfg_0, _ = seleccionar_y_evaluar(med)
assert cfg_0 == {'k': K_FINAL, 'max_depth': D_FINAL, 'min_samples_leaf': H_FINAL}
assert np.allclose(tabla_0.to_numpy(dtype=float), tabla_test.to_numpy(dtype=float))

tabla_s, tipos_s, cfg_s, reglas_s = seleccionar_y_evaluar(med[~med['id'].isin(IMPRECISOS)])
print('Movimientos retirados:', sorted(IMPRECISOS))
print('Configuración elegida:', cfg_s)
print(reglas_s)
print(tipos_s)
tabla_s.round(3)
""")

code(r"""
resultados['sensibilidad_sin_imprecisos'] = {
    'criterio_incertidumbre_s': INCERT_MAX_S, 'retirados': sorted(IMPRECISOS), 'seleccion': cfg_s,
    'test': {n: {k: float(v) for k, v in fila.items()} for n, fila in tabla_s.iterrows()}}
salida.write_text(json.dumps(resultados, ensure_ascii=False, indent=2), encoding='utf-8')
print('Actualizado:', salida.name)
""")

md(r"""
## 9. Prueba independiente: segunda campaña

El mismo día ejecutamos una segunda campaña de 104 movimientos con otro orden (semilla 304), guardada en `datos_replica/`. Esta vez el programa repitió durante la sesión toda medición con incertidumbre de llegada mayor que 0,5 s. La campaña se interrumpió en la ronda 3 porque el controlador dejó de ejecutar órdenes; reiniciamos el robot y continuamos desde el movimiento siguiente.

Aquí **no se ajusta nada**: aplicamos a los 104 movimientos nuevos los modelos ya entrenados con las rondas 0–4 de la primera campaña, incluida su referencia nominal. Los 104 sirven como prueba, sin importar su número de ronda.
""")

code(r"""
CARPETA_2 = None if PERMITIR_SIMULADO else next(
    (p for p in [Path('datos_replica'), Path('../datos_replica')] if (p / 'p03_movimientos.csv').exists()), None)

if CARPETA_2 is None:
    print('Sin segunda campaña: se omite esta sección.')
else:
    mov2 = pd.read_csv(CARPETA_2 / 'p03_movimientos.csv')
    tray2 = pd.read_csv(CARPETA_2 / 'p03_trayectorias.csv')
    HUELLAS_2 = {f: sha256(CARPETA_2 / f) for f in ['p03_movimientos.csv', 'p03_trayectorias.csv']}
    plan2 = pd.DataFrame(json.loads((CARPETA_2.parent / 'config' / 'plan_p03_replica.json').read_text(encoding='utf-8'))['movimientos'])
    assert list(mov2['id']) == list(plan2['id']) and (mov2['tipo'] == plan2['tipo']).all()
    assert set(mov2['modo']) == {'fisico'} and (mov2['estado'] == 'completado').all()
    assert set(mov2['id']) == set(tray2['id'])
    grupos2 = {i: g.sort_values('k') for i, g in tray2.groupby('id')}
    incert2 = [incertidumbre_llegada(f, grupos2[f['id']]) for _, f in mov2.iterrows()]
    assert max(incert2) <= INCERT_MAX_S
    med2 = pd.concat([mov2[['id', 'ronda', 'transicion', 'tipo', 'atipico']],
                      pd.DataFrame([medidas_movimiento(f, grupos2[f['id']]) for _, f in mov2.iterrows()])], axis=1)
    print('Movimientos:', len(mov2), '| lecturas:', len(tray2), '| incertidumbre máxima:', round(max(incert2), 3), 's')
    print({f: h[:16] for f, h in HUELLAS_2.items()})
""")

code(r"""
def evaluar_en_segunda(datos_train, k, d, h):
    # Entrena con la PRIMERA campaña y evalúa en la SEGUNDA, sin usar ningún dato de la segunda para ajustar.
    ref = referencia_nominal(datos_train)
    X_tr, _ = caracteristicas(datos_train, ref)
    X_2, z_2 = caracteristicas(med2, ref)
    m = DecisionTreeClassifier(max_depth=d, min_samples_leaf=h, random_state=SEMILLA).fit(X_tr, datos_train['atipico'])
    p = {'Umbral de duración': regla_umbral(z_2, k).to_numpy(), 'Árbol de decisión': m.predict(X_2)}
    tabla = pd.DataFrame({n: metricas(med2['atipico'], v) for n, v in p.items()}).T
    tipos = pd.DataFrame(p).groupby(med2['tipo']).sum().astype(int).reindex(['N', 'V-', 'V+', 'W', 'D'])
    tipos.insert(0, 'n', med2.groupby('tipo').size())
    y = med2['atipico'].to_numpy()
    ok_u, ok_a = p['Umbral de duración'] == y, p['Árbol de decisión'] == y
    b2, c2 = int((ok_a & ~ok_u).sum()), int((~ok_a & ok_u).sum())
    return tabla, tipos, (b2, c2, float(binomtest(min(b2, c2), b2 + c2, 0.5).pvalue))

if CARPETA_2 is not None:
    casos = {'Modelo principal (104 movimientos de la primera campaña)': (train, K_FINAL, D_FINAL, H_FINAL),
             'Modelo sin mediciones imprecisas': (train[~train['id'].isin(IMPRECISOS)], cfg_s['k'],
                                                  cfg_s['max_depth'], cfg_s['min_samples_leaf'])}
    resultados['segunda_campana'] = {'sha256': HUELLAS_2}
    for nombre, (datos_train, k, d, h) in casos.items():
        tabla_2, tipos_2, mc = evaluar_en_segunda(datos_train, k, d, h)
        print(f'\n=== {nombre}: k={k}, max_depth={d}, min_samples_leaf={h}')
        print(tabla_2.round(3).to_string())
        print(tipos_2.to_string())
        print(f'McNemar: árbol mejor = {mc[0]}, umbral mejor = {mc[1]}, p = {mc[2]:.2g}')
        resultados['segunda_campana'][nombre] = {
            'test': {n: {q: float(v) for q, v in f.items()} for n, f in tabla_2.iterrows()},
            'detectados_por_tipo': tipos_2.to_dict(), 'mcnemar': mc}
    salida.write_text(json.dumps(resultados, ensure_ascii=False, indent=2), encoding='utf-8')
""")

md(r"""
## 10. Conclusiones (campañas del 15/12/2026)

1. **Primera campaña, TEST de 32 movimientos (resultado principal).** El árbol obtuvo F1 = 0,909 y el umbral F1 = 0,800, con las mismas falsas alarmas (2 de 16). La ventaja está en D: 4 de 4 frente a 1 de 4. Con 7 discrepancias la diferencia no es significativa (McNemar, p = 0,45).
2. **Segunda campaña, 104 movimientos nuevos sin reajustar nada.** El árbol detectó 48 de 48 atípicos sin falsas alarmas; el umbral detectó 30 de 48, con 2 falsas alarmas de 56 (F1 = 0,750).
3. **Esa ventaja está en parte inflada.** Las mediciones imprecisas de la primera campaña aumentaron la desviación nominal de P0→P1 y P3→P0 y volvieron al umbral poco sensible. Si se entrenan ambos métodos sin esas mediciones, el umbral sube a F1 = 0,843 y el árbol queda en 0,980, con 2 falsas alarmas. Esta es la comparación más justa, y el árbol sigue siendo mejor (p = 0,007).
4. **Hipótesis.** Se confirma en las condiciones ensayadas: con mediciones correctas, ambos métodos casi empatan en V−, V+ y W, y el árbol detecta D (12 de 12), que el umbral no ve (0 de 12).
5. **Limitaciones.** Las dos campañas son del mismo robot, el mismo día y las mismas variaciones programadas, que quedan muy separadas entre sí: un acierto del 100 % no es esperable con fallos reales. El 50 % de atípicos tampoco es realista. Los movimientos de una misma ronda no son del todo independientes, así que los valores p son orientativos. Una regla sobre el error final también detectaría D; el aporte del árbol es integrar tiempo y posición en un solo modelo.
""")

nb = nbf.v4.new_notebook()
nb['cells'] = celdas
nb['metadata'] = {'kernelspec': {'name': 'python3', 'display_name': 'Python 3', 'language': 'python'},
                  'language_info': {'name': 'python'}}
salida = RAIZ / 'modelo' / '03_modelo_p03.ipynb'
nbf.write(nb, str(salida))
print('Cuaderno generado:', salida)
