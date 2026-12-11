#!/usr/bin/env python3
"""Lo que la analista consultó en SIGB, leído del `.docx` donde lo anotó.

Uso:  python parsear-sigb.py "<paquete>"              busca el documento adentro
      python parsear-sigb.py "<paquete>/<archivo>.docx"

Imprime un JSON por stdout y no escribe nada: cargarlo a la ficha es de otro
script. Por eso no hay `--aplicar`.

El `.docx` lo tipea la analista, así que no trae marca de fábrica: unos renglones
`etiqueta: valor` y después una captura de pantalla de SIGB, que acá NO se lee
—lo que importa ya está tipeado—. El formato acordado con las analistas el
09/12/2026 lleva el régimen y la cuota una vez, y un renglón por socio:

    <SIGLA DE LA COOPERATIVA>: usuario
    Cuota préstamo sigb: 324,78

    Socio 43: MODIFICACIÓN, al día SI
    Socio 95: NUEVA, al día NO

El formato anterior, de un solo socio, se sigue leyendo: `Tipo de subs: …` y
`Al día con cuota?: …` valen para todo el documento y salen como un renglón de
`socios` con `socio` en null.

Se reconoce por CONTENIDO, no por nombre, igual que el PDF de GAPEV: es SIGB el
`.docx` que trae al menos DOS de estas señales —las tres etiquetas de abajo o un
renglón de socio bien formado—, sin importar
mayúsculas ni tildes. Con una sola alcanzaría para confundirlo con cualquier nota
que mencione una cuota.

Tolerante con la forma —mayúsculas, tildes, plural, punto de miles—, estricto con
el contenido: un valor que no se entiende entero no se adivina. Lo que no se
reconoce va a `sin_reconocer` tal como vino, para que nadie pierda un renglón en
silencio. Ahí cae también un dato que vino dos veces con valores distintos: el
campo queda en null y los dos renglones a la vista, porque elegir uno sería
decidir por la analista.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import unicodedata
import zipfile
from xml.etree import ElementTree as ET

from comun import en_area_de_lectura

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"

# Las etiquetas, sobre el texto ya pasado por `_plano` (minúscula, sin tildes).
CUOTA = re.compile(r"\bcuota\b.*\bprest")
AL_DIA = re.compile(r"\bal dia\b")
TIPO = re.compile(r"\btipo\b.*\bsubs")
# Hoy viene un solo tipo por documento. Más adelante puede venir un renglón por
# socio —`Socio 95: …`, `Tipo de subs socio 95: …`, `Socio Nº 95: …`—, y el
# número sale de la etiqueta, nunca del valor.
_NUMERO_SOCIO = r"socio\s*(?:n(?:ro|o|°)?\.?\s*)?(\d{1,4})"
SOCIO = re.compile(rf"\b{_NUMERO_SOCIO}\b")
SOLO_SOCIO = re.compile(rf"^(?:{_NUMERO_SOCIO}|(\d{{1,4}}))$")

# Los valores. Enteros: un valor con algo más alrededor va a `sin_reconocer`.
REGIMEN = re.compile(r"^(?:de )?(usuario|propietario)s?\.?$")
SI_NO = re.compile(r"^(si|no)\.?$")
TIPO_VALOR = re.compile(r"^(nuev[ao]|renovacion|modificacion)\.?$")
TIPOS = {"nueva": "nueva", "nuevo": "nueva", "renovacion": "renovacion", "modificacion": "modificacion"}
# El «al día» cuando viene en el valor de un renglón de socio: `…, al día SI`.
AL_DIA_VALOR = re.compile(r"^al dia\s*:?\s*(si|no)\.?$")
# Está en UR: se acepta la marca, y nada más. Un `$` delante sería pesos.
CUOTA_VALOR = re.compile(r"^(?:u\.?r\.?\s*)?([\d.,]+)\s*(?:u\.?r\.?)?$")
MILES = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?")
COMA = re.compile(r"\d+(?:,\d+)?")
PUNTO_DECIMAL = re.compile(r"\d+\.\d{1,2}")


def renglones_docx(ruta: pathlib.Path) -> list[str]:
    """Los renglones con texto de `word/document.xml`, en orden: uno por párrafo o salto de línea.

    Levanta `ValueError` si el archivo no se puede leer como `.docx`.
    """
    try:
        with zipfile.ZipFile(ruta) as z:
            raiz = ET.fromstring(z.read("word/document.xml"))
    except (OSError, KeyError, zipfile.BadZipFile, ET.ParseError) as e:
        raise ValueError(f"{pathlib.Path(ruta).name} no se puede leer como .docx: {e}") from e
    # Word guarda un cuadro de texto dos veces —el moderno y un respaldo para
    # versiones viejas—: sin esto, su texto saldría repetido.
    for padre in list(raiz.iter()):
        for hijo in [h for h in padre if h.tag == f"{MC}Fallback"]:
            padre.remove(hijo)
    renglones: list[str] = []
    for parrafo in raiz.iter(f"{W}p"):
        actual = ""
        for nodo in _propios(parrafo):
            if nodo.tag == f"{W}t":
                actual += nodo.text or ""
            elif nodo.tag == f"{W}tab":
                actual += " "
            elif nodo.tag in (f"{W}br", f"{W}cr"):
                renglones.append(actual)
                actual = ""
        renglones.append(actual)
    return [" ".join(r.split()) for r in renglones if r.strip()]


def _propios(elemento: ET.Element):
    """Los descendientes de un párrafo sin entrar a los párrafos anidados, que se leen aparte."""
    for hijo in elemento:
        if hijo.tag == f"{W}p":
            continue
        yield hijo
        yield from _propios(hijo)


def _plano(texto: str) -> str:
    """Minúscula, sin tildes, sin signos de pregunta y con un solo espacio entre palabras."""
    sin_tildes = "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))
    return " ".join(sin_tildes.casefold().replace("¿", " ").replace("?", " ").split())


def _numero(texto: str) -> float | None:
    """`324,78`, `1.324,78` o `324` como float: coma decimal y punto de miles."""
    if MILES.fullmatch(texto) or COMA.fullmatch(texto):
        return float(texto.replace(".", "").replace(",", "."))
    # Un punto seguido de una o dos cifras no puede ser de miles: es el decimal
    # tipeado a la inglesa. `1.234`, en cambio, es mil doscientos treinta y cuatro.
    if PUNTO_DECIMAL.fullmatch(texto):
        return float(texto)
    return None


def _leer_socio(valor: str) -> dict | None:
    """El valor de un renglón de socio —`modificacion, al dia si`— como `{tipo, al_dia}`.

    Cualquiera de las dos partes puede faltar; una parte que no se entiende
    invalida el renglón entero.
    """
    leido: dict = {}
    for parte in (p.strip() for p in valor.split(",")):
        tipo, al_dia = TIPO_VALOR.match(parte), AL_DIA_VALOR.match(parte)
        if tipo and "tipo" not in leido:
            leido["tipo"] = TIPOS[tipo.group(1)]
        elif al_dia and "al_dia" not in leido:
            leido["al_dia"] = al_dia.group(1) == "si"
        else:
            return None
    return leido or None


def _leer_renglon(renglon: str) -> tuple[str, object] | None:
    """`(campo, valor)` si el renglón se entiende entero; `None` si no.

    Para un dato de socio, `campo` es `"socio"` y `valor` es
    `(numero | None, {tipo?, al_dia?})`; `None` es «vale para todo el documento».
    """
    etiqueta, dos_puntos, valor = renglon.partition(":")
    if not dos_puntos:
        return None
    e, v = _plano(etiqueta), _plano(valor)
    if CUOTA.search(e):
        m = CUOTA_VALOR.match(v)
        numero = _numero(m.group(1)) if m else None
        return None if numero is None else ("cuota_prestamo", numero)
    solo = SOLO_SOCIO.match(e)
    hallado = solo or SOCIO.search(e)
    numero = next((g for g in hallado.groups() if g), None) if hallado else None
    # `07` y `7` son el mismo socio.
    socio = str(int(numero)) if numero else None
    if solo:
        leido = _leer_socio(v)
        return ("socio", (socio, leido)) if leido else None
    if AL_DIA.search(e):
        m = SI_NO.match(v)
        return ("socio", (socio, {"al_dia": m.group(1) == "si"})) if m else None
    if TIPO.search(e):
        m = TIPO_VALOR.match(v)
        return ("socio", (socio, {"tipo": TIPOS[m.group(1)]})) if m else None
    # El primer renglón es `<sigla>: usuario`: la etiqueta es el nombre de la
    # cooperativa, así que se reconoce por el valor.
    m = REGIMEN.match(v)
    return ("regimen", m.group(1) + "s") if m else None


def parsear_renglones(renglones: list[str]) -> dict:
    """Los renglones del documento, ya separados, como el dict de salida sin `origen`."""
    # clave -> [(renglón, valor)]. La clave de un dato de socio es (socio, columna).
    leidos: dict[object, list[tuple[int, object]]] = {}
    sin_reconocer: list[tuple[int, str]] = []
    for i, renglon in enumerate(renglones):
        leido = _leer_renglon(renglon)
        if leido is None:
            sin_reconocer.append((i, renglon))
            continue
        campo, valor = leido
        if campo == "socio":
            socio, columnas = valor
            for columna, dato in columnas.items():
                leidos.setdefault((socio, columna), []).append((i, dato))
        else:
            leidos.setdefault(campo, []).append((i, valor))

    salida: dict = {"regimen": None, "cuota_prestamo": None, "socios": []}
    socios: dict[str | None, dict] = {}
    for clave, apariciones in leidos.items():
        # El mismo dato dos veces con valores distintos: no se elige uno.
        if len({v for _, v in apariciones}) > 1:
            sin_reconocer += [(i, renglones[i]) for i, _ in apariciones]
        elif isinstance(clave, tuple):
            socio, columna = clave
            fila = socios.setdefault(socio, {"socio": socio, "tipo": None, "al_dia": None})
            fila[columna] = apariciones[0][1]
        else:
            salida[clave] = apariciones[0][1]
    salida["socios"] = list(socios.values())
    salida["sin_reconocer"] = [r for _, r in sorted(set(sin_reconocer))]
    return salida


def es_sigb(ruta: pathlib.Path | str) -> bool:
    """¿Es el `.docx` de SIGB? Mira las etiquetas que trae, no el nombre del archivo."""
    ruta = pathlib.Path(ruta)
    # `~$…` es el candado que deja Word con el documento abierto.
    if ruta.suffix.lower() != ".docx" or ruta.name.startswith("~$"):
        return False
    try:
        renglones = renglones_docx(ruta)
    except ValueError:
        return False
    pares = [(_plano(e), _plano(v)) for e, _, v in (r.partition(":") for r in renglones if ":" in r)]
    etiquetas = [e for e, _ in pares]
    senales = sum(any(rx.search(e) for e in etiquetas) for rx in (CUOTA, AL_DIA, TIPO))
    # En el formato por socio no hay etiqueta de tipo ni de «al día»: la señal
    # es el renglón `Socio 43: MODIFICACIÓN, al día SI` bien formado.
    senales += any(SOLO_SOCIO.match(e) and _leer_socio(v) for e, v in pares)
    return senales >= 2


def buscar(carpeta: pathlib.Path | str) -> list[pathlib.Path]:
    """Los `.docx` de SIGB de la carpeta del paquete, los de la raíz primero. No entra a `db/`."""
    carpeta = pathlib.Path(carpeta)
    hallados = [
        p
        for p in carpeta.rglob("*")
        if p.suffix.lower() == ".docx" and en_area_de_lectura(p.relative_to(carpeta)) and p.is_file() and es_sigb(p)
    ]
    return sorted(hallados, key=lambda p: (len(p.relative_to(carpeta).parts), p.as_posix().casefold()))


def parsear(ruta: pathlib.Path | str) -> dict:
    """El documento SIGB entero, con `origen`. No chequea que lo sea: para eso está `es_sigb`."""
    ruta = pathlib.Path(ruta)
    salida = parsear_renglones(renglones_docx(ruta))
    salida["origen"] = ruta.name
    return salida


def _error(mensaje: str) -> int:
    print(mensaje, file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ruta", help="la carpeta del paquete, o el .docx de SIGB")
    args = ap.parse_args(argv)
    # El JSON sale en UTF-8 en cualquier consola: en Windows, un caño hereda cp1252.
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8")

    etiquetas = "«Cuota préstamo sigb», «Al día con cuota» y «Tipo de subs»"
    ruta = pathlib.Path(args.ruta)
    if ruta.is_dir():
        hallados = buscar(ruta)
        if not hallados:
            return _error(
                f"No encontré un documento SIGB en {ruta.resolve().name}. Se reconoce por contenido, "
                f"no por nombre: un .docx con al menos dos de las etiquetas {etiquetas}."
            )
        if len(hallados) > 1:
            nombres = ", ".join(p.relative_to(ruta).as_posix() for p in hallados)
            return _error(f"Hay {len(hallados)} documentos SIGB: {nombres}. Pasá el que corresponde.")
        docx = hallados[0]
    elif ruta.is_file():
        if not es_sigb(ruta):
            return _error(
                f"{ruta.name} no parece un documento SIGB: no tiene al menos dos de las etiquetas {etiquetas}."
            )
        docx = ruta
    else:
        return _error(f"No existe {ruta}")

    print(json.dumps(parsear(docx), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
