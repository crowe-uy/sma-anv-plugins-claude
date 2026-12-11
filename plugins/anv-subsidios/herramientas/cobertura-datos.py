#!/usr/bin/env python3
"""¿Alcanzan los datos extraídos para que un evaluador resuelva los controles?

Uso:  python analisis/cobertura-datos.py "<paquete>"
      python analisis/cobertura-datos.py "<paquete>" --detalle
      python analisis/cobertura-datos.py "<paquete>" --json

Es la **compuerta entre extraer y evaluar**. Corre antes de gastar un agente
evaluador: si al extractor se le quedó un dato, el evaluador no va a poder
concluir y lo va a descubrir después de leer la ficha entera.

Para cada control mira sus `entradas` del catálogo y pregunta si el dato está.
Hay tres respuestas y confundirlas da un número inútil:

  resuelto      están todos los datos que el control necesita
  no presentado el documento no vino en el paquete — **la ausencia ES la
                respuesta**: el control concluye `no_exigible` u observa la falta
  hueco         el documento SÍ está pero le falta el campo. Esto es lo único
                que significa que el extractor se dejó algo.

Y resuelve el **grafo cruzado**: un control de socio puede alimentarse de un
dato de cooperativa —`acta.categorizacion` entra en S03— que vive en
`cooperativa.json`, no en la ficha del socio. Sin eso el número da 76% cuando
en realidad es 96%.

Línea de base medida sobre las fichas que ya existen: 83% resuelto, 13% no
presentado, 3% huecos. Y los huecos se concentran en dos fichas de 47. **Más de
dos huecos en una ficha es la señal de que hay que rehacer la extracción.**
"""
import argparse
import collections
import json
import pathlib
import sys

from comun import cargar_herramienta

RAIZ = pathlib.Path(__file__).resolve().parents[1]
UMBRAL = 2          # huecos por ficha a partir de los cuales conviene rehacer


def cargar_validador():
    return cargar_herramienta("validar")


def campos_de(ficha):
    """{(documento, campo)} y {(documento, campo, columna)} que la ficha tiene.

    Las columnas también, porque hay controles que no necesitan el campo entero
    sino una columna concreta. S08 compara los egresos contra los ingresos
    **nominales**, no contra los líquidos — y el F21 del socio 30 de P8
    declara sólo líquidos. A nivel de campo eso se ve como «resuelto» y el
    evaluador después no encuentra contra qué comparar: la compuerta tiene que
    poder verlo antes.

    Una columna cuenta como poblada si **alguna** fila la trae.
    """
    out = set()
    for tipo, doc in (ficha.get("documentos") or {}).items():
        for v in doc.get("versiones", []):
            for campo, dato in (v.get("datos") or {}).items():
                out.add((tipo, campo))
                if not isinstance(dato, dict):
                    continue
                val = dato.get("valor")
                filas = val if isinstance(val, list) else [val]
                for fila in filas:
                    if isinstance(fila, dict):
                        for col, x in fila.items():
                            if x is not None:
                                out.add((tipo, campo, col))
    return out


def presentados(ficha):
    """Los documentos que de verdad llegaron.

    Estar en `documentos` no alcanza: una ficha registra el documento con
    `estado: falta` y sin archivos para dejar dicho que NO vino. Eso no es un
    documento vacio que haya que extraer mejor, es la constancia de una
    ausencia — y confundirlos hacia que la compuerta marcara como huecos cosas
    que estaban bien (socio-62 y socio-84 de P12).
    """
    out = set()
    for tipo, doc in (ficha.get("documentos") or {}).items():
        for v in doc.get("versiones", []):
            if (v.get("archivos") or []) or (v.get("datos") or {}):
                out.add(tipo)
                break
    return out


def revisar(ficha, val, extra_campos=frozenset(), extra_docs=frozenset()):
    """(resueltos, no_presentados, huecos, detalle) de una ficha."""
    nivel = "S" if ficha.get("tipo") == "socio" else "C"
    campos = campos_de(ficha) | set(extra_campos)
    docs = presentados(ficha) | set(extra_docs)
    res = nopres = 0
    huecos = []
    for cid, cat in sorted(val.CATALOGO.items()):
        if not cid.startswith(nivel):
            continue
        estado = (ficha.get("controles") or {}).get(cid, {}).get("estado")
        if estado in ("no_aplica", "no_exigible"):
            continue
        faltan = []
        for e in (cat.get("entradas") or []):
            clase, doc, campo = val.resolver_entrada(e)
            if clase != "documento":
                continue            # paquete, externo, estructura: no son datos
            raiz, _, col = campo.partition(".")
            clave = (doc, raiz, col) if col else (doc, raiz)
            if clave not in campos:
                faltan.append((e, doc))
        if not faltan:
            res += 1
        elif all(doc not in docs for _, doc in faltan):
            nopres += 1             # no lo presentaron: la ausencia es el dato
        else:
            huecos.append((cid, [e for e, d in faltan if d in docs]))
    return res, nopres, huecos


def recibos_sin_partidas(ficha: dict) -> dict:
    """Cuántos recibos tienen sus partidas y cuántos no.

    NO bloquea nada: ningún control las consume todavía. Es para que el informe
    diga cuántos recibos quedaron sin desglosar —los que se leyeron antes de que
    existiera `recibos.partidas`, o que el lector no pudo abrir— y se sepa si
    hace falta releerlos antes de completar un calculador. Un recibo que su
    comprobante marca `discrimina_partidas: false` (un ticket, una captura) no
    tiene qué desglosar: se cuenta aparte, no como falta.
    """
    def filas(campo: str):
        for v in ((ficha.get("documentos") or {}).get("recibos") or {}).get("versiones", []):
            valor = ((v.get("datos") or {}).get(campo) or {}).get("valor")
            yield from (f for f in (valor if isinstance(valor, list) else [])
                        if isinstance(f, dict))

    con = {(f.get("ci"), f.get("mes"), f.get("empleador")) for f in filas("partidas")}
    no_discriminan = {(f.get("ci"), f.get("mes")) for f in filas("comprobante")
                      if f.get("discrimina_partidas") is False}
    todos = {(f.get("ci"), f.get("mes"), f.get("empleador")) for f in filas("nominal")}
    faltan = todos - con
    return {"recibos": len(todos), "con_partidas": len(todos & con),
            "no_discriminan": len([k for k in faltan if k[:2] in no_discriminan]),
            "sin_partidas": len([k for k in faltan if k[:2] not in no_discriminan])}


def perdidas_del_paquete(db: pathlib.Path, val):
    """{unidad: [(ruta, documento)]} — paginas que llegaron y nadie leyo.

    Un hueco es discutible —el documento esta y le falta un campo— pero una
    pagina sin leer no: llego, y la ficha dice que ese documento no existe.

    El invariante vive en `validar.py::paginas_sin_cuenta` y compara contra el
    DISCO, no contra el manifiesto: el manifiesto ahora se deriva de los
    fragmentos, asi que compararlo contra las fichas seria tautologico y este
    guardia se apagaria en silencio. Contra el disco, ademas, se ve la pagina
    que nadie nombro — que antes no estaba en el manifiesto y por lo tanto no la
    miraba nadie hasta el final.
    """
    return val.paginas_sin_cuenta(db.parent)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("--detalle", action="store_true", help="qué entrada falta en cada hueco")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    raiz = pathlib.Path(args.paquete).resolve()
    db = raiz / "db"
    if not db.is_dir():
        sys.exit(f"No hay db/ en {raiz}")
    val = cargar_validador()

    coop_p = db / "cooperativa.json"
    coop = json.loads(coop_p.read_text(encoding="utf-8")) if coop_p.exists() else {}
    # Lo del cabezal está disponible para los controles de socio: es el grafo
    # cruzado, y sin esto los huecos que se reportan son falsos.
    campos_coop = campos_de(coop)
    docs_coop = presentados(coop)

    perdidas = perdidas_del_paquete(db, val)
    salida = {"paquete": raiz.name, "fichas": [], "umbral": UMBRAL,
              "paginas_perdidas": {u: [r for r, _ in v] for u, v in perdidas.items()}}
    tot = collections.Counter()
    for f in sorted(db.glob("*.json")):
        if f.name in ("paquete.json", "manifiesto.json"):
            continue
        ficha = json.loads(f.read_text(encoding="utf-8"))
        es_coop = ficha.get("tipo") == "cooperativa"
        res, nopres, huecos = revisar(
            ficha, val,
            frozenset() if es_coop else campos_coop,
            frozenset() if es_coop else docs_coop)
        tot.update(resueltos=res, no_presentados=nopres, huecos=len(huecos))
        salida["fichas"].append({
            "ficha": f.stem, "resueltos": res, "no_presentados": nopres,
            "huecos": [{"control": c, "entradas": e} for c, e in huecos],
            "rehacer": len(huecos) > UMBRAL,
            "partidas": recibos_sin_partidas(ficha),
        })

    n = sum(tot[k] for k in ("resueltos", "no_presentados", "huecos")) or 1
    salida["total"] = dict(tot)
    salida["porcentaje_resuelto"] = round(100 * tot["resueltos"] / n, 1)

    if args.json:
        print(json.dumps(salida, ensure_ascii=False, indent=2))
        return 1 if (perdidas or any(x["rehacer"] for x in salida["fichas"])) else 0

    print(f"{raiz.name}")
    print(f"    {'ficha':<18}{'resuelto':>9}{'no present.':>13}{'HUECOS':>8}")
    for x in salida["fichas"]:
        marca = "  ← rehacer la extracción" if x["rehacer"] else ""
        print(f"    {x['ficha']:<18}{x['resueltos']:>9}{x['no_presentados']:>13}"
              f"{len(x['huecos']):>8}{marca}")
        if args.detalle:
            for h in x["huecos"]:
                print(f"        {h['control']}: falta {', '.join(h['entradas'])}")

    if perdidas:
        n = sum(len(v) for v in perdidas.values())
        print(f"\n    \u2717 {n} p\u00e1gina(s) CLASIFICADAS que ninguna ficha "
              f"reclam\u00f3, en {len(perdidas)} unidad(es):")
        for unidad, filas in sorted(perdidas.items()):
            docs = sorted({d for _, d in filas if d})
            print(f"        {unidad}: {len(filas)} p\u00e1gina(s)"
                  + (f"  \u2014 {', '.join(docs)}" if docs else ""))
            for ruta, doc in filas[:3]:
                print(f"            {ruta}  ({doc})")
            if len(filas) > 3:
                print(f"            \u2026 y {len(filas) - 3} m\u00e1s")
        print("        Llegaron, alguien dijo que eran un documento, y la ficha "
              "dice que ese documento no existe.")
        print("        Hay que RE-EXTRAER esas unidades antes de evaluar: un "
              "control que concluye sobre un")
        print("        documento ausente le pide a la cooperativa algo que ya "
              "mand\u00f3.")

    sin_p = sum(x["partidas"]["sin_partidas"] for x in salida["fichas"])
    de_p = sum(x["partidas"]["recibos"] for x in salida["fichas"])
    if sin_p:
        print(f"\n    {sin_p} de {de_p} recibo(s) sin partidas desglosadas: no frena la "
              f"evaluación, pero un calculador de subsidio las necesita")
    print(f"\n    {salida['porcentaje_resuelto']}% de los controles tienen sus datos")
    print(f"    {tot['no_presentados']} el documento no se presentó (la ausencia es el dato)")
    print(f"    {tot['huecos']} hueco(s): el documento está y le falta el campo")
    malas = [x["ficha"] for x in salida["fichas"] if x["rehacer"]]
    if malas:
        print(f"\n    conviene rehacer la extracción de: {' '.join(malas)}")
        return 1
    # «Alcanza» no quiere decir «sin huecos»: por debajo del umbral los que
    # quedan suelen ser del documento y no de la lectura —un F21 que declara
    # sólo líquidos no tiene nominal para que S08 compare— y rehacer la
    # extracción no los va a llenar. Decirlo evita que alguien gaste un agente.
    print()
    if tot["huecos"]:
        print(f"    la extracción alcanza: se puede evaluar. Quedan "
              f"{tot['huecos']} hueco(s), por debajo del umbral de {UMBRAL} "
              f"por ficha: mirá si el dato está en el documento — si no está, "
              f"el control deriva a la analista y rehacer no cambia nada.")
    else:
        print("    la extracción alcanza: se puede evaluar, sin huecos")
    return 0


if __name__ == "__main__":
    sys.exit(main())
