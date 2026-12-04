#!/usr/bin/env python3
"""Deja un paquete listo para analizar, sin gastar un token.

Uso:  python analisis/preparar-paquete.py "<paquete>"
      python analisis/preparar-paquete.py "<paquete>" --aplicar
      python analisis/preparar-paquete.py "<paquete>" --aplicar \
             --fecha-solicitud 2026-11-20 --mes-carga 2026-12

Todo lo que se puede averiguar mirando el disco en vez de leyendo documentos:

  - **renderiza los PDF** que no tengan sus `.jpg` al lado. Sin esto un paquete
    que llega solo en PDF es ilegible para el analisis con vision.
  - **encuentra duplicados y archivos mal ubicados** por MD5. En COVITRAU habia
    el mismo documento dos veces en una carpeta, el mismo socio en dos carpetas,
    y el F20 de la cooperativa copiado dentro de la carpeta de un socio. Los tres
    los encontro un script, no un agente.
  - **arma `db/paquete.json`**: lo que vale para todo el paquete, en un lugar.

Es idempotente: correrlo de nuevo no rehace lo hecho ni pisa lo que cargo la
analista. Simula por defecto.
"""
import argparse
import datetime
import hashlib
import json
import pathlib
import re
import sys

DOCUMENTOS = {".pdf", ".xlsx", ".xls", ".doc", ".docx"}
IMAGENES = {".jpg", ".jpeg", ".png"}
RUIDO = {"thumbs.db", "desktop.ini"}
CARPETA_SOCIO = re.compile(r"^\d{1,3}$")
# El sufijo que le pone el renderizador: Nombre_123-0001.jpg
RENDER = re.compile(r"^(.*)-\d{4}$")


def ahora():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def md5(p: pathlib.Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as f:
        for trozo in iter(lambda: f.read(1 << 20), b""):
            h.update(trozo)
    return h.hexdigest()


def interesantes(raiz: pathlib.Path):
    """Los archivos que vale la pena mirar, con su extension."""
    for p in sorted(raiz.rglob("*")):
        if not p.is_file():
            continue
        if p.name.lower() in RUIDO or p.suffix.lower() == ".zip":
            continue
        # El render sin anotaciones es la misma pagina otra vez: contarla
        # inflaria `paginas` y romperia el invariante del inventario.
        if p.stem.endswith("-limpio"):
            continue
        if "db" in p.relative_to(raiz).parts[:1]:
            continue                      # las fichas no son recaudos
        yield p


def es_render_de_pdf(p: pathlib.Path) -> bool:
    """¿Este jpg lo genero render-pdfs.py a partir de un PDF que esta al lado?

    Importa para no reportar 400 duplicados de imagen cuando el duplicado real
    es un solo PDF: las paginas renderizadas heredan la igualdad del original.
    """
    if p.suffix.lower() not in IMAGENES:
        return False
    m = RENDER.match(p.stem)
    base = m.group(1) if m else p.stem
    for dire in (p.parent, p.parent / "PDFsORI"):
        if (dire / (base + ".pdf")).exists():
            return True
    return False


def carpetas_socio(raiz: pathlib.Path):
    """[(numero, carpeta)] ordenado. El nombre se conserva tal cual esta en el
    disco: las carpetas vienen con relleno de ceros (`02`) y reconstruirlas
    desde el entero da una ruta que no existe."""
    out = []
    for d in sorted(raiz.iterdir()):
        if d.is_dir() and CARPETA_SOCIO.match(d.name):
            out.append((int(d.name), d))
    return sorted(out)


def layout_de(carpetas):
    """plano = las paginas sueltas en la carpeta. preclasificado = subcarpetas."""
    planos = preclas = 0
    for _, d in carpetas:
        hay_sueltas = any(p.suffix.lower() in IMAGENES or p.suffix.lower() in DOCUMENTOS
                          for p in d.iterdir() if p.is_file())
        subcarpetas = [s for s in d.iterdir()
                       if s.is_dir() and s.name not in ("PDFsORI", "Obs")]
        if subcarpetas and not hay_sueltas:
            preclas += 1
        else:
            planos += 1
    if preclas and planos:
        return "mixto"
    return "preclasificado" if preclas else "plano"


def anotaciones_de(pdf: pathlib.Path):
    """Las anotaciones de un PDF, por pagina. [] si no tiene o no se puede abrir.

    Una anotacion NO esta en el papel: se dibuja encima del PDF y se puede
    quitar. Pero el render la imprime como si fuera tinta, y todo lo que lee
    este pipeline son renders — asi que mirando la imagen es **indetectable**.

    No es teorico. En COVIDECO 1 el F20 llego con una `X` puesta en «Situacion
    de Novacion» el dia DESPUES de que los socios firmaran el papel, y la
    planilla casa-socio con 27 trazos a mano tapando cuatro nombres y cuatro
    cuadros de texto encima con otros nombres. Los originales seguian vivos en
    la capa de texto porque nadie los borro: solo los taparon. El F20 es
    declaracion jurada.

    Es raro —1 de los 558 PDF del corpus— y por eso vale: cuesta milisegundos
    sobre un PDF que igual hay que abrir para renderizarlo, y lo que encuentra
    no lo encuentra nadie mas.
    """
    try:
        import warnings
        warnings.filterwarnings("ignore")
        import pymupdf
    except ImportError:
        return []                       # sin la libreria no se chequea, no se miente
    try:
        doc = pymupdf.open(pdf)
    except Exception:
        return []
    out = []
    try:
        for i, pagina in enumerate(doc, 1):
            for a in pagina.annots() or []:
                info = a.info or {}
                out.append({
                    "pagina": i,
                    "tipo": a.type[1],
                    "texto": (info.get("content") or "").strip()[:120] or None,
                    "creada": (info.get("creationDate") or "")[2:16] or None,
                    "modificada": (info.get("modDate") or "")[2:16] or None,
                })
    except Exception:
        pass
    finally:
        doc.close()
    return out


def inventariar(raiz: pathlib.Path):
    """(inventario, pdfs_sin_render). Una sola pasada de hash sobre el paquete."""
    por_hash = {}
    paginas = pdf = sin_render = 0
    pendientes = []
    hashes_docs = {}
    anotados = []

    for p in interesantes(raiz):
        ext = p.suffix.lower()
        rel = p.relative_to(raiz).as_posix()
        if ext in IMAGENES:
            paginas += 1
        elif ext in DOCUMENTOS:
            pdf += ext == ".pdf"
            if ext == ".pdf":
                destino = p.parent.parent if p.parent.name == "PDFsORI" else p.parent
                if not list(destino.glob(p.stem + "-*.jpg")) \
                        and not (destino / (p.stem + ".jpg")).exists():
                    sin_render += 1
                    pendientes.append(p)
                anots = anotaciones_de(p)
                if anots:
                    anotados.append({"ruta": rel, "anotaciones": anots})
        else:
            continue
        # Los renders no se hashean: su igualdad la hereda el PDF de origen.
        if es_render_de_pdf(p):
            continue
        h = md5(p)
        por_hash.setdefault(h, []).append((rel, p.stat().st_size))
        if rel.split("/")[0] == "DOCS":
            hashes_docs[h] = rel

    duplicados = [
        {"md5": h, "bytes": v[0][1], "rutas": [r for r, _ in v]}
        for h, v in sorted(por_hash.items()) if len(v) > 1
    ]
    ajenos = []
    for h, v in sorted(por_hash.items()):
        if h not in hashes_docs:
            continue
        for rel, _ in v:
            cab = rel.split("/")[0]
            if CARPETA_SOCIO.match(cab):
                ajenos.append({"ruta": rel, "igual_a": hashes_docs[h]})

    carpetas = carpetas_socio(raiz)
    inv = {
        "revisado": ahora(),
        "layout": layout_de(carpetas),
        "socios": [n for n, _ in carpetas],
        "paginas": paginas,
        "pdf": pdf,
        "sin_renderizar": sin_render,
        "duplicados": duplicados,
        "cooperativa_en_carpeta_de_socio": ajenos,
        "pdf_con_anotaciones": anotados,
    }
    return inv, pendientes


def cargar_render():
    """`render-pdfs.py` lleva guion en el nombre: no se puede importar normal."""
    import importlib.util
    ruta = pathlib.Path(__file__).resolve().parent / "render-pdfs.py"
    spec = importlib.util.spec_from_file_location("render_pdfs", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def departamento_de(nombre: str):
    m = re.search(r"\(([^)]+)\)\s*$", nombre)
    return m.group(1).strip() if m else None


def archivar(raiz: pathlib.Path, aplicar: bool):
    """Mueve las fichas y el manifiesto a db/anterior-<sello>/ y devuelve cuantas.

    Re-analizar un paquete no es volver a correr los agentes: `estado-paquete.py`
    deriva el estado del DISCO, asi que mientras las fichas viejas esten ahi
    contesta «el paquete esta completo» y no hay nada que lanzar. Borrarlas a
    mano funciona una vez; cinco paquetes son cinco oportunidades de borrar la
    que no era.

    Archiva, no borra: `db/paquete.json` se queda —es la identificacion del
    paquete, no un producto del analisis— y lo demas queda al lado para comparar
    las dos corridas, que es la medicion que justifica rehacer.
    """
    db = raiz / "db"
    if not db.is_dir():
        return None, []
    viejas = [f for f in sorted(db.glob("*.json")) if f.name != "paquete.json"]
    manifiesto = db / "manifiesto"
    extraido, evaluado = db / "extraido", db / "evaluado"
    mover = viejas + [d for d in (manifiesto, extraido, evaluado) if d.is_dir()]
    if not mover:
        return None, []
    destino = db / ("anterior-" + ahora().replace(":", "").replace("-", ""))
    if aplicar:
        destino.mkdir(parents=True)
        for x in mover:
            x.rename(destino / x.name)
    return destino, mover


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("--aplicar", action="store_true",
                    help="renderiza, crea db/ y escribe paquete.json")
    ap.add_argument("--fecha-solicitud", help="AAAA-MM-DD; si se sabe, se marca confirmada")
    ap.add_argument("--mes-carga", help="AAAA-MM")
    ap.add_argument("--regimen", choices=["usuarios", "propietarios"],
                    help="normalmente lo fija el cabezal; esto es para corregirlo a mano")
    ap.add_argument("--propagar", action="store_true",
                    help="escribir tambien en la identificacion de cada ficha del paquete")
    ap.add_argument("--rehacer", action="store_true",
                    help="archivar las fichas y el manifiesto para re-analizar "
                         "el paquete desde cero")
    args = ap.parse_args()

    raiz = pathlib.Path(args.paquete).resolve()
    if not raiz.is_dir():
        sys.exit(f"No existe la carpeta: {raiz}")

    print(f"{raiz.name}" + ("" if args.aplicar else "   (simulación: pasá --aplicar)"))

    if args.rehacer:
        destino, mover = archivar(raiz, args.aplicar)
        if not mover:
            print("    nada que archivar: el paquete ya está sin analizar")
        else:
            verbo = "archivado" if args.aplicar else "archivaría"
            print(f"    {verbo} {len(mover)} elemento(s) en "
                  f"{destino.relative_to(raiz).as_posix()}: "
                  + ", ".join(x.name for x in mover[:6])
                  + (" …" if len(mover) > 6 else ""))

    inv, pendientes = inventariar(raiz)

    print(f"    layout {inv['layout']} · {len(inv['socios'])} socio(s) · "
          f"{inv['paginas']} página(s) · {inv['pdf']} PDF")
    if inv["socios"]:
        print(f"    socios: {' '.join(str(s) for s in inv['socios'])}")

    if pendientes:
        print(f"\n  {len(pendientes)} PDF sin renderizar — ilegibles para visión hasta que se rendericen")
        if args.aplicar:
            mod = cargar_render()
            for p in pendientes:
                destino = p.parent.parent if p.parent.name == "PDFsORI" else p.parent
                salidas = mod.renderizar(p, destino)
                print(f"      {p.relative_to(raiz).as_posix()} -> {len(salidas)} página(s)")
            inv, pendientes = inventariar(raiz)      # el inventario cambió
            print(f"    ahora {inv['paginas']} página(s), {inv['sin_renderizar']} sin renderizar")

    if inv["duplicados"]:
        print(f"\n  {len(inv['duplicados'])} documento(s) repetido(s) — mismo contenido en dos rutas:")
        for d in inv["duplicados"][:8]:
            print(f"      {' = '.join(d['rutas'])}")
    if inv.get("pdf_con_anotaciones"):
        print("\n  \u2717 " + str(len(inv["pdf_con_anotaciones"])) + " PDF con "
              "ANOTACIONES \u2014 texto o trazos dibujados ENCIMA del documento, que "
              "el render imprime como si fueran tinta:")
        for a in inv["pdf_con_anotaciones"][:4]:
            print("      " + a["ruta"])
            porpag = {}
            for x in a["anotaciones"]:
                porpag.setdefault(x["pagina"], []).append(x)
            for pag in sorted(porpag):
                tipos = {}
                for x in porpag[pag]:
                    tipos[x["tipo"]] = tipos.get(x["tipo"], 0) + 1
                detalle = ", ".join(f"{n} {t}" for t, n in sorted(tipos.items()))
                fechas = sorted({x["modificada"] or x["creada"] or "?"
                                 for x in porpag[pag]})
                print(f"          p{pag}: {detalle}   ({', '.join(fechas[:3])})")
        print("      No estan en el papel. Hay que mirarlas antes de dar el "
              "documento por bueno.")
    if inv["cooperativa_en_carpeta_de_socio"]:
        print(f"\n  {len(inv['cooperativa_en_carpeta_de_socio'])} recaudo(s) de cooperativa "
              f"dentro de la carpeta de un socio — no son de ese socio:")
        for a in inv["cooperativa_en_carpeta_de_socio"][:8]:
            print(f"      {a['ruta']}  =  {a['igual_a']}")

    db = raiz / "db"
    pq = db / "paquete.json"
    previo = json.loads(pq.read_text(encoding="utf-8")) if pq.exists() else None

    ident = (previo or {}).get("identificacion", {}) if previo else {}

    # Si el cabezal ya se analizo, los datos del paquete estan resueltos ahi:
    # se rellenan desde su identificacion en vez de volver a preguntarlos. Es el
    # camino para los paquetes que se analizaron antes de que existiera
    # paquete.json.
    coop = db / "cooperativa.json"
    if not previo and coop.exists():
        try:
            di = (json.loads(coop.read_text(encoding="utf-8")).get("identificacion") or {})
            for k in ("cooperativa", "departamento", "regimen", "mes_carga",
                      "fecha_solicitud", "primera_vez"):
                if di.get(k) is not None:
                    ident.setdefault(k, di[k])
            if ident.get("fecha_solicitud"):
                print(f"    datos tomados de db/cooperativa.json, que ya estaba analizado")
        except (ValueError, OSError):
            pass

    # El nombre de la carpeta tal cual, parentesis del departamento incluido:
    # es lo que hacen las 45 fichas existentes. Quitarlo marcaba deriva en todas.
    ident.setdefault("cooperativa", raiz.name)
    ident.setdefault("departamento", departamento_de(raiz.name))
    ident.setdefault("regimen", None)
    ident.setdefault("mes_carga", None)
    ident.setdefault("fecha_solicitud", None)
    ident.setdefault("fecha_solicitud_confirmada", False)
    ident.setdefault("primera_vez", None)
    if args.fecha_solicitud:
        ident["fecha_solicitud"] = args.fecha_solicitud
        ident["fecha_solicitud_confirmada"] = True
    if args.mes_carga:
        ident["mes_carga"] = args.mes_carga
    if args.regimen:
        ident["regimen"] = args.regimen

    doc = {
        "schema_version": "1.0",
        "generado": (previo or {}).get("generado") or ahora(),
        "actualizado": ahora(),
        "identificacion": ident,
        "inventario": inv,
        "bitacora": (previo or {}).get("bitacora") or [
            {"fecha": ahora(), "evento": "paquete_preparado", "por": "automatico"}],
    }

    falta = [k for k in ("fecha_solicitud", "mes_carga") if not ident.get(k)]
    if falta:
        print(f"\n  falta cargar: {', '.join(falta)} — son datos del paquete, no salen "
              f"de ningún documento")

    if not args.aplicar:
        print(f"\n  escribiría {pq.relative_to(raiz).as_posix()}")
        return 0

    db.mkdir(exist_ok=True)
    pq.write_bytes((json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(f"\n  escrito {pq.relative_to(raiz).as_posix()}")

    if args.propagar:
        # Cada ficha guarda su copia de estos datos para poder leerse sola.
        # Corregir solo `paquete.json` deja las dos versiones en desacuerdo, y
        # `estado-paquete.py` lo marca como deriva en TODAS las fichas.
        COPIA = ("fecha_solicitud", "mes_carga", "regimen", "cooperativa", "departamento")
        tocadas = 0
        for f in sorted(db.glob("*.json")):
            if f.name in ("paquete.json", "manifiesto.json"):
                continue
            ficha = json.loads(f.read_text(encoding="utf-8"))
            ide = ficha.setdefault("identificacion", {})
            cambios = {k: (ide.get(k), ident[k]) for k in COPIA
                       if ident.get(k) is not None and ide.get(k) != ident[k]}
            if not cambios:
                continue
            for k, (_, valor) in cambios.items():
                ide[k] = valor
            ficha["actualizado"] = ahora()
            f.write_bytes((json.dumps(ficha, ensure_ascii=False, indent=2) + "\n")
                          .encode("utf-8"))
            tocadas += 1
            for k, (antes, valor) in cambios.items():
                print(f"    {f.name}: {k} {antes!r} -> {valor!r}")
        print(f"  {tocadas} ficha(s) actualizada(s)")
        if tocadas and ident.get("fecha_solicitud_confirmada"):
            print("\n  OJO: los `hallazgo` de los controles NO se tocaron. Los que dicen")
            print("  «si la solicitud fuera otra…» siguen diciéndolo hasta que un")
            print("  evaluador los rehaga. El dato está corregido; el juicio, pendiente.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
