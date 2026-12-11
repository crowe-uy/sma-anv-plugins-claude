"""Paquetes sintéticos para probar los fusionadores y `estado-paquete.py`.

Todo lo de acá se inventa en el momento: nada sale de `casos/`. Lo que hace
falta con forma de ficha real sale de `referencia/ejemplo-socio.json`, que está
anonimizado.
"""

from __future__ import annotations

import datetime
import json
import os
import pathlib
import re
import subprocess
import sys
import zipfile
from xml.sax.saxutils import escape

from conftest import HERRAMIENTAS

IDENT = {"cooperativa": "COOPERATIVA EJEMPLO (DEPARTAMENTO)", "departamento": "DEPARTAMENTO",
         "regimen": "propietarios", "mes_carga": "2026-12", "fecha_solicitud": "2026-11-20"}


def escribir(ruta: pathlib.Path, datos: dict, mtime: float | None = None) -> None:
    """JSON a disco, con la fecha de modificación que se pida."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    if mtime is not None:
        os.utime(ruta, (mtime, mtime))


def leer(ruta: pathlib.Path) -> dict:
    """JSON de disco."""
    return json.loads(ruta.read_text(encoding="utf-8"))


def correr(script: str, *args: str) -> subprocess.CompletedProcess:
    """Una herramienta, como la corre la skill."""
    return subprocess.run([sys.executable, str(HERRAMIENTAS / f"{script}.py"), *args],
                          capture_output=True, timeout=300, encoding="utf-8", errors="replace")


def ficha(catalogo: dict, unidad: str, sin: tuple[str, ...] = (), evaluada: bool = True) -> dict:
    """Una ficha mínima que valida: todos los controles del nivel, en revisión."""
    nivel = "C" if unidad == "cooperativa" else "S"
    ident = dict(IDENT, **({} if nivel == "C" else {"socio": int(unidad.split("-")[1])}))
    controles = {cid: {"estado": "revision_humana", "efecto": c.get("efecto"),
                       "decide": c.get("decide"), "hallazgo": "Sintético."}
                 for cid, c in catalogo.items() if cid.startswith(nivel) and cid not in sin}
    return {"schema_version": "1.2", "tipo": "cooperativa" if nivel == "C" else "socio",
            "generado": "2026-12-01T00:00:00Z", "actualizado": "2026-12-01T00:00:00Z",
            "identificacion": ident, "estado": {"resultado": "en_analisis", "ronda": 1},
            "documentos": {}, "controles": controles if evaluada else {}}


def mecanico_de(catalogo: dict, unidad: str, sin: tuple[str, ...] = ()) -> dict:
    """Un `mecanico.json` que le deja todo al agente, salvo lo que se pida sacar."""
    nivel = "C" if unidad == "cooperativa" else "S"
    return {"controles": {}, "campos_analista": {},
            "para_el_agente": [cid for cid in sorted(catalogo)
                               if cid.startswith(nivel) and cid not in sin]}


def paquete(raiz: pathlib.Path, ident: dict | None = None, leidas: tuple[str, ...] = ()) -> pathlib.Path:
    """`db/paquete.json` con un socio, y la lectura hecha de las unidades que se pidan."""
    escribir(raiz / "db/paquete.json",
             {"identificacion": IDENT if ident is None else ident, "inventario": {"socios": [99]}})
    for u in leidas:
        escribir(raiz / f"db/extraido/{u}/lectura.json", {"documentos": {}, "diferidos": []}, 1000)
    return raiz


# --- una unidad leída de verdad, para correr el pipeline de punta a punta ---

def dato(valor, archivo: str, confianza: float = 0.95) -> dict:
    """Un dato extraído, con su evidencia."""
    return {"valor": valor, "confianza": confianza, "origen": "extraido",
            "evidencia": {"archivo": archivo, "pagina": 1}}


def lectura_f21(total: int = 1000, archivo: str = "99/f21-0001.jpg") -> dict:
    """Un fragmento de lectura de socio con un F21 de una página."""
    return {"documentos": {"f21": {"estado": "revision_humana", "versiones": [{
        "v": 1, "recibido": "2026-11-20",
        "archivos": [{"ruta": archivo, "paginas": [1], "naturaleza": "escaneado",
                      "nivel": "socio", "socio": int(archivo.split("/")[0])}],
        "datos": {"egresos": dato({"alimentacion": total, "total": total}, archivo)},
    }]}}, "diferidos": []}


def poner_paginas(raiz: pathlib.Path, lectura: dict) -> None:
    """Las páginas que nombra un fragmento, en disco."""
    for doc in lectura["documentos"].values():
        for v in doc["versiones"]:
            for a in v.get("archivos") or []:
                p = raiz / a["ruta"]
                p.parent.mkdir(parents=True, exist_ok=True)
                if not p.exists():
                    p.write_bytes(f"página sintética {a['ruta']}".encode())


def leido(raiz: pathlib.Path, unidad: str, lectura: dict) -> None:
    """Lo que deja el lector: las páginas en disco y su fragmento."""
    poner_paginas(raiz, lectura)
    escribir(raiz / f"db/extraido/{unidad}/lectura.json", lectura)


def juicio_del_agente(raiz: pathlib.Path, unidad: str, hallazgo: str = "Sintético: lo mira la analista.") -> dict:
    """Lo que escribiría el evaluador: un veredicto por cada control de `para_el_agente`."""
    mec = leer(raiz / f"db/evaluado/{unidad}/mecanico.json")
    juicio = {"controles": {cid: {"estado": "revision_humana", "hallazgo": hallazgo}
                            for cid in mec.get("para_el_agente") or []}}
    escribir(raiz / f"db/evaluado/{unidad}/juicio.json", juicio)
    return juicio


def paquete_leido(raiz: pathlib.Path, total: int = 1000) -> pathlib.Path:
    """Un paquete de un socio con la lectura hecha del cabezal y del socio."""
    paquete(raiz)
    leido(raiz, "cooperativa", {"documentos": {}, "diferidos": []})
    leido(raiz, "socio-99", lectura_f21(total))
    return raiz


def evaluar(raiz: pathlib.Path, *unidades: str) -> None:
    """`preevaluar.py`, el agente sintético y `fusionar-evaluado.py`, unidad por unidad."""
    for u in unidades:
        r = correr("preevaluar", str(raiz), "--unidad", u, "--aplicar")
        assert r.returncode == 0, r.stdout + r.stderr
        juicio_del_agente(raiz, u)
        r = correr("fusionar-evaluado", str(raiz), "--unidad", u, "--aplicar")
        assert r.returncode == 0, r.stdout + r.stderr


def analizado(raiz: pathlib.Path, total: int = 1000) -> pathlib.Path:
    """Un paquete de punta a punta: leído, fundido, evaluado y con el visor."""
    paquete_leido(raiz, total)
    r = correr("fusionar-extraido", str(raiz), "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    r = correr("derivar-manifiesto", str(raiz), "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    evaluar(raiz, "cooperativa", "socio-99")
    r = correr("generar-ficha", str(raiz))
    assert r.returncode == 0, r.stdout + r.stderr
    return raiz


# --- la planilla de SIGB, armada en el momento -------------------------------

_XLSX_TIPOS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/xl/workbook.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    '<Override PartName="/xl/worksheets/sheet1.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
    '<Override PartName="/xl/sharedStrings.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
    "</Types>"
)
_XLSX_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
    'officeDocument" Target="xl/workbook.xml"/></Relationships>'
)
_XLSX_LIBRO_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
    'worksheet" Target="worksheets/sheet1.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
    'sharedStrings" Target="sharedStrings.xml"/></Relationships>'
)
_NS_HOJA = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'


def serie(iso: str, desde_1904: bool = False) -> int:
    """La fecha como número de serie de Excel, que es como la guarda."""
    base = datetime.date(1904, 1, 1) if desde_1904 else datetime.date(1899, 12, 30)
    return (datetime.date.fromisoformat(iso) - base).days


def armar_xlsx(ruta: pathlib.Path, celdas: dict[str, object], desde_1904: bool = False,
               en_linea: bool = False) -> pathlib.Path:
    """Un `.xlsx` mínimo de una hoja: `{"A1": "Cooperativa:", "B4": serie("2026-11-20")}`.

    El texto va a `sharedStrings`, como lo guarda Excel (o dentro de la celda,
    con `en_linea`); los números como número y los booleanos como booleano.
    """
    compartidas: list[str] = []
    filas: dict[int, list[str]] = {}
    for ref, valor in sorted(celdas.items(), key=lambda kv: (int(re.sub(r"\D", "", kv[0])),
                                                              len(kv[0]), kv[0])):
        fila = int(re.sub(r"\D", "", ref))
        if isinstance(valor, bool):
            c = f'<c r="{ref}" t="b"><v>{int(valor)}</v></c>'
        elif isinstance(valor, (int, float)):
            c = f'<c r="{ref}"><v>{valor}</v></c>'
        elif en_linea:
            c = f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(valor)}</t></is></c>'
        else:
            compartidas.append(valor)
            c = f'<c r="{ref}" t="s"><v>{len(compartidas) - 1}</v></c>'
        filas.setdefault(fila, []).append(c)
    hoja = "".join(f'<row r="{r}">{"".join(cs)}</row>' for r, cs in sorted(filas.items()))
    sst = "".join(f'<si><t xml:space="preserve">{escape(t)}</t></si>' for t in compartidas)
    pr = '<workbookPr date1904="1"/>' if desde_1904 else "<workbookPr/>"
    libro = (f'<workbook {_NS_HOJA} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/'
             f'relationships">{pr}<sheets><sheet name="Hoja1" sheetId="1" r:id="rId1"/></sheets></workbook>')
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _XLSX_TIPOS)
        z.writestr("_rels/.rels", _XLSX_RELS)
        z.writestr("xl/workbook.xml", libro)
        z.writestr("xl/_rels/workbook.xml.rels", _XLSX_LIBRO_RELS)
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet {_NS_HOJA}><sheetData>{hoja}</sheetData></worksheet>")
        z.writestr("xl/sharedStrings.xml", f'<sst {_NS_HOJA} count="{len(compartidas)}">{sst}</sst>')
    return ruta


def planilla(**cambios: object) -> dict[str, object]:
    """Las celdas de la planilla de SIGB completa, como la deja la analista.

    Con la forma del template: etiquetas en la columna A, valores en la B, la
    cuota en D2:E2 y la tabla de socios desde la fila 7. Un cambio en None
    borra la celda.
    """
    celdas: dict[str, object] = {
        "A1": "Cooperativa:", "B1": "COOPERATIVA EJEMPLO",
        "A2": "Tipo de cooperativa: ", "B2": "Usuarios", "D2": "Cuota préstamo sigb:", "E2": 324.78,
        "A3": "Tipo de calculador:", "B3": "FIDE 1 Usuarios AHP (U090)",
        "A4": "Fecha solicitud:", "B4": serie("2026-11-20"),
        "A5": "Mes carga:", "B5": "diciembre 2026",
        "A7": "Socios:", "B7": "Tipo", "C7": "Fecha última modif.", "D7": "Al día?",
        "A8": 43, "B8": "Modificación", "C8": serie("2026-06-15"), "D8": "Si",
        "A9": 95, "B9": "Nueva", "D9": "No",
    }  # fmt: skip
    for ref, valor in cambios.items():
        if valor is None:
            celdas.pop(ref, None)
        else:
            celdas[ref] = valor
    return celdas
