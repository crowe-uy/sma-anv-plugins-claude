"""Un documento válido que a esa persona no se le pide se aparta: lo marca el evaluador, lo mueve el script.

Todo con paquetes inventados en `tmp_path`.
"""

from __future__ import annotations

import copy
import pathlib

import sintetico as s
from comun import CARPETA_APARTADOS, cargar_herramienta, leer_apartados

AP = cargar_herramienta("apartar-sobrantes")
FE = cargar_herramienta("fusionar-evaluado")
VAL = cargar_herramienta("validar")

FUERA = CARPETA_APARTADOS
PAG1, PAG2 = "99/f21-0001.jpg", "99/f21-0002.jpg"
SOBRA = {"documento": "f21", "motivo": "Lo presentado no corresponde a ese ingreso.", "control": "S22"}


def lectura_de_dos_paginas() -> dict:
    """El F21 sintético, con una segunda página (la de «otro integrante»)."""
    lectura = s.lectura_f21()
    lectura["documentos"]["f21"]["versiones"][0]["archivos"].append(
        {"ruta": PAG2, "paginas": [1], "naturaleza": "escaneado", "nivel": "socio", "socio": 99})
    return lectura


def evaluado(raiz: pathlib.Path, sobran: list[dict] | None, dos_paginas: bool = False, rechaza: bool = False) -> None:
    """Un paquete leído y fundido, con el juicio del evaluador (que trae `sobran`) ya fundido."""
    s.paquete(raiz)
    s.leido(raiz, "cooperativa", {"documentos": {}, "diferidos": []})
    s.leido(raiz, "socio-99", lectura_de_dos_paginas() if dos_paginas else s.lectura_f21())
    assert s.correr("fusionar-extraido", str(raiz), "--aplicar").returncode == 0
    assert s.correr("derivar-manifiesto", str(raiz), "--aplicar").returncode == 0
    for u in ("cooperativa", "socio-99"):
        assert s.correr("preevaluar", str(raiz), "--unidad", u, "--aplicar").returncode == 0
        juicio = s.juicio_del_agente(raiz, u)
        if u == "socio-99" and sobran is not None:
            juicio["documentos_que_sobran"] = sobran
            s.escribir(raiz / f"db/evaluado/{u}/juicio.json", juicio)
        r = s.correr("fusionar-evaluado", str(raiz), "--unidad", u, "--aplicar")
        assert r.returncode == (1 if rechaza and u == "socio-99" else 0), r.stdout


def ficha(raiz: pathlib.Path) -> dict:
    return s.leer(raiz / "db/socio-99.json")


def rutas_f21(raiz: pathlib.Path) -> list[str]:
    return [a["ruta"] for a in ficha(raiz)["documentos"]["f21"]["versiones"][0]["archivos"]]


def apartar(raiz: pathlib.Path, *args: str):
    r = s.correr("apartar-sobrantes", str(raiz), *args)
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def estado(raiz: pathlib.Path) -> str:
    return s.correr("estado-paquete", str(raiz), "--liberar").stdout + s.correr("estado-paquete", str(raiz)).stdout


def valida(raiz: pathlib.Path) -> None:
    r = s.correr("validar", "--estricto", str(raiz / "db/cooperativa.json"), str(raiz / "db/socio-99.json"))
    assert "✗" not in r.stdout and r.returncode == 0, r.stdout + r.stderr


# --- el fusionador ----------------------------------------------------------------


def test_el_fusionador_deja_la_marca_en_la_ficha(tmp_path) -> None:
    evaluado(tmp_path, [SOBRA])
    marca = ficha(tmp_path)["documentos"]["f21"]["apartado"]
    assert marca == {"motivo": SOBRA["motivo"], "control": "S22"}
    assert (tmp_path / PAG1).exists()          # marcar no mueve nada


def test_el_fusionador_rechaza_un_documento_que_no_esta(tmp_path) -> None:
    evaluado(tmp_path, [dict(SOBRA, documento="recibos")], rechaza=True)
    assert "apartado" not in ficha(tmp_path)["documentos"]["f21"]
    juicio = s.leer(tmp_path / "db/evaluado/socio-99/juicio.json")
    r = s.correr("fusionar-evaluado", str(tmp_path), "--unidad", "socio-99")
    assert "recibos" in r.stdout and "no tiene ese documento" in r.stdout
    assert juicio["documentos_que_sobran"]


def test_el_fusionador_rechaza_una_ruta_ajena_el_control_inventado_y_el_motivo_vacio(tmp_path) -> None:
    evaluado(tmp_path, None)
    juicio = s.leer(tmp_path / "db/evaluado/socio-99/juicio.json")
    juicio["documentos_que_sobran"] = [
        dict(SOBRA, archivos=["99/otra-cosa.jpg"]), dict(SOBRA, control="S99"), dict(SOBRA, motivo=" ")]
    s.escribir(tmp_path / "db/evaluado/socio-99/juicio.json", juicio)
    r = s.correr("fusionar-evaluado", str(tmp_path), "--unidad", "socio-99", "--aplicar")
    assert r.returncode == 1
    for frase in ("no es archivo de ese documento", "no es un control", "falta el motivo"):
        assert frase in r.stdout
    assert "apartado" not in ficha(tmp_path)["documentos"]["f21"]


def test_si_las_rutas_alcanzan_a_todo_el_documento_la_marca_no_las_lista(tmp_path) -> None:
    evaluado(tmp_path, [dict(SOBRA, archivos=[PAG1, PAG2])], dos_paginas=True)
    assert "archivos" not in ficha(tmp_path)["documentos"]["f21"]["apartado"]


# --- mover y reescribir ------------------------------------------------------------


def test_apartar_mueve_el_documento_y_las_rutas_de_la_ficha_lo_siguen(tmp_path) -> None:
    evaluado(tmp_path, [SOBRA])
    r = apartar(tmp_path, "--aplicar", "--solo", "no-pedidos")
    assert not (tmp_path / PAG1).exists() and (tmp_path / FUERA / PAG1).is_file()
    assert rutas_f21(tmp_path) == [f"{FUERA}/{PAG1}"]
    d = ficha(tmp_path)["documentos"]["f21"]
    assert d["versiones"][0]["datos"]["egresos"]["evidencia"]["archivo"] == f"{FUERA}/{PAG1}"
    assert "Lo presentado no corresponde" in r.stdout and "S22" in r.stdout
    fila = leer_apartados(tmp_path)[0]
    assert fila["motivo"] == AP.NO_PEDIDO and "Lo presentado no corresponde" in fila["detalle"]
    assert "Lo presentado no corresponde" in (tmp_path / FUERA / "LEEME.txt").read_text(encoding="utf-8")
    valida(tmp_path)


def test_el_estado_llega_a_completo_y_el_manifiesto_se_deriva_igual(tmp_path) -> None:
    evaluado(tmp_path, [SOBRA])
    apartar(tmp_path, "--aplicar", "--solo", "no-pedidos")
    out = estado(tmp_path)
    assert "falta fundir" not in out and "evaluar de nuevo" not in out, out
    r = s.correr("derivar-manifiesto", str(tmp_path), "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    assert s.correr("generar-ficha", str(tmp_path)).returncode == 0
    assert "nada: el paquete está completo" in s.correr("estado-paquete", str(tmp_path)).stdout


def test_si_sobra_lo_de_un_integrante_se_apartan_sus_archivos_no_el_documento(tmp_path) -> None:
    evaluado(tmp_path, [dict(SOBRA, archivos=[PAG2])], dos_paginas=True)
    assert ficha(tmp_path)["documentos"]["f21"]["apartado"]["archivos"] == [PAG2]
    apartar(tmp_path, "--aplicar", "--solo", "no-pedidos")
    assert (tmp_path / PAG1).exists() and not (tmp_path / PAG2).exists()
    assert (tmp_path / FUERA / PAG2).is_file()
    assert rutas_f21(tmp_path) == [PAG1, f"{FUERA}/{PAG2}"]
    valida(tmp_path)


def test_correrlo_dos_veces_no_mueve_nada_la_segunda(tmp_path) -> None:
    evaluado(tmp_path, [SOBRA])
    apartar(tmp_path, "--aplicar", "--solo", "no-pedidos")
    despues, registro = ficha(tmp_path), leer_apartados(tmp_path)
    r = apartar(tmp_path, "--aplicar", "--solo", "no-pedidos")
    assert "nada que apartar" in r.stdout
    assert ficha(tmp_path) == despues and leer_apartados(tmp_path) == registro


def test_refundir_el_mismo_juicio_con_el_archivo_ya_movido_no_cambia_la_marca(tmp_path) -> None:
    evaluado(tmp_path, [SOBRA])
    apartar(tmp_path, "--aplicar", "--solo", "no-pedidos")
    antes = ficha(tmp_path)["documentos"]["f21"]["apartado"]
    r = s.correr("fusionar-evaluado", str(tmp_path), "--unidad", "socio-99", "--aplicar")
    assert r.returncode == 0, r.stdout
    d = ficha(tmp_path)["documentos"]["f21"]
    assert d["apartado"] == antes and d["versiones"][0]["archivos"][0]["ruta"] == f"{FUERA}/{PAG1}"


def test_la_simulacion_no_mueve_nada_ni_toca_la_ficha(tmp_path) -> None:
    evaluado(tmp_path, [SOBRA])
    antes = ficha(tmp_path)
    r = apartar(tmp_path, "--solo", "no-pedidos")
    assert "apartaría" in r.stdout and (tmp_path / PAG1).exists() and not (tmp_path / FUERA).exists()
    assert ficha(tmp_path) == antes


def test_sin_marca_el_script_no_aparta_ningun_documento(tmp_path) -> None:
    evaluado(tmp_path, None)
    r = apartar(tmp_path, "--aplicar")
    assert "nada que apartar" in r.stdout and (tmp_path / PAG1).exists()


# --- devolver ----------------------------------------------------------------------


def test_devolver_deja_la_ficha_y_el_disco_como_estaban_sin_la_marca(tmp_path) -> None:
    evaluado(tmp_path, [SOBRA])
    marcada = ficha(tmp_path)
    apartar(tmp_path, "--aplicar", "--solo", "no-pedidos")
    apartar(tmp_path, "--aplicar", "--devolver", PAG1)
    assert (tmp_path / PAG1).is_file() and not (tmp_path / FUERA).exists()
    vuelta = ficha(tmp_path)
    assert "apartado" not in vuelta["documentos"]["f21"]
    esperada = copy.deepcopy(marcada)
    del esperada["documentos"]["f21"]["apartado"]
    for f in (vuelta, esperada):
        f.pop("actualizado")
    assert vuelta == esperada
    valida(tmp_path)


def test_devolver_una_pagina_de_una_marca_parcial_saca_la_marca_y_es_idempotente(tmp_path) -> None:
    evaluado(tmp_path, [dict(SOBRA, archivos=[PAG2])], dos_paginas=True)
    apartar(tmp_path, "--aplicar", "--solo", "no-pedidos")
    apartar(tmp_path, "--aplicar", "--devolver", PAG2)
    assert rutas_f21(tmp_path) == [PAG1, PAG2] and "apartado" not in ficha(tmp_path)["documentos"]["f21"]
    r = apartar(tmp_path, "--aplicar", "--devolver", PAG2)
    assert "no figura entre los apartados" in r.stdout
    valida(tmp_path)


# --- el esquema ----------------------------------------------------------------------


def test_la_ficha_con_apartado_valida_contra_el_esquema_y_una_marca_mal_formada_no(tmp_path) -> None:
    evaluado(tmp_path, [SOBRA])
    f = tmp_path / "db/socio-99.json"
    problemas, _avisos, _ = VAL.validar(str(f))
    assert not problemas
    mala = ficha(tmp_path)
    mala["documentos"]["f21"]["apartado"] = {"motivo": "x"}
    s.escribir(f, mala)
    problemas, _avisos, _ = VAL.validar(str(f))
    assert any("control" in p for p in problemas), problemas
