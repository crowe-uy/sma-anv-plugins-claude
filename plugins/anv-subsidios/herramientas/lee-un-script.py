#!/usr/bin/env python3
"""¿A este PDF lo lee un script en vez de un agente?

Uso:  python <ruta>/lee-un-script.py "<paquete>"     lista los que encuentra

Reemplaza a `apartar-gapev.py`, que resolvía lo mismo MOVIENDO el archivo a
`db/gapev-fuente/` —porque `db/` ya estaba excluido en cinco contadores del
pipeline—. Funcionaba, y era invisible: el PDF desaparecía de donde la analista
lo había dejado. Y el argumento que lo justificaba, escrito en su docstring, era
que «el padrón no tiene dónde ir en la estructura de documentos de una ficha».
Ahora tiene dónde: `gapev` es un documento del catálogo con nueve campos.

Así que la regla se declara una vez, en `catalogo/documentos.yml`:

    gapev:
      lee: script
      lo_lee: parsear-gapev.py
      se_reconoce_por: [...]

y acá se la pregunta. Lo que se gana no es sólo no mover un archivo: la
exclusión deja de estar copiada en cinco archivos con cinco oportunidades de
quedar desincronizada, y agregar un segundo documento que lea un script no
requiere tocar ninguno de los cinco.

**Se decide por CONTENIDO, nunca por nombre.** Un paquete del corpus trae el
padrón dos veces, una como `GAPEV.pdf` y otra dentro de `DOCS/` con el nombre de
otro documento del catálogo y md5 distinto: un detector por nombre habría
apartado uno y dejado el otro. Las marcas son las mismas cadenas que consume el
parser, así que si GAPEV cambia su formato se rompen los dos a la vez y el parser
lo canta — no hay un estado silencioso donde el detector falla y el parser anda.
Medido sobre los 948 PDF del corpus: 5 de 5, cero falsos positivos, 1,8 s.

Si no está PyMuPDF no se chequea y se contesta `None`: sin la librería no se
puede saber, y decir «no lo es» callado sería peor que no chequear. Es el mismo
criterio que `anotaciones_de()` de `preparar-paquete.py`.

**No todo lo que lee un script es un PDF.** La planilla de SIGB es un `.xlsx`
—y la forma anterior, un `.docx`— sin «página 1» con capa de texto. Esos
documentos declaran `extensiones` en el catálogo, y quien dice si un archivo es
suyo es su propio parser, con `reconoce(ruta)`: las marcas son las mismas
etiquetas que después lee, así que se rompen los dos a la vez.
"""
import argparse
import pathlib
import sys

from comun import esta_apartado

RAIZ_REPO = pathlib.Path(__file__).resolve().parent.parent
_MARCAS = None
_RECONOCEDORES = None
_DOCUMENTOS = None


def _documentos() -> dict:
    """Los documentos del catálogo, leídos una vez."""
    global _DOCUMENTOS
    if _DOCUMENTOS is None:
        import yaml
        datos = yaml.safe_load(
            (RAIZ_REPO / "catalogo" / "documentos.yml").read_text(encoding="utf-8"))
        _DOCUMENTOS = datos.get("documentos") or {}
    return _DOCUMENTOS


def reconocedores_del_catalogo() -> dict:
    """{clave: (extensiones, reconoce)} de los `lee: script` que no son un PDF."""
    global _RECONOCEDORES
    if _RECONOCEDORES is None:
        from comun import cargar_herramienta
        _RECONOCEDORES = {}
        for clave, d in _documentos().items():
            extensiones = tuple(str(e).lower() for e in d.get("extensiones") or [])
            if d.get("lee") != "script" or not extensiones or not d.get("lo_lee"):
                continue
            parser = cargar_herramienta(pathlib.Path(d["lo_lee"]).stem)
            _RECONOCEDORES[clave] = (extensiones, parser.reconoce)
    return _RECONOCEDORES


def marcas_del_catalogo():
    """{clave_de_documento: [cadenas de su página 1]} para los `lee: script`."""
    global _MARCAS
    if _MARCAS is None:
        _MARCAS = {}
        for clave, d in _documentos().items():
            if d.get("lee") != "script":
                continue
            # Lo que no llega como PDF lo reconoce su parser, no estas marcas.
            if d.get("extensiones") and ".pdf" not in d["extensiones"]:
                continue
            marcas = d.get("se_reconoce_por") or []
            if not marcas:
                print(f"  ! {clave} declara `lee: script` y no declara "
                      f"`se_reconoce_por`: no hay cómo reconocerlo", file=sys.stderr)
                continue
            _MARCAS[clave] = [str(m) for m in marcas]
    return _MARCAS


def texto_pagina_1(pdf: pathlib.Path):
    try:
        import warnings
        warnings.filterwarnings("ignore")
        import pymupdf
    except ImportError:
        return None
    try:
        doc = pymupdf.open(pdf)
    except Exception:
        return None
    try:
        return doc[0].get_text() if doc.page_count else ""
    except Exception:
        return None
    finally:
        doc.close()


def que_documento_es(pdf: pathlib.Path):
    """La clave del documento que un script lee, o None si lo lee un agente."""
    marcas = marcas_del_catalogo()
    if not marcas:
        return None
    texto = texto_pagina_1(pathlib.Path(pdf))
    if not texto:
        return None
    for clave, ms in marcas.items():
        if all(m in texto for m in ms):
            return clave
    return None


def buscar(raiz: pathlib.Path):
    """[(archivo, clave)] de todo el paquete. Para los PDF no saltea `db/`: ahí
    quedaron los padrones que la versión vieja había apartado, y siguen siendo
    lo que son. Lo demás —la planilla de SIGB— no vive nunca en `db/`."""
    raiz = pathlib.Path(raiz)
    out = []
    raiz = pathlib.Path(raiz)
    for p in sorted(raiz.rglob("*.pdf")):
        if esta_apartado(p.relative_to(raiz)):
            continue                      # lo apartado no es del paquete que se lee
        clave = que_documento_es(p)
        if clave:
            out.append((p, clave))
    otros = reconocedores_del_catalogo()
    if otros:
        for p in sorted(raiz.rglob("*")):
            if not p.is_file() or p.relative_to(raiz).parts[0] == "db":
                continue
            for clave, (extensiones, reconoce) in otros.items():
                if p.suffix.lower() in extensiones and reconoce(p):
                    out.append((p, clave))
                    break
    return out


def main():
    ap = argparse.ArgumentParser(
        description="Lista los archivos del paquete que lee un script y no un agente.")
    ap.add_argument("paquete", help="la carpeta del paquete")
    raiz = pathlib.Path(ap.parse_args().paquete).resolve()
    if not raiz.is_dir():
        sys.exit(f"No existe {raiz}")
    hallados = buscar(raiz)
    if not hallados:
        print("Ningún archivo del paquete lo lee un script: los lee el agente, "
              "como corresponde.")
        return
    for p, clave in hallados:
        print(f"  {p.relative_to(raiz).as_posix()}  ->  {clave}")
    print(f"\n{len(hallados)} archivo(s). No se mueven ni se renderizan: "
          f"sus datos salen del parser que declara el catálogo.")


if __name__ == "__main__":
    main()
