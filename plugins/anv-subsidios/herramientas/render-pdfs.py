"""Renderiza a JPG las páginas de los PDF que no tienen sus .jpg al lado.

pdftoppm no está instalado en este entorno, pero PyMuPDF sí. Los paquetes que
llegan sólo como PDF (P4) quedan ilegibles para el análisis con visión
hasta que existen los renders por página, que es la convención del resto de
los casos.
"""
import pathlib
import sys

import pymupdf
from comun import en_area_de_lectura

DPI = 200

# El render de una pagina con anotaciones las imprime como si fueran tinta, y
# todo lo que lee este pipeline son renders: mirando la imagen es indetectable.
# Para una pagina asi se escribe TAMBIEN una version sin anotaciones, y el
# extractor compara las dos. Es un parametro de PyMuPDF, no un proyecto.
#
# No es teorico: un F20 llego con una `X` puesta en «Situacion de Novacion» el
# dia DESPUES de que los socios lo firmaran, y una planilla casa-socio con 27
# trazos a mano tapando cuatro nombres. La capa de texto delato lo primero
# —los nombres originales seguian debajo— pero un trazo dibujado no deja texto:
# para eso hace falta la imagen limpia.
SUFIJO_LIMPIO = "-limpio"


def renderizar(pdf: pathlib.Path, destino: pathlib.Path) -> list:
    doc = pymupdf.open(pdf)
    base = pdf.stem
    salidas = []
    for i, pagina in enumerate(doc, start=1):
        jpg = destino / ("%s-%04d.jpg" % (base, i))
        if not jpg.exists():
            pix = pagina.get_pixmap(dpi=DPI)
            pix.save(jpg, jpg_quality=88)
        salidas.append(jpg)

        # Solo si la pagina tiene anotaciones. Un render de mas por pagina
        # limpia seria duplicar el paquete por nada.
        try:
            tiene = any(True for _ in (pagina.annots() or []))
        except Exception:
            tiene = False
        if not tiene:
            continue
        limpio = destino / ("%s-%04d%s.jpg" % (base, i, SUFIJO_LIMPIO))
        if not limpio.exists():
            pix = pagina.get_pixmap(dpi=DPI, annots=False)
            pix.save(limpio, jpg_quality=88)
        salidas.append(limpio)
    doc.close()
    return salidas


def tiene_anotaciones(pdf: pathlib.Path) -> bool:
    try:
        doc = pymupdf.open(pdf)
    except Exception:
        return False
    try:
        for pagina in doc:
            if any(True for _ in (pagina.annots() or [])):
                return True
    except Exception:
        pass
    finally:
        doc.close()
    return False


_DET = None


def _lee_un_script(pdf):
    """¿El catalogo dice que a este PDF lo lee un script? (None si no se sabe)"""
    global _DET
    if _DET is None:
        import importlib.util
        ruta = pathlib.Path(__file__).resolve().parent / "lee-un-script.py"
        if not ruta.exists():
            _DET = False
        else:
            spec = importlib.util.spec_from_file_location("lee_un_script", ruta)
            _DET = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(_DET)
    if _DET is False:
        return None
    return _DET.que_documento_es(pdf)


def main(raiz):
    raiz = pathlib.Path(raiz)
    total_pdf = total_jpg = total_limpios = 0
    for pdf in sorted(raiz.rglob("*.pdf")):
        # `db/` no es area de lectura: ahi viven las fichas y el padron de GAPEV
        # apartado, que entra al analisis por otro camino. Era el unico script del
        # pipeline sin esta exclusion —los otros cuatro contadores la tienen— y
        # `CLAUDE.md` documenta correrlo suelto, asi que sin esto un
        # `render-pdfs.py "<paquete>"` despues del apartado volvia a abrir el PDF
        # del padron.
        rel = pdf.relative_to(raiz).as_posix()
        if not en_area_de_lectura(rel) or "/db/" in rel:
            continue
        # Y un documento que el catalogo declara `lee: script` tampoco se
        # renderiza: sus datos los saca un parser de la capa de texto, asi que
        # sus paginas no tienen que existir como `.jpg` ni entrar al area de
        # lectura. Antes esto se lograba MOVIENDO el archivo adentro de `db/`
        # —la exclusion de arriba— y el PDF desaparecia de donde la analista lo
        # habia dejado. Ahora se queda, y lo que lo excluye es lo que declara.
        if _lee_un_script(pdf):
            continue
        # Un PDF dentro de PDFsORI ya tiene sus jpg en la carpeta de arriba.
        destino = pdf.parent.parent if pdf.parent.name == "PDFsORI" else pdf.parent
        ya = (list(destino.glob(pdf.stem + "-*.jpg"))
              or (destino / (pdf.stem + ".jpg")).exists())
        # Un PDF ya renderizado se vuelve a abrir SOLO si tiene anotaciones y le
        # falta la version limpia. Sin esto, los paquetes que ya estaban
        # renderizados nunca la tendrian: el render limpio llego despues.
        if ya:
            if not tiene_anotaciones(pdf):
                continue
            faltan = [f for f in destino.glob(pdf.stem + "-*.jpg")
                      if not f.stem.endswith(SUFIJO_LIMPIO)
                      and not (destino / (f.stem + SUFIJO_LIMPIO + ".jpg")).exists()]
            if not faltan:
                continue
        salidas = renderizar(pdf, destino)
        limpios = [x for x in salidas if x.stem.endswith(SUFIJO_LIMPIO)]
        total_pdf += 0 if ya else 1
        total_jpg += 0 if ya else len(salidas)
        total_limpios += len(limpios)
        if ya:
            print("%s -> %d página(s) sin anotaciones (el PDF trae marcas dibujadas "
                  "encima)" % (pdf.relative_to(raiz), len(limpios)))
        else:
            print("%s -> %d páginas%s" % (
                pdf.relative_to(raiz), len(salidas),
                "  (%d sin anotaciones)" % len(limpios) if limpios else ""))
    print("%d PDF renderizados, %d páginas%s" % (
        total_pdf, total_jpg,
        ",  %d render(s) limpio(s) de páginas con anotaciones" % total_limpios
        if total_limpios else ""))


if __name__ == "__main__":
    main(sys.argv[1])
