#!/usr/bin/env python3
"""Deriva `db/manifiesto.json` de los fragmentos del lector.

Uso:  python analisis/derivar-manifiesto.py "<paquete>"
      python analisis/derivar-manifiesto.py "<paquete>" --aplicar
      python analisis/derivar-manifiesto.py "<paquete>" --verificar <manifiesto viejo>

**El manifiesto ya no lo escribe un agente.** Lo escribía un clasificador, en una
pasada propia, porque el ruteo de modelos era una precondición: para saber si un
documento iba a Sonnet o a Opus había que saber qué documento era. Eso costaba
una pasada de visión entera sobre cada página —el clasificador no recibía PDF,
recibía los `.jpg`, así que era visión por construcción— para producir un reparto
medido en 91,7% sonnet y 6,6% opus, casi constante, y que la pasada siguiente
contradecía: en un paquete de 946 páginas hubo 15 archivos donde el extractor,
que leyó el contenido, nombró otro documento que el manifiesto.

Ahora el lector abre cada página una vez, la nombra y la extrae en el mismo
acto, y difiere a la pasada cara lo manuscrito. Este script proyecta esos
fragmentos al manifiesto, con los mismos campos de antes, porque es lo que leen
`informe-paquete.py`, `cobertura-datos.py` y `estado-paquete.py`.

Lee los FRAGMENTOS y no las fichas, por tres razones: el fragmento es el
primitivo —`fichas_atrasadas()` existe porque la ficha puede quedar atrás—, una
ficha ya evaluada está protegida contra refundido, y el `modelo_usado` es del
fragmento y no de la ficha.

Y acá se chequea lo que un fragmento solo no puede chequear: que ninguna página
del paquete quede sin leer, que ninguna se lea dos veces, y que dos páginas no
sean la misma byte a byte.

Simula por defecto.
"""
import argparse
import datetime
import hashlib
import json
import pathlib
import re
import sys

from comun import cargar_herramienta, leer_apartados

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def ahora():
    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def cargar_validador():
    return cargar_herramienta("validar")


def md5(p: pathlib.Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as f:
        for trozo in iter(lambda: f.read(1 << 20), b""):
            h.update(trozo)
    return h.hexdigest()


def hashes_de(raiz: pathlib.Path, rutas):
    """{ruta relativa: md5}, calculado acá.

    Los renders no se hashean en `preparar-paquete.py` —su igualdad «la hereda el
    PDF de origen»— y eso falla cuando DOS páginas del MISMO PDF salen iguales.
    Calcularlo acá no le cuesta un token a nadie: es contenido de archivo, no
    lectura.
    """
    out = {}
    for rel in rutas:
        f = raiz / rel
        if f.exists():
            out[rel] = md5(f)
    return out


# Qué documento implica el NOMBRE del archivo, cuando lo dice.
#
# No todos los paquetes nombran así: P1 y P14 traen
# `<Apellido>_<id>-0003.jpg`, que no dice nada. Pero P8 llega con los PDF
# ya partidos y rotulados (`02_Historia_laboral_BPS`, `05_Facturas_UTE`), y
# entonces hay un chequeo gratis: si el nombre dice una cosa y el lector otra,
# alguien se equivocó y conviene mirar esa página.
#
# Antes esto comparaba el nombre contra una OJEADA —un agente que no leía el
# documento—. Ahora lo compara contra uno que sí lo leyó, así que cuando
# discrepan la apuesta se invierte: lo más probable es que el nombre esté mal.
# Medido sobre los 26 archivos del cabezal y el socio 2 de P8: 26 de 26.
POR_NOMBRE = [
    (re.compile(r"declaracion_jurada_f21|f21_declaracion", re.I), "f21"),
    (re.compile(r"dj_ingresos_informales|ingresos_informales", re.I),
     "declaracion_informales"),
    (re.compile(r"cedulas?_de_identidad|cedulas?_identidad", re.I), "cedulas"),
    (re.compile(r"negativo", re.I), "bps_negativo"),
    (re.compile(r"consulta_actividad", re.I), "bps_consulta_actividad"),
    (re.compile(r"historias?_laborales?_bps|historia_laboral", re.I), "bps_hln"),
    (re.compile(r"recibos?_(sueldo|jubilacion|bps)|asignacion_familiar", re.I),
     "recibos"),
    (re.compile(r"facturas?_(ute|ose|antel)|antel_movil", re.I), "servicios"),
    (re.compile(r"acta_asamblea", re.I), "acta_asamblea"),
    (re.compile(r"certificado_autoridades", re.I), "cert_notarial_autoridades"),
    (re.compile(r"cuadro", re.I), "cuadro_division"),
    (re.compile(r"f20", re.I), "f20"),
]


def documento_por_nombre(ruta):
    """La clave que implica el nombre, o None si el nombre no dice nada."""
    n = re.sub(r"-\d{4}\.jpg$", "", pathlib.Path(ruta).name)
    for rx, doc in POR_NOMBRE:
        if rx.search(n):
            return doc
    return None


def aviso_canonico(x):
    """La evidencia de un aviso va en `rutas`, que es como la llama el esquema.

    Los lectores la escriben a veces como `archivo` o `archivos`: el contrato
    mostraba `"avisos": []` y nunca la forma de uno. Es el mismo dato con otro
    nombre, y por un nombre el manifiesto entero dejaba de validar.
    """
    y = dict(x)
    rutas = list(y.pop("rutas", None) or [])
    a = y.pop("archivo", None)
    if a:
        rutas.append(a)
    rutas += list(y.pop("archivos", None) or [])
    if rutas:
        y["rutas"] = rutas
    return y


def json_por_renglon(doc, planos=("archivos", "sin_clasificar", "avisos")):
    """JSON legible: un registro por renglón en los arrays de registros chatos.

    `indent=2` pone cada clave de cada registro en su propio renglón, y el
    manifiesto de un paquete de 40 socios son 878 registros: **9.972 renglones
    para una tabla**. Un registro por renglón son ~966, con la misma información
    exacta. Importa porque esto lo lee una persona cuando algo salió mal.
    """
    nl = chr(10)
    partes = []
    for clave, valor in doc.items():
        if clave in planos and isinstance(valor, list):
            if not valor:
                partes.append("  " + json.dumps(clave) + ": []")
                continue
            filas = ["    " + json.dumps(x, ensure_ascii=False, sort_keys=True)
                     for x in valor]
            partes.append("  " + json.dumps(clave) + ": [" + nl
                          + ("," + nl).join(filas) + nl + "  ]")
        else:
            texto = json.dumps(valor, ensure_ascii=False, indent=2)
            partes.append("  " + json.dumps(clave) + ": "
                          + texto.replace(nl, nl + "  "))
    return "{" + nl + ("," + nl).join(partes) + nl + "}" + nl


# Los campos del archivo en la ficha que van tal cual al manifiesto. `md5`,
# `pagina` y `modelo` no están acá porque se derivan; `documento` tampoco,
# porque en la ficha es la clave y no un campo.
DIRECTOS = ("nivel", "socio", "instancia", "naturaleza", "excepcion",
            "legible", "nota")


def fila(archivo, documento, modelo, md5s):
    """Un archivo de la ficha, proyectado a una fila del manifiesto."""
    f = {"ruta": archivo.get("ruta"), "documento": documento}
    for k in DIRECTOS:
        if archivo.get(k) is not None:
            f[k] = archivo[k]
    # `pagina` es el mismo dato que `paginas` con otro nombre: el manifiesto
    # guarda un entero y la ficha una lista. Con una sola página son lo mismo;
    # con varias el manifiesto no tiene cómo decirlo, y se deja afuera.
    pgs = archivo.get("paginas") or []
    if len(pgs) == 1 and isinstance(pgs[0], int):
        f["pagina"] = pgs[0]
    # `confianza` del manifiesto es la confianza de QUÉ DOCUMENTO ES, que en la
    # ficha se llama `confianza_tipo` para no chocar con la del dato.
    if archivo.get("confianza_tipo") is not None:
        f["confianza"] = archivo["confianza_tipo"]
    if archivo.get("hash"):
        f["md5"] = archivo["hash"]
    elif archivo.get("ruta") in md5s:
        f["md5"] = md5s[archivo["ruta"]]
    if modelo:
        f["modelo"] = modelo
    if "nivel" not in f:
        f["nivel"] = "cooperativa" if f.get("socio") is None else "socio"
    return f


def modelo_del_fragmento(nombre, frag, por_defecto):
    """Con qué modelo se leyó ese fragmento, DE HECHO.

    Sale de `modelo_usado`. Si no está —los fragmentos de la arquitectura de dos
    pasadas no lo traían— se usa el nombre del archivo, que entonces era el
    modelo. Si tampoco, el de la tabla.
    """
    if frag.get("modelo_usado"):
        return frag["modelo_usado"]
    if nombre in ("sonnet", "opus", "haiku"):
        return nombre
    if nombre == "diferidos":
        return "opus"
    return por_defecto


def proyectar(raiz: pathlib.Path, val):
    """(manifiesto, problemas, avisos) desde los fragmentos del paquete."""
    db = raiz / "db"
    ext = db / "extraido"
    problemas, avisos = [], []
    archivos, sin_clasificar, avisos_unidad = [], [], []
    de_quien = {}                 # ruta -> "<unidad>/<fragmento>", para el choque
    pendientes = {}
    modelos_vistos = set()
    por_defecto = val.MODELOS.get("por_defecto", "sonnet")

    if not ext.is_dir():
        problemas.append("no hay db/extraido/: todavía no leyó nadie")
        return None, problemas, avisos

    # Los md5 de TODO lo que hay en disco, no sólo de lo reclamado: el cruce de
    # duplicados necesita el hash de la página que nadie nombró.
    md5s = hashes_de(raiz, val.renders_del_paquete(raiz))
    # Lo que `apartar-sobrantes.py` ya movió sigue nombrado en `sin_clasificar`
    # —el lector lo vio antes de que se apartara— y su md5 está en el registro.
    md5s.update({x["ruta_original"]: x["md5"] for x in leer_apartados(raiz) if x.get("md5")})

    for d in sorted(ext.iterdir()):
        if not d.is_dir():
            continue
        for p_f in sorted(d.glob("*.json")):
            try:
                frag = json.loads(p_f.read_text(encoding="utf-8"))
            except ValueError as e:
                problemas.append(f"{d.name}/{p_f.name}: no es JSON válido ({e})")
                continue
            if not isinstance(frag, dict):
                problemas.append(f"{d.name}/{p_f.name}: MAL FORMADO — es un "
                                 f"{type(frag).__name__}. Hay que volver a leer "
                                 f"esa unidad.")
                continue
            modelo = modelo_del_fragmento(p_f.stem, frag, por_defecto)
            modelos_vistos.add(modelo)
            quien = f"{d.name}/{p_f.stem}"

            for tipo, doc in (frag.get("documentos") or {}).items():
                if not isinstance(doc, dict):
                    continue
                for v in (doc.get("versiones") or []):
                    for a in (v.get("archivos") or []):
                        if not isinstance(a, dict) or not a.get("ruta"):
                            continue
                        r = a["ruta"]
                        if r in de_quien:
                            problemas.append(
                                f"{r}: lo leyeron {de_quien[r]} y {quien}. Una "
                                f"página se lee una vez: si dos fragmentos la "
                                f"reclaman, uno se equivocó de unidad.")
                            continue
                        de_quien[r] = quien
                        archivos.append(fila(a, tipo, modelo, md5s))

            # Lo diferido: reconocido y no leído por ESTE fragmento. Si la pasada
            # cara ya corrió, sus archivos ya entraron arriba y acá se saltean.
            for dif in val.diferidos_de(frag):
                for a in (dif.get("archivos") or []):
                    if not isinstance(a, dict) or not a.get("ruta"):
                        continue
                    r = a["ruta"]
                    if r in de_quien:
                        continue
                    pendientes.setdefault(d.name, []).append(r)
                    de_quien[r] = quien
                    # Sin `modelo`: nadie lo leyó todavía, y el manifiesto dice
                    # quién leyó de hecho. Poner el de la tabla sería volver a
                    # escribir una predicción.
                    archivos.append(fila(a, dif.get("documento"), None, md5s))

            for x in (frag.get("sin_clasificar") or []):
                if isinstance(x, dict) and x.get("ruta"):
                    y = dict(x)
                    if not y.get("md5") and y["ruta"] in md5s:
                        y["md5"] = md5s[y["ruta"]]
                    sin_clasificar.append(y)
            for x in (frag.get("avisos") or []):
                if isinstance(x, dict) and x.get("tipo"):
                    avisos_unidad.append(aviso_canonico(x))

    man = {
        "schema_version": "1.0",
        "paquete": raiz.name,
        "generado": ahora(),
        "archivos": sorted(archivos, key=lambda x: x.get("ruta") or ""),
        "sin_clasificar": sorted(sin_clasificar, key=lambda x: x.get("ruta") or ""),
        "avisos": avisos_unidad,
    }
    if len(modelos_vistos) == 1:
        man["modelo_usado"] = next(iter(modelos_vistos))

    if pendientes:
        n = sum(len(v) for v in pendientes.values())
        avisos.append(
            f"{n} página(s) de {len(pendientes)} unidad(es) están reconocidas y sin "
            f"leer: falta la pasada cara de {', '.join(sorted(pendientes)[:6])}. Van "
            f"al manifiesto sin `modelo`, porque el manifiesto dice quién leyó de "
            f"hecho.")
    return man, problemas, avisos


def chequear(raiz: pathlib.Path, man, val):
    """Lo que un fragmento solo no puede ver. (problemas, avisos)"""
    problemas, avisos = [], []
    rutas = {a["ruta"] for a in man["archivos"] if a.get("ruta")}
    sc = {x["ruta"] for x in man["sin_clasificar"] if x.get("ruta")}
    docs = val.DOCUMENTOS or {}

    # 1 · Una página del disco que nadie nombró. El invariante que más importa:
    # una página que llegó y que nadie leyó desaparece, y la ficha va a decir
    # que el documento no llegó.
    huerfanas = sorted(val.renders_del_paquete(raiz) - rutas - sc)
    if huerfanas:
        problemas.append(f"{len(huerfanas)} página(s) del paquete que NADIE nombró:"
                         + "".join(f"\n      {r}" for r in huerfanas[:10])
                         + (f"\n      y {len(huerfanas) - 10} más"
                            if len(huerfanas) > 10 else "")
                         + "\n      Falta leer esa unidad.")

    # 2 · Un documento que el diccionario declara sin papel.
    sin_pag = val.docs_sin_paginas()
    malos = [a for a in man["archivos"] if a.get("documento") in sin_pag]
    if malos:
        problemas.append(
            f"{len(malos)} archivo(s) con una clave que el diccionario declara SIN "
            f"páginas ({', '.join(sorted({a['documento'] for a in malos}))}): "
            + ", ".join(a["ruta"] for a in malos[:4])
            + ". El papel del BPS va en `bps_hln`, `bps_negativo` o "
              "`bps_consulta_actividad`, y un recibo de pago del BPS es un ingreso "
              "y va en `recibos`.")

    # 3 · Un PDF original con sus renders al lado: es el origen, no un documento.
    orig = val.originales_del_paquete(raiz) & rutas
    if orig:
        problemas.append(f"{len(orig)} PDF reclamado(s) que tiene(n) sus renders al "
                         f"lado: {', '.join(sorted(orig)[:3])}. Es el original del "
                         f"que salieron las páginas; el documento se lee de los "
                         f"`.jpg`, una sola vez.")

    # 4 · `instancia` donde el diccionario no declara `instancias`. De 150 usos
    # del corpus, 122 eran un contador de filas metido en un campo de agrupación.
    deriva = sorted({a["documento"] for a in man["archivos"]
                     if a.get("instancia") is not None
                     and not (docs.get(a.get("documento")) or {}).get("instancias")})
    if deriva:
        avisos.append(f"`instancia` en tipo(s) que no declaran `instancias`: "
                      f"{', '.join(deriva)}. Dos ejemplares del mismo tipo son "
                      f"instancias; 18 facturas de un socio son 18 filas.")

    # 5 · Páginas idénticas byte a byte. `preparar-paquete.py` no las ve: hashea
    # los PDF y no los renders, porque la igualdad de un render «la hereda el PDF
    # de origen» — y eso falla cuando dos páginas del MISMO PDF salen iguales. Lo
    # encontró un extractor en las facturas de ANTEL del socio 31: la hoja de
    # setiembre faltaba y en su lugar venía repetida la de agosto.
    por_hash = {}
    for a in man["archivos"]:
        if a.get("md5"):
            por_hash.setdefault(a["md5"], []).append(a["ruta"])
    rep = {h: r for h, r in por_hash.items() if len(r) > 1}
    if rep:
        n = sum(len(r) - 1 for r in rep.values())
        avisos.append(f"{n} página(s) repetida(s) byte a byte, en {len(rep)} "
                      f"grupo(s) —puede faltar la que debería estar en su lugar—:"
                      + "".join(f"\n      {' = '.join(r)}"
                                for r in list(rep.values())[:6]))

    # 6 · El nombre del archivo contra lo que dijo el lector. Primero el caso que
    # el cruce de abajo no puede ver: un archivo que nadie filió y cuyo nombre sí
    # dice un documento del catálogo. El `motivo` distingue el error del caso
    # legítimo —19 páginas llamadas `cuadro_de_division_de_cuotas` que eran otra
    # impresión del padrón de GAPEV.
    delatados = [(x["ruta"], documento_por_nombre(x["ruta"]), x.get("motivo", ""))
                 for x in man["sin_clasificar"] if x.get("ruta")]
    delatados = [(r, d, m) for r, d, m in delatados if d and d in docs]
    if delatados:
        avisos.append(
            f"{len(delatados)} archivo(s) sin clasificar cuyo NOMBRE dice un "
            f"documento del catálogo:"
            + "".join(f"\n      {r}\n          el nombre dice `{d}` · motivo: {m}"
                      for r, d, m in delatados[:6]))
    acuerdo = desacuerdo = 0
    detalle = []
    for a in man["archivos"]:
        n = documento_por_nombre(a.get("ruta") or "")
        if not n:
            continue
        if n == a.get("documento"):
            acuerdo += 1
        else:
            desacuerdo += 1
            if len(detalle) < 6:
                detalle.append((a["ruta"], n, a.get("documento")))
    if acuerdo or desacuerdo:
        avisos.append(f"nombre del archivo: {acuerdo}/{acuerdo + desacuerdo} de "
                      f"acuerdo con el lector"
                      + "".join(f"\n      {r}\n          el nombre dice {n}, el "
                                f"lector dijo {l}" for r, n, l in detalle))
    return problemas, avisos


def reparto(man, val):
    """Quién leyó qué, contra lo que la tabla habría ruteado."""
    leidos, por_tabla, pend, exc = {}, {}, 0, 0
    for a in man["archivos"]:
        m = a.get("modelo")
        if m:
            leidos[m] = leidos.get(m, 0) + 1
        else:
            pend += 1
        esp = val.modelo_de(a.get("documento"))
        por_tabla[esp] = por_tabla.get(esp, 0) + 1
        if a.get("excepcion"):
            exc += 1
    return leidos, por_tabla, pend, exc


def verificar(man, ruta_vieja):
    """Contra un manifiesto archivado: dónde cambió el documento de una página.

    Es la medición que paga el A/B. En un paquete de 946 páginas hubo 15
    archivos donde el extractor —que leyó el contenido— nombró otro documento
    que el clasificador, que había ojeado. Esto los cuenta por script, y mira lo
    que más duele y menos se ve: que `sin_clasificar` BAJE, que es el síntoma de
    haber forzado un archivo a la clave más parecida.
    """
    p = pathlib.Path(ruta_vieja)
    if not p.exists():
        return [f"no existe {p}"], []
    try:
        viejo = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        return [f"{p} no es JSON válido ({e})"], []
    antes = {a.get("ruta"): a.get("documento")
             for a in (viejo.get("archivos") or []) if a.get("ruta")}
    despues = {a["ruta"]: a.get("documento") for a in man["archivos"] if a.get("ruta")}
    comunes = set(antes) & set(despues)
    difieren = sorted((r, antes[r], despues[r]) for r in comunes
                      if antes[r] != despues[r])
    solo_antes = sorted(set(antes) - set(despues))
    solo_despues = sorted(set(despues) - set(antes))
    sc_antes = len(viejo.get("sin_clasificar") or [])
    sc_despues = len(man["sin_clasificar"])

    lineas = [f"  contra {p}:",
              f"    {len(comunes)} ruta(s) en los dos · {len(difieren)} con "
              f"documento distinto",
              f"    sin_clasificar: {sc_antes} antes · {sc_despues} ahora"
              + ("   <- BAJÓ: puede que se haya forzado algo a la clave más "
                 "parecida" if sc_despues < sc_antes else "")]
    for r, a, b in difieren[:20]:
        lineas.append(f"      {r}\n          antes {a}  ·  ahora {b}")
    if len(difieren) > 20:
        lineas.append(f"      y {len(difieren) - 20} más")
    if solo_antes:
        lineas.append(f"    {len(solo_antes)} ruta(s) que el viejo tenía y este no: "
                      + ", ".join(solo_antes[:4]))
    if solo_despues:
        lineas.append(f"    {len(solo_despues)} ruta(s) nueva(s): "
                      + ", ".join(solo_despues[:4]))
    return [], lineas


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--verificar", metavar="MANIFIESTO",
                    help="comparar contra un manifiesto archivado, y no escribir")
    args = ap.parse_args()

    raiz = pathlib.Path(args.paquete).resolve()
    db = raiz / "db"
    if not db.is_dir():
        sys.exit(f"No hay db/ en {raiz}")
    val = cargar_validador()
    print(f"{raiz.name}" + ("" if args.aplicar or args.verificar
                            else "   (simulación: pasá --aplicar)"))

    man, problemas, avisos = proyectar(raiz, val)
    if man is None:
        for x in problemas:
            print(f"  ✗ {x}")
        return 1

    p2, a2 = chequear(raiz, man, val)
    problemas += p2
    avisos += a2

    print(f"  {len(man['archivos'])} archivo(s) · "
          f"{len(man['sin_clasificar'])} sin clasificar · "
          f"{len(man['avisos'])} aviso(s) de los lectores")
    leidos, por_tabla, pend, exc = reparto(man, val)
    print("  leído por: "
          + (", ".join(f"{m} {n}" for m, n in sorted(leidos.items())) or "—")
          + (f" · {pend} sin leer todavía" if pend else "")
          + "   |   la tabla habría ruteado: "
          + ", ".join(f"{m} {n}" for m, n in sorted(por_tabla.items()))
          + f" · {exc} excepción(es) explicadas")

    for x in avisos:
        print(f"  · {x}")
    for x in problemas:
        print(f"  ✗ {x}")

    if args.verificar:
        pv, lineas = verificar(man, args.verificar)
        print()
        for x in lineas:
            print(x)
        for x in pv:
            print(f"  ✗ {x}")
        return 1 if (problemas or pv) else 0

    if problemas:
        print("\n  No se escribe el manifiesto con problemas sin resolver.")
        return 1
    if not args.aplicar:
        return 0

    destino = db / "manifiesto.json"
    destino.write_text(json_por_renglon(man), encoding="utf-8")
    pr, av, _ = val.validar(str(destino))
    if pr:
        print(f"\n  ✗ {destino.name} no valida:")
        for x in pr[:8]:
            print(f"      {x}")
        return 1
    print(f"\n  ✓ db/{destino.name}" + (f"  ({len(av)} aviso(s))" if av else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
