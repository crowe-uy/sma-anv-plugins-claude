#!/usr/bin/env python3
"""Compara dos fichas del mismo socio: la nueva contra una de referencia.

Uso:  python comparar-fichas.py <referencia.json> <nueva.json>

La extracción no es determinística, así que dos corridas del mismo socio nunca
salen idénticas y un diff de texto no sirve para nada. Lo que tiene que
coincidir es **el juicio**: qué controles observan, cuáles derivan a la analista
y cuáles cumplen. Y después, como señal secundaria, si los datos que sostienen
cada observación son los mismos.

Salida pensada para contestar una sola pregunta: ¿esta corrida haría que el
analista haga lo mismo que la otra?
"""
import argparse
import json
import pathlib
import sys

# El estado importa por lo que le hace hacer al analista, no por su nombre.
# Observar y detener le dan trabajo con la cooperativa; revisar y pendiente le
# dan trabajo a él; el resto no le da ninguno.
GRUPO = {
    "observado": "pide algo a la cooperativa",
    "detenido": "pide algo a la cooperativa",
    "revision_humana": "lo tiene que mirar el analista",
    "pendiente_dato": "lo tiene que mirar el analista",
    "cumple": "no da trabajo",
    "no_aplica": "no da trabajo",
    "no_exigible": "no da trabajo",
    "sin_evaluar": "no se evaluó",
}


def cargar(p):
    return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))


def estados(f):
    return {k: v.get("estado") for k, v in (f.get("controles") or {}).items()}


def main(ref_path, nueva_path):
    ref, nueva = cargar(ref_path), cargar(nueva_path)
    er, en = estados(ref), estados(nueva)

    ids = sorted(set(er) | set(en))
    iguales, distinto_estado, distinto_grupo = [], [], []
    for c in ids:
        a, b = er.get(c), en.get(c)
        if a == b:
            iguales.append(c)
        elif GRUPO.get(a) == GRUPO.get(b):
            distinto_estado.append((c, a, b))
        else:
            distinto_grupo.append((c, a, b))

    print(f"referencia : {pathlib.Path(ref_path).name}  ({len(er)} controles)")
    print(f"nueva      : {pathlib.Path(nueva_path).name}  ({len(en)} controles)")
    print()

    obs_r = {c for c, e in er.items() if e in ("observado", "detenido")}
    obs_n = {c for c, e in en.items() if e in ("observado", "detenido")}
    print("OBSERVACIONES — es lo que llega a la cooperativa")
    print(f"  en las dos          : {', '.join(sorted(obs_r & obs_n)) or '—'}")
    faltan = obs_r - obs_n
    sobran = obs_n - obs_r
    print(f"  sólo en referencia  : {', '.join(sorted(faltan)) or '—'}"
          + ("   <-- la nueva NO las detectó" if faltan else ""))
    print(f"  sólo en la nueva    : {', '.join(sorted(sobran)) or '—'}"
          + ("   <-- la nueva observa de más" if sobran else ""))
    print()

    if distinto_grupo:
        print("CAMBIOS QUE LE CAMBIAN EL TRABAJO AL ANALISTA")
        for c, a, b in distinto_grupo:
            print(f"  {c}: {a}  ->  {b}")
        print()
    if distinto_estado:
        print("cambios de estado que no cambian quién hace el trabajo")
        for c, a, b in distinto_estado:
            print(f"  {c}: {a} -> {b}")
        print()

    # Señal secundaria: la confianza mínima y cuántos campos quedaron bajo umbral
    # dicen si la corrida nueva leyó con la misma soltura.
    for etiqueta, f in (("referencia", ref), ("nueva", nueva)):
        e = f.get("estado") or {}
        print(f"  {etiqueta:<11} resultado={e.get('resultado')} "
              f"obs={e.get('observaciones_abiertas')} rev={e.get('revision_humana')} "
              f"conf.min={e.get('confianza_minima')} bajo_umbral={e.get('campos_bajo_umbral')}")

    total = len(ids) or 1
    print()
    print(f"coinciden exacto: {len(iguales)}/{total}"
          f"  ·  mismo tipo de trabajo: {len(iguales) + len(distinto_estado)}/{total}")

    # El veredicto es sobre las observaciones: lo demás es matiz.
    if not faltan and not sobran:
        print("\n  Las dos corridas le piden lo mismo a la cooperativa.")
        return 0
    print("\n  Las corridas NO coinciden en qué se le pide a la cooperativa.")
    return 1


def argumentos() -> argparse.Namespace:
    """La ficha de referencia y la nueva."""
    ap = argparse.ArgumentParser(
        description="Compara dos fichas del mismo socio por juicio, no por texto.")
    ap.add_argument("referencia", help="la ficha contra la que se compara")
    ap.add_argument("nueva", help="la ficha de la corrida nueva")
    return ap.parse_args()


if __name__ == "__main__":
    a = argumentos()
    sys.exit(main(a.referencia, a.nueva))
