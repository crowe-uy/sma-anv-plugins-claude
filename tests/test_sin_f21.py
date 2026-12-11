"""Un socio sin Formulario F21 no se sigue analizando, y un control sin su documento queda sin dato.

Validado con la analista el 11/12/2026: muchos controles dependen del F21, y si el
socio no lo mandó se lo observa pidiéndole que lo adjunte, y nada más. Lo decide
`preevaluar.py`, no el evaluador. De paso, la misma tabla resuelve sin agente los
controles cuyo `requiere` nombra un documento que no llegó.
"""

from __future__ import annotations

import pathlib

import pytest
import sintetico as s
from comun import cargar_herramienta

PRE = cargar_herramienta("preevaluar")
VAL = cargar_herramienta("validar")
EP = cargar_herramienta("estado-paquete")

COMPLETO = "nada: el paquete está completo"


def _doc(ruta: str) -> dict:
    """Un documento presentado: una versión con un archivo."""
    return {"estado": "revision_humana", "version_actual": 1, "versiones": [{
        "v": 1, "archivos": [{"ruta": ruta, "paginas": [1], "naturaleza": "escaneado",
                              "nivel": "socio", "socio": 99}], "datos": {}}]}


def _socio(*presentados: str, falta: tuple[str, ...] = ()) -> dict:
    """Una ficha de socio sintética con esos documentos presentados."""
    f = s.ficha(VAL.CATALOGO, "socio-99", evaluada=False)
    f["documentos"] = {d: _doc(f"99/{d}-0001.jpg") for d in presentados}
    # La ausencia también se puede dejar dicha: `falta` y sin archivos.
    f["documentos"].update({d: {"estado": "falta", "versiones": []} for d in falta})
    return f


# --- la primera variante de la plantilla ----------------------------------------


@pytest.mark.parametrize(
    ("plantilla", "esperada"),
    [
        ("[No se presentó el F21 del socio [N]. Deben presentarlo. / El F21 del socio [N] está incompleto: "
         "falta [el nombre / el número]. Deben completarlo.]",
         "No se presentó el F21 del socio 99. Deben presentarlo."),
        ("Una sola frase del socio [N].", "Una sola frase del socio 99."),
        ("[Única variante del socio [N]]", "Única variante del socio 99"),
        ("", ""),
    ],
)
def test_la_primera_variante_de_una_plantilla(plantilla: str, esperada: str) -> None:
    assert PRE.variante_inicial(plantilla, 99) == esperada


def test_la_primera_variante_de_s04_es_la_del_f21_que_no_llego() -> None:
    texto = PRE.variante_inicial(VAL.CATALOGO["S04"]["observacion"], 99)
    assert texto == "No se presentó el Formulario F21 del socio 99. Deben presentarlo."


def test_el_catalogo_dice_quien_observa_la_falta_del_f21() -> None:
    assert PRE.dueno_de_la_falta(VAL, "f21") == "S04"
    assert PRE.dueno_de_la_falta(VAL, "bps_hln") is None  # sólo el hogar declara dueño acá


# --- un socio sin F21 ---------------------------------------------------------------


@pytest.mark.parametrize("ficha", [_socio(), _socio("bps_hln", falta=("f21",))], ids=["sin_la_clave", "falta"])
def test_sin_f21_un_control_observa_y_el_resto_no_se_evalua(ficha: dict) -> None:
    veredictos, campos, quedan = PRE.resolver(ficha, VAL)
    assert quedan == [], "no queda nada para el agente"
    assert campos == {}
    nivel_s = {c for c in VAL.CATALOGO if c.startswith("S")}
    assert set(veredictos) == nivel_s, "todos los controles del socio quedan resueltos"
    s04 = veredictos["S04"]
    assert s04["estado"] == "observado" and s04["efecto"] == "observa"
    assert s04["observacion"]["texto"] == "No se presentó el Formulario F21 del socio 99. Deben presentarlo."
    otros = {cid: v for cid, v in veredictos.items() if cid != "S04"}
    assert {v["estado"] for v in otros.values()} == {"no_exigible"}
    assert all(v["hallazgo"] == "No se evalúa: falta el Formulario F21, que se observa." for v in otros.values())


def test_sin_f21_tampoco_se_le_pide_el_dato_a_la_analista() -> None:
    """S03 y S30 son de SIGB: sin F21 no se abre ningún campo para cargar a mano."""
    veredictos, campos, _ = PRE.resolver(_socio(), VAL)
    assert veredictos["S03"]["estado"] == "no_exigible" and veredictos["S30"]["estado"] == "no_exigible"
    assert campos == {}


def test_con_f21_el_script_no_observa_nada_por_su_cuenta() -> None:
    veredictos, _, quedan = PRE.resolver(_socio("f21"), VAL)
    assert "S04" in quedan and "S04" not in veredictos
    assert all(v["estado"] != "observado" for v in veredictos.values())


def test_el_cabezal_no_se_toca() -> None:
    cabezal = {"tipo": "cooperativa", "identificacion": {"regimen": "usuarios"}, "documentos": {}, "controles": {}}
    veredictos, _, _ = PRE.resolver(cabezal, VAL)
    assert all(v["estado"] != "observado" for v in veredictos.values())


def test_con_solo_un_control_la_ronda_respeta_el_f21() -> None:
    veredictos, _, quedan = PRE.resolver(_socio(), VAL, solo=["S31"])
    assert set(veredictos) == {"S31"} and veredictos["S31"]["estado"] == "no_exigible" and quedan == []


# --- requiere: un control sin su documento queda sin dato ---------------------------


def test_un_documento_requerido_que_no_llego_deja_el_control_sin_evaluar() -> None:
    veredictos, _, quedan = PRE.resolver(_socio("f21", "recibos"), VAL)
    for cid in ("S17", "S18", "S20", "S21"):  # requieren la HLN o el Negativo
        assert veredictos[cid]["estado"] == "no_exigible", cid
        assert veredictos[cid]["hallazgo"].startswith("No se evalúa: no se presentó "), cid
    assert "Historia Laboral Nominada" in veredictos["S17"]["hallazgo"]
    assert "Negativo de Actividad" in veredictos["S18"]["hallazgo"]
    assert "S16" in quedan, "que falte la HLN lo observa S16, que no requiere la HLN"
    assert "S23" in quedan and "S24" in quedan  # los recibos llegaron


def test_con_el_documento_el_control_va_al_agente() -> None:
    _, _, quedan = PRE.resolver(_socio("f21", "bps_hln", "bps_negativo", "recibos"), VAL)
    assert {"S17", "S18", "S20", "S21"} <= set(quedan)


def test_un_documento_que_lee_un_script_no_cuenta_como_faltante() -> None:
    """S05 requiere el padrón de GAPEV: sin él no se da por faltante, queda para quien lo mire."""
    veredictos, _, quedan = PRE.resolver(_socio("f21"), VAL)
    assert "S05" in quedan and "S05" not in veredictos


def test_el_requiere_de_un_control_no_nombra_lo_que_el_hogar_deja_observar() -> None:
    """Si S04 requiriera el F21 nunca lo vería faltar: el guardia ya lo canta."""
    assert "f21" not in VAL.CATALOGO["S04"]["requiere"]


# --- de punta a punta: el estado lo da por evaluado ----------------------------------


def _paquete_sin_f21(tmp_path: pathlib.Path) -> pathlib.Path:
    raiz = s.paquete(tmp_path)
    s.leido(raiz, "cooperativa", {"documentos": {}, "diferidos": []})
    s.leido(raiz, "socio-99", {"documentos": {}, "diferidos": []})
    r = s.correr("fusionar-extraido", str(raiz), "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    return raiz


def test_el_socio_sin_f21_se_evalua_sin_agente(tmp_path: pathlib.Path) -> None:
    raiz = _paquete_sin_f21(tmp_path)
    r = s.correr("preevaluar", str(raiz), "--unidad", "socio-99", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    mec = s.leer(raiz / "db/evaluado/socio-99/mecanico.json")
    assert mec["para_el_agente"] == []
    assert (raiz / "db/evaluado/socio-99/juicio.json").exists(), "un juicio vacío: nada que juzgar"

    # Sin evaluador, directo a fundir.
    r = s.correr("fusionar-evaluado", str(raiz), "--unidad", "socio-99", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    ficha = s.leer(raiz / "db/socio-99.json")
    estados = {c["estado"] for cid, c in ficha["controles"].items() if cid != "S04"}
    assert estados == {"no_exigible"}
    s04 = ficha["controles"]["S04"]
    assert s04["estado"] == "observado"
    assert s04["observacion"]["texto"] == "No se presentó el Formulario F21 del socio 99. Deben presentarlo."
    problemas, avisos, _ = VAL.validar(str(raiz / "db/socio-99.json"))
    assert problemas == [], problemas

    # El estado lo da por evaluado y no manda a evaluar nada.
    e = EP.estado(raiz)
    assert 99 in e["socios"]["hechos"], e["socios"]
    assert 99 not in e["socios"]["extraidos"] and 99 not in e["socios"]["a_medias"]
    assert "socio-99" not in (e["falta_fundir"]["evaluacion"] + list(e["reevaluar"]))


def test_si_llega_el_f21_la_unidad_se_evalua_de_nuevo(tmp_path: pathlib.Path) -> None:
    raiz = _paquete_sin_f21(tmp_path)
    r = s.correr("preevaluar", str(raiz), "--unidad", "socio-99", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    r = s.correr("fusionar-evaluado", str(raiz), "--unidad", "socio-99", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr

    s.leido(raiz, "socio-99", s.lectura_f21())                    # llega el F21
    r = s.correr("fusionar-extraido", str(raiz), "--unidad", "socio-99", "--forzar", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    r = s.correr("preevaluar", str(raiz), "--unidad", "socio-99", "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    mec = s.leer(raiz / "db/evaluado/socio-99/mecanico.json")
    assert "S04" in mec["para_el_agente"] and "S04" not in mec["controles"]
    assert not (raiz / "db/evaluado/socio-99/juicio.json").exists(), "el juicio vacío era de la lectura anterior"
