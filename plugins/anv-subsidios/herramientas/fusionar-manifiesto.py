#!/usr/bin/env python3
"""Junta los trozos que clasificaron los agentes y arma `db/manifiesto.json`.

Uso:  python analisis/fusionar-manifiesto.py "<paquete>"
      python analisis/fusionar-manifiesto.py "<paquete>" --aplicar

**Un clasificador no puede ver un paquete entero.** Medido: leer una página con
visión cuesta del orden de 3,4k tokens, así que las 285 páginas de COVIMA 90 son
unos 970k — cinco veces la ventana del modelo. Por eso se clasifica **por unidad**
—el cabezal y cada socio—, igual que se extrae, y cada agente escribe su trozo en
`db/manifiesto/<unidad>.json`. Este script los funde.

Un trozo tiene la misma forma que el manifiesto —`archivos`, `sin_clasificar`,
`avisos`— pero sólo con lo de su unidad. El andamiaje (`schema_version`,
`paquete`, `generado`) lo pone este script, por el mismo motivo que en
`fusionar-extraido.py`: pedírselo a cada agente es una forma barata de que
terminen discrepando.

El `md5` tampoco lo pone el agente: lo calcula este script, que tiene los archivos
a mano. Y acá se chequea lo único que un trozo no puede chequear solo:
**que ningún archivo del paquete quede sin clasificar y que ninguno aparezca dos
veces**, que es justo lo que se rompe al partir el trabajo.

Simula por defecto.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import pathlib
import re
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[1]
RUIDO = ("Thumbs.db",)


def ahora():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def cargar_validador():
    ruta = RAIZ / "diseno" / "validar.py"
    if not ruta.exists():
        ruta = pathlib.Path(__file__).resolve().parent / "validar.py"
    spec = importlib.util.spec_from_file_location("validar_mod", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def md5(p: pathlib.Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as f:
        for trozo in iter(lambda: f.read(1 << 20), b""):
            h.update(trozo)
    return h.hexdigest()


def hashes_de(raiz: pathlib.Path, rutas):
    """{ruta relativa: md5}, calculado acá.

    `paquete.json` sólo guarda los duplicados: los renders no se hashean porque
    su igualdad la hereda el PDF de origen. Pero el manifiesto es el primer lugar
    donde se pregunta «¿este archivo ya estaba en la ronda anterior?», y eso se
    responde por contenido. Calcularlo acá no le cuesta un token a nadie —es
    contenido de archivo, no lectura— y es el mismo criterio de
    `fusionar-extraido.py`.
    """
    out = {}
    for rel in rutas:
        f = raiz / rel
        if f.exists():
            out[rel] = md5(f)
    return out


# Qué documento implica el NOMBRE del archivo, cuando lo dice.
#
# No todos los paquetes nombran así: COVIANALPA y Covidusa traen
# `<Apellido>_<id>-0003.jpg`, que no dice nada. Pero COVIMA 90 llega con los PDF
# ya partidos y rotulados (`02_Historia_laboral_BPS`, `05_Facturas_UTE`), y
# entonces hay un chequeo gratis: si el nombre dice una cosa y el agente otra,
# alguien se equivocó y conviene mirar esa página.
#
# **No reemplaza al clasificador.** El nombre no dice si la página es manuscrita,
# y de eso depende el ruteo de modelo y la regla de corroboración del protocolo.
# Medido sobre los 26 archivos del cabezal y el socio 2 de COVIMA 90: 26 de 26
# de acuerdo.
POR_NOMBRE = [
    (re.compile(r"declaracion_jurada_f21|f21_declaracion", re.I), "f21"),
    (re.compile(r"dj_ingresos_informales|ingresos_informales", re.I),
     "declaracion_informales"),
    (re.compile(r"cedulas?_de_identidad|cedulas?_identidad", re.I), "cedulas"),
    (re.compile(r"negativo", re.I), "bps_negativo"),
    (re.compile(r"consulta_actividad", re.I), "bps_consulta_actividad"),
    (re.compile(r"historias?_laborales?_bps|historia_laboral", re.I), "bps_hln"),
    (re.compile(r"recibos?_(sueldo|jubilacion|bps)|asignacion_familiar", re.I), "recibos"),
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


# Lo que un clasificador puede legitimamente clasificar. El `.xlsx` no es un
# descuido: el Cuadro de Division de Cuotas TIENE que ser un xlsx de verdad
# —C16 observa si llega como PDF o escaneo— asi que es un documento, no ruido.
# Medido: el corpus tiene tres Cuadros en .xlsx, y con el filtro viejo —solo
# .jpg— el primer paquete de usuarios habria dicho que su Cuadro «no existe».
CLASIFICABLE = (".jpg", ".xlsx")


def es_original_con_renders(p: pathlib.Path):
    """Un PDF cuyas paginas ya estan renderizadas al lado: es el origen, no un
    documento.

    Vale aunque no viva en `PDFsORI/`: COVIDECO 1 lo deja suelto en `DOCS/` y un
    clasificador lo tomo por un Acta mas. Sin esto el extractor leeria el mismo
    documento dos veces, una por el PDF y otra por sus renders.
    """
    if p.suffix.lower() != ".pdf":
        return False
    return any(p.parent.glob(p.stem + "-[0-9][0-9][0-9][0-9].jpg"))


def docs_sin_paginas():
    """Las claves que el diccionario declara SIN papel en la carpeta.

    `bps` es un cuadro de control —que mayor de 18 presento que respaldo— y el
    papel vive en `bps_hln`, `bps_negativo` o `bps_consulta_actividad`; un recibo
    de pago del BPS es un ingreso y va en `recibos`. El diccionario lo dice en
    prosa desde COVIMA 90 y volvio a pasar en COVIDECO 1, en dos unidades a la
    vez: los dos extractores lo corrigieron a mano citando al diccionario. Si
    uno no lo hubiera hecho, su Liquidacion Presuntiva se perdia, porque `bps`
    no tiene donde poner una pagina.
    """
    import yaml
    doc = yaml.safe_load((RAIZ / "catalogo" / "documentos.yml")
                         .read_text(encoding="utf-8"))
    return {k for k, v in (doc.get("documentos") or {}).items()
            if v.get("sin_paginas")}


def json_por_renglon(doc, planos=("archivos", "sin_clasificar", "avisos")):
    """JSON legible: un registro por renglon en los arrays de registros chatos.

    `indent=2` pone cada clave de cada registro en su propio renglon, y el
    manifiesto de un paquete de 40 socios son 878 registros de 8 claves:
    **9.972 renglones para una tabla**. Un registro por renglon son ~966, con
    la misma informacion exacta, sin dejar de ser JSON valido ni diffeable.

    Importa porque estos archivos los lee una persona cuando algo salio mal, y
    diez mil renglones no se leen. Para los scripts da igual: todos usan
    `json.load`.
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


def renders_del_paquete(raiz: pathlib.Path):
    """Lo que de verdad hay en disco para clasificar, relativo a la raiz."""
    out = set()
    for p in raiz.rglob("*"):
        if p.is_dir() or p.suffix.lower() not in CLASIFICABLE:
            continue
        rel = p.relative_to(raiz).as_posix()
        if rel.startswith("db/") or "/PDFsORI/" in rel or p.name in RUIDO:
            continue
        # `<pagina>-limpio.jpg` es la MISMA pagina renderizada sin anotaciones,
        # para que el extractor compare y vea que se dibujo encima. No es una
        # pagina mas: contarla la dejaria eternamente «sin clasificar».
        if p.stem.endswith("-limpio"):
            continue
        out.add(rel)
    return out


def originales_del_paquete(raiz: pathlib.Path):
    """Los PDF que son origen de renders, relativos a la raiz."""
    out = set()
    for p in raiz.rglob("*.pdf"):
        rel = p.relative_to(raiz).as_posix()
        if rel.startswith("db/") or not es_original_con_renders(p):
            continue
        out.add(rel)
    return out


def fundir(trozos, nombre_paquete, md5s):
    """(manifiesto, choques). Un archivo lo clasifica una sola unidad."""
    man = {
        "schema_version": "1.0",
        "paquete": nombre_paquete,
        "generado": ahora(),
        "archivos": [],
        "sin_clasificar": [],
        "avisos": [],
    }
    de_quien, choques = {}, []
    modelos = set()
    for unidad, t in trozos:
        # Un trozo mal formado no puede voltear la fusion de los otros nueve.
        # Paso: un agente escribio la lista de archivos pelada, sin el objeto
        # que la envuelve. Y pasa tambien si se lee mientras se esta escribiendo.
        if isinstance(t, list):
            choques.append(f"{unidad}: el trozo es una lista pelada de "
                           f"{len(t)} elemento(s). Tiene que ser un objeto con "
                           f"`archivos`, `sin_clasificar` y `avisos`.")
            continue
        if not isinstance(t, dict) or not isinstance(t.get("archivos"), list):
            choques.append(f"{unidad}: el trozo no tiene una lista `archivos`. "
                           f"Claves: {sorted(t) if isinstance(t, dict) else type(t).__name__}")
            continue
        if t.get("modelo_usado"):
            modelos.add(t["modelo_usado"])
        for a in (t.get("archivos") or []):
            ruta = (a.get("ruta") or "").replace("\\", "/")
            a["ruta"] = ruta
            if ruta in de_quien:
                choques.append(f"{ruta}: lo clasificaron {de_quien[ruta]} y {unidad}")
                continue
            de_quien[ruta] = unidad
            if md5s.get(ruta) and not a.get("md5"):
                a["md5"] = md5s[ruta]
            man["archivos"].append(a)
        for x in (t.get("sin_clasificar") or []):
            x["ruta"] = (x.get("ruta") or "").replace("\\", "/")
            if md5s.get(x["ruta"]) and not x.get("md5"):
                x["md5"] = md5s[x["ruta"]]
            man["sin_clasificar"].append(x)
        man["avisos"].extend(t.get("avisos") or [])
    if len(modelos) == 1:
        man["modelo_usado"] = modelos.pop()
    man["archivos"].sort(key=lambda a: a["ruta"])
    return man, choques


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("--aplicar", action="store_true")
    args = ap.parse_args()

    raiz = pathlib.Path(args.paquete).resolve()
    db = raiz / "db"
    trozos_dir = db / "manifiesto"
    if not trozos_dir.is_dir():
        sys.exit(f"No hay {trozos_dir.relative_to(raiz).as_posix()}/: "
                 f"todavía no clasificó nadie")
    print(f"{raiz.name}" + ("" if args.aplicar else "   (simulación: pasá --aplicar)"))

    trozos = [(p.stem, json.loads(p.read_text(encoding="utf-8")))
              for p in sorted(trozos_dir.glob("*.json"))]
    if not trozos:
        sys.exit(f"No hay trozos en {trozos_dir}")

    # La forma se chequea UNA vez, antes de nada: un trozo mal formado no puede
    # voltear la fusion de los otros nueve, y hay que poder decir cual es.
    malos = [u for u, t in trozos
             if not isinstance(t, dict) or not isinstance(t.get("archivos"), list)]
    en_disco = renders_del_paquete(raiz)
    man, choques = fundir(trozos, raiz.name, hashes_de(raiz, en_disco))
    for unidad, t in trozos:
        if unidad in malos:
            forma = (f"objeto sin `archivos` (claves: {', '.join(sorted(t))})"
                     if isinstance(t, dict)
                     else f"{type(t).__name__} de {len(t)} elemento(s)")
            print(f"    {unidad}: ✗ MAL FORMADO — es un {forma}. "
                  f"Tiene que ser un objeto con `archivos`, `sin_clasificar` y "
                  f"`avisos`. Hay que volver a correr el clasificador de esa unidad.")
            continue
        print(f"    {unidad}: {len(t.get('archivos') or [])} archivo(s), "
              f"{len(t.get('sin_clasificar') or [])} sin clasificar, "
              f"{len(t.get('avisos') or [])} aviso(s)")

    if choques:
        print(f"\n  ✗ {len(choques)} archivo(s) clasificados por DOS unidades:")
        for c in choques[:8]:
            print(f"      {c}")
        return 1

    # Lo que un trozo no puede ver solo: qué páginas del paquete quedaron
    # afuera. Partir el trabajo es justo lo que abre este agujero.
    clasificados = {a["ruta"] for a in man["archivos"]} \
        | {x["ruta"] for x in man["sin_clasificar"]}
    faltan = sorted(en_disco - clasificados)
    sobran = sorted(clasificados - en_disco)

    print(f"\n  {len(man['archivos'])} archivo(s) clasificados · "
          f"{len(man['sin_clasificar'])} sin clasificar · "
          f"{len(man['avisos'])} aviso(s)")
    reparto = {}
    for a in man["archivos"]:
        reparto[a.get("modelo") or "(sin modelo)"] = \
            reparto.get(a.get("modelo") or "(sin modelo)", 0) + 1
    print(f"  reparto de modelos: "
          + " · ".join(f"{k} {v}" for k, v in sorted(reparto.items())))

    fallos = 0
    if faltan:
        fallos += 1
        print(f"\n  ✗ {len(faltan)} página(s) del paquete que NADIE clasificó:")
        for x in faltan[:10]:
            print(f"      {x}")
        print("      Falta correr el clasificador sobre esa unidad.")
    sin_pag = docs_sin_paginas()
    mal_ruteados = [a for a in man["archivos"] if a.get("documento") in sin_pag]
    if mal_ruteados:
        fallos += 1
        print("\n  \u2717 " + str(len(mal_ruteados)) + " archivo(s) clasificado(s) "
              "con una clave que el diccionario declara SIN p\u00e1ginas. El papel va "
              "en otra clave y ah\u00ed el dato se pierde:")
        for a in mal_ruteados[:10]:
            print("      " + a["ruta"] + "  ->  " + str(a.get("documento")))
        print("      Hay que reclasificar esa unidad.")

    if sobran:
        # «No existe» y «es el PDF del que salieron esas paginas» son dos
        # problemas distintos. El segundo lo decide un script —el PDF tiene sus
        # renders al lado, se ve sin abrir nada— asi que se descarta solo y se
        # avisa. Parar la cadena para que alguien borre a mano un renglon que
        # el disco ya desmiente seria pedirle a un agente lo que sabe un `glob`.
        originales = originales_del_paquete(raiz)
        pdf_origen = [x for x in sobran if x in originales]
        inexistentes = [x for x in sobran if x not in originales]
        if pdf_origen:
            man["archivos"] = [a for a in man["archivos"]
                               if a["ruta"] not in set(pdf_origen)]
            print("\n  \u26a0 " + str(len(pdf_origen)) + " PDF original(es) "
                  "clasificado(s) como documento, descartado(s) \u2014 sus "
                  "paginas ya estan clasificadas al lado, y el extractor habria "
                  "leido el mismo documento dos veces:")
            for x in pdf_origen[:10]:
                print("      " + x)
        if inexistentes:
            fallos += 1
            print("\n  \u2717 " + str(len(inexistentes)) + " ruta(s) "
                  "clasificadas que no existen en disco:")
            for x in inexistentes[:10]:
                print("      " + x)

    # Páginas idénticas byte a byte. `preparar-paquete.py` no las ve: hashea los
    # PDF y no los renders, porque la igualdad de un render «la hereda el PDF de
    # origen» — y eso falla cuando DOS páginas del MISMO PDF salen iguales. Acá
    # los hash de los renders ya están calculados, así que el cruce es gratis.
    # Lo encontró un extractor en las facturas de ANTEL del socio 31: la hoja de
    # detalle de setiembre faltaba y en su lugar venía repetida la de agosto.
    por_hash = {}
    for a in man["archivos"]:
        if a.get("md5"):
            por_hash.setdefault(a["md5"], []).append(a["ruta"])
    repetidos = {h: r for h, r in por_hash.items() if len(r) > 1}
    if repetidos:
        n = sum(len(r) - 1 for r in repetidos.values())
        print()
        print(f"  {n} página(s) repetida(s) byte a byte, en {len(repetidos)} grupo(s) "
              f"—puede faltar la que debería estar en su lugar—:")
        for r in list(repetidos.values())[:6]:
            print(f"      {' = '.join(r)}")

    # Un archivo cuyo NOMBRE dice que es un documento exigido y que nadie
    # clasifico. El chequeo de abajo solo compara los archivos clasificados, asi
    # que este caso no lo miraba nadie.
    #
    # Va como AVISO y no como falla porque el clasificador puede tener razon, y
    # las dos posibilidades importan:
    #
    #   - En un paquete, 19 paginas se llamaban `cuadro_de_division_de_cuotas` y
    #     el clasificador anoto «se llama asi pero NO lo es: es otra impresion
    #     del padron de GAPEV». Tenia razon — y para una cooperativa de usuarios
    #     eso significa que el Cuadro NO llego y llego otra cosa, que es una
    #     observacion de C16, no un error de clasificacion.
    #   - En otro, un `F20_covigrecar_122.pdf` quedo afuera con el motivo
    #     «documento_de_cooperativa_en_carpeta_de_socio». Ahi el clasificador se
    #     equivoco contra su propio contrato: el nivel lo decide que documento
    #     ES, no en que carpeta esta. Un F20 obligatorio se perdio por estar mal
    #     ubicado.
    #
    # El `motivo` que escribio el clasificador es lo que distingue un caso del
    # otro, asi que se imprime.
    nombrados_sin_clasificar = []
    for x in man.get("sin_clasificar") or []:
        ruta = x.get("ruta") if isinstance(x, dict) else x
        if not ruta:
            continue
        doc = documento_por_nombre(ruta)
        if doc:
            nombrados_sin_clasificar.append(
                (ruta, doc, (x.get("motivo") or "").strip()
                 if isinstance(x, dict) else ""))
    if nombrados_sin_clasificar:
        print()
        print(f"  \u26a0 {len(nombrados_sin_clasificar)} archivo(s) SIN CLASIFICAR "
              f"cuyo nombre dice que son un documento declarado:")
        vistos = set()
        for ruta, doc, motivo in nombrados_sin_clasificar:
            clave = (doc, motivo[:40])
            if clave in vistos:
                continue
            vistos.add(clave)
            print(f"      {ruta}")
            print(f"          el nombre dice `{doc}`")
            print(f"          el clasificador: {motivo[:120] or '(sin motivo anotado)'}")
        if len(nombrados_sin_clasificar) > len(vistos):
            print(f"      (+{len(nombrados_sin_clasificar) - len(vistos)} m\u00e1s del mismo caso)")
        print("      O el clasificador se equivoc\u00f3 \u2014y hay que reclasificar\u2014, o la "
              "cooperativa mand\u00f3")
        print("      otro documento con ese nombre, que es una observaci\u00f3n. El "
              "motivo lo distingue.")

    discrepan = [(a["ruta"], documento_por_nombre(a["ruta"]), a["documento"])
                 for a in man["archivos"]
                 if documento_por_nombre(a["ruta"])
                 and documento_por_nombre(a["ruta"]) != a["documento"]]
    nombrados = sum(1 for a in man["archivos"] if documento_por_nombre(a["ruta"]))
    if nombrados:
        print(f"  nombre del archivo: {nombrados - len(discrepan)}/{nombrados} "
              f"de acuerdo con el clasificador")
    if discrepan:
        print()
        print(f"  ADVERTENCIA: {len(discrepan)} archivo(s) donde el nombre y el agente no "
              f"coinciden —hay que mirar la página—:")
        for ruta, n, a in discrepan[:10]:
            print(f"      {ruta}")
            print(f"          el nombre dice {n}, el agente dijo {a}")

    if not args.aplicar:
        return 1 if fallos else 0

    destino = db / "manifiesto.json"
    destino.write_text(json_por_renglon(man), encoding="utf-8")

    # Y reescribir los trozos en el mismo formato. Los escribe un agente, que no
    # tiene por que acordarse de como formatear: el que sabe es este script, que
    # acaba de leerlos. Un trozo de 29 archivos pasa de ~250 renglones a ~40, y
    # el contenido es el mismo —`json.load` no distingue—.
    reescritos = 0
    for unidad, t in trozos:
        if unidad in malos or not isinstance(t, dict):
            continue
        f = trozos_dir / f"{unidad}.json"
        try:
            nuevo_texto = json_por_renglon(t)
            if f.read_text(encoding="utf-8") != nuevo_texto:
                f.write_text(nuevo_texto, encoding="utf-8")
                reescritos += 1
        except OSError:
            continue
    if reescritos:
        print(f"  {reescritos} trozo(s) reescritos con un registro por renglón")
    val = cargar_validador()
    problemas, avisos, _ = val.validar(str(destino))
    if problemas:
        print(f"\n  ✗ {destino.name} no valida:")
        for x in problemas[:6]:
            print(f"      {x}")
        return 1
    print(f"\n  ✓ {destino.relative_to(raiz).as_posix()}"
          + (f"  ({len(avisos)} aviso(s) del validador)" if avisos else ""))
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
