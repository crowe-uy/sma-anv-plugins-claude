#!/usr/bin/env python3
"""Deja una plantilla de calculador lista para viajar con el plugin.

Uso:  python limpiar-plantilla.py "<calculador.xlsx | carpeta con calculadores>"
      python limpiar-plantilla.py "<...>" --aplicar [--destino <carpeta>]

Simula por defecto: dice qué sacaría de cada archivo. Con `--aplicar` escribe
`<codigo>.xlsx` en `plantillas/calculadores/` (o en `--destino`) y actualiza
`huellas.json` con la huella de cada una. El original no se toca.

Qué saca, y por qué:

- **Los datos de entrada.** Toda constante numérica de `VALORES` e `INGRESOS`
  (una cédula, un valor de UR de otro año) y de `CALCULADOR`, salvo el código de
  `A1` y los porcentajes fijos —un decimal entre 0 y 1, como el 20% de afectación
  de los FIDE—. La celda queda vacía y CONSERVA su estilo: las celdas de entrada
  se reconocen por el relleno.
- **Quién lo editó.** Creador y último editor (`docProps/core.xml`), la empresa
  (`app.xml`), los autores de los comentarios —también dentro del texto— y la
  carpeta del servidor donde se guardó (`absPath`).
- **Lo que Office guarda por su cuenta:** la miniatura (`thumbnail.emf`, que
  muestra la hoja tal como se vio al guardar) y la configuración de impresora
  (`printerSettings*.bin`, que lleva el usuario de Windows, el equipo y la ruta de
  red de la impresora).

Y pone `fullCalcOnLoad`: lo que la plantilla trae en caché ya no corresponde a
las celdas vacías, así que Excel recalcula todo al abrir.

NO reescribe ninguna hoja con un parser de XML. `ElementTree` elimina las
declaraciones de prefijos que no ve usadas (`x14ac`, `xr`…) mientras
`mc:Ignorable` las sigue nombrando, y Excel toma el archivo por dañado. Acá se
edita el texto de cada `<c>` con expresiones regulares y el resto de las partes
pasa byte a byte. Las fórmulas, los estilos, los rangos con nombre, las formas y
el dibujo no se tocan.

Se vuelve a correr cada vez que la ANV mande una plantilla nueva.
"""

from __future__ import annotations

import argparse
import io
import json
import pathlib
import re
import sys
import zipfile

import huella_plantilla as hp

AUTOR = "ANV"
_CELDA = re.compile(r'<c r="([A-Z]+\d+)"([^>]*?)(?:/>|>(.*?)</c>)', re.S)
_ABSPATH = re.compile(
    r"<mc:AlternateContent\b[^>]*>\s*<mc:Choice\b[^>]*>\s*<x15ac:absPath\b[^>]*/>\s*</mc:Choice>\s*</mc:AlternateContent>"
)
_TIPOS_NO_NUMERICOS =("s", "str", "b", "e", "inlineStr")


def _hojas(z: zipfile.ZipFile) -> dict[str, str]:
    """`{nombre de la hoja: ruta de su XML}`, leyendo sólo el orden de `workbook.xml`."""
    libro = z.read("xl/workbook.xml").decode("utf-8")
    rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    destino = {}
    for r in re.findall(r"<Relationship\b[^>]*>", rels):
        ident = re.search(r'Id="([^"]+)"', r)
        meta = re.search(r'Target="([^"]+)"', r)
        if ident and meta:
            destino[ident.group(1)] = meta.group(1).lstrip("/")
    out = {}
    for h in re.findall(r"<sheet\b[^>]*>", libro):
        nombre = re.search(r'name="([^"]*)"', h)
        rid = re.search(r'r:id="([^"]+)"', h)
        if nombre and rid:
            ruta = destino[rid.group(1)]
            out[nombre.group(1)] = ruta if ruta.startswith("xl/") else "xl/" + ruta
    return out


def _es_porcentaje_fijo(valor: str) -> bool:
    try:
        return 0 < float(valor) < 1
    except ValueError:
        return False


def vaciar_entradas(xml: str, hoja: str, conservar: frozenset[str]) -> tuple[str, list[str]]:
    """Vacía las constantes numéricas de una hoja, dejando el estilo.

    Devuelve el XML y las direcciones que vació (`HOJA!B6`). En `CALCULADOR` se
    conservan `A1`, los porcentajes fijos y lo que diga `conservar`.
    """
    vaciadas: list[str] = []

    def cambiar(m: re.Match) -> str:
        ref, atributos, cuerpo = m.group(1), m.group(2), m.group(3)
        if not cuerpo or "<f" in cuerpo:
            return m.group(0)
        tipo = re.search(r'\bt="(\w+)"', atributos)
        if tipo and tipo.group(1) in _TIPOS_NO_NUMERICOS:
            return m.group(0)
        v = re.search(r"<v>([^<]*)</v>", cuerpo)
        if not v:
            return m.group(0)
        if hoja == "CALCULADOR" and (
            ref == "A1" or f"{hoja}!{ref}" in conservar or _es_porcentaje_fijo(v.group(1))
        ):
            return m.group(0)
        vaciadas.append(f"{hoja}!{ref}")
        sin_tipo = re.sub(r'\s+t="\w+"', "", atributos)
        return f'<c r="{ref}"{sin_tipo}/>'

    return _CELDA.sub(cambiar, xml), vaciadas


def _sin_impresora(xml: str) -> str:
    """Saca la referencia a la configuración de impresora de `<pageSetup>`."""
    return re.sub(r'(<pageSetup\b[^>]*?)\s+r:id="[^"]*"', r"\1", xml)


def limpiar(datos: bytes, conservar: frozenset[str] = frozenset()) -> tuple[bytes, list[str]]:
    """Devuelve la plantilla limpia y el informe de lo que se sacó."""
    informe: list[str] = []
    with zipfile.ZipFile(io.BytesIO(datos)) as z:
        entradas = z.infolist()
        partes = {i.filename: z.read(i.filename) for i in entradas}
        hojas = _hojas(z)

    def texto(nombre: str) -> str:
        return partes[nombre].decode("utf-8")

    def poner(nombre: str, nuevo: str) -> None:
        partes[nombre] = nuevo.encode("utf-8")

    # 1. Las celdas de entrada.
    for hoja, ruta in hojas.items():
        xml, vaciadas = vaciar_entradas(texto(ruta), hoja, conservar)
        if vaciadas:
            poner(ruta, xml)
            informe.append(f"celdas de entrada vaciadas: {', '.join(vaciadas)}")

    # 2. Quién lo editó.
    if "docProps/core.xml" in partes:
        core = texto("docProps/core.xml")
        nuevo = re.sub(r"<dc:creator>[^<]*</dc:creator>|<dc:creator/>", f"<dc:creator>{AUTOR}</dc:creator>", core)
        nuevo = re.sub(
            r"<cp:lastModifiedBy>[^<]*</cp:lastModifiedBy>|<cp:lastModifiedBy/>",
            f"<cp:lastModifiedBy>{AUTOR}</cp:lastModifiedBy>",
            nuevo,
        )
        if nuevo != core:
            poner("docProps/core.xml", nuevo)
            informe.append(f"creador y último editor: «{AUTOR}»")
    if "docProps/app.xml" in partes:
        app = texto("docProps/app.xml")
        nuevo = re.sub(r"<Company>[^<]*</Company>|<Company/>", f"<Company>{AUTOR}</Company>", app)
        if nuevo != app:
            poner("docProps/app.xml", nuevo)
            informe.append("empresa de las propiedades")
    for nombre in [n for n in partes if re.fullmatch(r"xl/comments\d*\.xml", n)]:
        xml = texto(nombre)
        autores = [a for a in re.findall(r"<author>([^<]*)</author>", xml) if a != AUTOR]
        if autores:
            # Un solo autor: Excel no abre un archivo con dos autores iguales.
            nuevo = re.sub(r"<authors>.*?</authors>", f"<authors><author>{AUTOR}</author></authors>", xml, flags=re.S)
            nuevo = re.sub(r'authorId="\d+"', 'authorId="0"', nuevo)
            for a in set(autores):
                nuevo = nuevo.replace(f"<t>{a}:</t>", f"<t>{AUTOR}:</t>")
            poner(nombre, nuevo)
            informe.append(f"autores de los comentarios ({nombre}): {len(set(autores))} distintos pasan a «{AUTOR}»")

    # 3. La carpeta del servidor y el recálculo.
    libro = texto("xl/workbook.xml")
    nuevo = _ABSPATH.sub("", libro)
    if nuevo != libro:
        informe.append("carpeta de la máquina donde se guardó (absPath)")
    nuevo2 = re.sub(r"<calcPr\b(?![^>]*fullCalcOnLoad)([^>]*?)(/?)>", r'<calcPr\1 fullCalcOnLoad="1"\2>', nuevo)
    if nuevo2 != nuevo:
        informe.append("recálculo completo al abrir (fullCalcOnLoad)")
    if nuevo2 != libro:
        poner("xl/workbook.xml", nuevo2)

    # 4. La miniatura y la configuración de impresora.
    sacar = {n for n in partes if re.match(r"docProps/thumbnail\.", n) or n.startswith("xl/printerSettings/")}
    if sacar:
        informe.append(f"partes que Office guarda solo: {', '.join(sorted(sacar))}")
    for nombre in [n for n in partes if n.endswith(".rels")]:
        rels = texto(nombre)
        sin = re.sub(r'<Relationship\b[^>]*Target="[^"]*(?:thumbnail\.[^"]*|printerSettings[^"]*)"[^>]*/>', "", rels)
        if sin == rels:
            continue
        if "<Relationship " in sin:
            poner(nombre, sin)
        else:
            sacar.add(nombre)
    for hoja_xml in hojas.values():
        poner(hoja_xml, _sin_impresora(texto(hoja_xml)))
    tipos = texto("[Content_Types].xml")
    nuevo_tipos = re.sub(r'<Default Extension="(?:emf|bin)"[^>]*/>', "", tipos)
    nuevo_tipos = re.sub(
        r'<Override PartName="/(?:docProps/thumbnail|xl/printerSettings)[^"]*"[^>]*/>', "", nuevo_tipos
    )
    if nuevo_tipos != tipos:
        poner("[Content_Types].xml", nuevo_tipos)

    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w") as z:
        for i in entradas:
            if i.filename in sacar:
                continue
            info = zipfile.ZipInfo(i.filename, i.date_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = i.external_attr
            z.writestr(info, partes[i.filename])
    return salida.getvalue(), informe


def _candidatos(origen: pathlib.Path) -> list[pathlib.Path]:
    if origen.is_file():
        return [origen]
    return sorted(p for p in origen.glob("*.xlsx") if not p.name.startswith("~$"))


def main() -> int:
    ap = argparse.ArgumentParser(description="Deja una plantilla de calculador lista para viajar con el plugin.")
    ap.add_argument("origen", help="un calculador .xlsx, o la carpeta que tiene los cuatro")
    ap.add_argument("--aplicar", action="store_true", help="escribir (sin esto sólo se simula)")
    ap.add_argument("--destino", default=str(hp.CARPETA), help="carpeta de salida (por defecto, la del plugin)")
    ap.add_argument(
        "--conservar",
        action="append",
        default=[],
        metavar="CALCULADOR!D22",
        help="una constante de CALCULADOR que no es entrada",
    )
    args = ap.parse_args()

    origen = pathlib.Path(args.origen).expanduser()
    archivos = _candidatos(origen) if origen.exists() else []
    if not archivos:
        sys.exit(f"No encuentro calculadores .xlsx en {origen}")
    destino = pathlib.Path(args.destino)
    huellas_ruta = destino / "huellas.json"
    huellas = json.loads(huellas_ruta.read_text(encoding="utf-8")) if huellas_ruta.is_file() else {}

    vistos: dict[str, pathlib.Path] = {}
    for p in archivos:
        limpio, informe = limpiar(p.read_bytes(), frozenset(args.conservar))
        codigo = hp.codigo_de(limpio)
        if not re.fullmatch(r"\d{4}", codigo):
            print(f"{p.name}: no encuentro el código en CALCULADOR!A1 ({codigo!r}); lo salteo")
            continue
        if codigo in vistos:
            sys.exit(f"Dos archivos dicen ser el calculador {codigo}: {vistos[codigo].name} y {p.name}")
        vistos[codigo] = p
        print(f"{codigo}  ({p.name})")
        for linea in informe:
            print(f"    {linea}")
        if args.aplicar:
            destino.mkdir(parents=True, exist_ok=True)
            hp.ruta_plantilla(codigo, destino).write_bytes(limpio)
            huellas[codigo] = hp.huella(limpio)
            print(f"    escrito {hp.ruta_plantilla(codigo, destino).name}")
    if args.aplicar:
        contenido = json.dumps(dict(sorted(huellas.items())), indent=2, ensure_ascii=False)
        huellas_ruta.write_text(contenido + "\n", encoding="utf-8")
        print(f"huellas en {huellas_ruta}")
    else:
        print("\nSimulado: no se escribió nada. Con --aplicar se escriben las plantillas y las huellas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
