"""Sin saber el régimen no se descarta ningún control."""

from __future__ import annotations

USUARIOS = {"aplica_a": "usuarios"}
PRIMERA_VEZ = {"aplica_a": "propietarios_primera_vez"}


def _cabezal(regimen=None, f20=None) -> dict:
    ficha: dict = {"tipo": "cooperativa", "identificacion": {"regimen": regimen}, "documentos": {}, "controles": {}}
    if f20 is not None:
        filas = [{"formulario": i + 1, "regimen": r} for i, r in enumerate(f20)]
        ficha["documentos"]["f20"] = {"versiones": [{"v": 1, "datos": {"datos_institucionales": {"valor": filas}}}]}
    return ficha


def test_sin_regimen_no_se_descarta_nada(herramienta) -> None:
    val = herramienta("validar")
    assert val.regimen_de(_cabezal()) is None
    assert val.aplica_a_la_ficha(USUARIOS, _cabezal())
    assert val.aplica_a_la_ficha(PRIMERA_VEZ, _cabezal())


def test_el_regimen_confirmado_decide(herramienta) -> None:
    val = herramienta("validar")
    assert val.aplica_a_la_ficha(USUARIOS, _cabezal("usuarios"))
    assert not val.aplica_a_la_ficha(USUARIOS, _cabezal("propietarios"))
    assert not val.aplica_a_la_ficha(PRIMERA_VEZ, _cabezal("usuarios"))


def test_si_falta_se_toma_el_del_f20(herramienta) -> None:
    val = herramienta("validar")
    assert val.regimen_de(_cabezal(f20=["usuarios", "usuarios"])) == "usuarios"
    assert not val.aplica_a_la_ficha(USUARIOS, _cabezal(f20=["propietarios"]))
    # el de la analista manda sobre el del formulario
    assert val.regimen_de(_cabezal("propietarios", f20=["usuarios"])) == "propietarios"


def test_dos_f20_que_no_coinciden_no_deciden(herramienta) -> None:
    val = herramienta("validar")
    assert val.regimen_de(_cabezal(f20=["usuarios", "propietarios"])) is None
    assert val.regimen_de(_cabezal(f20=[None, "otra cosa"])) is None


def test_preevaluar_no_marca_no_aplica_sin_regimen(herramienta) -> None:
    pre, val = herramienta("preevaluar"), herramienta("validar")
    veredictos, _campos, _quedan = pre.resolver(_cabezal(), val)
    # Los retirados (C01, C02) se descartan siempre: no dependen del régimen.
    retirados = {c for c, cat in val.CATALOGO.items() if cat.get("estado") == "retirado"}
    descartados = [c for c, v in veredictos.items() if v["estado"] == "no_aplica" and c not in retirados]
    assert not descartados, descartados
    veredictos, _campos, _quedan = pre.resolver(_cabezal(f20=["usuarios"]), val)
    assert veredictos["C20"]["estado"] == "no_aplica"
    assert "C19" not in veredictos or veredictos["C19"]["estado"] != "no_aplica"
