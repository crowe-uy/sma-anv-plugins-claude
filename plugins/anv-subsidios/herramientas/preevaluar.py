#!/usr/bin/env python3
"""Resuelve los controles que NO necesitan un agente, y dice qué queda.

Uso:  python preevaluar.py "<paquete>"
      python preevaluar.py "<paquete>" --unidad socio-43
      python preevaluar.py "<paquete>" --aplicar
      python preevaluar.py "<paquete>" --unidad socio-43 --solo S31 --aplicar

Corre ANTES del agente evaluador. Hay cuatro clases de control cuyo veredicto
sale del catálogo y de la ficha, sin leer un criterio ni juzgar nada:

  no_aplica       el `aplica_a` no alcanza a esta unidad. El Cuadro de División
                  es sólo de usuarios: en una cooperativa de propietarios
                  C16-C19 **no se evalúan**, que no es lo mismo que incumplirse.
  no_exigible     el control compara contra una versión anterior
                  (`entradas` con prefijo `historico.`) y estamos en ronda 1:
                  no hay versión previa contra la cual comparar. C21, S11, S12.
  pendiente_dato  el dato vive en GAPEV o en SIGB (`fuente: externo`) y la
                  analista todavía no lo cargó; o el control es de `alcance:
                  previo`, que vive fuera de la herramienta —el correo está en
                  Outlook—. Medido sobre el corpus: los 236 `pendiente_dato` son
                  externos, los 236.

Y además **arma los `campos_analista`** que esos controles necesitan, con la
etiqueta y el sistema que declara el catálogo, para que el visor dibuje el campo
donde la analista carga lo que encontró en GAPEV.

Medido: resuelve ~7 de los 30 controles de un socio y ~12 de los 25 de un
cabezal de propietarios. Lo que queda es juicio, y para eso está el agente.

Cada corrida **abre una ronda de evaluación**: `mecanico.json` lleva la huella de
la lectura que tiene la ficha (`lectura`), y un `juicio.json` de una ronda sobre
otra lectura se aparta a `juicio-anterior.json`. Así el juicio que escriba el
agente dice sobre qué lectura se hizo, sin pedírselo.

**`--solo`** abre una ronda que abarca sólo esos controles: es para los que el
catálogo sumó después de evaluar la unidad —S31 en las fichas de antes de
0.5.0—. `para_el_agente` lista sólo esos, así que el evaluador no rehace el
resto, y `fusionar-evaluado.py` lee `solo` en `mecanico.json` y deja los demás
controles de la ficha como estaban.

Simula por defecto.
"""
import argparse
import json
import pathlib
import sys

from comun import cargar_herramienta, huella_lectura, leer_fundido

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def cargar_validador():
    return cargar_herramienta("validar")


def apartar_juicio_de_otra_lectura(carpeta: pathlib.Path, lectura: str | None, aplicar: bool) -> bool:
    """Aparta a `juicio-anterior.json` un `juicio.json` que no es de esta lectura.

    `preevaluar.py` abre la ronda y anota en `mecanico.json` sobre qué lectura
    se hace (`lectura`, la huella de lo que la ficha tiene fundido). Todo
    `juicio.json` que quede al lado lo escribió el agente en esta ronda, así
    que es de esa lectura: el juicio dice sobre qué lectura se hizo sin
    pedirle nada al agente. Para que eso sea cierto, el de una ronda sobre
    OTRA lectura no puede quedar ahí: si quedaba, `fusionar-evaluado.py` lo
    fundía sobre la lectura nueva y la ficha quedaba «completa» con
    veredictos viejos. Se aparta, no se borra: sirve para comparar.

    Si la ronda anterior era de la MISMA lectura, su juicio sigue valiendo y
    se queda: la skill corre `preevaluar.py` para todo el paquete en cada
    tanda, y un juicio todavía sin fundir no tiene por qué pagarse dos veces.
    Una ronda vieja sin `lectura` no dice de cuál era, y se aparta.
    """
    juicio = carpeta / "juicio.json"
    if not juicio.exists():
        return False
    try:
        viejo = json.loads((carpeta / "mecanico.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        viejo = {}
    if isinstance(viejo, dict) and "lectura" in viejo and viejo["lectura"] == lectura:
        return False
    if aplicar:
        juicio.replace(carpeta / "juicio-anterior.json")
    return True


def mira_el_historico(cat):
    """Si alguna entrada del control compara contra la versión anterior."""
    return any(str(e).startswith("historico.") for e in (cat.get("entradas") or []))


def resolver(ficha, val, solo=None):
    """({control: veredicto}, {control: campo_analista}, [los que quedan]).

    Nada de acá es un juicio: son cuatro preguntas al catálogo. Con `solo`,
    sólo esos controles.
    """
    nivel = val.nivel_de(ficha)
    ronda = ((ficha.get("estado") or {}).get("ronda")) or 1
    cargados = ficha.get("campos_analista") or {}

    veredictos, campos, quedan = {}, {}, []
    for cid, cat in sorted(val.CATALOGO.items()):
        if not cid.startswith(nivel) or (solo and cid not in solo):
            continue
        base = {"efecto": cat.get("efecto"), "decide": cat.get("decide")}

        if cat.get("estado") == "retirado":
            veredictos[cid] = dict(base, estado="no_aplica", hallazgo=(
                "No se evalúa: este control se retiró del análisis documental."))
            continue
        if not val.aplica_a_la_ficha(cat, ficha):
            veredictos[cid] = dict(base, estado="no_aplica", hallazgo=(
                f"No se evalúa: el catálogo lo exige a «{cat.get('aplica_a')}» y "
                f"esta cooperativa es de «{val.regimen_de(ficha)}»."))
            continue

        if mira_el_historico(cat) and ronda == 1:
            veredictos[cid] = dict(base, estado="no_exigible", hallazgo=(
                "No exigible en la primera entrega: compara contra una versión "
                "anterior del documento y todavía no hay ninguna."))
            continue

        # Un dato de GAPEV/SIGB, o uno que vive fuera de la herramienta.
        externo = cat.get("fuente") == "externo" or cat.get("alcance") == "previo"
        if externo:
            etiqueta = cat.get("campo_analista") or cat.get("nombre")
            prev = cargados.get(cid) or {}
            campos[cid] = {
                "etiqueta": etiqueta,
                **({"sistema": cat["sistema"]} if cat.get("sistema") else {}),
                "valor": prev.get("valor"),
                "cargado": bool(prev.get("cargado")),
                **({"conforme": prev["conforme"]} if "conforme" in prev else {}),
            }
            if not prev.get("cargado"):
                # C01 y C02 son los dos `alcance: previo`: el dato es el correo,
                # que vive en Outlook y no en el paquete. No es que no apliquen
                # —aplican a toda cooperativa—: es que el dato está afuera.
                de = (f"de {cat['sistema']}" if cat.get("sistema")
                      else ("del correo, que vive fuera del paquete"
                            if cat.get("alcance") == "previo" else "del analista"))
                veredictos[cid] = dict(base, estado="pendiente_dato", hallazgo=(
                    f"Falta el dato {de}: {etiqueta}"))
                continue
            # Ya cargado: lo juzga el agente contra lo que la analista encontró.

        quedan.append(cid)
    return veredictos, campos, quedan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("--unidad", help="sólo ésta: cooperativa, socio-43…")
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--solo", nargs="+", metavar="CONTROL",
                    help="abrir una ronda sólo con estos controles (S31, o «C21,C25»): "
                         "los que el catálogo sumó después de evaluar")
    args = ap.parse_args()
    solo = sorted({c.strip() for x in (args.solo or []) for c in x.split(",") if c.strip()})
    if solo:
        desconocidos = [c for c in solo if c not in cargar_validador().CATALOGO]
        if desconocidos:
            sys.exit(f"No están en el catálogo: {', '.join(desconocidos)}")

    raiz = pathlib.Path(args.paquete).resolve()
    db = raiz / "db"
    if not db.is_dir():
        sys.exit(f"No hay db/ en {raiz}")
    val = cargar_validador()
    print(f"{raiz.name}" + ("" if args.aplicar else "   (simulación: pasá --aplicar)"))

    fichas = [f for f in sorted(db.glob("*.json"))
              if f.name not in ("paquete.json", "manifiesto.json")]
    if args.unidad:
        fichas = [f for f in fichas if f.stem == args.unidad]
        if not fichas:
            sys.exit(f"No hay db/{args.unidad}.json")

    total_v = total_q = 0
    for f in fichas:
        ficha = json.loads(f.read_text(encoding="utf-8"))
        # Una ronda `--solo S31` no le abre nada al cabezal: pisarle el
        # `mecanico.json` con una ronda vacía le borraría qué abarcó la suya.
        if solo and not any(c.startswith(val.nivel_de(ficha)) for c in solo):
            continue
        ver, campos, quedan = resolver(ficha, val, solo)
        total_v += len(ver)
        total_q += len(quedan)
        por = {}
        for v in ver.values():
            por[v["estado"]] = por.get(v["estado"], 0) + 1
        print(f"    {f.stem:<14}{len(ver):>3} resuelto(s) sin agente "
              f"({' · '.join(f'{k} {n}' for k, n in sorted(por.items())) or '—'})"
              f"  ·  {len(quedan)} para el agente"
              + (f"  (sólo {' '.join(solo)})" if solo else ""))
        destino = db / "evaluado" / f.stem
        lectura = leer_fundido(db, f.stem).get("lectura") or huella_lectura(db, f.stem)
        if apartar_juicio_de_otra_lectura(destino, lectura, args.aplicar):
            print(f"{'':18}el juicio.json que había es de otra lectura: "
                  + ("queda en juicio-anterior.json" if args.aplicar else "se apartaría"))
        if not args.aplicar:
            continue
        destino.mkdir(parents=True, exist_ok=True)
        (destino / "mecanico.json").write_bytes(
            (json.dumps({"controles": ver, "campos_analista": campos,
                         "para_el_agente": quedan, **({"solo": solo} if solo else {}),
                         "lectura": lectura},
                        ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    print(f"\n  {total_v} control(es) resueltos sin gastar un token · "
          f"{total_q} para el agente evaluador")
    if args.aplicar:
        print("  escrito en db/evaluado/<unidad>/mecanico.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
