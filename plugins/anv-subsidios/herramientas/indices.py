"""Consulta de los índices que usan los calculadores: UR, CBA, línea de indigencia y de pobreza.

Los datos viven en `catalogo/indices.yml` (los regenera `actualizar-indices.py`
desde los `.xls` de la ANV). Acá sólo se consultan, con la biblioteca estándar
y PyYAML, que ya está en `requirements.txt`.

**Nunca devuelve el mes más cercano.** Si el mes no está, levanta
`IndiceFaltante` con el rango que sí hay: un valor de otro mes cambia el
subsidio en silencio, y una cooperativa lo paga o lo cobra de menos. Qué mes
corresponde a cada socio lo decide quien llama; esto sólo contesta «¿cuánto vale
en AAAA-MM?».

    >>> indices.ur("2026-09")
    >>> indices.cba("2026-09", "interior")
    >>> indices.lp("2026-09", "montevideo", "no_inquilinos")   # la serie la elige quien llama
"""

from __future__ import annotations

import datetime
import functools
import pathlib
import re

import yaml

PLUGIN = pathlib.Path(__file__).resolve().parent.parent
RUTA = PLUGIN / "catalogo/indices.yml"

REGIONES = ("montevideo", "interior")
TENENCIAS = ("inquilinos", "no_inquilinos")
_MES = re.compile(r"\d{4}-(0[1-9]|1[0-2])")


class IndiceFaltante(LookupError):
    """El mes (o la serie) que se pidió no está en `indices.yml`."""


@functools.lru_cache(maxsize=4)
def cargar(ruta: pathlib.Path = RUTA) -> dict:
    """El contenido de `indices.yml`, leído una sola vez por ruta."""
    return yaml.safe_load(pathlib.Path(ruta).read_text(encoding="utf-8"))


def mes_de(mes: str | datetime.date) -> str:
    """Normaliza a `AAAA-MM`. Acepta `"2026-09"` o una fecha."""
    if isinstance(mes, datetime.date):
        return f"{mes.year:04d}-{mes.month:02d}"
    if not isinstance(mes, str) or not _MES.fullmatch(mes):
        raise ValueError(f"el mes tiene que ser AAAA-MM, no {mes!r}")
    return mes


def _buscar(serie: dict, mes: str, nombre: str, ruta: pathlib.Path) -> float:
    if mes in serie:
        return float(serie[mes])
    meses = sorted(serie)
    raise IndiceFaltante(
        f"falta {nombre} de {mes} en catalogo/indices.yml (hay de {meses[0]} a {meses[-1]}): "
        "actualizá el plugin, o cargá el mes con actualizar-indices.py"
        + ("" if ruta == RUTA else f" [{ruta}]")
    )


def ur(mes: str | datetime.date, ruta: pathlib.Path = RUTA) -> float:
    """Valor en pesos de la Unidad Reajustable del mes (fuente: BHU)."""
    return _buscar(cargar(ruta)["ur"], mes_de(mes), "la UR", ruta)


def _canasta(mes: str | datetime.date, region: str, serie: str, nombre: str, ruta: pathlib.Path) -> float:
    if region not in REGIONES:
        raise ValueError(f"la región es una de {REGIONES}, no {region!r}")
    return _buscar(cargar(ruta)["canastas"][region][serie], mes_de(mes), f"{nombre} ({region})", ruta)


def cba(mes: str | datetime.date, region: str, ruta: pathlib.Path = RUTA) -> float:
    """Canasta Básica Alimentaria por persona, en pesos. `region`: `montevideo` o `interior`."""
    return _canasta(mes, region, "cba", "la CBA", ruta)


def li(mes: str | datetime.date, region: str, ruta: pathlib.Path = RUTA) -> float:
    """Línea de Indigencia: es la CBA (los calculadores la rotulan «CBA (LI)»)."""
    return cba(mes, region, ruta)


def lp(mes: str | datetime.date, region: str, tenencia: str, ruta: pathlib.Path = RUTA) -> float:
    """Canasta Básica Total, que el INE publica como Línea de Pobreza (hogar unipersonal).

    `tenencia` es obligatoria y no tiene valor por defecto: el archivo del INE trae
    dos series —hogares inquilinos y no inquilinos— y cuál usan los calculadores
    es una duda abierta (ver el encabezado de `indices.yml`). Elegir una en
    silencio sería inventar el criterio.
    """
    if tenencia not in TENENCIAS:
        raise ValueError(f"la tenencia es una de {TENENCIAS}, no {tenencia!r}")
    return _canasta(mes, region, f"cbt_{tenencia}", f"la línea de pobreza ({tenencia})", ruta)


def meses(serie: dict) -> list[str]:
    """Los meses de una serie de `indices.yml`, ordenados."""
    return sorted(serie)
