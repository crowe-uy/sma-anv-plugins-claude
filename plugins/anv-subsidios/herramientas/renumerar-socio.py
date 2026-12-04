#!/usr/bin/env python3
"""Renumera un socio cuya carpeta no coincide con su número real.

Uso:  python analisis/renumerar-socio.py "<paquete>" 20 48
      python analisis/renumerar-socio.py "<paquete>" 20 48 --aplicar

La carpeta de cada socio la arma la analista a mano y a veces le pone mal el
número. El número válido es el que coinciden el Acta y el F20 — eso lo decide
el análisis del cabezal, no este script.

Cambia las tres cosas a la vez, porque dejar dos coherentes y una no es peor
que no tocar nada:

  - la carpeta `<viejo>/` pasa a `<nuevo>/`
  - `db/socio-<viejo>.json` pasa a `db/socio-<nuevo>.json`, con
    `identificacion.socio` actualizado
  - **todas las rutas de archivo** que empiezan con `<viejo>/` pasan a
    `<nuevo>/`, en cualquier ficha del paquete — no sólo en la del socio
    renumerado: otra ficha puede apuntar a esa carpeta en
    `archivos_sin_ubicar`.

Simula por defecto. Verifica que toda ruta exista antes y después.
"""
import argparse
import json
import pathlib
import sys


def rutas_de(ficha):
    """(objeto, clave) de cada lugar donde una ficha nombra un archivo."""
    for doc in (ficha.get("documentos") or {}).values():
        for v in doc.get("versiones", []):
            for a in v.get("archivos", []):
                if isinstance(a, dict) and a.get("ruta"):
                    yield a, "ruta"
            for dato in (v.get("datos") or {}).values():
                ev = dato.get("evidencia") if isinstance(dato, dict) else None
                if isinstance(ev, dict) and ev.get("archivo"):
                    yield ev, "archivo"
    for a in ficha.get("archivos_sin_ubicar") or []:
        if isinstance(a, dict) and a.get("ruta"):
            yield a, "ruta"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("viejo")
    ap.add_argument("nuevo")
    ap.add_argument("--aplicar", action="store_true")
    args = ap.parse_args()

    paq = pathlib.Path(args.paquete).resolve()
    viejo, nuevo = args.viejo, args.nuevo
    cv, cn = paq / viejo, paq / nuevo
    db = paq / "db"

    if not cv.is_dir():
        sys.exit(f"No existe la carpeta {cv}")
    if cn.exists():
        sys.exit(f"Ya existe {cn}: no se pisa nada")
    fv = db / f"socio-{viejo}.json"
    fn = db / f"socio-{nuevo}.json"
    # Que la ficha destino ya exista sólo es un problema si además está la
    # vieja: ahí habría que pisar una. Si el agente ya la escribió con el
    # número correcto y lo único desalineado es la carpeta, es el caso normal.
    if fn.exists() and fv.exists():
        sys.exit(f"Existen las dos fichas, socio-{viejo} y socio-{nuevo}: "
                 f"resolvé cuál vale antes de renumerar")

    print(f"{paq.name}:  socio {viejo}  ->  {nuevo}"
          + ("" if args.aplicar else "   (simulación)"))

    # 1. Las rutas, en TODAS las fichas del paquete.
    cambios = {}
    faltantes = []
    for f in sorted(db.glob("*.json")):
        ficha = json.loads(f.read_text(encoding="utf-8"))
        n = 0
        for obj, clave in rutas_de(ficha):
            r = obj[clave]
            if r.split("/")[0] != viejo:
                continue
            nueva = nuevo + r[len(viejo):]
            if not (paq / r).exists():
                faltantes.append(f"{f.name}: {r} no existe hoy")
            obj[clave] = nueva
            n += 1
        if n:
            cambios[f] = (ficha, n)
            print(f"    {f.name}: {n} ruta(s)")

    if faltantes:
        print("\n  OJO, rutas que hoy no resuelven:")
        for x in faltantes[:6]:
            print(f"    {x}")

    # 2. El número dentro de la ficha del socio.
    if fv.exists():
        ficha, n = cambios.get(fv, (json.loads(fv.read_text(encoding="utf-8")), 0))
        antes = (ficha.get("identificacion") or {}).get("socio")
        ficha.setdefault("identificacion", {})["socio"] = int(nuevo)
        cambios[fv] = (ficha, n)
        print(f"    {fv.name}: identificacion.socio {antes} -> {nuevo},"
              f" y pasa a llamarse socio-{nuevo}.json")
    else:
        print(f"    (no hay db/socio-{viejo}.json; sólo se renombra la carpeta)")

    if not args.aplicar:
        print("\n  pasá --aplicar para escribir")
        return 0

    for f, (ficha, _) in cambios.items():
        f.write_text(json.dumps(ficha, ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8")
    cv.rename(cn)
    if fv.exists():
        fv.rename(fn)

    # 3. Verificación: toda ruta referenciada tiene que existir ahora.
    rotas = 0
    for f in sorted(db.glob("*.json")):
        ficha = json.loads(f.read_text(encoding="utf-8"))
        for obj, clave in rutas_de(ficha):
            if not (paq / obj[clave]).exists():
                rotas += 1
                print(f"    ROTA  {f.name}: {obj[clave]}")
    print(f"\n  hecho · rutas rotas tras el cambio: {rotas}")
    return 1 if rotas else 0


if __name__ == "__main__":
    sys.exit(main())
