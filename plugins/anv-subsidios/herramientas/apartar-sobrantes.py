#!/usr/bin/env python3
"""Aparta del paquete lo que no es parte del análisis: duplicados, hojas en blanco y papeles ajenos.

Uso:  python apartar-sobrantes.py "<paquete>"                       (simula)
      python apartar-sobrantes.py "<paquete>" --aplicar
      python apartar-sobrantes.py "<paquete>" --aplicar --solo duplicados
      python apartar-sobrantes.py "<paquete>" --aplicar --solo en-blanco
      python apartar-sobrantes.py "<paquete>" --aplicar --solo no-pedidos
      python apartar-sobrantes.py "<paquete>" --aplicar --devolver "95/archivo-0003.jpg"
      python apartar-sobrantes.py "<paquete>" --aplicar --devolver-todo

Mueve a `<paquete>/Fuera del análisis/`, conservando adentro la ruta relativa
original, lo que un script puede decidir que sobra:

  duplicados exactos   los que `preparar-paquete.py` detecta por MD5. Va ANTES de
                       leer, así ningún lector gasta una página en un duplicado.
  sin clasificar       lo que los lectores dejaron en `sin_clasificar`: hojas en
                       blanco y papeles que no son ningún documento del
                       catálogo. Va DESPUÉS de `derivar-manifiesto.py`.
  no pedidos           un documento válido del catálogo que a esa persona no se le
                       pide (una Declaración Jurada de un ingreso que el F21 y la
                       Historia Laboral muestran como monotributo). Lo decide el
                       evaluador, que deja `documentos.<tipo>.apartado` en la
                       ficha; va DESPUÉS de `fusionar-evaluado.py` y antes de
                       generar el visor.

Mueve, nunca borra ni pisa: si el destino existe no toca nada y lo dice. Es
idempotente. Deja el registro en la misma carpeta —`LEEME.txt` para la analista,
`apartados.json` para los scripts— y NO en `db/`, donde un JSON que no es ficha
ya rompió varias herramientas. El visor no muestra lo apartado.

Un archivo que una ficha cita no se mueve por duplicado ni por en blanco, pero
sí por «no pedido»: ahí las rutas de la ficha se reescriben a su lugar nuevo
(`Fuera del análisis/…`), así que ninguna queda rota, y `--devolver` las vuelve
a su lugar y saca la marca.

Qué NO aparta, a propósito:

  - una página ilegible: es algo que se observa (S02), no algo que sobra;
  - un archivo que una ficha ya cita: la ficha no puede quedar con una ruta rota;
  - copias idénticas en carpetas de socios distintos: puede ser un documento que
    dos socios comparten de verdad, y apartarlo le dejaría a uno sin él.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import pathlib
import re
import sys

from comun import (
    CARPETA_APARTADOS,
    LEEME_APARTADOS,
    REGISTRO_APARTADOS,
    archivos_de_documento,
    cargar_herramienta,
    esta_apartado,
    leer_apartados,
    ruta_original,
)

DUPLICADO = "duplicado_exacto"
EN_BLANCO = "pagina_en_blanco"
NO_CATALOGADO = "no_es_del_catalogo"
NO_PEDIDO = "no_se_pide"
ETIQUETA = {DUPLICADO: "duplicado exacto", EN_BLANCO: "hoja en blanco",
            NO_CATALOGADO: "papel que no es ningún documento del análisis",
            NO_PEDIDO: "documento que a esa persona no se le pide"}
PLURAL = {DUPLICADO: "duplicado(s) exacto(s)", EN_BLANCO: "hoja(s) en blanco",
          NO_CATALOGADO: "papel(es) que no son ningún documento del análisis",
          NO_PEDIDO: "archivo(s) de documentos que no se le piden a esa persona"}

# Lo que dice el lector en `sin_clasificar[].motivo`. Es texto libre, así que se
# mira primero lo único que NO se puede apartar:
#
#   ilegible    se queda: una página que no se lee es una observación (S02);
#   en blanco   se aparta, como hoja en blanco, sólo si el motivo dice que la
#               HOJA está en blanco o vacía. «Formulario en blanco» es un
#               documento sin completar, y «escaneado en blanco y negro» no dice
#               nada de la hoja: esos dos caen en `otro`;
#   otro        un papel que el catálogo no declara —un ticket, una carátula—.
#               También se aparta (decidido con el dueño el 11/12/2026): no es
#               parte del análisis y nadie tiene que gastar una evaluación en
#               él. Si resulta ser un documento válido, la analista lo ve en la
#               carpeta y pide que se analice; se devuelve con `--devolver`.
ILEGIBLE = re.compile(
    r"ilegible|no se (puede )?le[ea]|borros|ininteligible|desenfoc|poco legible|cortad|incompleta|girad|rotad",
    re.IGNORECASE,
)
HOJA_EN_BLANCO = re.compile(
    r"\b(hoja|p[aá]gina|cara|reverso|anverso)\s+(completamente\s+|totalmente\s+|casi\s+)?(en\s+blanco|vac[ií]a|vac[ií]o)\b"
    r"|\bsin\s+(contenido|texto|escritura|impresi[oó]n)\b"
    r"|\bhoja\s+de\s+separaci[oó]n\b|\bseparador\b",
    re.IGNORECASE,
)
NO_ES_HOJA = re.compile(r"formulario|plantilla|planilla|acta\b|declaraci[oó]n", re.IGNORECASE)


def clase_del_motivo(motivo: str | None) -> str:
    """`ilegible`, `en_blanco` u `otro`, según lo que dijo el lector."""
    texto = motivo or ""
    if ILEGIBLE.search(texto):
        return "ilegible"
    if HOJA_EN_BLANCO.search(texto) and not NO_ES_HOJA.search(texto):
        return "en_blanco"
    return "otro"


def ahora() -> str:
    """Sello de tiempo UTC."""
    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def md5(p: pathlib.Path) -> str:
    """MD5 del contenido de un archivo."""
    h = hashlib.md5()
    with p.open("rb") as f:
        for trozo in iter(lambda: f.read(1 << 20), b""):
            h.update(trozo)
    return h.hexdigest()


def rel(raiz: pathlib.Path, p: pathlib.Path) -> str:
    """Ruta relativa a la raíz, con barras."""
    return p.relative_to(raiz).as_posix()


# --- qué se aparta --------------------------------------------------------------


def clave_de_original(ruta: str) -> tuple:
    """Orden para elegir el ejemplar que queda: DOCS/ primero, fuera de `Obs/`, y por ruta."""
    partes = ruta.split("/")
    return (partes[0] != "DOCS", "Obs" in partes, ruta)


def con_sus_renders(prep, raiz: pathlib.Path, p: pathlib.Path) -> list[tuple[pathlib.Path, str | None]]:
    """`[(archivo, parte_de)]`: el archivo y, si es un PDF, los `.jpg` que se renderizaron de él."""
    out: list[tuple[pathlib.Path, str | None]] = [(p, None)]
    if p.suffix.lower() == ".pdf":
        out += [(j, rel(raiz, p)) for j in prep.renders_de(p)]
    return out


def plan_de_duplicados(raiz: pathlib.Path, val, prep) -> tuple[list[dict], list[list[str]]]:
    """(a apartar, repetidos que se dejan). Los MD5 salen del disco, no de `paquete.json`.

    En cada grupo de copias queda UN ejemplar y se apartan las demás, con una
    regla distinta según dónde estén:

      - en la misma unidad —la misma carpeta de socio, o el cabezal— queda el
        primero: el de `DOCS/` si lo hay, si no uno fuera de `Obs/` (un reenvío
        idéntico al de la ronda anterior no trae nada nuevo), si no el de ruta
        menor. Es el mismo que el pipeline trata como original;
      - un recaudo de la cooperativa copiado en la carpeta de un socio
        (`cooperativa_en_carpeta_de_socio`): queda el de `DOCS/`, que es el que
        lee el cabezal; la copia del socio no es de ese socio y sobra;
      - copias en carpetas de socios DISTINTOS: no se tocan, se informan.
    """
    por_hash: dict[str, list[str]] = {}
    for p in prep.interesantes(raiz):
        if p.suffix.lower() not in prep.IMAGENES | prep.DOCUMENTOS or prep.es_render_de_pdf(p):
            continue
        por_hash.setdefault(md5(p), []).append(rel(raiz, p))

    citadas = rutas_citadas(raiz, val)
    plan: list[dict] = []
    quedan: list[list[str]] = []
    for _huella, rutas in sorted(por_hash.items()):
        if len(rutas) < 2:
            continue
        por_unidad: dict[str, list[str]] = {}
        for r in sorted(rutas, key=clave_de_original):
            por_unidad.setdefault(val.unidad_de_ruta(r), []).append(r)
        hay_docs = any(r.split("/")[0] == "DOCS" for r in rutas)
        original = min(rutas, key=clave_de_original)
        sobran: list[tuple[str, str]] = []  # (ruta, a qué copia se parece)
        for unidad, mias in por_unidad.items():
            if unidad == "cooperativa" or not hay_docs:
                # Dentro de la unidad queda el primero; los demás sobran.
                sobran += [(r, mias[0]) for r in mias[1:]]
            else:
                # Hay un ejemplar en DOCS/: ninguna copia de socio hace falta.
                sobran += [(r, original) for r in mias]
        if len(sobran) < len(rutas) - 1:
            quedan.append(sorted(set(rutas) - {r for r, _ in sobran}))
        for ruta, igual_a in sobran:
            if ruta in citadas:
                quedan.append([ruta, igual_a])
                continue
            copia_de_coop = hay_docs and val.unidad_de_ruta(ruta) != "cooperativa"
            detalle = (
                f"recaudo de la cooperativa copiado en la carpeta de un socio; igual a {original}"
                if copia_de_coop
                else f"idéntico byte a byte a {igual_a}, que queda"
            )
            for archivo, parte_de in con_sus_renders(prep, raiz, raiz / ruta):
                item = {"ruta": rel(raiz, archivo), "motivo": DUPLICADO, "detalle": detalle}
                if parte_de:
                    item["parte_de"] = parte_de
                    item["detalle"] = f"página renderizada de {parte_de}, que se aparta"
                plan.append(item)
    return plan, quedan


def rutas_citadas(raiz: pathlib.Path, val) -> set[str]:
    """Las rutas que alguna ficha de `db/` ya cita: moverlas dejaría un enlace roto."""
    out: set[str] = set()
    for f in sorted((raiz / "db").glob("*.json")):
        if f.name in ("paquete.json", "manifiesto.json"):
            continue
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict):
            out |= val.rutas_reclamadas(doc)
    return out


def plan_de_hojas_en_blanco(raiz: pathlib.Path, val) -> tuple[list[dict], list[str] | None, int]:
    """(a apartar, ilegibles que se quedan | None si no hay manifiesto, otras que se quedan)."""
    f = raiz / "db" / "manifiesto.json"
    if not f.is_file():
        return [], None, 0
    try:
        man = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], None, 0
    citadas = rutas_citadas(raiz, val)
    plan: list[dict] = []
    ilegibles: list[str] = []
    otras = 0
    for x in man.get("sin_clasificar") or []:
        ruta = x.get("ruta") if isinstance(x, dict) else None
        if not ruta or not (raiz / ruta).is_file() or esta_apartado(ruta):
            continue
        clase = clase_del_motivo(x.get("motivo"))
        if clase == "ilegible":
            ilegibles.append(ruta)
        elif ruta in citadas:
            otras += 1          # una ficha lo cita: moverlo le rompería la ruta
        else:
            motivo = EN_BLANCO if clase == "en_blanco" else NO_CATALOGADO
            plan.append({"ruta": ruta, "motivo": motivo, "detalle": f"el lector dijo: {x.get('motivo')}"})
            limpio = (raiz / ruta).with_name(pathlib.Path(ruta).stem + "-limpio.jpg")
            if limpio.is_file():
                detalle = f"versión sin anotaciones de {ruta}"
                plan.append({"ruta": rel(raiz, limpio), "motivo": motivo, "detalle": detalle})
    return plan, ilegibles, otras


def fichas_de(raiz: pathlib.Path) -> list[pathlib.Path]:
    """Los JSON de `db/` que pueden ser fichas (cooperativa y socios)."""
    return [f for f in sorted((raiz / "db").glob("*.json")) if f.name not in ("paquete.json", "manifiesto.json")]


def leer_ficha(f: pathlib.Path) -> dict | None:
    """La ficha, o None si no se lee o no es una ficha."""
    try:
        doc = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) and isinstance(doc.get("documentos"), dict) else None


def plan_de_no_pedidos(raiz: pathlib.Path, prep) -> list[dict]:
    """Los archivos de los documentos que el evaluador marcó con `apartado` y todavía están en su lugar.

    Si la marca trae `archivos`, sólo esos: un mismo documento puede juntar los
    papeles de dos personas y sobrar lo de una.
    """
    plan: list[dict] = []
    for f in fichas_de(raiz):
        ficha = leer_ficha(f)
        for tipo, doc in ((ficha or {}).get("documentos") or {}).items():
            marca = doc.get("apartado") if isinstance(doc, dict) else None
            if not isinstance(marca, dict):
                continue
            propios = archivos_de_documento(doc)
            rutas = [ruta_original(r) for r in marca.get("archivos") or []] or propios
            detalle = f"{tipo} de {f.stem}: {marca.get('motivo')} ({marca.get('control')})"
            for ruta in rutas:
                if ruta in propios and (raiz / ruta).is_file():
                    for archivo, parte_de in con_sus_renders(prep, raiz, raiz / ruta):
                        item = {"ruta": rel(raiz, archivo), "motivo": NO_PEDIDO, "detalle": detalle}
                        if parte_de:
                            item["parte_de"] = parte_de
                        plan.append(item)
                    limpio = (raiz / ruta).with_name(pathlib.Path(ruta).stem + "-limpio.jpg")
                    if limpio.is_file():
                        plan.append({"ruta": rel(raiz, limpio), "motivo": NO_PEDIDO,
                                     "detalle": f"versión sin anotaciones de {ruta}"})
    return plan


def reescribir(nodo, mapa: dict[str, str]) -> int:
    """Cambia, en el árbol JSON, cada texto que sea una clave de `mapa` por su valor; cuántos cambió."""
    n = 0
    pares = nodo.items() if isinstance(nodo, dict) else enumerate(nodo) if isinstance(nodo, list) else ()
    for k, v in list(pares):
        if isinstance(v, str) and v in mapa:
            nodo[k] = mapa[v]
            n += 1
        else:
            n += reescribir(v, mapa)
    return n


def quitar_marcas(ficha: dict, devueltas: set[str]) -> int:
    """Saca `apartado` de los documentos con algún archivo devuelto; en una marca parcial, sólo los devueltos."""
    n = 0
    for doc in ficha["documentos"].values():
        marca = doc.get("apartado") if isinstance(doc, dict) else None
        if not isinstance(marca, dict) or not devueltas & set(archivos_de_documento(doc)):
            continue
        quedan = [r for r in marca.get("archivos") or [] if r not in devueltas]
        if marca.get("archivos") and quedan:
            marca["archivos"] = quedan
        else:
            del doc["apartado"]
        n += 1
    return n


def reencaminar_fichas(raiz: pathlib.Path, mapa: dict[str, str], aplicar: bool, volviendo: bool = False) -> int:
    """Cambia en las fichas las rutas de `mapa` (ruta vieja -> ruta nueva); cuántas toca.

    Es lo que evita la ruta rota: mover un archivo que la ficha cita sin esto
    deja el enlace del visor y la evidencia apuntando a la nada. `volviendo` es
    el camino de `--devolver`: además de las rutas, saca la marca `apartado` de
    lo que volvió al análisis.
    """
    total = 0
    for f in fichas_de(raiz):
        ficha = leer_ficha(f)
        if ficha is None:
            continue
        n = reescribir(ficha["documentos"], mapa) + reescribir(ficha.get("archivos_sin_ubicar") or [], mapa)
        if volviendo:
            n += quitar_marcas(ficha, set(mapa.values()))
        if n and aplicar:
            ficha["actualizado"] = ahora()
            f.write_bytes((json.dumps(ficha, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        total += n
    return total


# --- mover --------------------------------------------------------------------


def mover(raiz: pathlib.Path, plan: list[dict], aplicar: bool) -> tuple[list[dict], list[str]]:
    """(movidos, avisos). Mueve sin pisar: si el destino existe, no toca nada y lo dice."""
    movidos: list[dict] = []
    avisos: list[str] = []
    vistos: set[str] = set()
    for item in plan:
        ruta = item["ruta"]
        if ruta in vistos:
            continue
        vistos.add(ruta)
        origen = raiz / ruta
        destino = raiz / CARPETA_APARTADOS / ruta
        if not origen.is_file():
            continue
        if destino.exists():
            avisos.append(f"{ruta}: ya hay algo en {CARPETA_APARTADOS}/{ruta}; no se toca ninguno de los dos")
            continue
        fila = {
            "ruta_original": ruta,
            "ruta_nueva": f"{CARPETA_APARTADOS}/{ruta}",
            "motivo": item["motivo"],
            "detalle": item["detalle"],
            "md5": md5(origen),
            "fecha": ahora(),
        }
        if item.get("parte_de"):
            fila["parte_de"] = item["parte_de"]
        if aplicar:
            destino.parent.mkdir(parents=True, exist_ok=True)
            origen.rename(destino)
        movidos.append(fila)
    return movidos, avisos


def escribir_registro(raiz: pathlib.Path, filas: list[dict]) -> None:
    """Reescribe `apartados.json` y `LEEME.txt` desde las mismas filas, así dicen lo mismo."""
    carpeta = raiz / CARPETA_APARTADOS
    json_ = carpeta / REGISTRO_APARTADOS
    leeme = carpeta / LEEME_APARTADOS
    if not filas:
        for p in (json_, leeme):
            p.unlink(missing_ok=True)
        podar(carpeta)
        return
    carpeta.mkdir(parents=True, exist_ok=True)
    doc = {"schema_version": "1.0", "apartados": filas}
    json_.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    leeme.write_text(texto_leeme(filas), encoding="utf-8")


def texto_leeme(filas: list[dict]) -> str:
    """El `LEEME.txt`: un renglón por archivo, para una persona."""
    lineas = [
        "Fuera del análisis",
        "",
        "Acá están los archivos que el plugin sacó del paquete porque no son parte del análisis.",
        "No se borró nada: cada archivo conserva adentro la misma ruta que tenía en el paquete.",
        "Ningún análisis los lee ni los cuenta, y el visor no los muestra.",
        "",
        "Para devolver uno a su lugar:",
        '    python apartar-sobrantes.py "<paquete>" --aplicar --devolver "<ruta original>"',
        "",
        "Fecha       Estaba en  ->  Por qué",
        "",
    ]
    for x in sorted(filas, key=lambda y: (y["fecha"], y["ruta_original"])):
        por_que = f"{ETIQUETA.get(x['motivo'], x['motivo'])}: {x['detalle']}"
        lineas.append(f"{x['fecha'][:10]}  {x['ruta_original']}  ->  {por_que}")
    return "\n".join(lineas) + "\n"


def podar(carpeta: pathlib.Path) -> None:
    """Saca las carpetas vacías de `Fuera del análisis/`, y ella misma si queda vacía."""
    if not carpeta.is_dir():
        return
    for d in sorted((p for p in carpeta.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
        if not any(d.iterdir()):
            d.rmdir()
    if not any(carpeta.iterdir()):
        carpeta.rmdir()


# --- el inventario ------------------------------------------------------------


def ajustar_inventario(raiz: pathlib.Path, prep) -> None:
    """Deja `inventario` de `db/paquete.json` de acuerdo con el disco, sin tocar nada más.

    `estado-paquete.py` compara el disco contra `paginas` y `pdf`; si apartar
    cambiara el disco y no el inventario, avisaría de un paquete que «cambió
    después de prepararlo». Y los duplicados ya resueltos dejan de contarse.
    """
    f = raiz / "db" / "paquete.json"
    if not f.is_file():
        return
    try:
        doc = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    inv = doc.get("inventario")
    if not isinstance(inv, dict):
        return
    archivos = list(prep.interesantes(raiz))
    inv["paginas"] = sum(p.suffix.lower() in prep.IMAGENES for p in archivos)
    inv["pdf"] = sum(p.suffix.lower() == ".pdf" for p in archivos)
    existe = {rel(raiz, p) for p in archivos}
    inv["duplicados"] = [
        d | {"rutas": [r for r in d["rutas"] if r in existe]}
        for d in inv.get("duplicados") or []
        if sum(r in existe for r in d["rutas"]) > 1
    ]
    inv["cooperativa_en_carpeta_de_socio"] = [
        a for a in inv.get("cooperativa_en_carpeta_de_socio") or [] if a["ruta"] in existe
    ]
    f.write_bytes((json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


# --- devolver -----------------------------------------------------------------


def a_devolver(raiz: pathlib.Path, pedidas: list[str], todo: bool) -> tuple[list[dict], list[str]]:
    """(filas a devolver, avisos). Pedir un PDF devuelve también sus páginas renderizadas."""
    filas = leer_apartados(raiz)
    if todo:
        return filas, []
    avisos: list[str] = []
    elegidas: list[dict] = []
    for pedida in pedidas:
        r = pedida.replace("\\", "/").strip("/")
        if esta_apartado(r):
            r = r.split("/", 1)[1] if "/" in r else r
        halladas = [x for x in filas if x["ruta_original"] == r or x.get("parte_de") == r]
        if not halladas:
            avisos.append(f"{pedida}: no figura entre los apartados")
        elegidas += [x for x in halladas if x not in elegidas]
    return elegidas, avisos


def devolver(raiz: pathlib.Path, filas: list[dict], aplicar: bool) -> tuple[list[dict], list[str]]:
    """(devueltos, avisos). No pisa: si el lugar de origen está ocupado, no lo devuelve."""
    devueltos: list[dict] = []
    avisos: list[str] = []
    for x in filas:
        origen = raiz / x["ruta_nueva"]
        destino = raiz / x["ruta_original"]
        if destino.exists():
            avisos.append(f"{x['ruta_original']}: ya hay un archivo en su lugar; no se devuelve")
        elif not origen.is_file():
            # Se sacó a mano de la carpeta: el registro no puede seguir diciendo que está.
            devueltos.append(x)
            avisos.append(f"{x['ruta_original']}: ya no está en {CARPETA_APARTADOS}/; se saca del registro")
        else:
            if aplicar:
                destino.parent.mkdir(parents=True, exist_ok=True)
                origen.rename(destino)
            devueltos.append(x)
    return devueltos, avisos


# --- el resumen -----------------------------------------------------------------


def resumen(movidos: list[dict], aplicar: bool, verbo_pasado: str, verbo_cond: str, preposicion: str) -> list[str]:
    """Líneas para la analista: qué se movió y por qué, agrupado por motivo."""
    if not movidos:
        return []
    verbo = verbo_pasado if aplicar else verbo_cond
    lineas = [f"  {verbo} {len(movidos)} archivo(s) {preposicion} «{CARPETA_APARTADOS}/»:"]
    for motivo in (DUPLICADO, EN_BLANCO, NO_CATALOGADO, NO_PEDIDO):
        grupo = [x for x in movidos if x["motivo"] == motivo]
        if not grupo:
            continue
        lineas.append(f"    {len(grupo)} {PLURAL[motivo]}")
        for x in grupo[:10]:
            lineas.append(f"        {x['ruta_original']}  —  {x['detalle']}")
        if len(grupo) > 10:
            lineas.append(f"        y {len(grupo) - 10} más (están todos en el LEEME.txt)")
    return lineas


def main() -> int:
    """Punto de entrada."""
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("paquete", help="la carpeta del paquete")
    ap.add_argument("--aplicar", action="store_true", help="mover de verdad; sin esto sólo se muestra")
    ap.add_argument("--solo", choices=["duplicados", "en-blanco", "no-pedidos"], help="sólo uno de los tres momentos")
    ap.add_argument("--devolver", action="append", default=[], metavar="RUTA", help="devolver un archivo a su lugar")
    ap.add_argument("--devolver-todo", action="store_true", help="devolver todo lo apartado")
    args = ap.parse_args()

    raiz = pathlib.Path(args.paquete).resolve()
    if not raiz.is_dir():
        sys.exit(f"No existe la carpeta: {raiz}")
    val = cargar_herramienta("validar")
    prep = cargar_herramienta("preparar-paquete")
    print(raiz.name + ("" if args.aplicar else "   (simulación: pasá --aplicar)"))

    if args.devolver or args.devolver_todo:
        filas, avisos = a_devolver(raiz, args.devolver, args.devolver_todo)
        devueltos, mas = devolver(raiz, filas, args.aplicar)
        for a in avisos + mas:
            print(f"  ! {a}")
        if args.aplicar and devueltos:
            ids = {x["ruta_original"] for x in devueltos}
            escribir_registro(raiz, [x for x in leer_apartados(raiz) if x["ruta_original"] not in ids])
            ajustar_inventario(raiz, prep)
            mapa = {x["ruta_nueva"]: x["ruta_original"] for x in devueltos}
            if reencaminar_fichas(raiz, mapa, True, volviendo=True):
                print("  las rutas de las fichas volvieron a su lugar; regenerá el visor (generar-ficha.py)")
        lineas = resumen(devueltos, args.aplicar, "devuelto", "devolvería", "de")
        print("\n".join(lineas) if lineas else "  nada que devolver")
        return 0

    plan: list[dict] = []
    quedan: list[list[str]] = []
    ilegibles: list[str] | None = []
    otras = 0
    if args.solo in (None, "duplicados"):
        p, quedan = plan_de_duplicados(raiz, val, prep)
        plan += p
    if args.solo in (None, "en-blanco"):
        p, ilegibles, otras = plan_de_hojas_en_blanco(raiz, val)
        plan += p

    if args.solo in (None, "no-pedidos"):
        plan += plan_de_no_pedidos(raiz, prep)

    movidos, avisos = mover(raiz, plan, args.aplicar)
    if args.aplicar and movidos:
        escribir_registro(raiz, leer_apartados(raiz) + movidos)
        ajustar_inventario(raiz, prep)
        mapa = {x["ruta_original"]: x["ruta_nueva"] for x in movidos if x["motivo"] == NO_PEDIDO}
        if mapa and reencaminar_fichas(raiz, mapa, True):
            print("  las rutas de las fichas apuntan a su lugar nuevo; si ya hay visor, regeneralo (generar-ficha.py)")

    lineas = resumen(movidos, args.aplicar, "apartado", "apartaría", "a")
    print("\n".join(lineas) if lineas else "  nada que apartar")
    for a in avisos:
        print(f"  ! {a}")
    for grupo in quedan[:6]:
        print(f"  se deja, no es una copia que sobre: {' = '.join(grupo)}")
    if ilegibles:
        print(f"  {len(ilegibles)} página(s) ilegible(s) NO se apartan: se observan (S02)")
    if ilegibles is None and args.solo != "duplicados":
        print("  todavía no hay db/manifiesto.json: las hojas en blanco se apartan después de derivar-manifiesto.py")
    if otras:
        print(f"  {otras} papel(es) sin clasificar se quedan en su lugar porque una ficha los cita")
    if movidos:
        print('  Para devolver uno: apartar-sobrantes.py "<paquete>" --aplicar --devolver "<ruta>"')
    return 0


if __name__ == "__main__":
    sys.exit(main())
