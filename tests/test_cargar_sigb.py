"""La planilla de SIGB en las fichas, y los cuatro controles que se resuelven con ella.

Todo sintético: paquetes armados en el momento con `sintetico.py`.
"""

from __future__ import annotations

import json
import pathlib

import pytest
import sintetico as s
from comun import cargar_herramienta, version_vigente
from test_parsear_sigb import EJEMPLO, armar_docx

VAL = cargar_herramienta("validar")
PRE = cargar_herramienta("preevaluar")
CS = cargar_herramienta("cargar-sigb")
CARPETA = "COOPERATIVA EJEMPLO (DEPARTAMENTO)"


def paquete_con_fichas(tmp_path: pathlib.Path, socios=(43, 95, 7), celdas: dict | None = None) -> pathlib.Path:
    """Un paquete con la planilla en la raíz y las fichas recién fundidas, sin evaluar."""
    raiz = tmp_path / CARPETA
    s.paquete(raiz)
    for unidad in ["cooperativa"] + [f"socio-{n}" for n in socios]:
        ficha = dict(s.ficha(VAL.CATALOGO, unidad, evaluada=False), schema_version=version_vigente())
        s.escribir(raiz / f"db/{unidad}.json", ficha)
    if celdas is not False:
        s.armar_xlsx(raiz / "Planilla Sigb.xlsx", celdas or s.planilla())
    return raiz


def cargar(raiz: pathlib.Path, *args: str):
    r = s.correr("cargar-sigb", str(raiz), *args)
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def sigb_de(raiz: pathlib.Path, unidad: str) -> dict | None:
    hallado = CS.datos_de(s.leer(raiz / f"db/{unidad}.json"))
    return hallado[0] if hallado else None


# ------------------------------------------------------------ cargar-sigb.py


def test_carga_la_planilla_en_las_fichas(tmp_path) -> None:
    raiz = paquete_con_fichas(tmp_path)
    r = cargar(raiz, "--aplicar")
    coop = sigb_de(raiz, "cooperativa")
    assert coop["regimen"] == "usuarios" and coop["cuota_prestamo"] == 324.78
    assert coop["tipo_calculador"] == {"texto": "FIDE 1 Usuarios AHP (U090)", "codigo": "2225"}
    assert (coop["fecha_solicitud"], coop["mes_carga"]) == ("2026-11-20", "2026-12")
    assert [f["socio"] for f in coop["socios"]] == [43, 95]
    assert sigb_de(raiz, "socio-43")["socios"] == [
        {"socio": 43, "tipo": "modificacion", "fecha_ultima_modificacion": "2026-06-15", "al_dia": True}]
    assert set(sigb_de(raiz, "socio-95")) == {"socios"}
    # El socio que la planilla no trae se queda sin `sigb`: le pide el dato a la analista.
    assert sigb_de(raiz, "socio-7") is None
    assert "socio-7.json: la planilla no trae al socio 7" in r.stdout
    for unidad in ("cooperativa", "socio-43", "socio-95"):
        ficha = s.leer(raiz / f"db/{unidad}.json")
        version = ficha["documentos"]["sigb"]["versiones"][0]
        assert version["archivos"][0]["ruta"] == "Planilla Sigb.xlsx" and version["archivos"][0]["hash"]
        problemas, avisos, _ = VAL.validar(str(raiz / f"db/{unidad}.json"), solo_extraccion=True)
        assert not problemas and not avisos, problemas + avisos


def test_simula_por_defecto(tmp_path) -> None:
    raiz = paquete_con_fichas(tmp_path)
    antes = (raiz / "db/cooperativa.json").read_bytes()
    r = cargar(raiz)
    assert "escribiría cooperativa.json" in r.stdout
    assert (raiz / "db/cooperativa.json").read_bytes() == antes


def test_es_idempotente(tmp_path) -> None:
    raiz = paquete_con_fichas(tmp_path)
    cargar(raiz, "--aplicar")
    antes = {p.name: p.read_bytes() for p in (raiz / "db").glob("*.json")}
    r = cargar(raiz, "--aplicar")
    assert "0 ficha(s) actualizadas" in r.stdout
    assert {p.name: p.read_bytes() for p in (raiz / "db").glob("*.json")} == antes


def test_no_pisa_lo_que_cargo_la_analista(tmp_path) -> None:
    raiz = paquete_con_fichas(tmp_path)
    ficha = s.leer(raiz / "db/socio-43.json")
    ficha["campos_analista"] = {
        # Lo cargó ella, a mano, antes de que llegara la planilla.
        "S30": {"etiqueta": "x", "sistema": "SIGB", "valor": True, "cargado": True, "conforme": True},
        # Lo armó `preevaluar.py` y ella no lo tocó.
        "S03": {"etiqueta": "x", "sistema": "SIGB", "valor": None, "cargado": False},
    }
    s.escribir(raiz / "db/socio-43.json", ficha)
    r = cargar(raiz, "--aplicar")
    campos = s.leer(raiz / "db/socio-43.json")["campos_analista"]
    assert campos["S30"]["valor"] is True and "S03" not in campos
    assert "S30: la analista ya cargó el dato a mano" in r.stdout


def test_una_ficha_evaluada_no_se_pisa_sin_forzar(tmp_path) -> None:
    raiz = paquete_con_fichas(tmp_path, socios=(43,))
    cargar(raiz, "--aplicar")
    ficha = s.leer(raiz / "db/socio-43.json")
    ficha["controles"] = {"S30": {"estado": "cumple", "efecto": "observa", "decide": "regla", "hallazgo": "x"}}
    s.escribir(raiz / "db/socio-43.json", ficha)
    s.armar_xlsx(raiz / "Planilla Sigb.xlsx", s.planilla(D8="No"))
    r = cargar(raiz, "--aplicar")
    assert "no se pisa sin --forzar" in r.stdout
    assert sigb_de(raiz, "socio-43")["socios"][0]["al_dia"] is True
    cargar(raiz, "--forzar", "--aplicar")
    assert sigb_de(raiz, "socio-43")["socios"][0]["al_dia"] is False


def test_el_docx_de_un_solo_socio_va_al_unico_socio(tmp_path) -> None:
    raiz = paquete_con_fichas(tmp_path, socios=(43,), celdas=False)
    armar_docx(raiz / "SIGB.docx", EJEMPLO)
    cargar(raiz, "--aplicar")
    assert sigb_de(raiz, "socio-43")["socios"] == [
        {"socio": 43, "tipo": "modificacion", "fecha_ultima_modificacion": None, "al_dia": True}]
    assert sigb_de(raiz, "cooperativa")["regimen"] == "usuarios"


def test_sin_planilla_no_hace_nada(tmp_path) -> None:
    raiz = paquete_con_fichas(tmp_path, celdas=False)
    antes = (raiz / "db/cooperativa.json").read_bytes()
    r = cargar(raiz, "--aplicar")
    assert "No hay planilla de SIGB" in r.stdout
    assert (raiz / "db/cooperativa.json").read_bytes() == antes


# ------------------------------------------------------------ los controles


def ficha_socio(fila: dict | None, solicitud: str = "2026-11-20", campos: dict | None = None) -> dict:
    """Una ficha de socio con su renglón de la planilla, o sin planilla.

    Con el F21 presentado: sin él `preevaluar.py` no sigue con el socio.
    """
    f = {"tipo": "socio", "identificacion": {"socio": 43, "fecha_solicitud": solicitud},
         "documentos": {"f21": {"estado": "revision_humana", "version_actual": 1, "versiones": [
             {"v": 1, "archivos": [{"ruta": "43/f21-0001.jpg", "paginas": [1]}], "datos": {}}]}},
         "controles": {}}
    if fila is not None:
        f["documentos"]["sigb"] = CS.documento({"socios": [dict({"socio": 43}, **fila)]}, "Planilla Sigb.xlsx")
    if campos:
        f["campos_analista"] = campos
    return f


def ficha_coop(datos: dict | None, encabezado: dict | None = None, confianza: float = 0.95) -> dict:
    """Un cabezal de usuarios con la planilla y el encabezado del Cuadro."""
    f = {"tipo": "cooperativa", "identificacion": {"regimen": "usuarios", "fecha_solicitud": "2026-11-20"},
         "documentos": {}, "controles": {}}
    if datos is not None:
        f["documentos"]["sigb"] = CS.documento(datos, "Planilla Sigb.xlsx")
    if encabezado is not None:
        f["documentos"]["cuadro_division"] = {"estado": "revision_humana", "version_actual": 1, "versiones": [
            {"v": 1, "recibido": "2026-11-20", "datos": {"encabezado": s.dato(encabezado, "DOCS/cuadro.xlsx",
                                                                              confianza)}}]}
    return f


def resolver(ficha: dict) -> tuple[dict, dict, list]:
    return PRE.resolver(ficha, VAL)


@pytest.mark.parametrize(("al_dia", "estado"), [(True, "cumple"), (False, "observado")])
def test_s30_lo_resuelve_el_script(al_dia, estado) -> None:
    ver, campos, quedan = resolver(ficha_socio({"tipo": "nueva", "al_dia": al_dia}))
    assert ver["S30"]["estado"] == estado
    assert ver["S30"]["entradas_resueltas"] == {"sigb.socios": "documentos.sigb.versiones[0].datos.socios"}
    assert "S30" not in campos and "S30" not in quedan
    if not al_dia:
        assert ver["S30"]["observacion"]["texto"].startswith("El socio 43 no se encuentra al día")


@pytest.mark.parametrize(
    ("ultima", "estado"),
    [
        ("2026-09-01", "observado"),       # menos de 3 meses: se observa sin mirar el Acta
        ("2026-08-21", "observado"),       # un día antes del plazo
        ("2026-08-20", "agente"),          # justo 3 meses: el plazo se cumple
        ("2025-01-10", "agente"),          # una modificación vieja
    ],
)  # fmt: skip
def test_s03_una_modificacion_reciente_y_una_vieja(ultima, estado) -> None:
    ver, campos, quedan = resolver(ficha_socio({"tipo": "modificacion", "fecha_ultima_modificacion": ultima}))
    assert "S03" not in campos
    if estado == "agente":
        # Que el Acta aclare la Modificación lo cruza el evaluador.
        assert "S03" in quedan and "S03" not in ver
    else:
        assert ver["S03"]["estado"] == "observado"
        assert "no han transcurrido 3 meses" in ver["S03"]["observacion"]["texto"]
        assert "20/11/2026" in ver["S03"]["hallazgo"]


def test_s03_una_modificacion_sin_fecha_queda_para_la_analista() -> None:
    ver, campos, quedan = resolver(ficha_socio({"tipo": "modificacion", "al_dia": True}))
    assert ver["S03"]["estado"] == "pendiente_dato"
    assert "no trae la fecha" in ver["S03"]["hallazgo"]
    assert campos["S03"]["cargado"] is False and campos["S03"]["sistema"] == "SIGB"
    # El «al día» sí vino: S30 se resuelve igual.
    assert ver["S30"]["estado"] == "cumple"


def test_s03_nueva_o_renovacion_va_al_evaluador() -> None:
    _ver, campos, quedan = resolver(ficha_socio({"tipo": "renovacion"}))
    assert "S03" in quedan and "S03" not in campos


def test_el_plazo_de_tres_meses_en_un_fin_de_mes() -> None:
    import datetime as dt

    assert PRE.mas_meses(dt.date(2026, 11, 30), 3) == dt.date(2027, 2, 28)
    assert PRE.mas_meses(dt.date(2026, 8, 20), 3) == dt.date(2026, 11, 20)


@pytest.mark.parametrize(
    ("encabezado", "confianza", "estado", "dice"),
    [
        ({"cuota_total": 324.78, "suma_cuota_resultante": 324.78}, 0.95, "cumple", None),
        ({"cuota_total": 324.70, "suma_cuota_resultante": 324.70}, 0.95, "observado", "la cuota registrada"),
        ({"cuota_total": 324.78, "suma_cuota_resultante": 324.74}, 0.95, "observado", "la suma de la columna"),
        ({"cuota_total": 300.0, "suma_cuota_resultante": 299.0}, 0.95, "observado", "ni con la suma"),
        ({"cuota_total": 324.70}, 0.95, "observado", "la cuota registrada"),
        ({"cuota_total": 324.78}, 0.95, "agente", None),          # falta la suma: la hace el evaluador
        ({"cuota_total": 324.70, "suma_cuota_resultante": 324.70}, 0.7, "agente", None),  # Cuadro flojo
    ],
)  # fmt: skip
def test_c19_lo_resuelve_el_script(encabezado, confianza, estado, dice) -> None:
    ver, campos, quedan = resolver(ficha_coop({"cuota_prestamo": 324.78}, encabezado, confianza))
    assert "C19" not in campos
    if estado == "agente":
        assert "C19" in quedan
        return
    assert ver["C19"]["estado"] == estado
    assert set(ver["C19"]["entradas_resueltas"]) == {"cuadro.encabezado", "sigb.cuota_prestamo"}
    if dice:
        assert dice in ver["C19"]["observacion"]["texto"]
        assert "UR" in ver["C19"]["observacion"]["texto"]


def test_c11_con_la_planilla_va_al_evaluador() -> None:
    _ver, campos, quedan = resolver(ficha_coop({"socios": [{"socio": 43, "tipo": "modificacion"}]}))
    assert "C11" in quedan and "C11" not in campos


def test_sin_planilla_se_le_pide_el_dato_a_la_analista_como_siempre() -> None:
    for ficha, controles in ((ficha_socio(None), ("S03", "S30")), (ficha_coop(None, {"cuota_total": 1.0}),
                                                                     ("C11", "C19"))):
        ver, campos, _quedan = resolver(ficha)
        for cid in controles:
            assert ver[cid]["estado"] == "pendiente_dato" and ver[cid]["hallazgo"].startswith("Falta el dato de SIGB")
            assert campos[cid]["cargado"] is False


def test_lo_que_la_analista_cargo_a_mano_manda_sobre_la_planilla() -> None:
    campo = {"etiqueta": "x", "sistema": "SIGB", "valor": True, "cargado": True}
    ver, campos, quedan = resolver(ficha_socio({"tipo": "nueva", "al_dia": False}, campos={"S30": campo}))
    assert "S30" in quedan and "S30" not in ver
    assert campos["S30"]["cargado"] is True


# ------------------------------------------------------- de punta a punta


def test_de_punta_a_punta_con_la_planilla(tmp_path) -> None:
    raiz = tmp_path / CARPETA
    s.armar_xlsx(raiz / "Planilla Sigb.xlsx", s.planilla(
        B2="Propietarios", A8=99, B8="Modificación", C8=s.serie("2026-10-01"), D8="No", A9=None, B9=None, D9=None))
    s.paquete_leido(raiz)
    for paso in (("preparar-paquete", "--aplicar"), ("fusionar-extraido", "--aplicar"),
                 ("cargar-sigb", "--aplicar"), ("derivar-manifiesto", "--aplicar")):
        r = s.correr(paso[0], str(raiz), *paso[1:])
        assert r.returncode == 0, paso[0] + "\n" + r.stdout + r.stderr
    # La planilla no es una página que alguien tenga que leer.
    assert "Planilla Sigb.xlsx" not in VAL.renders_del_paquete(raiz)
    estado = json.loads(s.correr("estado-paquete", str(raiz), "--json").stdout)
    assert not {"S03", "S30"} & set(estado["consultas_por_socio"].get("99") or [])
    s.evaluar(raiz, "cooperativa", "socio-99")
    controles = s.leer(raiz / "db/socio-99.json")["controles"]
    assert controles["S30"]["estado"] == "observado" and controles["S30"]["observacion"]["texto"]
    assert controles["S03"]["estado"] == "observado"
    assert controles["S30"]["confianza"] == 1.0
    r = s.correr("generar-ficha", str(raiz))
    assert r.returncode == 0, r.stdout + r.stderr


# ------------------------------------------------------ preparar-paquete.py


def paquete_sin_preparar(tmp_path: pathlib.Path, celdas: dict | None = None, carpeta: str = CARPETA) -> pathlib.Path:
    raiz = tmp_path / carpeta
    (raiz / "43").mkdir(parents=True)
    (raiz / "43" / "pagina-0001.jpg").write_bytes(b"pagina sintetica")
    if celdas is not False:
        s.armar_xlsx(raiz / "Planilla Sigb.xlsx", celdas or s.planilla())
    return raiz


def preparar(raiz: pathlib.Path, *args: str):
    r = s.correr("preparar-paquete", str(raiz), "--aplicar", *args)
    assert r.returncode == 0, r.stdout + r.stderr
    return r, s.leer(raiz / "db/paquete.json")


def test_preparar_toma_fecha_mes_y_regimen_de_la_planilla(tmp_path) -> None:
    raiz = paquete_sin_preparar(tmp_path)
    _r, pq = preparar(raiz)
    ident = pq["identificacion"]
    assert (ident["fecha_solicitud"], ident["mes_carga"], ident["regimen"]) == ("2026-11-20", "2026-12", "usuarios")
    assert ident["fecha_solicitud_confirmada"] is True
    assert pq["inventario"]["lee_script"] == [{"ruta": "Planilla Sigb.xlsx", "documento": "sigb"}]
    problemas, _avisos, _ = VAL.validar(str(raiz / "db/paquete.json"))
    assert not problemas


def test_la_linea_de_comandos_manda_sobre_la_planilla(tmp_path) -> None:
    raiz = paquete_sin_preparar(tmp_path)
    r, pq = preparar(raiz, "--fecha-solicitud", "2026-11-25", "--regimen", "propietarios")
    assert pq["identificacion"]["fecha_solicitud"] == "2026-11-25"
    assert pq["identificacion"]["regimen"] == "propietarios"
    assert pq["identificacion"]["mes_carga"] == "2026-12"
    assert "manda la línea de comandos" in r.stdout


def test_lo_que_ya_estaba_no_lo_pisa_la_planilla(tmp_path) -> None:
    raiz = paquete_sin_preparar(tmp_path, celdas=False)
    preparar(raiz, "--regimen", "propietarios", "--fecha-solicitud", "2026-11-18", "--mes-carga", "2026-12")
    s.armar_xlsx(raiz / "Planilla Sigb.xlsx", s.planilla())
    r, pq = preparar(raiz)
    assert pq["identificacion"]["regimen"] == "propietarios"
    assert pq["identificacion"]["fecha_solicitud"] == "2026-11-18"
    assert "paquete.json tiene propietarios y la planilla dice usuarios" in r.stdout


def test_una_fecha_supuesta_la_reemplaza_la_planilla(tmp_path) -> None:
    raiz = paquete_sin_preparar(tmp_path, celdas=False)
    s.escribir(raiz / "db/paquete.json", {"schema_version": "1.0", "identificacion": {
        "cooperativa": CARPETA, "fecha_solicitud": "2026-11-01", "fecha_solicitud_confirmada": False}})
    s.armar_xlsx(raiz / "Planilla Sigb.xlsx", s.planilla())
    _r, pq = preparar(raiz)
    assert pq["identificacion"]["fecha_solicitud"] == "2026-11-20"
    assert pq["identificacion"]["fecha_solicitud_confirmada"] is True


def test_otra_cooperativa_es_un_aviso_y_no_un_error(tmp_path) -> None:
    raiz = paquete_sin_preparar(tmp_path, celdas=s.planilla(B1="OTRA COOPERATIVA"))
    r, pq = preparar(raiz)
    assert "la planilla dice «OTRA COOPERATIVA»" in r.stdout
    assert pq["identificacion"]["fecha_solicitud"] == "2026-11-20"


def test_preparar_sin_planilla_sigue_como_antes(tmp_path) -> None:
    raiz = paquete_sin_preparar(tmp_path, celdas=False)
    r, pq = preparar(raiz)
    assert "sin planilla de SIGB" in r.stdout
    assert pq["identificacion"]["fecha_solicitud"] is None and pq["identificacion"]["regimen"] is None
    assert pq["inventario"]["lee_script"] == []
