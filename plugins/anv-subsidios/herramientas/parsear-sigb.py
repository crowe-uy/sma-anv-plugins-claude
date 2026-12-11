#!/usr/bin/env python3
"""Lo que la analista consultó en SIGB, leído de la planilla donde lo anotó.

Uso:  python parsear-sigb.py "<paquete>"                        busca la planilla adentro
      python parsear-sigb.py "<paquete>/Planilla Sigb.xlsx"
      python parsear-sigb.py "<paquete>/<archivo>.docx"          la forma anterior

Imprime un JSON por stdout y no escribe nada: cargarlo a las fichas es de
`cargar-sigb.py`. Por eso no hay `--aplicar`.

**La planilla** (desde el 11/12/2026) es un `.xlsx` de una sola hoja, el que
viaja en `plantillas/Planilla Sigb.xlsx`. Arriba van pares etiqueta y valor, con
el valor en la celda de la derecha; abajo, una tabla con un renglón por socio
que solicita:

    Cooperativa:          <nombre>
    Tipo de cooperativa:  Usuarios            Cuota préstamo sigb:  324,78
    Tipo de calculador:   FIDE 1 Usuarios
    Fecha solicitud:      20/11/2026
    Mes carga:            12/2026

    Socios:   Tipo           Fecha última modif.   Al día?
    43        Modificación   15/06/2026            Si

Se lee por ETIQUETA, no por celda: la analista puede correr un bloque, cambiar
mayúsculas o tildes, o escribir el valor en la misma celda que la etiqueta. Las
fechas llegan como número de serie de Excel o como texto, y el mes de carga
además como `diciembre 2026`, `12/2026` o `2026-12`.

**El `.docx`** es la forma anterior y se sigue leyendo: unos renglones
`etiqueta: valor` tipeados en Word, con una captura de SIGB abajo que acá NO se
lee. Trae el régimen, la cuota y un renglón por socio —`Socio 43: MODIFICACIÓN,
al día SI`—; los campos que sólo tiene la planilla salen en null. El formato de
un solo socio —`Tipo de subs: …`, `Al día con cuota?: …`— sale como un renglón
de `socios` con `socio` en null. Si en el paquete están los dos, gana la
planilla y se avisa.

Se reconoce por CONTENIDO, no por nombre, igual que el PDF de GAPEV: la planilla
tiene que traer al menos DOS de sus etiquetas («Cuota préstamo sigb», «Fecha
solicitud», «Mes carga», «Tipo de calculador» o la tabla de socios), y el
`.docx` dos de las suyas. Con una sola alcanzaría para confundirlo con
cualquier nota que mencione una cuota.

Tolerante con la forma, estricto con el contenido: un valor que no se entiende
entero no se adivina. Lo que no se reconoce va a `sin_reconocer` tal como vino,
para que nadie pierda un renglón en silencio. Ahí cae también un dato que vino
dos veces con valores distintos: el campo queda en null y los dos a la vista,
porque elegir uno sería decidir por la analista.
"""

from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import posixpath
import re
import sys
import unicodedata
import zipfile
from xml.etree import ElementTree as ET

from comun import en_area_de_lectura

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
X = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"

# Lo que `lee-un-script.py` le pregunta a este parser: qué archivos mirar y
# cómo saber si uno es de SIGB. Lo declara `extensiones` en documentos.yml.
EXTENSIONES = (".xlsx", ".docx")

# El orden de las claves de la salida, el mismo para la planilla y el `.docx`.
CAMPOS = ("cooperativa", "regimen", "cuota_prestamo", "tipo_calculador", "fecha_solicitud", "mes_carga")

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

# Las etiquetas de arriba de la planilla. El régimen va antes que la
# cooperativa: «Tipo de cooperativa» es el régimen, no el nombre.
ETIQUETAS = (
    ("regimen", re.compile(r"^(?:tipo de cooperativa|regimen)\b")),
    ("cooperativa", re.compile(r"^(?:nombre de (?:la )?)?cooperativa$")),
    ("cuota_prestamo", CUOTA),
    ("tipo_calculador", re.compile(r"\bcalculador\b")),
    ("fecha_solicitud", re.compile(r"^fecha\b.*\bsolicitud\b")),
    ("mes_carga", re.compile(r"^mes\b.*\bcarga\b")),
)
# Las columnas de la tabla de socios.
COLUMNAS = (
    ("socio", re.compile(r"^(?:n(?:ro|o|°)?\.?\s*(?:de\s+)?)?socios?$")),
    ("tipo", re.compile(r"^tipo(?: de (?:tramite|subsidio|subs))?\.?$")),
    ("fecha_ultima_modificacion", re.compile(r"\b(?:fecha|ultima)\b.*\bmodif")),
    ("al_dia", AL_DIA),
)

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

# Las fechas escritas como texto: día primero, como se escribe acá.
FECHA_DMA = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})$")
FECHA_ISO = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:t[\d:.]+)?$")
FECHA_LARGA = re.compile(r"^(\d{1,2}) de ([a-z]+)\.? de (\d{4})$")
MES_AM = re.compile(r"^(\d{4})[/-](\d{1,2})$")
MES_MA = re.compile(r"^(\d{1,2})[/-](\d{4})$")
MES_NOMBRE = re.compile(r"^([a-z]+)\.?(?:\s*de)?[\s/-]*(\d{4}|\d{2})$")
MESES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
    "setiembre": 9, "septiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8,
    "set": 9, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dic": 12,
}  # fmt: skip
# Una fecha fuera de esto es un número que no era una fecha: 43 en la celda de
# la fecha da el 11 de febrero de 1900.
ANIOS = (1950, 2100)

# Los cuatro calculadores de subsidio, por el código que cada uno guarda en su
# celda `TipoCALC` (y lleva al final del nombre del archivo).
CALCULADORES = {
    "2222": "Reglamento 2008, 2011 y 2015",
    "2223": "Reglamento 1994, Convenio 2008",
    "2224": "FIDE 1 Propietarios (U090 U091)",
    "2225": "FIDE 1 Usuarios AHP (U090)",
}


def _vacia() -> dict:
    """La salida sin ningún dato, con las claves en su orden."""
    return {**dict.fromkeys(CAMPOS), "socios": [], "sin_reconocer": []}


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


def _es_numero(valor: object) -> bool:
    return isinstance(valor, (int, float)) and not isinstance(valor, bool)


def _texto(valor: object) -> str:
    """Una celda como la vería la analista: `43` y no `43.0`."""
    if _es_numero(valor) and float(valor).is_integer():
        return str(int(valor))
    if _es_numero(valor):
        return f"{valor:g}".replace(".", ",")
    if isinstance(valor, bool):
        return "VERDADERO" if valor else "FALSO"
    return " ".join(str(valor).split())


# --------------------------------------------------------------- las fechas


def _dia(anio: int, mes: int, dia: int) -> datetime.date | None:
    """La fecha si existe y es plausible; None si no."""
    try:
        d = datetime.date(anio, mes, dia)
    except ValueError:
        return None
    return d if ANIOS[0] <= d.year <= ANIOS[1] else None


def _de_serie(numero: float, es_1904: bool) -> datetime.date | None:
    """Un número de serie de Excel como fecha. La hora, si la trae, se descarta."""
    if numero < 1 or numero > 2958465:
        return None
    base = datetime.date(1904, 1, 1) if es_1904 else datetime.date(1899, 12, 30)
    d = base + datetime.timedelta(days=int(numero))
    return d if ANIOS[0] <= d.year <= ANIOS[1] else None


def _anio(texto: str) -> int:
    """`26` es 2026: dos cifras de año, en este dominio, son de este siglo."""
    return int(texto) + (2000 if len(texto) == 2 else 0)


def _fecha_texto(texto: str) -> datetime.date | None:
    t = _plano(texto)
    if m := FECHA_DMA.match(t):
        return _dia(_anio(m.group(3)), int(m.group(2)), int(m.group(1)))
    if m := FECHA_ISO.match(t):
        return _dia(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    if (m := FECHA_LARGA.match(t)) and m.group(2) in MESES:
        return _dia(int(m.group(3)), MESES[m.group(2)], int(m.group(1)))
    return None


def leer_fecha(valor: object, es_1904: bool = False) -> str | None:
    """`AAAA-MM-DD` de una celda: número de serie de Excel o texto. None si no se entiende."""
    if _es_numero(valor):
        d = _de_serie(float(valor), es_1904)
    elif isinstance(valor, str):
        d = _fecha_texto(valor)
    else:
        d = None
    return d.isoformat() if d else None


def leer_mes(valor: object, es_1904: bool = False) -> str | None:
    """`AAAA-MM` de una celda: fecha de Excel, `diciembre 2026`, `dic-26`, `12/2026` o `2026-12`."""
    if _es_numero(valor):
        d = _de_serie(float(valor), es_1904)
        return f"{d.year:04d}-{d.month:02d}" if d else None
    if not isinstance(valor, str):
        return None
    t = _plano(valor)
    anio = mes = None
    if m := MES_AM.match(t):
        anio, mes = int(m.group(1)), int(m.group(2))
    elif m := MES_MA.match(t):
        anio, mes = int(m.group(2)), int(m.group(1))
    elif (m := MES_NOMBRE.match(t)) and m.group(1) in MESES:
        anio, mes = _anio(m.group(2)), MESES[m.group(1)]
    elif d := _fecha_texto(valor):
        anio, mes = d.year, d.month
    if anio is None or mes is None or not 1 <= mes <= 12 or _dia(anio, mes, 1) is None:
        return None
    return f"{anio:04d}-{mes:02d}"


# ------------------------------------------------------------- el calculador


def codigo_calculador(texto: str) -> str | None:
    """El código del calculador (`2222`…`2225`) si el texto lo dice sin ambigüedad; None si no.

    Vale el código escrito tal cual, o lo que distingue a cada uno: FIDE 1 con
    usuarios o con propietarios, el Reglamento de 1994 (o el Convenio 2008) y el
    de 2008, 2011 y 2015. «FIDE 1» solo no alcanza: hay dos.
    """
    t = _plano(texto)
    hallados = set(re.findall(r"\b(222[2-5])\b", t))
    if re.search(r"\bfide", t):
        usuarios, propietarios = re.search(r"\busuario", t), re.search(r"\bpropietario", t)
        if usuarios and not propietarios:
            hallados.add("2225")
        elif propietarios and not usuarios:
            hallados.add("2224")
    if re.search(r"\bu091\b", t):
        hallados.add("2224")
    if re.search(r"\b1994\b|\bconvenio\b", t):
        hallados.add("2223")
    if re.search(r"\b(?:2011|2015)\b|\breglament\w*\s+2008\b", t):
        hallados.add("2222")
    return hallados.pop() if len(hallados) == 1 else None


def misma_cooperativa(de_la_planilla: str, carpeta: str) -> bool:
    """Si el nombre de la planilla y el de la carpeta son la misma cooperativa.

    El departamento entre paréntesis de la carpeta no cuenta, y alcanza con que
    las palabras de uno estén todas en el otro: «Cooperativa de Vivienda X 12»
    es la carpeta «X 12 (DEPTO)». «X 1» no es «X 12».
    """

    def palabras(texto: str) -> list[str]:
        return re.findall(r"[a-z0-9]+", _plano(re.sub(r"\([^)]*\)\s*$", "", texto)))

    a, b = palabras(de_la_planilla), palabras(carpeta)
    if not a or not b:
        return False
    return "".join(a) == "".join(b) or set(a) <= set(b) or set(b) <= set(a)


# -------------------------------------------------------------- el .docx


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
    socio = int(numero) if numero else None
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


def _fila_vacia(socio: int | None) -> dict:
    return {"socio": socio, "tipo": None, "fecha_ultima_modificacion": None, "al_dia": None}


def parsear_renglones(renglones: list[str]) -> dict:
    """Los renglones del `.docx`, ya separados, como el dict de salida sin `origen`."""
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

    salida = _vacia()
    socios: dict[int | None, dict] = {}
    for clave, apariciones in leidos.items():
        # El mismo dato dos veces con valores distintos: no se elige uno.
        if len({v for _, v in apariciones}) > 1:
            sin_reconocer += [(i, renglones[i]) for i, _ in apariciones]
        elif isinstance(clave, tuple):
            socio, columna = clave
            socios.setdefault(socio, _fila_vacia(socio))[columna] = apariciones[0][1]
        else:
            salida[clave] = apariciones[0][1]
    salida["socios"] = list(socios.values())
    salida["sin_reconocer"] = [r for _, r in sorted(set(sin_reconocer))]
    return salida


# -------------------------------------------------------------- la planilla


def _columna(letras: str) -> int:
    """`A` -> 1, `AB` -> 28."""
    n = 0
    for letra in letras:
        n = n * 26 + ord(letra) - 64
    return n


def _celda(fila: int, columna: int) -> str:
    """(4, 2) -> `B4`."""
    letras = ""
    while columna:
        columna, resto = divmod(columna - 1, 26)
        letras = chr(65 + resto) + letras
    return f"{letras}{fila}"


def _texto_rico(elemento: ET.Element) -> str:
    """El texto de un `<si>` o un `<is>`, sin la guía fonética (`rPh`)."""
    partes = []
    for hijo in elemento:
        if hijo.tag == f"{X}t":
            partes.append(hijo.text or "")
        elif hijo.tag == f"{X}r":
            partes += [t.text or "" for t in hijo.iter(f"{X}t")]
    return "".join(partes)


def _hoja(z: zipfile.ZipFile, libro: ET.Element) -> str:
    """La ruta, dentro del zip, de la primera hoja del libro."""
    hoja = libro.find(f"{X}sheets/{X}sheet")
    if hoja is None:
        raise ValueError("el libro no tiene hojas")
    rid = hoja.get(R_ID)
    relaciones = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    for rel in relaciones.iter(f"{PKG}Relationship"):
        if rel.get("Id") == rid:
            destino = rel.get("Target") or ""
            return destino.lstrip("/") if destino.startswith("/") else posixpath.normpath(f"xl/{destino}")
    raise ValueError("no encuentro la primera hoja")


def _valor(c: ET.Element, compartidas: list[str]) -> object:
    """El valor de una celda: str, float o bool. None si está vacía."""
    tipo = c.get("t", "n")
    if tipo == "inlineStr":
        caja = c.find(f"{X}is")
        return _texto_rico(caja) if caja is not None else None
    v = c.find(f"{X}v")
    if v is None or v.text is None:
        return None
    if tipo == "s":
        return compartidas[int(v.text)]
    if tipo == "b":
        return v.text.strip() in ("1", "true")
    if tipo == "d":
        return v.text[:10]
    if tipo in ("str", "e"):
        return v.text
    try:
        return float(v.text)
    except ValueError:
        return v.text


def celdas_xlsx(ruta: pathlib.Path | str) -> tuple[dict[tuple[int, int], object], bool]:
    """({(fila, columna): valor} de la primera hoja, si el libro cuenta las fechas desde 1904).

    Sólo la biblioteca estándar: el `.xlsx` es un zip con XML adentro. Las
    celdas vacías no están. Levanta `ValueError` si no se puede leer.
    """
    ruta = pathlib.Path(ruta)
    try:
        with zipfile.ZipFile(ruta) as z:
            libro = ET.fromstring(z.read("xl/workbook.xml"))
            nombres = set(z.namelist())
            compartidas = []
            if "xl/sharedStrings.xml" in nombres:
                sst = ET.fromstring(z.read("xl/sharedStrings.xml"))
                compartidas = [_texto_rico(si) for si in sst.findall(f"{X}si")]
            hoja = ET.fromstring(z.read(_hoja(z, libro)))
    except (OSError, KeyError, IndexError, zipfile.BadZipFile, ET.ParseError, ValueError) as e:
        raise ValueError(f"{ruta.name} no se puede leer como .xlsx: {e}") from e
    pr = libro.find(f"{X}workbookPr")
    es_1904 = pr is not None and (pr.get("date1904") or "").lower() in ("1", "true")
    celdas: dict[tuple[int, int], object] = {}
    numero_fila = 0
    for fila in hoja.iter(f"{X}row"):
        numero_fila = int(fila.get("r") or numero_fila + 1)
        columna = 0
        for c in fila.findall(f"{X}c"):
            m = re.match(r"^([A-Z]{1,3})(\d+)$", c.get("r") or "")
            columna = _columna(m.group(1)) if m else columna + 1
            try:
                valor = _valor(c, compartidas)
            except (IndexError, ValueError):
                valor = None
            if valor is None or (isinstance(valor, str) and not valor.strip()):
                continue
            celdas[(int(m.group(2)) if m else numero_fila, columna)] = valor
    return celdas, es_1904


def _mostrar(campo: str | None, valor: object, es_1904: bool) -> str:
    """Una celda para `sin_reconocer`: una fecha de Excel como fecha, no como su número de serie."""
    if campo in ("fecha_solicitud", "mes_carga", "fecha_ultima_modificacion") and _es_numero(valor):
        d = _de_serie(float(valor), es_1904)
        if d:
            return d.strftime("%d/%m/%Y")
    return _texto(valor)


def _etiqueta(valor: object) -> tuple[str, str] | None:
    """(campo, lo que sigue a los dos puntos) si la celda es una etiqueta de arriba."""
    if not isinstance(valor, str):
        return None
    etiqueta, _, resto = valor.partition(":")
    e = _plano(etiqueta)
    if not e or len(e) > 40:
        return None
    for campo, rx in ETIQUETAS:
        if rx.search(e):
            return campo, resto.strip()
    return None


def _encabezado(valor: object) -> str | None:
    """La columna de la tabla de socios que nombra la celda, o None."""
    if not isinstance(valor, str):
        return None
    etiqueta, _, resto = valor.partition(":")
    e = _plano(etiqueta)
    if resto.strip() or not e or len(e) > 40:
        return None
    return next((campo for campo, rx in COLUMNAS if rx.search(e)), None)


def _cabecera(filas: dict[int, dict[int, object]]) -> tuple[int, dict[int, str]] | None:
    """(fila, {columna: campo}) del encabezado de la tabla de socios, o None si no hay.

    Es la primera fila que nombra la columna del socio y al menos otra.
    """
    for r in sorted(filas):
        columnas = {c: campo for c, v in filas[r].items() if (campo := _encabezado(v))}
        if "socio" in columnas.values() and len(set(columnas.values())) >= 2:
            return r, columnas
    return None


def _leer_campo(campo: str, valor: object, es_1904: bool) -> object:
    """El valor de un campo de arriba ya normalizado, o None si no se entiende entero."""
    if campo == "cooperativa":
        return _texto(valor) or None
    if campo == "regimen":
        m = REGIMEN.match(_plano(valor)) if isinstance(valor, str) else None
        return m.group(1) + "s" if m else None
    if campo == "cuota_prestamo":
        if _es_numero(valor):
            return round(float(valor), 4) if valor > 0 else None
        m = CUOTA_VALOR.match(_plano(valor)) if isinstance(valor, str) else None
        numero = _numero(m.group(1)) if m else None
        return numero if numero and numero > 0 else None
    if campo == "tipo_calculador":
        texto = _texto(valor)
        return {"texto": texto, "codigo": codigo_calculador(texto)} if texto else None
    if campo == "fecha_solicitud":
        return leer_fecha(valor, es_1904)
    if campo == "mes_carga":
        return leer_mes(valor, es_1904)
    return None


def _socio(valor: object) -> int | None:
    if _es_numero(valor):
        return int(valor) if float(valor).is_integer() and 0 < valor < 10000 else None
    m = SOLO_SOCIO.match(_plano(valor)) if isinstance(valor, str) else None
    return int(next(g for g in m.groups() if g)) if m else None


def _renglon_de_socio(fila: dict[int, object], columnas: dict[int, str], es_1904: bool) -> dict | None:
    """El renglón de un socio, o None si alguna de sus celdas no se entiende entera."""
    leido = _fila_vacia(None)
    for c, campo in columnas.items():
        valor = fila.get(c)
        if valor is None:
            continue
        if campo == "socio":
            leido["socio"] = _socio(valor)
            if leido["socio"] is None:
                return None
        elif campo == "tipo":
            m = TIPO_VALOR.match(_plano(valor)) if isinstance(valor, str) else None
            if not m:
                return None
            leido["tipo"] = TIPOS[m.group(1)]
        elif campo == "fecha_ultima_modificacion":
            leido[campo] = leer_fecha(valor, es_1904)
            if leido[campo] is None:
                return None
        elif campo == "al_dia":
            m = SI_NO.match(_plano(valor)) if isinstance(valor, str) else None
            if isinstance(valor, bool):
                leido["al_dia"] = valor
            elif m:
                leido["al_dia"] = m.group(1) == "si"
            else:
                return None
    return leido if leido["socio"] is not None else None


def parsear_celdas(celdas: dict[tuple[int, int], object], es_1904: bool = False) -> dict:
    """Las celdas de la planilla como el dict de salida sin `origen`."""
    filas: dict[int, dict[int, object]] = {}
    for (r, c), v in celdas.items():
        filas.setdefault(r, {})[c] = v
    cabecera = _cabecera(filas)
    leidos: dict[str, list[tuple[tuple[int, int], str, object]]] = {}
    sin_reconocer: list[tuple[tuple[int, int], str]] = []
    renglones: list[tuple[int, str, dict]] = []

    for r in sorted(filas):
        fila = filas[r]
        if cabecera and r == cabecera[0]:
            continue
        etiquetas = {c for c, v in fila.items() if _etiqueta(v)}
        # Debajo del encabezado van los socios. Un renglón con una etiqueta de
        # arriba se lee igual como etiqueta: alguien corrió un bloque.
        if cabecera and r > cabecera[0] and not etiquetas:
            columnas = cabecera[1]
            sueltas = sorted(set(fila) - set(columnas))
            for c in sueltas:
                sin_reconocer.append(((r, c), f"{_texto(fila[c])} ({_celda(r, c)})"))
            if not set(fila) & set(columnas):
                continue
            texto = f"fila {r}: " + " | ".join(_mostrar(columnas[c], fila.get(c, ""), es_1904)
                                               for c in sorted(columnas))
            leido = _renglon_de_socio(fila, columnas, es_1904)
            if leido is None:
                sin_reconocer.append(((r, min(columnas)), texto))
            else:
                renglones.append((r, texto, leido))
            continue
        usadas: set[int] = set()
        for c in sorted(etiquetas):
            campo, resto = _etiqueta(fila[c])
            usadas.add(c)
            crudo = resto or None
            if crudo is None:
                derecha = next((k for k in sorted(fila) if k > c), None)
                if derecha is None or derecha in etiquetas:
                    continue  # la etiqueta está, el valor no: la analista no lo completó
                crudo = fila[derecha]
                usadas.add(derecha)
            texto = (_texto(fila[c]) + ("" if resto else f" {_mostrar(campo, crudo, es_1904)}")
                     + f" ({_celda(r, c)})")
            valor = _leer_campo(campo, crudo, es_1904)
            if valor is None:
                sin_reconocer.append(((r, c), texto))
            else:
                leidos.setdefault(campo, []).append(((r, c), texto, valor))
        for c in sorted(set(fila) - usadas):
            sin_reconocer.append(((r, c), f"{_texto(fila[c])} ({_celda(r, c)})"))

    salida = _vacia()
    for campo, apariciones in leidos.items():
        if len({json.dumps(v, sort_keys=True) for _, _, v in apariciones}) > 1:
            sin_reconocer += [(donde, texto) for donde, texto, _ in apariciones]
        else:
            salida[campo] = apariciones[0][2]
    # Un socio dos veces con datos distintos: no se elige uno.
    por_socio: dict[int, list[tuple[int, str, dict]]] = {}
    for r, texto, leido in renglones:
        por_socio.setdefault(leido["socio"], []).append((r, texto, leido))
    for r, texto, leido in renglones:
        mismos = por_socio[leido["socio"]]
        if len({json.dumps(x, sort_keys=True) for _, _, x in mismos}) > 1:
            sin_reconocer.append(((r, 0), texto))
        elif mismos[0][0] == r:
            salida["socios"].append(leido)
    salida["sin_reconocer"] = [t for _, t in sorted(sin_reconocer)]
    return salida


def _senales_planilla(celdas: dict[tuple[int, int], object]) -> int:
    """Cuántas etiquetas propias de la planilla de SIGB trae una hoja."""
    campos = {e[0] for v in celdas.values() if (e := _etiqueta(v))}
    filas: dict[int, dict[int, object]] = {}
    for (r, c), v in celdas.items():
        filas.setdefault(r, {})[c] = v
    propias = {"cuota_prestamo", "fecha_solicitud", "mes_carga", "tipo_calculador"}
    return len(campos & propias) + (_cabecera(filas) is not None)


# ------------------------------------------------------------- reconocerlo


def es_sigb(ruta: pathlib.Path | str) -> bool:
    """¿Es la planilla de SIGB, o el `.docx` de antes? Mira las etiquetas, no el nombre."""
    ruta = pathlib.Path(ruta)
    # `~$…` es el candado que dejan Word y Excel con el archivo abierto.
    if ruta.suffix.lower() not in EXTENSIONES or ruta.name.startswith("~$"):
        return False
    if ruta.suffix.lower() == ".xlsx":
        try:
            celdas, _ = celdas_xlsx(ruta)
        except ValueError:
            return False
        return _senales_planilla(celdas) >= 2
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


# Lo que llama `lee-un-script.py`: el mismo nombre para cualquier parser.
reconoce = es_sigb


def buscar(carpeta: pathlib.Path | str) -> list[pathlib.Path]:
    """La planilla y los `.docx` de SIGB del paquete, los de la raíz primero. No entra a `db/`."""
    carpeta = pathlib.Path(carpeta)
    hallados = [
        p
        for p in carpeta.rglob("*")
        if p.suffix.lower() in EXTENSIONES
        and en_area_de_lectura(p.relative_to(carpeta))
        and p.is_file()
        and es_sigb(p)
    ]
    return sorted(hallados, key=lambda p: (len(p.relative_to(carpeta).parts), p.as_posix().casefold()))


def elegir(hallados: list[pathlib.Path]) -> tuple[pathlib.Path | None, list[str]]:
    """(el archivo que vale, avisos). Gana la planilla; el `.docx` es la forma anterior.

    Sin ninguno, `(None, [])`. Si no se puede elegir —dos planillas, o dos
    `.docx` sin planilla— `(None, [por qué])`: decidirlo sería adivinar.
    """
    planillas = [p for p in hallados if p.suffix.lower() == ".xlsx"]
    docx = [p for p in hallados if p.suffix.lower() == ".docx"]
    for cuales, que in ((planillas, "planillas de SIGB"), (docx if not planillas else [], "documentos SIGB")):
        if len(cuales) > 1:
            nombres = ", ".join(p.name for p in cuales)
            return None, [f"Hay {len(cuales)} {que}: {nombres}. Pasá el que corresponde."]
    if planillas:
        avisos = [
            f"también está {p.name}, el .docx de antes: vale la planilla {planillas[0].name}" for p in docx
        ]
        return planillas[0], avisos
    return (docx[0], []) if docx else (None, [])


def parsear(ruta: pathlib.Path | str) -> dict:
    """La planilla o el `.docx` entero, con `origen`. No chequea que lo sea: para eso está `es_sigb`."""
    ruta = pathlib.Path(ruta)
    if ruta.suffix.lower() == ".xlsx":
        salida = parsear_celdas(*celdas_xlsx(ruta))
    else:
        salida = parsear_renglones(renglones_docx(ruta))
    salida["origen"] = ruta.name
    return salida


def _error(mensaje: str) -> int:
    print(mensaje, file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ruta", help="la carpeta del paquete, la planilla .xlsx o el .docx de SIGB")
    args = ap.parse_args(argv)
    # El JSON sale en UTF-8 en cualquier consola: en Windows, un caño hereda cp1252.
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8")

    como = (
        "una planilla .xlsx con al menos dos de «Cuota préstamo sigb», «Fecha solicitud», «Mes carga», "
        "«Tipo de calculador» o la tabla de socios, o un .docx con dos de «Cuota préstamo sigb», "
        "«Al día con cuota» y «Tipo de subs»"
    )
    ruta = pathlib.Path(args.ruta)
    if ruta.is_dir():
        elegido, avisos = elegir(buscar(ruta))
        if elegido is None:
            if avisos:
                return _error(avisos[0])
            return _error(
                f"No encontré un documento SIGB en {ruta.resolve().name}. Se reconoce por contenido, "
                f"no por nombre: {como}."
            )
        for aviso in avisos:
            print(f"aviso: {aviso}", file=sys.stderr)
    elif ruta.is_file():
        if not es_sigb(ruta):
            return _error(f"{ruta.name} no parece un documento SIGB: se espera {como}.")
        elegido = ruta
    else:
        return _error(f"No existe {ruta}")

    try:
        salida = parsear(elegido)
    except ValueError as e:
        return _error(str(e))
    print(json.dumps(salida, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
