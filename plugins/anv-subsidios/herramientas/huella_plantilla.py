"""La huella de las plantillas de calculador: qué hay adentro y si cambió.

Una plantilla de calculador es un `.xlsx` que la ANV edita a mano. El generador
de calculadores va a escribir en celdas por su dirección (`D40`, `INGRESOS!B8`):
si la ANV mueve una fila o cambia una fórmula, escribiría en la celda
equivocada y nadie lo notaría. Para eso está la huella: un hash de lo que hace
que la plantilla sea ESA plantilla —las fórmulas, los rótulos, las constantes
que quedan, los rangos con nombre, las celdas que existen y las combinadas—,
guardado en `plantillas/calculadores/huellas.json`.

`verificar(codigo)` compara la plantilla del plugin contra su huella y dice, en
castellano, qué sección cambió. Lee con `zipfile` y `ElementTree`, sólo para
leer: reescribir una hoja con ElementTree la daña (ver `limpiar-plantilla.py`).

Módulo, no script: lo importan `limpiar-plantilla.py`, los tests y el generador.
"""

from __future__ import annotations

import hashlib
import io
import json
import pathlib
import re
import xml.etree.ElementTree as ET
import zipfile

PLUGIN = pathlib.Path(__file__).resolve().parent.parent
CARPETA = PLUGIN / "plantillas/calculadores"
HUELLAS = CARPETA / "huellas.json"
CODIGOS = ("2222", "2223", "2224", "2225")

_NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
_M = "{" + _NS["m"] + "}"
_R = "{" + _NS["r"] + "}"


class PlantillaCambiada(Exception):
    """La plantilla del plugin no coincide con su huella."""


def _texto(si: ET.Element) -> str:
    return "".join(t.text or "" for t in si.iter(_M + "t"))


def leer_estructura(datos: bytes) -> dict:
    """Lo que identifica a una plantilla, como un dict de JSON.

    `{"hojas": {"CALCULADOR": {"formulas": {...}, "textos": {...}, "constantes": {...},
    "celdas": [...], "combinadas": [...]}}, "nombres": [...]}`. Las celdas con
    valor en caché de una fórmula no cuentan: la fórmula es lo que importa.
    """
    with zipfile.ZipFile(io.BytesIO(datos)) as z:
        libro = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        destino = {r.get("Id"): r.get("Target") for r in rels.iter("{" + _NS["rel"] + "}Relationship")}
        compartidas: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            sst = ET.fromstring(z.read("xl/sharedStrings.xml"))
            compartidas = [_texto(si) for si in sst.iter(_M + "si")]

        hojas: dict[str, dict] = {}
        for h in libro.find("m:sheets", _NS):
            ruta = destino[h.get(_R + "id")].lstrip("/")
            ruta = ruta if ruta.startswith("xl/") else "xl/" + ruta
            raiz = ET.fromstring(z.read(ruta))
            formulas: dict[str, list] = {}
            textos: dict[str, str] = {}
            constantes: dict[str, str] = {}
            celdas: list[str] = []
            for c in raiz.iter(_M + "c"):
                ref = c.get("r")
                celdas.append(ref)
                f = c.find("m:f", _NS)
                v = c.find("m:v", _NS)
                tipo = c.get("t")
                if f is not None:
                    formulas[ref] = [f.get("t") or "", f.get("si") or "", f.get("ref") or "", f.text or ""]
                elif tipo == "s" and v is not None:
                    textos[ref] = compartidas[int(v.text)]
                elif tipo == "inlineStr":
                    textos[ref] = _texto(c.find("m:is", _NS))
                elif v is not None and tipo in (None, "n"):
                    constantes[ref] = v.text or ""
            combinadas = sorted(m.get("ref") for m in raiz.iter(_M + "mergeCell"))
            hojas[h.get("name")] = {
                "formulas": formulas,
                "textos": textos,
                "constantes": constantes,
                "celdas": celdas,
                "combinadas": combinadas,
            }
        nombres = sorted(
            f"{d.get('name')}|{d.get('localSheetId') or ''}|{d.text or ''}"
            for d in libro.iter(_M + "definedName")
        )
    return {"hojas": hojas, "nombres": nombres}


def _hash(objeto: object) -> str:
    canonico = json.dumps(objeto, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonico.encode("utf-8")).hexdigest()


def secciones(estructura: dict) -> dict[str, str]:
    """Un hash por sección, para poder decir QUÉ cambió y no sólo que cambió."""
    out = {"nombres": _hash(estructura["nombres"])}
    for hoja, partes in estructura["hojas"].items():
        for parte, valor in partes.items():
            out[f"{hoja}/{parte}"] = _hash(valor)
    return dict(sorted(out.items()))


def huella(datos: bytes) -> dict:
    """La huella de una plantilla: el hash total y el de cada sección."""
    parcial = secciones(leer_estructura(datos))
    return {"sha256": _hash(parcial), "secciones": parcial}


def codigo_de(datos: bytes) -> str:
    """El código que dice la plantilla en `CALCULADOR!A1` (el rango con nombre `TipoCALC`)."""
    celda = leer_estructura(datos)["hojas"].get("CALCULADOR", {}).get("constantes", {}).get("A1", "")
    return re.sub(r"\.0+$", "", celda)


def cargar_huellas(ruta: pathlib.Path = HUELLAS) -> dict[str, dict]:
    """Lo guardado en `huellas.json`: `{codigo: {"sha256": ..., "secciones": {...}}}`."""
    return json.loads(ruta.read_text(encoding="utf-8"))


def ruta_plantilla(codigo: str, carpeta: pathlib.Path = CARPETA) -> pathlib.Path:
    """`plantillas/calculadores/<codigo>.xlsx`."""
    return carpeta / f"{codigo}.xlsx"


def diferencias(datos: bytes, esperada: dict) -> list[str]:
    """Qué secciones de `datos` no coinciden con la huella `esperada` (vacío si coincide)."""
    actual = huella(datos)
    if actual["sha256"] == esperada["sha256"]:
        return []
    ahora, antes = actual["secciones"], esperada["secciones"]
    return [
        f"cambió «{k}»" if k in ahora and k in antes else f"«{k}» {'ya no está' if k not in ahora else 'es nueva'}"
        for k in sorted(set(ahora) | set(antes))
        if ahora.get(k) != antes.get(k)
    ]


def verificar(codigo: str, carpeta: pathlib.Path = CARPETA, huellas: pathlib.Path | None = None) -> list[str]:
    """Los motivos por los que la plantilla `codigo` no coincide con su huella (vacío: está igual)."""
    ruta = ruta_plantilla(codigo, carpeta)
    todas = cargar_huellas(huellas or carpeta / "huellas.json")
    if codigo not in todas:
        return [f"no hay huella guardada para la plantilla {codigo}"]
    if not ruta.is_file():
        return [f"falta la plantilla {ruta.name}"]
    return diferencias(ruta.read_bytes(), todas[codigo])


def exigir(codigo: str, carpeta: pathlib.Path = CARPETA, huellas: pathlib.Path | None = None) -> pathlib.Path:
    """La ruta de la plantilla `codigo`, o `PlantillaCambiada` si no coincide con su huella.

    Es lo que llama el generador antes de escribir una sola celda.
    """
    motivos = verificar(codigo, carpeta, huellas)
    if motivos:
        raise PlantillaCambiada(
            f"la plantilla {codigo} cambió: revisá el mapeo de celdas antes de usarla ({'; '.join(motivos)})"
        )
    return ruta_plantilla(codigo, carpeta)
