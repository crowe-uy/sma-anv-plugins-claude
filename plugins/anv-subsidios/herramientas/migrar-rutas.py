#!/usr/bin/env python3
"""Deja las rutas de `entradas_resueltas` en una forma que un script pueda seguir.

Uso:  python analisis/migrar-rutas.py "casos"
      python analisis/migrar-rutas.py "casos" --aplicar

De esas rutas salen **la confianza de cada control** y **qué re-ejecutar cuando
llega un reenvío**, así que una ruta que no resuelve no es un detalle de forma:
es un control sin respaldo trazable.

Dos problemas conviven en el corpus, los dos por no haber declarado la notación
a tiempo:

  **La ruta cruzada.** Varios controles de socio se resuelven contra el cabezal
  —S01 cruza contra los socios del Acta y del F20— y eso no está en la ficha del
  socio. Se improvisaron tres formas en una misma corrida: `cooperativa.json
  <ruta>`, `cooperativa.json → <ruta>` y `cooperativa.json` a secas. La declarada
  es `cooperativa.json#<ruta>`.

  **La prosa.** Muchas rutas no son rutas: «documentos.f21 — estado 'falta': el
  documento no llegó en el envío», «(fichas socio-21, 43 y 51 del paquete)».
  Explican en vez de apuntar.

En los dos casos la salida es la misma, y **no es adivinar**: el NOMBRE de la
entrada ya dice qué documento y qué campo es —`acta.socios` resuelve contra el
diccionario a `acta_asamblea.socios`— así que la ruta se reconstruye desde ahí y
**sólo si el dato está de verdad en la ficha**. Si no está, se lista y no se toca.

**Corre ANTES de `fusionar-evaluado.py --recalcular-confianza`**: al revés, los
controles cuyas rutas no resuelven se quedarían sin confianza, y la confianza es
lo que decide si un control concluye o deriva.

Simula por defecto.
"""
import argparse
import importlib.util
import json
import pathlib
import re
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[1]
FICHA = re.compile(r"(?:cooperativa|socio-\d+)\.json")


def cargar_validador():
    ruta = RAIZ / "diseno" / "validar.py"
    if not ruta.exists():
        ruta = pathlib.Path(__file__).resolve().parent / "validar.py"
    spec = importlib.util.spec_from_file_location("validar_mod", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def en_ruta(doc, ruta):
    """El valor en una ruta interna, o None."""
    cur = doc
    for parte in re.findall(r"[^.\[\]]+", str(ruta)):
        if isinstance(cur, list):
            if not parte.isdigit() or int(parte) >= len(cur):
                return None
            cur = cur[int(parte)]
        elif isinstance(cur, dict):
            cur = cur.get(parte)
        else:
            return None
        if cur is None:
            return None
    return cur


def abrir(db, nombre, cache):
    if nombre not in cache:
        p = db / nombre
        cache[nombre] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    return cache[nombre]


def resuelve(ruta, ficha, db, cache):
    """La ruta lleva de verdad a un dato, acá o en la ficha vecina."""
    ruta = str(ruta)
    if "*" in ruta:
        # Comodín: S01 y S02 lo usan para decir «todos los documentos». No es
        # una ruta rota, es una convención, y no aporta confianza de todos modos.
        return True
    if "#" in ruta:
        arch, _, interna = ruta.partition("#")
        destino = abrir(db, arch, cache)
        return bool(interna) and destino is not None \
            and en_ruta(destino, interna) is not None
    if FICHA.search(ruta):
        return False            # nombra otra ficha sin `#`: no se puede seguir
    return en_ruta(ficha, ruta) is not None


def reconstruir(entrada, ficha, db, cache, val):
    """La ruta canónica de esa entrada, si el dato existe. None si no."""
    clase, doc, campo = val.resolver_entrada(entrada)
    if clase == "paquete":
        # Verificar que el dato este, igual que en la rama de documento: si no,
        # devolveriamos la ruta canonica tal cual estaba y contariamos como
        # «reconstruida» una ruta que sigue sin resolver.
        ruta = f"identificacion.{campo}" if campo else None
        return ruta if ruta and en_ruta(ficha, ruta) is not None else None
    if clase != "documento" or not campo:
        return None
    campo = campo.split(".")[0]

    def buscar(d):
        docs = ((d or {}).get("documentos") or {}).get(doc) or {}
        for i, v in enumerate(docs.get("versiones") or []):
            if (v.get("datos") or {}).get(campo) is not None:
                return f"documentos.{doc}.versiones[{i}].datos.{campo}"
        return None

    propia = buscar(ficha)
    if propia:
        return propia
    # Si no está acá, el cabezal es el único otro lugar donde puede estar.
    vecina = buscar(abrir(db, "cooperativa.json", cache))
    return f"cooperativa.json#{vecina}" if vecina else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ruta", help="casos/, o un paquete")
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--detalle", action="store_true", help="mostrar cada cambio")
    args = ap.parse_args()

    base = pathlib.Path(args.ruta)
    if not base.is_absolute():
        base = (RAIZ / base).resolve()
    fichas = [f for f in sorted(base.rglob("db/*.json"))
              if f.name not in ("paquete.json", "manifiesto.json")]
    if not fichas:
        sys.exit(f"No encontré fichas bajo {base}")
    print(f"{len(fichas)} ficha(s)"
          + ("" if args.aplicar else "   (simulación: pasá --aplicar)"))

    val = cargar_validador()
    ya = arregladas = 0
    sin_arreglar = []
    for f in fichas:
        ficha = json.loads(f.read_text(encoding="utf-8"))
        cache = {f.name: ficha}
        tocado = False
        for cid, c in (ficha.get("controles") or {}).items():
            er = c.get("entradas_resueltas") or {}
            for entrada, ruta in list(er.items()):
                if resuelve(ruta, ficha, f.parent, cache):
                    ya += 1
                    continue
                nueva = reconstruir(entrada, ficha, f.parent, cache, val)
                if nueva is None:
                    sin_arreglar.append(
                        f"{f.parent.parent.name}/{f.stem} {cid} · {entrada}: "
                        f"{str(ruta)[:60]}")
                    continue
                if args.detalle:
                    print(f"    {f.stem:<14}{cid} · {entrada}")
                    print(f"        {str(ruta)[:72]}")
                    print(f"        -> {nueva}")
                er[entrada] = nueva
                arregladas += 1
                tocado = True
        if tocado and args.aplicar:
            f.write_bytes((json.dumps(ficha, ensure_ascii=False, indent=2) + "\n")
                          .encode("utf-8"))

    print()
    print(f"  {ya} ruta(s) ya resolvían · {arregladas} reconstruidas desde el "
          f"nombre de la entrada")
    if sin_arreglar:
        print()
        print(f"  {len(sin_arreglar)} que no se pudieron reconstruir —el dato no "
              f"está en ninguna ficha del paquete—:")
        for x in sin_arreglar[:12]:
            print(f"      {x}")
        if len(sin_arreglar) > 12:
            print(f"      … y {len(sin_arreglar) - 12} más")
    return 0


if __name__ == "__main__":
    sys.exit(main())
