"""Un control retirado queda en el catálogo, pero no se evalúa ni se le exige a nadie."""

from __future__ import annotations

import yaml


def _cabezal() -> dict:
    return {"tipo": "cooperativa", "identificacion": {"regimen": "usuarios"}, "documentos": {}, "controles": {}}


def test_c01_y_c02_estan_retirados_y_siguen_en_el_catalogo(plugin) -> None:
    catalogo = yaml.safe_load((plugin / "catalogo/controles.yml").read_text(encoding="utf-8"))
    controles = {c["id"]: c for c in catalogo["controles"]}
    assert controles["C01"]["estado"] == "retirado"
    assert controles["C02"]["estado"] == "retirado"
    assert "Retirado" in controles["C01"]["nota"]


def test_un_retirado_no_le_aplica_a_ninguna_ficha(herramienta) -> None:
    val = herramienta("validar")
    assert not val.aplica_a_la_ficha(val.CATALOGO["C01"], _cabezal())
    assert val.aplica_a_la_ficha(val.CATALOGO["C03"], _cabezal())


def test_preevaluar_no_le_pide_el_dato_a_la_analista(herramienta) -> None:
    pre, val = herramienta("preevaluar"), herramienta("validar")
    veredictos, campos, quedan = pre.resolver(_cabezal(), val)
    for cid in ("C01", "C02"):
        assert veredictos[cid]["estado"] == "no_aplica"
        assert "retiró" in veredictos[cid]["hallazgo"]
        assert cid not in campos, "un control retirado no abre un campo para cargar"
        assert cid not in quedan


def test_el_visor_recibe_la_marca(herramienta) -> None:
    catalogo = herramienta("generar-ficha").cargar_controles(extendido=True)
    assert catalogo["C01"]["retirado"] is True
    assert catalogo["C03"]["retirado"] is False
