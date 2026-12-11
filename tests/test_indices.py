"""`catalogo/indices.yml` (UR, CBA, línea de indigencia y de pobreza), su consulta y el script que lo regenera.

Los `.xls` no se pueden armar sin `xlwt`, así que el script se prueba con las
filas que `xlrd` entrega, inventadas acá. Los números de abajo son de juguete.
"""

from __future__ import annotations

import datetime
import itertools
import pathlib
import sys

import indices
import pytest

CANASTAS = ("cba", "cbna_inquilinos", "cbna_no_inquilinos", "cbt_inquilinos", "cbt_no_inquilinos")


def _serie_excel(anio: int, mes: int) -> float:
    return float((datetime.date(anio, mes, 1) - datetime.date(1899, 12, 30)).days)


def _meses_seguidos(desde: str, hasta: str) -> list[str]:
    out, (a, m) = [], (int(desde[:4]), int(desde[5:]))
    while f"{a:04d}-{m:02d}" <= hasta:
        out.append(f"{a:04d}-{m:02d}")
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)
    return out


# --- el catálogo que viaja ----------------------------------------------------


def test_indices_carga_y_cubre_un_rango_continuo() -> None:
    datos = indices.cargar()
    assert datos["version"] == 1 and datos["fuentes"]["ur"] and datos["actualizado"]
    series = {"ur": datos["ur"]} | {
        f"{r}.{s}": datos["canastas"][r][s] for r, s in itertools.product(indices.REGIONES, CANASTAS)
    }
    for nombre, serie in series.items():
        meses = sorted(serie)
        assert meses == _meses_seguidos(meses[0], meses[-1]), f"{nombre} tiene meses salteados"
        assert all(isinstance(v, float) and v > 0 for v in serie.values()), nombre
    assert min(datos["ur"]) <= "2016-01" and max(datos["ur"]) >= "2026-09"
    assert min(datos["canastas"]["montevideo"]["cba"]) == "2016-01"
    assert datos["ultimo_mes"]["ur"] == max(datos["ur"])
    assert datos["ultimo_mes"]["canastas"] == max(datos["canastas"]["montevideo"]["cba"])


def test_las_cinco_series_de_las_dos_regiones_cubren_los_mismos_meses() -> None:
    canastas = indices.cargar()["canastas"]
    meses = {frozenset(s) for r in canastas.values() for s in r.values()}
    assert len(meses) == 1


def test_consulta_devuelve_el_valor_del_mes() -> None:
    datos = indices.cargar()
    assert indices.ur("2026-09") == datos["ur"]["2026-09"]
    assert indices.ur(datetime.date(2026, 9, 15)) == indices.ur("2026-09")
    for region in indices.REGIONES:
        assert indices.cba("2026-09", region) == datos["canastas"][region]["cba"]["2026-09"]
        assert indices.li("2026-09", region) == indices.cba("2026-09", region)
        for tenencia in indices.TENENCIAS:
            assert indices.lp("2026-09", region, tenencia) == datos["canastas"][region][f"cbt_{tenencia}"]["2026-09"]
    # La línea de pobreza es más alta que la de indigencia, y la de inquilinos más que la de no inquilinos.
    assert indices.lp("2026-09", "montevideo", "no_inquilinos") > indices.li("2026-09", "montevideo")
    assert indices.lp("2026-09", "interior", "inquilinos") > indices.lp("2026-09", "interior", "no_inquilinos")


def test_valores_de_referencia_de_los_archivos_de_la_anv() -> None:
    """Filas leídas a mano de `CBA_LP_LI_2017.xls` y `UR.xls`: fijan qué columna es cada serie."""
    assert round(indices.cba("2026-11", "montevideo"), 2) == 6971.13
    assert round(indices.cba("2026-11", "interior"), 2) == 6019.30
    assert round(indices.lp("2026-11", "montevideo", "inquilinos"), 2) == 25704.59
    assert round(indices.lp("2026-11", "montevideo", "no_inquilinos"), 2) == 15931.73
    assert round(indices.lp("2026-11", "interior", "inquilinos"), 2) == 20673.61
    assert round(indices.lp("2026-11", "interior", "no_inquilinos"), 2) == 13862.75
    assert indices.ur("2025-07") == 1829.06  # venía como texto «1.829,06»
    assert indices.ur("2022-09") == 1487.3


def test_un_mes_que_no_esta_falla_y_no_devuelve_otro() -> None:
    ultimo = indices.cargar()["ultimo_mes"]["canastas"]
    siguiente = _meses_seguidos(ultimo, f"{int(ultimo[:4]) + 1}-12")[1]
    for pedir in (
        lambda: indices.cba(siguiente, "montevideo"),
        lambda: indices.li(siguiente, "interior"),
        lambda: indices.lp(siguiente, "montevideo", "inquilinos"),
        lambda: indices.ur("1900-01"),
        lambda: indices.ur("2999-12"),
    ):
        with pytest.raises(indices.IndiceFaltante, match="actualizá el plugin"):
            pedir()
    with pytest.raises(indices.IndiceFaltante, match=r"hay de 2016-01 a "):
        indices.cba("2015-12", "montevideo")


def test_la_consulta_no_adivina_ni_acepta_cualquier_cosa() -> None:
    for malo in ("2026-9", "2026/09", "26-09", "2026-13", "", 202609):
        with pytest.raises(ValueError, match="AAAA-MM"):
            indices.ur(malo)
    with pytest.raises(ValueError, match="región"):
        indices.cba("2026-09", "rural")
    with pytest.raises(ValueError, match="tenencia"):
        indices.lp("2026-09", "montevideo", "propietarios")
    with pytest.raises(TypeError):
        indices.lp("2026-09", "montevideo")  # type: ignore[call-arg]  # la tenencia es obligatoria


# --- el script que lo regenera -------------------------------------------------


@pytest.fixture(scope="module")
def act(herramienta):
    return herramienta("actualizar-indices")


def _filas_ur(extra: list[list[object]] | None = None) -> list[list[object]]:
    cuerpo = [
        [_serie_excel(2025, 6), 1827.85],
        [_serie_excel(2025, 7), "1.829,06"],  # el único valor que viene como texto
        [_serie_excel(2025, 8), 1829.02],
        ["", ""],
        ["Fuente: Banco Hipotecario del Uruguay (BHU).", ""],
    ]
    return [["Unidad Reajustable", ""], ["", ""], ["Mes y año", "Valor"], ["", ""], *(extra or []), *cuerpo]


def _filas_canastas(meses: list[tuple[int, int]] = ((2026, 1), (2026, 2), (2026, 3))) -> list[list[object]]:
    cab = [
        ["Líneas de pobreza e indigencia", *[""] * 11],
        ["Mes y año", "Montevideo", "", "", "", "", "", "Interior ", "", "", "", ""],
        ["", "CBA (1) ", "CBNA (2)", "CBNA (3)", "CBT (4)", "CBT (5)", "",
         "CBA (1) ", "CBNA (2)", "CBNA (3)", "CBT (4)", "CBT (5)"],
        ["", "", "inquilinos", "no inquilinos", "inquilinos", "no inquilinos", "",
         "", "inquilinos", "no inquilinos", "inquilinos", "no inquilinos"],
        [""] * 12,
    ]
    datos = []
    for k, (a, m) in enumerate(meses, start=1):
        datos.append([_serie_excel(a, m), *[100.0 * k + c for c in range(5)], "", *[50.0 * k + c for c in range(5)]])
    return [*cab, *datos, ["Fuente: INE.", *[""] * 11]]


def test_parsear_ur_lee_numeros_y_texto_en_formato_espanol(act) -> None:
    assert act.parsear_ur(_filas_ur()) == {"2025-06": 1827.85, "2025-07": 1829.06, "2025-08": 1829.02}


def test_parsear_canastas_asigna_cada_columna_a_su_serie(act) -> None:
    c = act.parsear_canastas(_filas_canastas())
    assert c["montevideo"]["cba"] == {"2026-01": 100.0 + 0, "2026-02": 200.0, "2026-03": 300.0}
    assert c["montevideo"]["cbt_inquilinos"]["2026-02"] == 203.0
    assert c["montevideo"]["cbt_no_inquilinos"]["2026-02"] == 204.0
    assert c["interior"]["cba"]["2026-01"] == 50.0
    assert c["interior"]["cbna_no_inquilinos"]["2026-03"] == 152.0
    assert set(c["interior"]) == set(CANASTAS)


def test_si_cambia_la_forma_del_archivo_no_escribe(act) -> None:
    filas = _filas_canastas()
    filas[3][4], filas[3][5] = filas[3][5], filas[3][4]  # «no inquilinos» e «inquilinos» cambiadas de lugar
    with pytest.raises(ValueError, match="cambió la forma del archivo"):
        act.parsear_canastas(filas)
    sin_interior = _filas_canastas()
    sin_interior[1][7] = "Rural"
    with pytest.raises(ValueError, match="bloque «interior»"):
        act.parsear_canastas(sin_interior)
    with pytest.raises(ValueError, match="encabezado"):
        act.parsear_ur([["x", "y"], [_serie_excel(2025, 6), 1.0]])
    with pytest.raises(ValueError, match="primer día"):
        act.parsear_ur(_filas_ur([[_serie_excel(2025, 5) + 14, 1.0]]))
    with pytest.raises(ValueError, match="aparece dos veces"):
        act.parsear_ur(_filas_ur([[_serie_excel(2025, 6), 1.0]]))
    with pytest.raises(ValueError, match="no puedo leer"):
        act.parsear_ur(_filas_ur([[_serie_excel(2025, 5), "mil"]]))
    with pytest.raises(ValueError, match="no es positivo"):
        act.parsear_ur(_filas_ur([[_serie_excel(2025, 5), 0.0]]))


def test_faltantes_avisa_los_meses_salteados(act) -> None:
    assert act.faltantes({"2025-11": 1.0, "2026-02": 1.0}) == ["2025-12", "2026-01"]
    assert act.faltantes({"2025-11": 1.0, "2025-12": 1.0}) == []


def test_el_yaml_generado_se_consulta_igual(act, tmp_path) -> None:
    ruta = tmp_path / "indices.yml"
    ruta.write_text(
        act.armar_yaml(
            act.parsear_ur(_filas_ur()), act.parsear_canastas(_filas_canastas()), datetime.date(2026, 12, 11)
        ),
        encoding="utf-8",
    )
    assert indices.ur("2025-07", ruta) == 1829.06
    assert indices.cba("2026-03", "interior", ruta) == 150.0
    assert indices.lp("2026-01", "montevideo", "inquilinos", ruta) == 103.0
    assert indices.cargar(ruta)["actualizado"] == "2026-12-11"
    assert indices.cargar(ruta)["ultimo_mes"] == {"ur": "2025-08", "canastas": "2026-03"}
    with pytest.raises(indices.IndiceFaltante, match="hay de 2026-01 a 2026-03"):
        indices.cba("2026-04", "montevideo", ruta)


def test_el_script_simula_y_con_aplicar_escribe(act, tmp_path, monkeypatch, capsys) -> None:
    for nombre in ("UR.xls", "CBA.xls"):
        (tmp_path / nombre).write_bytes(b"x")
    filas = {"UR.xls": _filas_ur(), "CBA.xls": _filas_canastas()}
    monkeypatch.setattr(act, "leer_xls", lambda ruta: filas[ruta.name])
    salida = tmp_path / "indices.yml"
    base = ["actualizar-indices.py", str(tmp_path / "UR.xls"), str(tmp_path / "CBA.xls"), "--salida", str(salida),
            "--fecha", "2026-12-11"]
    monkeypatch.setattr(sys, "argv", base)
    assert act.main() == 0
    assert "Simulado" in capsys.readouterr().out and not salida.exists()
    monkeypatch.setattr(sys, "argv", [*base, "--aplicar"])
    assert act.main() == 0
    assert indices.ur("2025-06", salida) == 1827.85
    # Una segunda corrida cuenta qué cambió contra lo que ya hay.
    filas["UR.xls"] = _filas_ur([[_serie_excel(2025, 5), 1800.0]])
    monkeypatch.setattr(sys, "argv", base)
    assert act.main() == 0
    assert "UR +1 meses" in capsys.readouterr().out
    # Y un archivo que no tiene la forma conocida no escribe nada.
    salida.unlink()
    filas["CBA.xls"] = [["otra cosa", ""]]
    monkeypatch.setattr(sys, "argv", [*base, "--aplicar"])
    with pytest.raises(SystemExit, match="No escribo nada"):
        act.main()
    assert not salida.exists()


def test_sin_xlrd_el_script_lo_dice(act, tmp_path, monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "xlrd", None)  # `import xlrd` falla con ImportError
    with pytest.raises(SystemExit, match="pip install xlrd"):
        act.leer_xls(tmp_path / "UR.xls")


def test_xlrd_no_esta_en_los_requisitos(plugin) -> None:
    lineas = [x.strip().lower() for x in (plugin / "requirements.txt").read_text(encoding="utf-8").splitlines()]
    assert not [x for x in lineas if x.startswith("xlrd")], "las analistas no lo necesitan: es de mantenimiento"


def test_el_yaml_que_viaja_es_lo_que_genera_el_script_desde_los_xls(act) -> None:
    """Sólo corre donde están los `.xls` y `xlrd` (la máquina de quien publica)."""
    pytest.importorskip("xlrd")
    templates = pathlib.Path(__file__).resolve().parents[1] / "anv-subsidios/templates"
    ur_xls, canastas_xls = templates / "UR.xls", templates / "CBA_LP_LI_2017.xls"
    if not (ur_xls.is_file() and canastas_xls.is_file()):
        pytest.skip("los .xls de la ANV no están en esta máquina")
    previo = indices.cargar()
    ur = act.parsear_ur(act.leer_xls(ur_xls))
    canastas = act.parsear_canastas(act.leer_xls(canastas_xls))
    assert ur == previo["ur"]
    assert canastas == previo["canastas"]
