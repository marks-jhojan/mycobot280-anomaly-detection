"""01_posturas.py — Registro de P0-P3, velocidades y validación docente (Fase A).

Comandos interactivos:
  leer                      ángulos actuales
  soltar                    libera servos para mover el brazo a mano (¡sujetarlo antes!)
  fijar                     vuelve a habilitar los servos (el brazo se sostiene solo)
  guardar P0|P1|P2|P3       guarda la postura actual (lectura estable, mediana de 4)
  escribir P2 a1 a2 a3 a4 a5 a6   escribe una postura indicada por el docente
  velocidades 20 40         define V1 y V2 (valores enteros de la API, 1-100)
  probar P1 [V1|V2]         mueve a la postura, con confirmación, y mide la duración
  validar                   registra la validación docente de posturas y velocidades
  ver                       muestra la configuración
  salir

Cambiar una postura o una velocidad anula la validación docente de lo cambiado.
"""
import argparse
import sys

import cobot_tiempos as ct


def mostrar(cfg):
    for n in ct.NOMBRES_POSTURAS:
        p = cfg['posturas'][n]
        print('  %s: %s  validada=%s' % (n, p['angulos_deg'], p['validada_docente']))
    print('  velocidades:', cfg['velocidades_api'], ' validadas=%s' % cfg['velocidades_validadas_docente'])
    print('  docente:', cfg['validacion_docente'])
    problemas = ct.comprobar_config_para_mover(cfg)
    print('  estado: ' + ('LISTA para la campaña' if not problemas else '; '.join(problemas)))


def asignar_postura(cfg, nombre, q, origen):
    if not ct.dentro_de_limites(q, cfg['limites_deg']):
        raise ValueError('Postura fuera de límites articulares.')
    for otro in ct.NOMBRES_POSTURAS:
        qo = cfg['posturas'][otro]['angulos_deg']
        if otro != nombre and qo is not None and max(abs(a - b) for a, b in zip(q, qo)) < cfg['separacion_minima_deg']:
            raise ValueError('%s queda a menos de %s° de %s en todas las articulaciones.' % (
                nombre, cfg['separacion_minima_deg'], otro))
    cfg['posturas'][nombre] = {'angulos_deg': [round(v, 2) for v in q],
                               'registrada': '%s %s' % (origen, ct.ahora_iso()),
                               'validada_docente': False}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--simulado', action='store_true')
    args = ap.parse_args()
    cfg, path = ct.cargar_config(args.simulado)
    r = ct.rutas(args.simulado)
    robot = ct.conectar(cfg, args.simulado)
    print(__doc__)
    mostrar(cfg)
    try:
        while True:
            try:
                partes = input('posturas> ').strip().split()
            except EOFError:
                break
            if not partes:
                continue
            cmd = partes[0].lower()
            try:
                if cmd in ('salir', 'q'):
                    break
                elif cmd == 'leer':
                    print('  ', [round(v, 2) for v in ct.leer_angulos(robot)])
                elif cmd == 'ver':
                    mostrar(cfg)
                elif cmd == 'soltar':
                    ct.confirmar('Los servos quedarán libres y el brazo CAERÁ si no lo sujeta.', 'SOLTAR')
                    robot.release_all_servos()
                    ct.evento(r['eventos'], 'servos_liberados')
                    print('  Servos libres. Mueva el brazo a mano y use "guardar Px". Luego "fijar".')
                elif cmd == 'fijar':
                    ct.confirmar('Mantenga el brazo sujeto: al habilitar los servos puede moverse levemente.', 'FIJAR')
                    robot.focus_all_servos()
                    ct.evento(r['eventos'], 'servos_habilitados')
                    print('  Servos habilitados. Compruebe que el brazo se sostiene solo.')
                elif cmd == 'guardar' and len(partes) == 2 and partes[1] in ct.NOMBRES_POSTURAS:
                    q = ct.lectura_estable(robot)
                    asignar_postura(cfg, partes[1], q, 'leida_robot')
                    ct.guardar_config(cfg, path)
                    ct.evento(r['eventos'], 'postura_guardada', nombre=partes[1], angulos=q)
                    print('  %s = %s (pendiente de validación docente)' % (partes[1], cfg['posturas'][partes[1]]['angulos_deg']))
                elif cmd == 'escribir' and len(partes) == 8 and partes[1] in ct.NOMBRES_POSTURAS:
                    q = ct.vector([float(x.replace(',', '.')) for x in partes[2:]])
                    asignar_postura(cfg, partes[1], q, 'indicada_docente')
                    ct.guardar_config(cfg, path)
                    ct.evento(r['eventos'], 'postura_escrita', nombre=partes[1], angulos=q)
                    print('  %s = %s (pendiente de validación docente)' % (partes[1], q))
                elif cmd == 'velocidades' and len(partes) == 3:
                    v1, v2 = int(partes[1]), int(partes[2])
                    if not (1 <= v1 <= 100 and 1 <= v2 <= 100) or v1 == v2:
                        raise ValueError('Use dos enteros distintos entre 1 y 100.')
                    cfg['velocidades_api'] = {'V1': min(v1, v2), 'V2': max(v1, v2)}
                    cfg['velocidades_validadas_docente'] = False
                    ct.guardar_config(cfg, path)
                    print('  V1=%d (lenta), V2=%d (rápida). Pendientes de validación.' % (min(v1, v2), max(v1, v2)))
                elif cmd == 'probar' and len(partes) in (2, 3) and partes[1] in ct.NOMBRES_POSTURAS:
                    etiqueta = partes[2] if len(partes) == 3 else 'V1'
                    v = cfg['velocidades_api'].get(etiqueta)
                    q_obj = cfg['posturas'][partes[1]]['angulos_deg']
                    if v is None or q_obj is None:
                        raise ValueError('Defina primero la postura y las velocidades.')
                    ct.comprobar_listo(robot)
                    q = ct.lectura_estable(robot)
                    print('  desde', [round(a, 1) for a in q], '\n  hacia', q_obj, ' v =', v)
                    ct.confirmar('Prueba supervisada: zona despejada y paro accesible.', 'MOVER')
                    res = ct.mover_y_medir(robot, q_obj, v, cfg['limites_deg'], cfg['tolerancia_deg'],
                                           cfg['plazo_s'], cfg['confirmaciones_llegada'])
                    ct.evento(r['eventos'], 'prueba_postura', destino=partes[1], velocidad=v,
                              duracion_s=res['duracion_real_s'], q_fin=res['q_fin'])
                    print('  Llegada confirmada en %.3f s (no se registra como dato de campaña).' % res['duracion_real_s'])
                elif cmd == 'validar':
                    problemas = ct.comprobar_config_para_mover(cfg, exigir_validacion=False)
                    if problemas:
                        raise ValueError('Antes complete: ' + '; '.join(problemas))
                    mostrar(cfg)
                    docente = input('  Nombre del docente que valida: ').strip()
                    obs = input('  Observaciones (opcional): ').strip()
                    ct.confirmar('¿El docente revisó las 4 posturas, sus recorridos y las 2 velocidades?', 'VALIDADO')
                    for n in ct.NOMBRES_POSTURAS:
                        cfg['posturas'][n]['validada_docente'] = True
                    cfg['velocidades_validadas_docente'] = True
                    cfg['validacion_docente'] = {'docente': docente, 'fecha_hora': ct.ahora_iso(), 'observaciones': obs}
                    ct.guardar_config(cfg, path)
                    ct.evento(r['eventos'], 'validacion_docente', docente=docente, posturas=cfg['posturas'],
                              velocidades=cfg['velocidades_api'])
                    print('  Validación registrada.')
                else:
                    print('  Comando no reconocido. Escriba uno de los comandos de la ayuda.')
            except KeyboardInterrupt:
                ct.detener(robot)
                print('  Cancelado; se solicitó parada.')
            except (ValueError, ct.LecturaError, ct.MovimientoError, RuntimeError) as exc:
                print('  ', exc)
    finally:
        try:
            robot.close()
        except Exception:
            pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
