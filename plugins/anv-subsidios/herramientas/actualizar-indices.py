#!/usr/bin/env python3
"""Regenera `catalogo/indices.yml` desde los dos `.xls` que baja la ANV.

Uso:  python actualizar-indices.py "<UR.xls>" "<CBA_LP_LI_2017.xls>"             simula
      python actualizar-indices.py "<UR.xls>" "<CBA_LP_LI_2017.xls>" --aplicar   escribe

Es una herramienta de MANTENIMIENTO: la corre quien publica el plugin una vez por
mes, después de bajar los dos archivos. Las analistas no la corren: reciben el
`indices.yml` nuevo con `claude plugin update`. Por eso lee `.xls` con `xlrd`,
que NO está en `requirements.txt`; sin él dice cómo instalarlo y se detiene.

Simula por defecto: muestra el rango de meses de cada serie y qué cambió respecto
del `indices.yml` que hay. Con `--aplicar` lo reescribe entero.

**Se planta, no adivina.** Si el archivo no tiene la forma conocida —los rótulos
de las columnas no son los esperados, una fecha no es el primer día de un mes,
un valor no se puede leer, un mes aparece dos veces— no escribe nada: asignar
una columna equivocada a una serie es peor que no actualizar. Un mes que falta
en el medio sólo se avisa: la consulta (`indices.py`) falla con ese mes.

El detalle de qué columna de cada archivo es cada serie está en el encabezado del
propio `indices.yml`, que esta herramienta reescribe de la constante `ENCABEZADO`.
"""

from __future__ import annotations

import argparse
import datetime
import pathlib
import re
import sys
import unicodedata

import indices

ENCABEZADO = """\
# Índices que usan los calculadores de subsidio: UR, CBA, línea de indigencia y de pobreza.
#
# GENERADO por `herramientas/actualizar-indices.py` desde los dos `.xls` que baja la
# ANV. No se edita a mano: se pisa en la próxima corrida. Para sumar un mes se bajan
# los dos archivos de nuevo, se corre el script con --aplicar y se publica una versión.
# Se consulta con `herramientas/indices.py` (`ur(mes)`, `cba(mes, region)`, `li(...)`,
# `lp(...)`), que falla con `IndiceFaltante` si el mes no está: nunca devuelve el más cercano.
#
# Las claves de los meses son `AAAA-MM`. Los valores son pesos uruguayos, tal como vienen.
#
# ── `ur` ─────────────────────────────────────────────────────────────────────────────
# Archivo `UR.xls`, hoja «Unidad Reajustable», fuente BHU. Dos columnas: A «Mes y año»
# (una fecha, siempre el día 1) y B «Valor» (valor en pesos de la Unidad Reajustable).
# Un valor viene escrito como TEXTO con formato español (`1.829,06`, julio de 2025):
# el script lo convierte, y no hay otro caso en el archivo.
#
# ── `canastas` ───────────────────────────────────────────────────────────────────────
# Archivo `CBA_LP_LI_2017.xls`, hoja «CBA_CBNA_CBT», fuente INE, metodología 2017.
# Valores PER CÁPITA en pesos por mes. Columna A «Mes y año» (día 1) y dos bloques:
#
#   Montevideo (B a F)                    Interior (H a L)         series
#   B  CBA (1)                            H  CBA (1)               cba               Canasta Básica Alimentaria
#   C  CBNA (2) inquilinos                I  CBNA (2) inquilinos   cbna_inquilinos   Canasta Básica No Alimentaria
#   D  CBNA (3) no inquilinos             J  CBNA (3) no inq.      cbna_no_inquilinos
#   E  CBT (4)  inquilinos                K  CBT (4)  inquilinos   cbt_inquilinos    Canasta Básica Total
#   F  CBT (5)  no inquilinos             L  CBT (5)  no inq.      cbt_no_inquilinos
#
# La columna G está vacía (separa los bloques). Según el pie del archivo, los valores de
# CBT corresponden a un HOGAR UNIPERSONAL.
#
# Cómo se llaman en los calculadores:
#   - LI, línea de indigencia  = `cba`. El 2223 lo rotula «CBA (LI)».
#   - LP, línea de pobreza     = `cbt_*`, la Canasta Básica Total. El 2223 lo rotula «LP».
#   - «CBA» a secas (2222, 2224, 2225) = `cba`.
#   - Los calculadores dicen «Resto país urbano»; este archivo dice «Interior».
#
# ── DUDAS ABIERTAS (no se resolvieron en silencio) ───────────────────────────────────
# 1. LÍNEA DE POBREZA: el archivo trae DOS series de CBT, para hogares inquilinos y no
#    inquilinos, ambas de un hogar unipersonal. No dice cuál es «la LP» del 2223. Por eso
#    `indices.lp()` exige elegir la tenencia. No hay LP por tamaño de hogar ni por región
#    rural: sólo Montevideo e Interior.
# 2. «Interior» se toma como «Resto del país urbano». El archivo no aclara si incluye
#    localidades pequeñas y rural.
# 3. Qué mes de UR corresponde a un mes de recibo: el 2224 de la ANV traía, rotulada con el
#    mes 3 de 2023, la UR que este archivo da para 2023-04 (1584.25). Puede ser que la
#    analista cargue la UR del mes SIGUIENTE al del recibo. Lo decide la regla de elección
#    de mes, no esta tabla.
# 4. Las series no llegan al mismo mes (ver `ultimo_mes`): una consulta de un mes que una de
#    ellas no tiene falla; no se completa con otro mes.
"""


def _sin_tildes(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower().strip()


def _mes_de_serie(valor: float, donde: str) -> str:
    """Una fecha de Excel (serie, calendario 1900) a `AAAA-MM`; exige el día 1."""
    fecha = datetime.date(1899, 12, 30) + datetime.timedelta(days=int(valor))
    if fecha.day != 1 or valor != int(valor):
        raise ValueError(f"{donde}: la fecha {fecha} no es el primer día de un mes")
    return f"{fecha.year:04d}-{fecha.month:02d}"


def _numero(valor: object, donde: str) -> float:
    """Un valor de celda a float: acepta número o texto con formato español (`1.829,06`)."""
    if isinstance(valor, float):
        return valor
    if isinstance(valor, str) and re.fullmatch(r"\d{1,3}(\.\d{3})*(,\d+)?|\d+(,\d+)?", valor.strip()):
        return float(valor.strip().replace(".", "").replace(",", "."))
    raise ValueError(f"{donde}: no puedo leer el valor {valor!r}")


def _agregar(serie: dict[str, float], mes: str, valor: float, donde: str) -> None:
    if mes in serie:
        raise ValueError(f"{donde}: el mes {mes} aparece dos veces")
    if valor <= 0:
        raise ValueError(f"{donde}: el valor de {mes} no es positivo ({valor})")
    serie[mes] = valor


def parsear_ur(filas: list[list[object]]) -> dict[str, float]:
    """`{mes: valor}` de las filas de `UR.xls`. Exige el encabezado «Mes y año» / «Valor»."""
    cabecera = next((i for i, f in enumerate(filas) if _sin_tildes(str(f[0])) == "mes y ano"), None)
    if cabecera is None or _sin_tildes(str(filas[cabecera][1])) != "valor":
        raise ValueError("UR.xls: no encuentro el encabezado «Mes y año» / «Valor»")
    serie: dict[str, float] = {}
    for i, f in enumerate(filas[cabecera + 1 :], start=cabecera + 2):
        if not isinstance(f[0], float):
            continue  # filas en blanco y el pie con la fuente
        donde = f"UR.xls fila {i}"
        _agregar(serie, _mes_de_serie(f[0], donde), _numero(f[1], donde), donde)
    if not serie:
        raise ValueError("UR.xls: no hay ningún valor")
    return serie


# (clave de la serie, rótulo de la fila 1, rótulo de la fila 2), en el orden de las columnas.
SERIES_CANASTA = (
    ("cba", "cba (1)", ""),
    ("cbna_inquilinos", "cbna (2)", "inquilinos"),
    ("cbna_no_inquilinos", "cbna (3)", "no inquilinos"),
    ("cbt_inquilinos", "cbt (4)", "inquilinos"),
    ("cbt_no_inquilinos", "cbt (5)", "no inquilinos"),
)


def parsear_canastas(filas: list[list[object]]) -> dict[str, dict[str, dict[str, float]]]:
    """`{region: {serie: {mes: valor}}}` de las filas de `CBA_LP_LI_2017.xls`.

    Ubica cada bloque por su rótulo («Montevideo», «Interior») y verifica los
    rótulos de las cinco columnas de cada uno antes de leer un solo valor.
    """
    cab = next((i for i, f in enumerate(filas) if _sin_tildes(str(f[0])) == "mes y ano"), None)
    if cab is None or len(filas) < cab + 3:
        raise ValueError("CBA_LP_LI_2017.xls: no encuentro el encabezado «Mes y año»")
    regiones = {_sin_tildes(str(c)): j for j, c in enumerate(filas[cab]) if str(c).strip()}
    salida: dict[str, dict[str, dict[str, float]]] = {}
    for region in indices.REGIONES:
        if region not in regiones:
            raise ValueError(f"CBA_LP_LI_2017.xls: no encuentro el bloque «{region}»")
        ini = regiones[region]
        for k, (clave, r1, r2) in enumerate(SERIES_CANASTA):
            if ini + k >= len(filas[cab + 1]):
                raise ValueError(f"CBA_LP_LI_2017.xls: al bloque «{region}» le faltan columnas")
            hallado = (_sin_tildes(str(filas[cab + 1][ini + k])), _sin_tildes(str(filas[cab + 2][ini + k])))
            if hallado != (r1, r2):
                raise ValueError(
                    f"CBA_LP_LI_2017.xls: la columna {ini + k + 1} del bloque «{region}» dice {hallado} "
                    f"y esperaba {(r1, r2)} ({clave}); cambió la forma del archivo"
                )
        salida[region] = {clave: {} for clave, _, _ in SERIES_CANASTA}
    for i, f in enumerate(filas[cab + 3 :], start=cab + 4):
        if not isinstance(f[0], float):
            continue
        mes = _mes_de_serie(f[0], f"CBA_LP_LI_2017.xls fila {i}")
        for region in indices.REGIONES:
            for k, (clave, _, _) in enumerate(SERIES_CANASTA):
                donde = f"CBA_LP_LI_2017.xls fila {i} ({region}, {clave})"
                _agregar(salida[region][clave], mes, _numero(f[regiones[region] + k], donde), donde)
    if not salida["montevideo"]["cba"]:
        raise ValueError("CBA_LP_LI_2017.xls: no hay ningún valor")
    return salida


def faltantes(serie: dict[str, float]) -> list[str]:
    """Los meses que faltan entre el primero y el último de una serie."""
    meses = sorted(serie)
    a, z = (int(meses[0][:4]), int(meses[0][5:])), (int(meses[-1][:4]), int(meses[-1][5:]))
    todos, (y, m) = [], a
    while (y, m) <= z:
        todos.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return [x for x in todos if x not in serie]


def _serie_yaml(serie: dict[str, float], sangria: int) -> str:
    return "".join(f'{" " * sangria}"{mes}": {valor!r}\n' for mes, valor in sorted(serie.items()))


def armar_yaml(
    ur_serie: dict[str, float], canastas: dict[str, dict[str, dict[str, float]]], fecha: datetime.date
) -> str:
    """El texto completo de `indices.yml`."""
    t = [ENCABEZADO, "\nversion: 1\n", f'actualizado: "{fecha.isoformat()}"\n', "fuentes:\n"]
    t.append('  ur: "Banco Hipotecario del Uruguay (BHU), archivo UR.xls"\n')
    t.append('  canastas: "Instituto Nacional de Estadística (INE), archivo CBA_LP_LI_2017.xls, metodología 2017"\n')
    t.append("ultimo_mes:\n")
    t.append(f'  ur: "{max(ur_serie)}"\n')
    t.append(f'  canastas: "{max(canastas["montevideo"]["cba"])}"\n')
    t.append("ur:\n" + _serie_yaml(ur_serie, 2))
    t.append("canastas:\n")
    for region in indices.REGIONES:
        t.append(f"  {region}:\n")
        for clave, serie in canastas[region].items():
            t.append(f"    {clave}:\n" + _serie_yaml(serie, 6))
    return "".join(t)


def leer_xls(ruta: pathlib.Path) -> list[list[object]]:
    """Las filas de la primera hoja de un `.xls` (necesita `xlrd`)."""
    try:
        import xlrd
    except ImportError:
        sys.exit(
            "Falta xlrd para leer .xls. Esta herramienta es de mantenimiento: instalalo con\n"
            "    python -m pip install xlrd\n"
            "(no está en requirements.txt a propósito: las analistas no lo necesitan)."
        )
    libro = xlrd.open_workbook(str(ruta))
    if libro.datemode != 0:
        sys.exit(f"{ruta.name}: usa el calendario 1904 y esta herramienta sólo conoce el de 1900")
    hoja = libro.sheet_by_index(0)
    return [hoja.row_values(i) for i in range(hoja.nrows)]


def resumen(nombre: str, serie: dict[str, float]) -> str:
    meses = sorted(serie)
    huecos = faltantes(serie)
    extra = f"  FALTAN {len(huecos)} meses: {', '.join(huecos[:6])}" if huecos else ""
    return f"  {nombre:<34} {meses[0]} a {meses[-1]}  ({len(serie)} meses){extra}"


def main() -> int:
    ap = argparse.ArgumentParser(description="Regenera catalogo/indices.yml desde UR.xls y CBA_LP_LI_2017.xls.")
    ap.add_argument("ur", help="UR.xls")
    ap.add_argument("canastas", help="CBA_LP_LI_2017.xls")
    ap.add_argument("--aplicar", action="store_true", help="escribir (sin esto sólo se simula)")
    ap.add_argument("--salida", default=str(indices.RUTA), help="el indices.yml a escribir")
    ap.add_argument("--fecha", help="fecha de la actualización AAAA-MM-DD (por defecto, hoy)")
    args = ap.parse_args()

    rutas = [pathlib.Path(args.ur).expanduser(), pathlib.Path(args.canastas).expanduser()]
    for r in rutas:
        if not r.is_file():
            sys.exit(f"No existe {r}")
    try:
        ur_serie = parsear_ur(leer_xls(rutas[0]))
        canastas = parsear_canastas(leer_xls(rutas[1]))
    except ValueError as e:
        sys.exit(f"No escribo nada: {e}")
    fecha = datetime.date.fromisoformat(args.fecha) if args.fecha else datetime.date.today()
    texto = armar_yaml(ur_serie, canastas, fecha)

    print("Series leídas:")
    print(resumen("ur", ur_serie))
    for region in indices.REGIONES:
        for clave, serie in canastas[region].items():
            print(resumen(f"canastas.{region}.{clave}", serie))

    destino = pathlib.Path(args.salida)
    if destino.is_file():
        previo = indices.cargar.__wrapped__(destino)
        nuevo_ur, viejo_ur = set(ur_serie), set(previo["ur"])
        print(f"\nContra el indices.yml actual: UR +{len(nuevo_ur - viejo_ur)} meses, -{len(viejo_ur - nuevo_ur)}")
        cambiados = [m for m in nuevo_ur & viejo_ur if ur_serie[m] != previo["ur"][m]]
        if cambiados:
            print(f"  ATENCIÓN: {len(cambiados)} meses de UR ya cargados cambiaron de valor: {sorted(cambiados)[:5]}")
    if not args.aplicar:
        print("\nSimulado: no se escribió nada. Con --aplicar se reescribe", destino)
        return 0
    destino.write_text(texto, encoding="utf-8")
    print(f"\nEscrito {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
