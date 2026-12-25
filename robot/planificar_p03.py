"""planificar_p03.py — Plan de la campaña P03 (semilla fija, se genera ANTES de tomar datos).

Tarea nominal: ciclo P0 -> P1 -> P2 -> P3 -> P0 (4 transiciones) a la velocidad nominal.
  Ronda 0 (TRAIN, verificación nominal): 2 ciclos = 8 movimientos nominales.
  Rondas 1-6: 4 ciclos = 16 movimientos. En cada ronda, cada transición aparece 4 veces:
    2 nominales (N) y 2 atípicas. Cada par de rondas (1-2, 3-4, 5-6) contiene las 4 variaciones
    (V-, V+, W, D) en las 4 transiciones exactamente una vez.
  Rondas 1-4 -> TRAIN.  Rondas 5-6 -> TEST (fijadas a priori; cubren las 16 combinaciones).
Total: 104 movimientos (56 nominales y 48 atípicos).

Uso:  python3 planificar_p03.py                 (muestra el plan vigente o lo crea)
      python3 planificar_p03.py --regenerar --semilla 303
"""
import argparse
from collections import Counter
import json
import random

import cobot_tiempos as ct

PLAN_P03 = ct.RAIZ / 'config' / 'plan_p03.json'
PLAN_REPLICA = ct.RAIZ / 'config' / 'plan_p03_replica.json'   # mismo diseño, semilla 304
CICLO = ['P0', 'P1', 'P2', 'P3']
TRANSICIONES = [(CICLO[i], CICLO[(i + 1) % 4]) for i in range(4)]
ATIPICOS = ['V-', 'V+', 'W', 'D']
RONDAS_TEST = [5, 6]


def generar(semilla):
    rng = random.Random(semilla)
    movimientos = []

    def agregar(ronda, tipos_por_ciclo):
        n = 0
        for ciclo in tipos_por_ciclo:
            for (a, b), tipo in zip(TRANSICIONES, ciclo):
                n += 1
                movimientos.append({'id': 'R%d-M%02d' % (ronda, n), 'ronda': ronda,
                                    'conjunto': 'TEST' if ronda in RONDAS_TEST else 'TRAIN',
                                    'origen': a, 'destino': b, 'transicion': '%s-%s' % (a, b),
                                    'tipo': tipo, 'signo': 0})

    agregar(0, [['N'] * 4, ['N'] * 4])
    for par in ((1, 2), (3, 4), (5, 6)):
        por_ronda = {par[0]: [], par[1]: []}
        for _t in range(4):
            tipos = ATIPICOS[:]
            rng.shuffle(tipos)
            for ronda, pareja in zip(par, (tipos[:2], tipos[2:])):
                ocurrencias = ['N', 'N'] + pareja
                rng.shuffle(ocurrencias)
                por_ronda[ronda].append(ocurrencias)
        for ronda in par:
            # por_ronda[ronda][t][c] = tipo de la transición t en el ciclo c
            ciclos = [[por_ronda[ronda][t][c] for t in range(4)] for c in range(4)]
            agregar(ronda, ciclos)
    # Signo de la desviación D: mitad +, mitad -, al azar.
    d = [m for m in movimientos if m['tipo'] == 'D']
    signos = [1, -1] * (len(d) // 2)
    rng.shuffle(signos)
    for m, s in zip(d, signos):
        m['signo'] = s
    for k, m in enumerate(movimientos, 1):
        m['orden_global'] = k
    return {'semilla': semilla, 'ciclo': CICLO, 'rondas_test': RONDAS_TEST,
            'descripcion': __doc__.strip().splitlines()[0], 'movimientos': movimientos}


def verificar(plan):
    movs = plan['movimientos']
    assert len(movs) == 104, len(movs)
    for r in range(1, 7):
        ronda = [m for m in movs if m['ronda'] == r]
        assert len(ronda) == 16 and sum(m['tipo'] != 'N' for m in ronda) == 8
        for t in TRANSICIONES:
            assert Counter(m['tipo'] for m in ronda if (m['origen'], m['destino']) == t)['N'] == 2
    for par in ((1, 2), (3, 4), (5, 6)):
        combos = Counter((m['transicion'], m['tipo']) for m in movs if m['ronda'] in par and m['tipo'] != 'N')
        assert len(combos) == 16 and set(combos.values()) == {1}, combos
    # Recorrido continuo: cada movimiento empieza donde terminó el anterior.
    for a, b in zip(movs, movs[1:]):
        assert a['destino'] == b['origen']
    return True


def resumen(plan):
    movs = plan['movimientos']
    print('Semilla %s · %d movimientos · TEST = rondas %s' % (plan['semilla'], len(movs), plan['rondas_test']))
    for r in sorted({m['ronda'] for m in movs}):
        ronda = [m for m in movs if m['ronda'] == r]
        c = Counter(m['tipo'] for m in ronda)
        print('  Ronda %d (%s): %2d mov.  %s' % (r, ronda[0]['conjunto'], len(ronda),
                                              '  '.join('%s=%d' % (t, c[t]) for t in ['N'] + ATIPICOS if c[t])))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--regenerar', action='store_true')
    ap.add_argument('--semilla', type=int, default=303)
    ap.add_argument('--listar', action='store_true')
    args = ap.parse_args()
    if args.regenerar or not PLAN_P03.exists():
        plan = generar(args.semilla)
        verificar(plan)
        PLAN_P03.write_text(json.dumps(plan, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        print('Plan guardado en', PLAN_P03)
    plan = json.loads(PLAN_P03.read_text(encoding='utf-8'))
    verificar(plan)
    resumen(plan)
    if args.listar:
        for m in plan['movimientos']:
            print('  %s  %s  %-6s %s%s' % (m['id'], m['conjunto'], m['transicion'], m['tipo'],
                                          {1: ' (+)', -1: ' (-)'}.get(m['signo'], '')))
    return 0


if __name__ == '__main__':
    main()
