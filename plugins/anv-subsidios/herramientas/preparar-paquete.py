#!/usr/bin/env python3
"""Deja un paquete listo para analizar, sin gastar un token.

Uso:  python analisis/preparar-paquete.py "<paquete>"
      python analisis/preparar-paquete.py "<paquete>" --aplicar
      python analisis/preparar-paquete.py "<paquete>" --aplicar \
             --fecha-solicitud 2026-11-20 --mes-carga 2026-12

Todo lo que se puede averiguar mirando el disco en vez de leyendo documentos:

  - **renderiza los PDF** que no tengan sus `.jpg` al lado. Sin esto un paquete
    que llega solo en PDF es ilegible para el analisis con vision.
  - **encuentra duplicados y archivos mal ubicados** por MD5. En P12 habia
    el mismo documento dos veces en una carpeta, el mismo socio en dos carpetas,
    y el F20 de la cooperativa copiado dentro de la carpeta de un socio. Los tres
    los encontro un script, no un agente.
  - **arma `db/paquete.json`**: lo que vale para todo el paquete, en un lugar.

Es idempotente: correrlo de nuevo no rehace lo hecho ni pisa lo que cargo la
analista. Simula por defecto.
"""
import argparse
import datetime
import glob
import hashlib
import json
import pathlib
import re
import shutil
import sys
import tempfile

from comun import en_area_de_lectura

DOCUMENTOS = {".pdf", ".xlsx", ".xls", ".doc", ".docx"}
IMAGENES = {".jpg", ".jpeg", ".png"}
RUIDO = {"thumbs.db", "desktop.ini"}
CARPETA_SOCIO = re.compile(r"^\d{1,3}$")
# El sufijo que le pone el renderizador: Nombre_123-0001.jpg
RENDER = re.compile(r"^(.*)-\d{4}$")


def ahora():
    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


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
        if not en_area_de_lectura(p.relative_to(raiz)):
            continue            # ni las fichas ni lo apartado son recaudos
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

    No es teorico. En P4 el F20 llego con una `X` puesta en «Situacion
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


def renders_de(pdf: pathlib.Path) -> list[pathlib.Path]:
    """Los `.jpg` que el renderizador dejó al lado de un PDF: `<nombre>-0001.jpg`, …"""
    destino = pdf.parent.parent if pdf.parent.name == "PDFsORI" else pdf.parent
    return sorted(p for p in destino.glob(glob.escape(pdf.stem) + "-[0-9][0-9][0-9][0-9]*.jpg") if p.is_file())


def borrar_renders_de_scripts(pdfs: list[pathlib.Path], raiz: pathlib.Path, aplicar: bool) -> int:
    """Saca las páginas renderizadas de los PDF que lee un script. Devuelve cuántas.

    Esos PDF no se miran con visión: su dato sale de la capa de texto. Un `.jpg`
    por hoja al lado del padrón es ruido en la carpeta de la analista y páginas
    de más para el lector. Sólo se tocan los archivos con el nombre exacto que
    pone el renderizador; el PDF se queda.
    """
    sobran = [j for pdf in pdfs for j in renders_de(pdf)]
    if sobran:
        verbo = "se borran" if aplicar else "se borrarían"
        print(f"    {verbo} {len(sobran)} página(s) renderizada(s) que no hacen falta: "
              f"{sobran[0].relative_to(raiz).as_posix()} …")
        if aplicar:
            for j in sobran:
                j.unlink()
    return len(sobran)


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


def cargar_detector():
    """`lee-un-script.py` lleva guion en el nombre: no se puede importar normal.

    Reemplaza a `cargar_apartador()`. El padron ya no se MUEVE a `db/gapev-fuente/`:
    se queda donde la analista lo dejo y el catalogo lo excluye declarando
    `lee: script`. Lo que se movia era un archivo de ella, y se movia en silencio.
    """
    import importlib.util
    ruta = pathlib.Path(__file__).resolve().parent / "lee-un-script.py"
    if not ruta.exists():
        return None
    spec = importlib.util.spec_from_file_location("lee_un_script", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def ramal_gapev(raiz: pathlib.Path, aplicar: bool):
    """Parsea el padron apartado y lo carga en las fichas. (lineas que decir)

    El padron es la impresion de un sistema externo y su dato lo saca un script de
    la capa de texto, gratis y exacto. Hasta ahora eso era manual y opcional —«si
    la analista trajo el padron»— y lo que pasaba era lo peor de los dos mundos: un
    paquete del corpus tenia el PDF ahi desde el principio, el lector le gasto 38
    lecturas con vision para decir 38 veces «no es un recaudo», y nadie lo parseo
    nunca, asi que sus C03, C04, C10 y S05 siguen sin dato.

    Carga solo hechos transcriptos, nunca un veredicto: las comparaciones —C01,
    C05, S09, S10— las sigue haciendo la analista. Y si el parseo deja problemas,
    se imprimen y NO se carga.
    """
    import subprocess
    db = raiz / "db"
    det = cargar_detector()
    pdfs = [q for q, clave in (det.buscar(raiz) if det else []) if clave == "gapev"]
    if not pdfs:
        return []
    # El padron parseado va AL LADO DE SU PDF, no en `db/`. En `db/` viven las
    # fichas, y hay dieciseis lugares que hacen `db.glob("*.json")` para
    # listarlas: nueve excluyen `paquete.json` y `manifiesto.json` a mano, uno
    # excluye solo el primero, y dos no excluyen nada. Un tercer archivo que no
    # es una ficha tiene que acordarse de excluirlo cada uno de los dieciseis.
    #
    # No se acordaron, y esto es lo que paso en una corrida real con el JSON en
    # `db/gapev.json`: `--propagar` le escribio `identificacion` adentro como si
    # fuera una ficha, `cobertura-datos.py` lo conto como una cuarta ficha, y
    # `preevaluar.py` le invento una unidad `gapev` con 23 controles que despues
    # le toco a un agente evaluador. Tres herramientas, el mismo defecto.
    #
    # Sacarlo de `db/` arregla los dieciseis de una vez y sin tocarlos: el
    # archivo deja de estar donde miran.
    # El parseado NO queda en disco. Era `db/gapev-fuente/gapev.json`, un tercer
    # archivo que no es una ficha en el directorio donde diecisiete lugares hacen
    # `db.glob("*.json")` para listarlas — y de los 122 socios que trae el padron
    # de un paquete real se usan los que tienen ficha, cuatro: el resto era cache
    # de algo que el PDF vuelve a dar en 1,8 segundos. La fuente es el PDF; lo
    # extraido vive en `documentos.gapev` de cada ficha, que es donde se lee.
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="gapev-"))
    salida = tmp / "gapev.json"
    lineas = []
    if not aplicar:
        shutil.rmtree(tmp, ignore_errors=True)
        return [f"parsearía {pdfs[0].name} (donde está) y escribiría documentos.gapev "
                f"en la ficha de la cooperativa y en la de cada socio"]
    r = subprocess.run([sys.executable,
                        str(pathlib.Path(__file__).resolve().parent / "parsear-gapev.py"),
                        str(pdfs[0]), str(salida)],
                       capture_output=True, text=True, encoding="utf-8")
    lineas += [x for x in (r.stdout or "").strip().splitlines() if x.strip()]
    if r.returncode != 0:
        return lineas + [f"✗ no se pudo parsear el padrón: "
                         f"{(r.stderr or '').strip().splitlines()[-1:] or ['?']}"]
    try:
        g = json.loads(salida.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return lineas + [f"✗ el padrón parseado no se puede leer: {e}"]
    if g.get("problemas"):
        # Se carga solo si el padron salio limpio. No es puritanismo: de ahi salen
        # C10 y C18 —que cuentan socios y unidades— y S05, S09 y S10 de cada socio,
        # y un padron al que le falta un renglon los hace salir mal en silencio.
        # Medido: de los 3 padrones parseados del corpus, 2 tienen problemas —un
        # socio duplicado en uno, un renglon ilegible en otro.
        out = lineas + [f"✗ el padrón tiene {len(g['problemas'])} problema(s), así que "
                        f"NO se carga solo:"]
        out += [f"    {x}" for x in g["problemas"][:6]]
        if len(g["problemas"]) > 6:
            out.append(f"    … y {len(g['problemas']) - 6} más")
        out.append("  Mirá el padrón, y si el dato igual sirve cargalo a mano con "
                   "`cargar-gapev.py \"<paquete>\" --aplicar`.")
        return out
    r = subprocess.run([sys.executable,
                        str(pathlib.Path(__file__).resolve().parent / "cargar-gapev.py"),
                        str(raiz), str(salida), "--aplicar"],
                       capture_output=True, text=True, encoding="utf-8")
    lineas += [x for x in (r.stdout or "").strip().splitlines() if x.strip()]
    shutil.rmtree(tmp, ignore_errors=True)
    return lineas


def cargar_render():
    """`render-pdfs.py` lleva guion en el nombre: no se puede importar normal."""
    import importlib.util
    ruta = pathlib.Path(__file__).resolve().parent / "render-pdfs.py"
    spec = importlib.util.spec_from_file_location("render_pdfs", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def de_la_planilla(raiz: pathlib.Path, ident: dict, args: argparse.Namespace) -> list[str]:
    """Fecha de solicitud, mes de carga y régimen desde la planilla de SIGB. (líneas que decir)

    Los toma ANTES de leer nada, para que el régimen esté en `paquete.json` —y
    de ahí en cada ficha— cuando se evalúa. En el primer análisis real se
    escribió tarde y el Cuadro de División entero salió «no aplica».

    Lo que se pasa por línea de comandos manda sobre la planilla, y lo que ya
    estaba en `paquete.json` también —salvo una fecha que era un supuesto—: la
    planilla completa lo que falta, no pisa. Si difieren, se dice.
    """
    from comun import cargar_herramienta

    sigb = cargar_herramienta("parsear-sigb")
    planilla, avisos = sigb.elegir(sigb.buscar(raiz))
    if planilla is None:
        return [f"✗ {a}" for a in avisos] or [
            "sin planilla de SIGB: la fecha, el mes y el régimen se cargan por línea de comandos"]
    try:
        salida = sigb.parsear(planilla)
    except ValueError as e:
        return [f"✗ la planilla de SIGB no se puede leer: {e}"]
    lineas = [f"planilla de SIGB: {planilla.relative_to(raiz).as_posix()}"] + [f"  ! {a}" for a in avisos]
    if salida.get("cooperativa") and not sigb.misma_cooperativa(salida["cooperativa"], raiz.name):
        lineas.append(f"  ! la planilla dice «{salida['cooperativa']}» y la carpeta es «{raiz.name}»: "
                      f"¿es la planilla de este paquete?")
    for clave, opcion in (("fecha_solicitud", "--fecha-solicitud"), ("mes_carga", "--mes-carga"),
                          ("regimen", "--regimen")):
        valor, por_comando, guardado = salida.get(clave), getattr(args, clave), ident.get(clave)
        if not valor:
            continue
        if por_comando:
            if por_comando != valor:
                lineas.append(f"  ! {clave}: la línea de comandos dice {por_comando} y la planilla {valor} "
                              f"— manda la línea de comandos")
            continue
        supuesto = clave == "fecha_solicitud" and not ident.get("fecha_solicitud_confirmada")
        if guardado and guardado != valor and not supuesto:
            lineas.append(f"  ! {clave}: paquete.json tiene {guardado} y la planilla dice {valor} — queda "
                          f"{guardado}. Si vale la planilla: {opcion} {valor}")
            continue
        if guardado != valor:
            lineas.append(f"  {clave} {valor}, de la planilla")
        ident[clave] = valor
        if clave == "fecha_solicitud":
            ident["fecha_solicitud_confirmada"] = True
    if salida.get("sin_reconocer"):
        lineas.append(f"  ! {len(salida['sin_reconocer'])} renglón(es) de la planilla no se entendieron: "
                      + " · ".join(salida["sin_reconocer"][:3]))
    return lineas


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

    # El padron de GAPEV sale del area de lectura ANTES de inventariar, asi que
    # `inventario.paginas` no lo cuenta y sus paginas no se renderizan nunca.
    ap_mod = cargar_detector()
    lee_script = []
    if ap_mod:
        padrones = ap_mod.buscar(raiz)
        lee_script = [{"ruta": q.relative_to(raiz).as_posix(), "documento": clave}
                      for q, clave in padrones]
        if padrones:
            print()
            print(f"  {len(padrones)} archivo(s) que lee un script, no el agente — "
                  f"su dato lo saca un programa, gratis y exacto")
            for pdf, clave in padrones:
                print(f"      {pdf.relative_to(raiz).as_posix()}  ->  {clave}")
            print("    se quedan donde están y no se renderizan: "
                  "los excluye `lee: script` del catálogo, no su ubicación")

    # Antes de inventariar: las páginas que sobran no se cuentan ni se leen.
    de_script = [q for q, _clave in (padrones if ap_mod else [])]
    borrar_renders_de_scripts(de_script, raiz, args.aplicar)

    inv, pendientes = inventariar(raiz)
    # `inventariar` anota todo PDF sin `.jpg` como pendiente de render. Los que
    # lee un script no lo están: sin este filtro el padrón de GAPEV se
    # renderizaba igual, hoja por hoja, y quedaban 18 imágenes en la carpeta.
    resueltos = {q.resolve() for q in de_script}
    sobraban = [p for p in pendientes if p.resolve() in resueltos]
    pendientes = [p for p in pendientes if p.resolve() not in resueltos]
    inv["sin_renderizar"] -= len(sobraban)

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
                print("    datos tomados de db/cooperativa.json, que ya estaba analizado")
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
    print()
    for linea in de_la_planilla(raiz, ident, args):
        print(f"  {linea}")
    if args.fecha_solicitud:
        ident["fecha_solicitud"] = args.fecha_solicitud
        ident["fecha_solicitud_confirmada"] = True
    if args.mes_carga:
        ident["mes_carga"] = args.mes_carga
    if args.regimen:
        ident["regimen"] = args.regimen

    # Los PDF que lee un script, anotados donde todos miran. `lee: script` evita
    # que se rendericen, pero no borra los renders que ya estaban de antes: en
    # P11 quedaban 13 páginas del padrón, el guardia del disco exigía que
    # alguien las nombrara, y un lector terminó nombrándolas como un `gapev`
    # vacío que después bloqueó la carga del padrón. Con esto los guardias no
    # las cuentan y el lector no tiene por qué verlas.
    inv["lee_script"] = lee_script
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
        print(f"\n  falta cargar: {', '.join(falta)} — son datos del paquete: van en la "
              f"planilla de SIGB, o por línea de comandos")

    # Un paquete sin una sola pagina para leer: es lo honesto que hay que decirle
    # al analista, y pasa de verdad — un paquete del corpus trae SOLO la impresion
    # del padron, asi que no llego ningun recaudo todavia.
    if not inv["paginas"]:
        print("")
        print("  ✗ este paquete no tiene ni una página para leer. Si lo único "
              "que llegó")
        print("      fue la impresión de GAPEV, los recaudos todavía no están: no hay")
        print("      nada que analizar hasta que la cooperativa los mande.")
    for _x in ramal_gapev(raiz, args.aplicar) if not args.aplicar else []:
        print(f"  {_x}")
    if not args.aplicar:
        print(f"\n  escribiría {pq.relative_to(raiz).as_posix()}")
        return 0

    db.mkdir(exist_ok=True)
    pq.write_bytes((json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(f"\n  escrito {pq.relative_to(raiz).as_posix()}")

    # El ramal de GAPEV: parsear el padron apartado y cargarlo en las fichas. Va
    # DESPUES de escribir paquete.json porque `cargar-gapev.py` escribe en las
    # fichas, que ya tienen que existir.
    _lineas = ramal_gapev(raiz, True)
    if _lineas:
        print("")
        print("  el padrón de GAPEV:")
        for _x in _lineas:
            print(f"      {_x}")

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
