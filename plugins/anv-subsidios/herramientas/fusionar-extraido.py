#!/usr/bin/env python3
"""Junta lo que extrajeron los agentes de una unidad y arma la ficha.

Uso:  python analisis/fusionar-extraido.py "<paquete>"
      python analisis/fusionar-extraido.py "<paquete>" --aplicar
      python analisis/fusionar-extraido.py "<paquete>" --unidad socio-2 --aplicar
      python analisis/fusionar-extraido.py "<paquete>" --rellenar-hash --aplicar

Un socio se extrae con **un agente por grupo de modelo** —el F21 manuscrito en
Opus, los otros seis documentos en Sonnet—, así que lo que llega son dos o tres
fragmentos que hay que fundir. Cada uno escribe
`db/extraido/<unidad>/<modelo>.json` con la forma `{documentos, archivos_sin_ubicar}`.

**El agente escribe un fragmento, no una ficha.** Todo el andamiaje lo pone este
script, y por buenas razones:

  - `schema_version`, `tipo`, `identificacion` salen de `db/paquete.json`: son
    los mismos para todo el paquete y pedírselos a cada agente es una forma
    barata de que terminen discrepando.
  - `hash` es **contenido de archivo, no lectura**: calcularlo acá no le agrega
    un byte de contexto al agente. Hoy la cobertura es del 51% y bajando
    —P14 100%, P12 2,9%— y el flujo de reenvío depende de eso.
  - `version_actual` lo exige `validar.py` aunque el esquema no lo pida, y es
    `max(v)`: no hay nada que decidir.
  - `controles` arranca `{}`. Los llena el evaluador, que es la etapa siguiente.

`--rellenar-hash` corre sólo esa parte sobre las fichas que ya existen: sube la
cobertura sin reprocesar ni releer nada.

**Refundir no pisa lo de la analista.** Si la ficha ya existe, se conservan los
datos que ella corrigió (`origen: "analista"`), los `campos_analista` con algo
suyo, los controles que ella decidió, sus observaciones libres, el `anulado`,
la bitácora y la fecha de `generado`. Lo
del evaluador se descarta —se apoyaba en la lectura vieja— y por eso una ficha
evaluada pide `--forzar`, y después hay que evaluarla de nuevo. Qué lectura quedó
en la ficha se anota, por su huella, en `db/evaluado/<unidad>/fundido.json`.

Si un dato corregido no tiene dónde quedar porque la relectura no trae su
documento o su versión, la unidad no se escribe.

Simula por defecto.
"""
import argparse
import datetime
import hashlib
import json
import pathlib
import sys

from comun import (
    anotar_fundido,
    campo_con_trabajo,
    cargar_herramienta,
    con_lo_del_catalogo,
    ficha_evaluada,
    huella,
    huella_lectura,
    lo_decidio_la_analista,
    marcas_de_la_ficha,
    version_vigente,
)

RAIZ = pathlib.Path(__file__).resolve().parents[1]
# Lo que el esquema admite en `identificacion`. `paquete.json` trae alguna clave
# mas (`fecha_solicitud_confirmada`) que ahi no va: `claves_desconocidas()` la
# marcaria como problema.
IDENT_OK = ("cooperativa", "departamento", "regimen", "mes_carga",
            "socio", "vivienda", "primera_vez", "fecha_solicitud")


def ahora():
    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def md5(p: pathlib.Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as f:
        for trozo in iter(lambda: f.read(1 << 20), b""):
            h.update(trozo)
    return h.hexdigest()


def cargar_validador():
    return cargar_herramienta("validar")


def archivos_de(ficha):
    """Cada dict de `archivos[]` de la ficha, para recorrerlos y tocarlos."""
    for doc in (ficha.get("documentos") or {}).values():
        for v in doc.get("versiones", []):
            for a in (v.get("archivos") or []):
                if isinstance(a, dict):
                    yield a


def poner_hash(ficha, raiz: pathlib.Path):
    """(puestos, ya_tenian, no_existen). Sólo agrega; nunca pisa uno escrito."""
    puestos = tenian = faltan = 0
    for a in archivos_de(ficha):
        if a.get("hash"):
            tenian += 1
            continue
        ruta = a.get("ruta")
        p = raiz / ruta if ruta else None
        if not p or not p.exists():
            faltan += 1
            continue
        a["hash"] = md5(p)
        puestos += 1
    return puestos, tenian, faltan


def poner_version_actual(ficha):
    n = 0
    for doc in (ficha.get("documentos") or {}).values():
        vs = [v.get("v") for v in doc.get("versiones", []) if isinstance(v.get("v"), int)]
        if vs and doc.get("version_actual") != max(vs):
            doc["version_actual"] = max(vs)
            n += 1
    return n


def ronda_de(raiz: pathlib.Path, unidad: str):
    """2 si la carpeta de la unidad tiene `Obs/`. Lo dice el disco."""
    if unidad == "cooperativa":
        return 2 if list(raiz.glob("*/Obs")) else 1
    num = unidad.split("-", 1)[1]
    for d in raiz.iterdir():
        if d.is_dir() and d.name.lstrip("0") == num.lstrip("0") and (d / "Obs").is_dir():
            return 2
    return 1


def andamiaje(unidad, paquete, raiz):
    """La ficha vacía, con todo lo que no es extracción."""
    ident = {k: v for k, v in (paquete.get("identificacion") or {}).items()
             if k in IDENT_OK and v is not None}
    if unidad != "cooperativa":
        ident["socio"] = int(unidad.split("-", 1)[1])
    else:
        # Entrada de C15, que cruza los socios del Acta, los del F20 y los que
        # de verdad mandaron recaudos. Sale del inventario de carpetas, no de
        # las fichas: en el flujo acotado a `--unidad cooperativa` todavia no
        # hay ninguna ficha de socio, y una lista vacia ahi diria «miré y no
        # mandó nadie», que es lo contrario de lo que pasa.
        socios = ((paquete.get("inventario") or {}).get("socios")) or None
        if socios:
            ident["socios_con_documentacion"] = sorted(socios)
    return {
        "schema_version": version_vigente(),
        "tipo": "cooperativa" if unidad == "cooperativa" else "socio",
        "generado": ahora(),
        "actualizado": ahora(),
        "identificacion": ident,
        "estado": {"resultado": "en_analisis", "ronda": ronda_de(raiz, unidad)},
        "documentos": {},
        "controles": {},
        "bitacora": [{"fecha": ahora(), "evento": "analisis_inicial", "por": "automatico"}],
    }


def fundir(unidad, fragmentos, paquete, raiz):
    """(ficha, choques). Un documento lo escribe un solo fragmento.

    Lo que un fragmento trae y a la ficha NO pasa, dicho para que no se lea como
    un descuido —es la clase de cosa que se pierde en silencio—:

    - `diferidos` y `modelo_usado` son estado de PROCESO, no de la ficha, y una
      unidad tiene dos fragmentos con `modelo_usado` distinto. Los leen de los
      fragmentos quien los necesita: `estado-paquete.py` para saber si falta la
      pasada cara, y `derivar-manifiesto.py` para saber quien leyo cada archivo.
    - `sin_clasificar` y `avisos` van al `db/manifiesto.json` que deriva
      `derivar-manifiesto.py`, que es de donde los lee `informe-paquete.py`.
      Duplicarlos en la ficha seria tener dos verdades sobre lo mismo.

    Si algun dia la ficha tiene que valerse sin los fragmentos, esto es lo que
    hay que mudar — y entonces hay que mudarlo, no agregarlo: el que lo lea tiene
    que seguir encontrandolo en un solo lugar.
    """
    ficha = andamiaje(unidad, paquete, raiz)
    de_quien = {}
    choques = []
    for nombre, frag in fragmentos:
        for tipo, doc in (frag.get("documentos") or {}).items():
            if tipo in de_quien:
                choques.append(f"{tipo}: lo escribieron {de_quien[tipo]} y {nombre}")
                continue
            de_quien[tipo] = nombre
            ficha["documentos"][tipo] = doc
        sueltos = frag.get("archivos_sin_ubicar") or []
        if sueltos:
            ficha.setdefault("archivos_sin_ubicar", []).extend(sueltos)
    return ficha, choques


def papeles(version: dict) -> dict[str, str | None]:
    """{ruta: hash} de las páginas de una versión."""
    return {a["ruta"]: a.get("hash") for a in (version.get("archivos") or [])
            if isinstance(a, dict) and a.get("ruta")}


def mismo_contenido(antes: str | None, ahora: str | None) -> bool:
    """Si dos hash dicen lo mismo; sin uno de los dos no hay con qué decir que no."""
    return not (antes and ahora) or antes == ahora


def destino_del_dato(previa: dict, dato: dict, nuevas: list[dict]) -> tuple[dict | None, str | None]:
    """(la versión de la relectura donde va un dato corregido, None), o (None, por qué no tiene lugar).

    Un dato corregido vale por el PAPEL de donde salió, no por el número de
    versión: si la relectura encuentra un F21 anterior, lo que era la v1 pasa
    a ser la v2, y emparejar por número pegaba la corrección en otro papel.

      - con `evidencia.archivo`: va a la versión nueva que trae ese papel —la
        del mismo número si lo trae—; si ninguna lo trae, o el papel cambió de
        contenido (otro hash con el mismo nombre), no tiene lugar;
      - sin evidencia: va a la versión del mismo número sólo si trae los mismos
        papeles. Si cambiaron no hay cómo saber a cuál se refería.

    Una versión vieja que no anotaba sus páginas no tiene con qué compararse,
    y se empareja por número como antes.
    """
    misma = next((v for v in nuevas if v.get("v") == previa.get("v")), None)
    antes = papeles(previa)
    ev = (dato.get("evidencia") or {}).get("archivo")
    if ev:
        con_el_papel = [v for v in nuevas if ev in papeles(v)]
        if not con_el_papel:
            return None, f"la relectura no trae el papel de donde sale ({ev})"
        destino = next((v for v in con_el_papel if v is misma), None)
        if destino is None and len(con_el_papel) > 1:
            return None, f"el papel de donde sale ({ev}) está en más de una versión de la relectura"
        destino = destino or con_el_papel[0]
        if not mismo_contenido(antes.get(ev), papeles(destino).get(ev)):
            return None, f"el papel de donde sale ({ev}) cambió: tiene otro contenido"
        return destino, None
    if misma is None:
        return None, f"la relectura no trae la v{previa.get('v')}"
    ahora = papeles(misma)
    if antes and (set(antes) != set(ahora)
                  or not all(mismo_contenido(antes[r], ahora[r]) for r in antes)):
        return None, f"los papeles de la v{previa.get('v')} cambiaron y el dato no dice de cuál salió"
    return misma, None


def conservar_lo_de_la_analista(previa: dict, ficha: dict,
                                catalogo: dict | None = None) -> tuple[list[str], list[str]]:
    """Pasa a `ficha` lo que la analista hizo sobre `previa`: (conservado, sin_lugar).

    Con `catalogo`, los controles que ella decidió llevan el `efecto` y el
    `decide` de hoy: son del catálogo, no suyos.

    `sin_lugar` son los datos que ella corrigió y que la ficha nueva no tiene
    dónde poner —ver `destino_del_dato`—, cada uno como `{documento, v, campo,
    dato, motivo, archivos}`. Con alguno ahí la ficha nueva no se escribe,
    salvo con `--apartar`: perderlos en silencio es lo que esto existe para
    evitar.
    """
    conservado, sin_lugar = [], []
    for tipo, doc in sorted((previa.get("documentos") or {}).items()):
        nuevas = (ficha["documentos"].get(tipo) or {}).get("versiones") or []
        for ver in (doc or {}).get("versiones") or []:
            corregidos = {c: d for c, d in (ver.get("datos") or {}).items()
                          if isinstance(d, dict) and d.get("origen") == "analista"}
            for campo, dato in sorted(corregidos.items()):
                destino, motivo = destino_del_dato(ver, dato, nuevas)
                if destino is None:
                    sin_lugar.append({"documento": tipo, "v": ver.get("v"), "campo": campo,
                                      "dato": dato, "motivo": motivo,
                                      "archivos": ver.get("archivos") or []})
                    continue
                destino.setdefault("datos", {})[campo] = dato
                donde = (f"v{ver.get('v')}" if destino.get("v") == ver.get("v")
                         else f"de la v{ver.get('v')} a la v{destino.get('v')}, con su papel")
                conservado.append(f"dato {tipo}.{campo} ({donde})")

    campos = previa.get("campos_analista") or {}
    for cid, campo in sorted(campos.items()):
        if campo_con_trabajo(campo):
            ficha.setdefault("campos_analista", {})[cid] = campo
            conservado.append(f"campo {cid}")
    for cid, ctrl in sorted((previa.get("controles") or {}).items()):
        if lo_decidio_la_analista(ctrl, campos.get(cid)):
            ficha["controles"][cid] = con_lo_del_catalogo(ctrl, (catalogo or {}).get(cid))
            conservado.append(f"control {cid}")

    # Lo de la ficha entera: lo que escribió en «observaciones libres» —con su
    # `enviada`, si ya salió— y el anulado. Antes se perdían al refundir, con o
    # sin `--forzar`, y un `anulado` volvía a `en_analisis`.
    marcas = marcas_de_la_ficha(previa)
    if marcas.get("observaciones_libres"):
        ficha["observaciones_libres"] = marcas["observaciones_libres"]
        conservado.append(f"{len(marcas['observaciones_libres'])} observación(es) libre(s)")
    if marcas.get("resultado"):
        ficha.setdefault("estado", {})["resultado"] = marcas["resultado"]
        conservado.append(f"el resultado «{marcas['resultado']}»")

    if previa.get("bitacora"):
        ficha["bitacora"] = previa["bitacora"]
    if previa.get("generado"):
        ficha["generado"] = previa["generado"]
    return conservado, sin_lugar


def escribir(p: pathlib.Path, ficha):
    p.write_bytes((json.dumps(ficha, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def leer_fragmentos(carpeta: pathlib.Path) -> tuple[list[tuple[str, dict]], list[str]]:
    """([(nombre, fragmento)], [los que no se pueden fundir y por qué]) de una unidad."""
    frags, malos = [], []
    for p_f in sorted(carpeta.glob("*.json")):
        try:
            cont = json.loads(p_f.read_text(encoding="utf-8"))
        except ValueError as e:
            malos.append(f"{p_f.name}: no es JSON válido ({e})")
            continue
        # Un fragmento mal formado no puede voltear la fusión de los otros
        # nueve. Pasó: un agente escribió la lista de documentos pelada, sin
        # el objeto que la envuelve, y el fusionador se caía con
        # AttributeError en vez de decir qué unidad había que rehacer.
        if not isinstance(cont, dict) or not isinstance(cont.get("documentos"), dict):
            forma = type(cont).__name__ if not isinstance(cont, dict) else "objeto sin `documentos`"
            malos.append(f"{p_f.name}: MAL FORMADO — es un {forma}. "
                         f"Hay que volver a leer esa unidad.")
            continue
        frags.append((p_f.stem, cont))
    return frags, malos


def sobre_la_previa(previo: dict, ficha: dict, val) -> tuple[list[str], list[dict]]:
    """Pasa a la ficha nueva lo que no sale de los fragmentos: (conservado, sin_lugar)."""
    # Lo que carga un SCRIPT y no un lector —hoy `gapev`, que declara
    # `lee: script`— no viene en ningún fragmento, así que fundir desde
    # los fragmentos lo borraba: cada relectura de una unidad dejaba la
    # ficha sin padrón, en silencio, y los ocho controles que se
    # resuelven contra él sin dato. Pasó al releer el socio 5 de
    # P11. Se conserva lo que estaba.
    for tipo, doc in (previo.get("documentos") or {}).items():
        if ((val.DOCUMENTOS.get(tipo) or {}).get("lee") == "script"
                and tipo not in ficha["documentos"]):
            ficha["documentos"][tipo] = doc
    return conservar_lo_de_la_analista(previo, ficha, val.CATALOGO)


def sin_lugar_al_refundir(raiz: pathlib.Path, unidad: str) -> list[dict]:
    """Lo corregido que refundir `unidad` dejaría sin lugar; [] si nada, o si no se puede refundir.

    Lo pregunta `estado-paquete.py` antes de mandar a refundir, para decir
    `--apartar` cuando hace falta: si no, recomendaba un paso que este script
    rechaza, y lo volvía a recomendar.
    """
    db = pathlib.Path(raiz) / "db"
    destino = db / f"{unidad}.json"
    frags, malos = leer_fragmentos(db / "extraido" / unidad)
    if malos or not frags or not destino.exists():
        return []
    try:
        previo = json.loads(destino.read_text(encoding="utf-8"))
        paquete = json.loads((db / "paquete.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    ficha, choques = fundir(unidad, frags, paquete, raiz)
    if choques:
        return []
    poner_hash(ficha, raiz)
    return sobre_la_previa(previo, ficha, cargar_validador())[1]


SIN_LUGAR = "sin-lugar"


def apartar(db: pathlib.Path, unidad: str, sin_lugar: list[dict]) -> pathlib.Path:
    """Guarda en `db/sin-lugar/<unidad>.json` lo corregido que la relectura dejó sin lugar.

    Es la salida para que una relectura así no bloquee la unidad para siempre,
    y es explícita —`--apartar`— porque el dato sale de la ficha. Va a un
    archivo al lado y no adentro de la ficha porque el esquema no tiene un
    lugar que diga esto: `archivos_sin_ubicar` es de S01 —páginas cuyo dueño no
    se sabe— y pide ruta y socio; `bitacora` registra eventos, sin valores;
    `observaciones_libres` es lo que se le manda a la cooperativa; `avisos`
    tiene un vocabulario cerrado. Meterlo en cualquiera es cambiarle el
    significado o agregarle un campo, y eso es un cambio de esquema.

    Nadie lo levanta como ficha —no está en `db/*.json`— y `estado-paquete.py`
    no da el paquete por completo mientras la analista no vuelva a cargar cada
    dato. Apartar dos veces lo mismo no lo duplica.
    """
    p = db / SIN_LUGAR / f"{unidad}.json"
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    datos = [x for x in ((doc if isinstance(doc, dict) else {}).get("datos") or []) if isinstance(x, dict)]
    ya = {(x.get("documento"), x.get("v"), x.get("campo"), huella(x.get("dato"))) for x in datos}
    for x in sin_lugar:
        clave = (x["documento"], x["v"], x["campo"], huella(x["dato"]))
        if clave not in ya:
            datos.append(dict(x, apartado=ahora()))
            ya.add(clave)
    p.parent.mkdir(parents=True, exist_ok=True)
    escribir(p, {
        "unidad": unidad,
        "que_es": ("Datos que corrigió la analista y que una relectura dejó sin lugar en la "
                   "ficha: el documento, la versión o el papel de donde salían ya no están. "
                   "Hay que volver a cargarlos en el visor, donde correspondan; mientras "
                   "tanto estado-paquete.py no da el paquete por completo."),
        "datos": datos,
    })
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--unidad", help="sólo esta: cooperativa, socio-43…")
    ap.add_argument("--forzar", action="store_true",
                    help="pisar una ficha que ya tiene controles evaluados")
    ap.add_argument("--apartar", action="store_true",
                    help="si la relectura deja sin lugar un dato que corrigió la analista, "
                         "guardarlo en db/sin-lugar/<unidad>.json y escribir la ficha igual")
    ap.add_argument("--rellenar-hash", action="store_true",
                    help="sólo pone los hash que falten en las fichas que ya existen")
    args = ap.parse_args()

    raiz = pathlib.Path(args.paquete).resolve()
    db = raiz / "db"
    if not db.is_dir():
        sys.exit(f"No hay db/ en {raiz}")
    print(f"{raiz.name}" + ("" if args.aplicar else "   (simulación: pasá --aplicar)"))

    if args.rellenar_hash:
        tot = tenian_t = faltan_t = 0
        for f in sorted(db.glob("*.json")):
            if f.name in ("paquete.json", "manifiesto.json"):
                continue
            ficha = json.loads(f.read_text(encoding="utf-8"))
            puestos, tenian, faltan = poner_hash(ficha, raiz)
            tot += puestos
            tenian_t += tenian
            faltan_t += faltan
            if puestos:
                print(f"    {f.name}: +{puestos} hash"
                      + (f", {faltan} archivo(s) que ya no están" if faltan else ""))
                if args.aplicar:
                    escribir(f, ficha)
        print(f"\n  {tot} hash puestos · {tenian_t} ya lo tenían · "
              f"{faltan_t} sin archivo en disco")
        return 0

    ext = db / "extraido"
    if not ext.is_dir():
        sys.exit(f"No hay {ext.relative_to(raiz).as_posix()}: todavía no extrajo nadie")

    val = cargar_validador()
    paquete = json.loads((db / "paquete.json").read_text(encoding="utf-8")) \
        if (db / "paquete.json").exists() else {}
    unidades = [d for d in sorted(ext.iterdir()) if d.is_dir()]
    if args.unidad:
        unidades = [d for d in unidades if d.name == args.unidad]
        if not unidades:
            sys.exit(f"No hay db/extraido/{args.unidad}/")

    fallos = 0
    for d in unidades:
        frags, malos = leer_fragmentos(d)
        if malos:
            print(f"    {d.name}: fragmento(s) que no se pueden fundir")
            for m in malos:
                print(f"        {m}")
            fallos += 1
            continue
        if not frags:
            continue
        ficha, choques = fundir(d.name, frags, paquete, raiz)
        if choques:
            print(f"    {d.name}: DOS GRUPOS escribieron el mismo documento")
            for c in choques:
                print(f"        {c}")
            print("        Se difiere el DOCUMENTO, no la página: si una página de")
            print("        un tipo se difiere, el tipo entero se difiere. Dos")
            print("        fragmentos no pueden escribir el mismo documento.")
            fallos += 1
            continue
        puestos, _tenian, faltan = poner_hash(ficha, raiz)
        poner_version_actual(ficha)
        destino = db / f"{d.name}.json"

        # Una ficha ya evaluada tiene horas de trabajo adentro: los controles
        # resueltos, lo que cargo la analista, los veredictos a mano. Lo del
        # evaluador se regenera desde `db/evaluado/`; lo de la analista no, y
        # se conserva siempre (ver `conservar_lo_de_la_analista`).
        conservado: list[str] = []
        aparte: list[dict] = []
        previo = None
        if destino.exists():
            try:
                previo = json.loads(destino.read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:
                print(f"    {d.name}: la ficha que ya está no se puede leer ({e}). No se pisa.")
                fallos += 1
                continue
        if previo is not None:
            if ficha_evaluada(previo) and not args.forzar:
                print(f"    {d.name}: YA ESTÁ EVALUADA "
                      f"({len(previo['controles'])} controles resueltos). No se pisa.")
                print("        Si de verdad querés rehacerla, pasá --forzar: se descarta lo")
                print("        del evaluador y se conserva lo que tocó la analista.")
                fallos += 1
                continue
            conservado, sin_lugar = sobre_la_previa(previo, ficha, val)
            if sin_lugar:
                print(f"    {d.name}: la relectura no trae dónde poner {len(sin_lugar)} "
                      f"dato(s) que corrigió la analista:")
                for x in sin_lugar:
                    print(f"        {x['documento']} v{x['v']} · {x['campo']} — {x['motivo']}")
                if not args.apartar:
                    print("        No se pisa. Si la relectura está bien, --apartar los guarda en")
                    print(f"        db/{SIN_LUGAR}/{d.name}.json y escribe la ficha; estado-paquete.py")
                    print("        los sigue mostrando hasta que la analista los vuelva a cargar.")
                    fallos += 1
                    continue
                aparte = sin_lugar
        print(f"    {d.name}: {len(frags)} fragmento(s) "
              f"({', '.join(n for n, _ in frags)}) · "
              f"{len(ficha['documentos'])} documento(s) · +{puestos} hash"
              + (f" · {faltan} archivo(s) que no existen" if faltan else ""))
        if conservado:
            print(f"        se conserva lo de la analista: {', '.join(conservado)}")
        if not args.aplicar:
            continue
        escribir(destino, ficha)
        if aparte:
            print(f"        apartado(s) en {apartar(db, d.name, aparte).relative_to(raiz).as_posix()}")
        # Qué lectura quedó en la ficha, y que ya no tiene juicio fundido: lo
        # del evaluador se descartó. Con esto `estado-paquete.py` sabe por
        # contenido si falta fundir, y `fusionar-evaluado.py` no funde sobre
        # esta lectura un juicio hecho sobre otra.
        anotar_fundido(db, d.name, lectura=huella_lectura(db, d.name), juicio=None)
        problemas, avisos, _ = val.validar(str(destino), solo_extraccion=True)
        if problemas + avisos:
            fallos += 1
            print("        ✗ no valida:")
            for x in (problemas + avisos)[:4]:
                print(f"          {x}")
        else:
            print(f"        ✓ {destino.name} pasa --extraccion")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
