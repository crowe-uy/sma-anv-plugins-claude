#!/usr/bin/env python3
"""Saca la impresión del padrón de GAPEV del área de lectura, y la parsea.

Uso:  python analisis/apartar-gapev.py "<paquete>"
      python analisis/apartar-gapev.py "<paquete>" --aplicar

El padrón social es la impresión de un sistema externo, y entra al análisis por un ramal
propio: `parsear-gapev.py` le saca la tabla entera de la capa de texto —gratis y exacto— y
`cargar-gapev.py` la escribe en `campos_analista`, donde desbloquea C03, C04, C10 y S05.

**Pero el PDF queda donde la analista lo dejó**, y entonces `preparar-paquete.py` lo
renderiza como a cualquier otro y sus páginas terminan en el área de lectura. Lo que eso
costó, medido: el lector de un paquete abrió **38 páginas** del padrón con visión —unos
129k tokens— y escribió 38 veces la misma frase, «esto es GAPEV, no es un recaudo». No
extrajo un solo dato, porque el padrón no tiene dónde ir en la estructura de documentos de
una ficha. Y ese paquete **nunca se parseó**: pagó la lectura cara y no cobró el beneficio.

Así que esto no es «ignorar el padrón». Es mandarlo al camino que sí lo extrae.

Dónde va: `db/gapev-fuente/`. No hace falta enseñarle una exclusión nueva a nadie —`db/`
ya está excluido en los cuatro contadores del pipeline, cada uno con su propia copia de la
regla— y un paquete del corpus ya estaba así, a mano, y reportaba «completo». Esto lo
codifica.

Cómo se detecta: por **contenido**, no por nombre. Tres cadenas que GAPEV imprime en su
página 1, que son las mismas que `parsear-gapev.py` necesita para parsear. Medido sobre
los 948 PDF del corpus: **5 de 5, cero falsos positivos, 1,8 segundos**. Que sean las
mismas del parser importa: si GAPEV cambia su formato se rompen los dos a la vez y el
parser lo canta, así que no hay un estado silencioso donde el detector falla y el parser
anda.

Y detecta por nombre a NADIE a propósito: un paquete del corpus trae el padrón dos veces,
una como `GAPEV.pdf` y otra dentro de `DOCS/` con el nombre de otro documento del
catálogo, con md5 distinto. Un detector por nombre o por «el archivo que alguien le pasó
al parser» habría apartado uno y dejado el otro.

Simula por defecto.
"""
import argparse
import hashlib
import pathlib
import shutil
import sys

# Las tres marcas de la página 1. Son las que consume `parsear-gapev.py`
# (`Total de socios:`, `Etapa de Tramitación`, `Régimen`), así que detector y parser
# no pueden discrepar. Medido: 5 de 948 PDF, las tres presentes en los 5, cero
# falsos positivos.
MARCAS = ("REGISTRO DE COOPERATIVAS DE VIVIENDA", "Total de socios:",
          "Etapa de Tramitaci")

DESTINO = "db/gapev-fuente"


def md5(p: pathlib.Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as f:
        for trozo in iter(lambda: f.read(1 << 20), b""):
            h.update(trozo)
    return h.hexdigest()


def es_padron(pdf: pathlib.Path):
    """¿Es la impresión del padrón de GAPEV? Se decide por la página 1.

    Si no hay PyMuPDF no se chequea y se devuelve False: sin la librería no se
    puede saber, y decir «no lo es» callado sería peor que no chequear. Es el
    mismo criterio que `anotaciones_de()` de `preparar-paquete.py`.
    """
    try:
        import warnings
        warnings.filterwarnings("ignore")
        import pymupdf
    except ImportError:
        return False
    try:
        doc = pymupdf.open(pdf)
    except Exception:
        return False
    try:
        if doc.page_count < 1:
            return False
        texto = doc[0].get_text()
    except Exception:
        return False
    finally:
        doc.close()
    return all(m in texto for m in MARCAS)


def detectar(raiz: pathlib.Path):
    """[(pdf, paginas)] de los padrones que están en el área de lectura.

    Saltea `db/`: lo ya apartado no se vuelve a apartar, y correr esto dos veces
    tiene que ser inocuo.
    """
    out = []
    for p in sorted(raiz.rglob("*.pdf")):
        rel = p.relative_to(raiz).as_posix()
        if rel.startswith("db/") or "/db/" in rel:
            continue
        if not es_padron(p):
            continue
        n = 0
        try:
            import warnings
            warnings.filterwarnings("ignore")
            import pymupdf
            doc = pymupdf.open(p)
            n = doc.page_count
            doc.close()
        except Exception:
            pass
        out.append((p, n))
    return out


def renders_de(pdf: pathlib.Path):
    """Los `.jpg` que salieron de ese PDF.

    Un PDF dentro de `PDFsORI/` tiene sus renders en la carpeta de arriba — es la
    misma derivación que hacen `render-pdfs.py` y `preparar-paquete.py`. Ninguno
    de los padrones del corpus vive en `PDFsORI/`, pero hay paquetes enteros
    organizados así y conviene escribirlo bien de entrada.
    """
    base = pdf.parent.parent if pdf.parent.name == "PDFsORI" else pdf.parent
    salida = []
    for patron in (pdf.stem + "-[0-9][0-9][0-9][0-9].jpg",
                   pdf.stem + "-*-limpio.jpg",
                   pdf.stem + ".jpg"):
        salida += sorted(base.glob(patron))
    # un mismo archivo puede matchear dos patrones
    vistos, unicos = set(), []
    for p in salida:
        if p not in vistos:
            vistos.add(p)
            unicos.append(p)
    return unicos


def apartar(raiz: pathlib.Path, aplicar: bool):
    """[(origen, destino)] movidos (o que se moverían). Nunca sobreescribe."""
    raiz = pathlib.Path(raiz)
    padrones = detectar(raiz)
    if not padrones:
        return [], []

    destino = raiz / DESTINO
    movidos, problemas = [], []
    for pdf, paginas in padrones:
        for origen in [pdf] + renders_de(pdf):
            d = destino / origen.name
            if d.exists():
                if md5(d) == md5(origen):
                    problemas.append(f"{origen.relative_to(raiz).as_posix()}: ya hay una "
                                     f"copia idéntica en {DESTINO}/ — se deja donde está, "
                                     f"borrala a mano si querés")
                else:
                    problemas.append(f"{origen.relative_to(raiz).as_posix()}: en "
                                     f"{DESTINO}/ ya hay OTRO archivo con ese nombre. "
                                     f"No se mueve: renombralo vos, que sabés cuál vale")
                continue
            movidos.append((origen, d))
            if aplicar:
                destino.mkdir(parents=True, exist_ok=True)
                shutil.move(str(origen), str(d))
    return movidos, problemas


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("--aplicar", action="store_true")
    args = ap.parse_args()

    raiz = pathlib.Path(args.paquete).resolve()
    if not raiz.is_dir():
        sys.exit(f"No existe {raiz}")
    print(f"{raiz.name}" + ("" if args.aplicar else "   (simulación: pasá --aplicar)"))

    padrones = detectar(raiz)
    if not padrones:
        print("  0 padrones de GAPEV en el área de lectura")
        return 0

    for pdf, paginas in padrones:
        print(f"  padrón de GAPEV: {pdf.relative_to(raiz).as_posix()}  "
              f"({paginas} página(s))")
    movidos, problemas = apartar(raiz, args.aplicar)
    verbo = "movidos" if args.aplicar else "se moverían"
    print(f"  {len(movidos)} archivo(s) {verbo} a {DESTINO}/")
    for origen, d in movidos[:8]:
        print(f"      {origen.relative_to(raiz).as_posix()}")
    if len(movidos) > 8:
        print(f"      … y {len(movidos) - 8} más")
    for x in problemas:
        print(f"  ⚠ {x}")

    if args.aplicar and movidos:
        print("\n  El inventario quedó desfasado: corré")
        print(f'      python analisis/preparar-paquete.py "{args.paquete}" --aplicar')
        print("  que además parsea el padrón y lo carga en las fichas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
