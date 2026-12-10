#!/usr/bin/env python3
"""Lleva una ficha de la versión de esquema que tiene a la vigente.

Uso:  python migrar.py [ficha.json ...]      aplica y escribe
      python migrar.py --todas               las que encuentre bajo el cwd
      python migrar.py --simular ...         dice qué haría, no escribe

Migra FICHAS —`cooperativa.json`, `socio-NN.json`—. Lo demás que vive en `db/`
tiene esquema propio y se saltea: ver `NO_SON_FICHAS`.

Cada migración vive en `diseno/migraciones/<desde>-a-<hasta>.py` y declara
`DESDE`, `HASTA`, `DESCRIPCION` y `migrar(ficha) -> [cambios]`. La versión
vigente no se escribe en ningún lado: **es el `HASTA` de la última migración**,
así no hay dos lugares que puedan discrepar.

No toda modificación del esquema necesita una migración. Un campo nuevo y
opcional —`veredicto_analista`, por ejemplo— deja válidas a las fichas viejas y
no hay nada que transformar: alcanza con registrar el salto de versión. Hacen
falta migraciones de verdad cuando algo se renombra, se mueve, cambia de tipo o
cambia de significado.

Y hay algo que una migración NO puede hacer: resolver un control nuevo del
catálogo. Eso no es transformar un dato, es evaluarlo. El visor los muestra como
`sin_evaluar` y los resuelve la analista; inventarles un resultado acá sería
hacerle decir a la ficha que alguien los miró.
"""
import argparse
import importlib.util
import json
import pathlib
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[1]
DIR = RAIZ / "esquema/migraciones"

# Lo que vive en `db/` y NO es una ficha. Cada uno tiene su propio esquema, con
# `schema_version` clavada en `const: "1.0"`: aplicarles las migraciones de la
# ficha los deja marcados con una version que su esquema rechaza, y despues no
# validan. Se despachan por nombre, igual que en `validar.py` —`manifiesto.json`,
# `gapev.json`, `paquete.json`—, para que los dos scripts no puedan discrepar.
# Pasa siempre que alguien escribe `migrar.py <paquete>/db/*.json`, que es la
# forma natural de pedirlo.
NO_SON_FICHAS = {"paquete.json", "manifiesto.json", "gapev.json"}


def _version(v):
    """'1.10' ordena después de '1.9', no antes."""
    return tuple(int(x) for x in str(v).split("."))


def cargar():
    """Las migraciones disponibles, ordenadas por versión de destino."""
    pasos = []
    for f in sorted(DIR.glob("*.py")):
        if f.name.startswith("_"):
            continue
        spec = importlib.util.spec_from_file_location(f.stem, f)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        faltan = [a for a in ("DESDE", "HASTA", "migrar") if not hasattr(mod, a)]
        if faltan:
            sys.exit(f"{f.name}: le falta {', '.join(faltan)}")
        pasos.append(mod)
    pasos.sort(key=lambda m: _version(m.HASTA))

    # La cadena tiene que ser continua: sin saltos ni bifurcaciones.
    for anterior, siguiente in zip(pasos, pasos[1:]):
        if anterior.HASTA != siguiente.DESDE:
            sys.exit(f"cadena rota: {anterior.HASTA} -> {siguiente.DESDE}")
    return pasos


def vigente(pasos):
    return pasos[-1].HASTA if pasos else "1.0"


def migrar_ficha(ficha, pasos):
    """Aplica en orden lo que falte. Devuelve (version_final, cambios)."""
    actual = ficha.get("schema_version", "1.0")
    cambios = []
    for m in pasos:
        if _version(actual) != _version(m.DESDE):
            continue
        hechos = m.migrar(ficha) or []
        cambios += [f"{m.DESDE}→{m.HASTA}: {c}" for c in hechos]
        if not hechos:
            cambios.append(f"{m.DESDE}→{m.HASTA}: sin cambios de datos")
        actual = m.HASTA
        ficha["schema_version"] = actual
    return actual, cambios


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("fichas", nargs="*")
    ap.add_argument("--todas", action="store_true")
    ap.add_argument("--simular", action="store_true")
    args = ap.parse_args()

    pasos = cargar()
    objetivo = vigente(pasos)
    print(f"versión vigente del esquema: {objetivo}"
          f"  ({len(pasos)} migración/es declaradas)")

    rutas = [pathlib.Path(x) for x in args.fichas]
    nombradas = bool(rutas)
    if args.todas:
        # `casos/*/*/db/*.json` ataba el script a un cwd que ya no existe: el
        # corpus se mudo y `--todas` no encontraba nada, pero salia con el
        # mismo mensaje que si no le hubieras pasado argumentos. Desde el cwd
        # hacia abajo funciona desde la raiz del repo y desde adentro de
        # `anv-subsidios/`, que son los dos lugares desde donde se corre.
        rutas = sorted(pathlib.Path.cwd().glob("**/db/*.json"))
        if not rutas:
            sys.exit(f"--todas no encontro ninguna ficha bajo {pathlib.Path.cwd()}"
                     f"\n  busca `**/db/*.json`: pone el cwd donde esten los casos,"
                     f"\n  o pasa las fichas por nombre.")
    if not rutas:
        sys.exit("nada que migrar: pasá fichas o --todas")

    tocadas = aldia = 0
    for r in rutas:
        if r.name in NO_SON_FICHAS:
            # Si lo nombraste, se te dice; si entro por un glob, es ruido.
            if nombradas:
                print(f"  {r.name}: no es una ficha, tiene esquema propio — no se toca")
            continue
        ficha = json.loads(r.read_text(encoding="utf-8"))
        antes = ficha.get("schema_version", "1.0")
        if _version(antes) == _version(objetivo):
            aldia += 1
            continue
        if _version(antes) > _version(objetivo):
            print(f"  {r.name}: versión {antes}, MÁS NUEVA que la vigente — no se toca")
            continue
        final, cambios = migrar_ficha(ficha, pasos)
        if _version(final) != _version(objetivo):
            print(f"  {r.name}: quedó en {final}, no hay camino hasta {objetivo}")
            continue
        tocadas += 1
        print(f"  {r.name}: {antes} -> {final}")
        for c in cambios:
            print(f"      {c}")
        if not args.simular:
            r.write_text(json.dumps(ficha, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")

    print(f"{tocadas} migrada(s), {aldia} ya al día"
          + ("  (simulación: no se escribió nada)" if args.simular else ""))


if __name__ == "__main__":
    main()
