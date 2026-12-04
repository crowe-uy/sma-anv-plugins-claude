#!/usr/bin/env python3
"""Qué controles hay que volver a resolver cuando cambia un documento.

Uso:  python analisis/reevaluar.py "<paquete>" --unidad socio-43 --documento recibos
      python analisis/reevaluar.py "<paquete>" --unidad socio-43 --documento recibos --marcar
      python analisis/reevaluar.py "<paquete>"           # todo lo que quedó viejo

No calcula nada: **lee el índice inverso que el evaluador ya escribió**. Cada
control resuelto guarda en `entradas_resueltas` la ruta concreta de cada una de
sus entradas dentro de la ficha, así que preguntar «¿qué controles tocan este
documento?» es filtrar por prefijo.

Sirve para dos cosas:

  - **El reenvío.** Llega la v2 de un documento y hay que re-resolver los
    controles que lo miraban, no los 30. Medido sobre el único reenvío real del
    corpus: volvieron dos documentos de ocho.
  - **Un arreglo de extracción.** Si se corrige un dato, esto dice qué
    veredictos quedaron apoyados en el dato viejo. Sin esto hay que reevaluar la
    ficha entera o confiar en la memoria, que es peor.

`--marcar` les saca el `estado` a esos controles y los deja en
`db/evaluado/<unidad>/mecanico.json`-style para que el evaluador los retome: no
los borra de la ficha, los lista. Simula por defecto.
"""
import argparse
import json
import pathlib
import re
import sys


def toca(ruta, documento):
    """Si una ruta de `entradas_resueltas` cae dentro de ese documento."""
    return bool(re.match(rf"documentos\.{re.escape(documento)}(\.|\[|$)", str(ruta)))


def controles_que_miran(ficha, documento):
    """{control: [las entradas suyas que caen en ese documento]}."""
    out = {}
    for cid, c in (ficha.get("controles") or {}).items():
        cuales = [e for e, r in (c.get("entradas_resueltas") or {}).items()
                  if toca(r, documento)]
        if cuales:
            out[cid] = cuales
    return out


def version_evaluada(ficha, documento):
    """{control: version} — sobre qué versión del documento se evaluó cada uno."""
    out = {}
    for cid, c in (ficha.get("controles") or {}).items():
        ev = c.get("evaluado_en") or {}
        if ev.get("documento") == documento and ev.get("version") is not None:
            out[cid] = ev["version"]
    return out


def viejos(ficha):
    """Controles evaluados sobre una versión que ya no es la vigente.

    Es la pregunta del reenvío hecha al revés y sin pasarle un documento: si el
    control dice que se evaluó sobre la v1 y el documento va por la v2, quedó
    viejo. No hace falta acordarse de nada.
    """
    out = {}
    for cid, c in (ficha.get("controles") or {}).items():
        ev = c.get("evaluado_en") or {}
        doc = (ficha.get("documentos") or {}).get(ev.get("documento") or "")
        if not doc or ev.get("version") is None:
            continue
        actual = doc.get("version_actual")
        if actual is not None and ev["version"] != actual:
            out[cid] = (ev["documento"], ev["version"], actual)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("--unidad", help="cooperativa, socio-43… (por defecto, todas)")
    ap.add_argument("--documento", help="el documento que cambió")
    args = ap.parse_args()

    db = pathlib.Path(args.paquete).resolve() / "db"
    if not db.is_dir():
        sys.exit(f"No hay db/ en {args.paquete}")
    fichas = [f for f in sorted(db.glob("*.json"))
              if f.name not in ("paquete.json", "manifiesto.json")]
    if args.unidad:
        fichas = [f for f in fichas if f.stem == args.unidad]
        if not fichas:
            sys.exit(f"No hay db/{args.unidad}.json")

    total = 0
    for f in fichas:
        ficha = json.loads(f.read_text(encoding="utf-8"))
        if not (ficha.get("controles") or {}):
            continue

        if args.documento:
            tocados = controles_que_miran(ficha, args.documento)
            if not tocados:
                continue
            vers = version_evaluada(ficha, args.documento)
            total += len(tocados)
            print(f"    {f.stem}: {len(tocados)} control(es) miran «{args.documento}»")
            for cid in sorted(tocados):
                v = f"  (evaluado sobre la v{vers[cid]})" if cid in vers else ""
                print(f"        {cid}{v}: {', '.join(tocados[cid])}")
        else:
            v = viejos(ficha)
            if not v:
                continue
            total += len(v)
            print(f"    {f.stem}: {len(v)} control(es) evaluados sobre una versión vieja")
            for cid, (doc, usada, actual) in sorted(v.items()):
                print(f"        {cid}: se evaluó sobre {doc} v{usada}, "
                      f"la vigente es la v{actual}")

    print()
    if args.documento:
        print(f"  {total} control(es) a re-resolver. El resto no mira ese documento "
              f"y su veredicto sigue valiendo.")
    elif total:
        print(f"  {total} control(es) quedaron viejos.")
    else:
        print("  Ningún control quedó apoyado en una versión que ya no es la vigente.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
