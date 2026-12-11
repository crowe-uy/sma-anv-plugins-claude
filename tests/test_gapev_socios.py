"""Lo que `cargar-gapev.py` saca del padrón para la ficha: los socios y el Jefe."""

from __future__ import annotations

import yaml


def test_los_socios_del_padron_con_su_estado(herramienta) -> None:
    padron = {
        "95": {"socio": 95, "egreso": None, "integrantes": []},
        "7": {"socio": 7, "egreso": "24/05/2018", "integrantes": []},
        "12": {"socio": 12, "integrantes": []},
    }
    assert herramienta("cargar-gapev").socios_del_padron(padron) == [
        {"socio": 7, "activo": False},
        {"socio": 12, "activo": True},
        {"socio": 95, "activo": True},
    ]


def test_el_titular_es_el_jefe_y_no_la_columna_tit(herramienta) -> None:
    nucleo = [
        {"orden": 1, "nombre": "A", "parentesco": "Jefe", "titular": False},
        {"orden": 2, "nombre": "B", "parentesco": "Cónyuge / Pareja", "titular": True},
    ]
    assert herramienta("cargar-gapev").jefe_del_nucleo(nucleo)["nombre"] == "A"


def test_un_nucleo_sin_jefe_no_tiene_titular(herramienta) -> None:
    nucleo = [{"orden": 1, "nombre": "B", "parentesco": "Cónyuge / Pareja", "titular": True}]
    assert herramienta("cargar-gapev").jefe_del_nucleo(nucleo) is None
    assert herramienta("cargar-gapev").jefe_del_nucleo([]) is None


def test_el_certificado_que_falta_lo_observa_s22(plugin) -> None:
    catalogo = yaml.safe_load((plugin / "catalogo/controles.yml").read_text(encoding="utf-8"))
    controles = {c["id"]: c for c in catalogo["controles"]}
    assert not controles["S22"].get("cede_a"), "S22 es el dueño de la falta: no la cede"
    assert controles["S26"]["requiere"] == ["certificado_contador"], "S26 sólo corre si el certificado llegó"
    assert "f21.ingresos" in controles["S22"]["entradas"]
    assert "gapev.socios" in controles["C18"]["entradas"]
    assert "gapev.socios" in controles["C15"]["entradas"]
