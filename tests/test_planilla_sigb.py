"""La planilla `.xlsx` donde la analista anota lo que consultó en SIGB.

Las planillas se arman acá mismo con `zipfile` (`sintetico.armar_xlsx`), con una
cooperativa inventada. La única que no es sintética es la plantilla vacía que
viaja con el plugin.
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest
import yaml
from conftest import HERRAMIENTAS
from sintetico import armar_xlsx, planilla, serie
from test_parsear_sigb import EJEMPLO, armar_docx

import publicar


@pytest.fixture(scope="module")
def sigb(herramienta):
    return herramienta("parsear-sigb")


def leer(sigb, tmp_path, celdas: dict, **opciones) -> dict:
    return sigb.parsear(armar_xlsx(tmp_path / "Planilla Sigb.xlsx", celdas, **opciones))


# ------------------------------------------------------------- la plantilla


def test_la_planilla_completa(sigb, tmp_path) -> None:
    ruta = armar_xlsx(tmp_path / "Planilla Sigb.xlsx", planilla())
    assert sigb.es_sigb(ruta)
    assert sigb.parsear(ruta) == {
        "cooperativa": "COOPERATIVA EJEMPLO",
        "regimen": "usuarios",
        "cuota_prestamo": 324.78,
        "tipo_calculador": {"texto": "FIDE 1 Usuarios AHP (U090)", "codigo": "2225"},
        "fecha_solicitud": "2026-11-20",
        "mes_carga": "2026-12",
        "socios": [
            {"socio": 43, "tipo": "modificacion", "fecha_ultima_modificacion": "2026-06-15", "al_dia": True},
            {"socio": 95, "tipo": "nueva", "fecha_ultima_modificacion": None, "al_dia": False},
        ],
        "sin_reconocer": [],
        "origen": "Planilla Sigb.xlsx",
    }


def test_la_plantilla_que_viaja_esta_vacia_y_limpia(sigb, plugin) -> None:
    ruta = plugin / "plantillas/Planilla Sigb.xlsx"
    assert sigb.es_sigb(ruta), "la plantilla vacía tiene que reconocerse: es lo que copia la analista"
    salida = sigb.parsear(ruta)
    assert {k: salida[k] for k in sigb.CAMPOS} == dict.fromkeys(sigb.CAMPOS)
    assert salida["socios"] == [] and salida["sin_reconocer"] == []
    # Ni el nombre de quien la armó ni la carpeta donde se guardó.
    assert publicar.revisar(ruta) == []


def test_las_etiquetas_del_catalogo_son_las_del_parser(sigb, plugin, tmp_path) -> None:
    doc = yaml.safe_load((plugin / "catalogo/documentos.yml").read_text(encoding="utf-8"))["documentos"]["sigb"]
    etiquetas = doc["se_reconoce_por"]
    assert all(sigb._etiqueta(f"{e}:") for e in etiquetas), "una etiqueta del catálogo que el parser no lee"
    assert sigb.es_sigb(armar_xlsx(tmp_path / "a.xlsx", {f"A{i}": f"{e}:" for i, e in enumerate(etiquetas, 1)}))
    assert tuple(doc["extensiones"]) == sigb.EXTENSIONES


# ---------------------------------------------------------------- las fechas


@pytest.mark.parametrize(
    "valor",
    [serie("2026-11-20"), serie("2026-11-20") + 0.5, "20/11/2026", "20/11/26", "20-11-2026", "20.11.2026",
     "2026-11-20", "20 de noviembre de 2026", " 20/11/2026 "],
)  # fmt: skip
def test_la_fecha_como_serie_o_como_texto(sigb, tmp_path, valor) -> None:
    salida = leer(sigb, tmp_path, planilla(B4=valor))
    assert salida["fecha_solicitud"] == "2026-11-20"
    assert salida["sin_reconocer"] == []


def test_la_fecha_en_un_libro_de_1904(sigb, tmp_path) -> None:
    celdas = planilla(B4=serie("2026-11-20", desde_1904=True), C8=serie("2026-06-15", desde_1904=True))
    salida = leer(sigb, tmp_path, celdas, desde_1904=True)
    assert salida["fecha_solicitud"] == "2026-11-20"
    assert salida["socios"][0]["fecha_ultima_modificacion"] == "2026-06-15"


@pytest.mark.parametrize("valor", ["31/02/2026", "20/11", "mañana", 43, "20/11/2026 o 21/11/2026"])
def test_una_fecha_que_no_se_entiende_no_se_adivina(sigb, tmp_path, valor) -> None:
    salida = leer(sigb, tmp_path, planilla(B4=valor))
    assert salida["fecha_solicitud"] is None
    assert len(salida["sin_reconocer"]) == 1 and salida["sin_reconocer"][0].startswith("Fecha solicitud:")


@pytest.mark.parametrize(
    "valor",
    [serie("2026-12-01"), "diciembre 2026", "Diciembre de 2026", "DICIEMBRE-2026", "dic-26", "Dic. 2026",
     "12/2026", "12-2026", "2026-12", "2026/12", "01/12/2026"],
)  # fmt: skip
def test_el_mes_de_carga_en_sus_formas(sigb, tmp_path, valor) -> None:
    salida = leer(sigb, tmp_path, planilla(B5=valor))
    assert salida["mes_carga"] == "2026-12"
    assert salida["sin_reconocer"] == []


@pytest.mark.parametrize("valor", ["13/2026", "diciembre", "12/26", "invierno 2026", "2026"])
def test_un_mes_que_no_se_entiende_no_se_adivina(sigb, tmp_path, valor) -> None:
    salida = leer(sigb, tmp_path, planilla(B5=valor))
    assert salida["mes_carga"] is None
    assert salida["sin_reconocer"][0].startswith("Mes carga:")


# ------------------------------------------------------------- las etiquetas


def test_las_etiquetas_con_otra_forma_y_en_otro_lugar(sigb, tmp_path) -> None:
    # Corrida dos columnas y tres filas, con otras mayúsculas, tildes y palabras.
    celdas = {
        "C3": "NOMBRE DE LA COOPERATIVA", "D3": "COOPERATIVA EJEMPLO",
        "C4": "Régimen:", "D4": "propietarios",
        "C5": "Cuota del Préstamo SIGB (UR):", "D5": "1.324,78",
        "C6": "  calculador  ", "D6": "Reglamento 1994 Convenio 2008",
        "C7": "FECHA DE SOLICITUD: 20/11/2026",
        "C8": "Mes de carga", "D8": "dic 2026",
        "C10": "Nº socio", "D10": "Tipo de trámite", "E10": "Última modificación", "F10": "Al día",
        "C11": "7", "D11": "RENOVACIÓN", "F11": "sí",
    }  # fmt: skip
    salida = leer(sigb, tmp_path, celdas)
    assert salida["sin_reconocer"] == []
    assert salida["cooperativa"] == "COOPERATIVA EJEMPLO"
    assert salida["regimen"] == "propietarios"
    assert salida["cuota_prestamo"] == 1324.78
    assert salida["tipo_calculador"] == {"texto": "Reglamento 1994 Convenio 2008", "codigo": "2223"}
    assert (salida["fecha_solicitud"], salida["mes_carga"]) == ("2026-11-20", "2026-12")
    assert salida["socios"] == [{"socio": 7, "tipo": "renovacion", "fecha_ultima_modificacion": None, "al_dia": True}]


def test_el_texto_en_la_celda_y_no_en_la_hoja_compartida(sigb, tmp_path) -> None:
    salida = leer(sigb, tmp_path, planilla(), en_linea=True)
    assert salida["regimen"] == "usuarios" and len(salida["socios"]) == 2


def test_una_etiqueta_sin_valor_no_es_un_error(sigb, tmp_path) -> None:
    # B2 vacía: lo que sigue a la derecha es otra etiqueta, no el régimen.
    salida = leer(sigb, tmp_path, planilla(B2=None))
    assert salida["regimen"] is None and salida["cuota_prestamo"] == 324.78
    assert salida["sin_reconocer"] == []


@pytest.mark.parametrize(
    ("celda", "valor", "campo", "esperado"),
    [
        ("E2", "324,78", "cuota_prestamo", 324.78),
        ("E2", "UR 1.324,78", "cuota_prestamo", 1324.78),
        ("B2", "Propietarios", "regimen", "propietarios"),
        ("B2", "de usuarios", "regimen", "usuarios"),
        ("B3", 2224, "tipo_calculador", {"texto": "2224", "codigo": "2224"}),
        ("B3", "FIDE 1", "tipo_calculador", {"texto": "FIDE 1", "codigo": None}),
    ],
)
def test_los_valores_en_sus_formas(sigb, tmp_path, celda, valor, campo, esperado) -> None:
    salida = leer(sigb, tmp_path, planilla(**{celda: valor}))
    assert salida[campo] == esperado
    assert salida["sin_reconocer"] == []


@pytest.mark.parametrize(("celda", "valor"), [("E2", "$ 324,78"), ("E2", -3), ("B2", "Mixta"), ("B2", "usuarios?!")])
def test_un_valor_que_no_se_entiende_entero(sigb, tmp_path, celda, valor) -> None:
    salida = leer(sigb, tmp_path, planilla(**{celda: valor}))
    campo = "cuota_prestamo" if celda == "E2" else "regimen"
    assert salida[campo] is None
    assert len(salida["sin_reconocer"]) == 1


def test_un_dato_repetido_y_distinto_no_se_elige(sigb, tmp_path) -> None:
    salida = leer(sigb, tmp_path, planilla(A6="Fecha solicitud:", B6="21/11/2026"))
    assert salida["fecha_solicitud"] is None
    assert len(salida["sin_reconocer"]) == 2


# ------------------------------------------------------------ los socios


def test_un_renglon_de_socio_que_no_se_entiende(sigb, tmp_path) -> None:
    salida = leer(sigb, tmp_path, planilla(B8="Modif. pendiente", A10="cuarenta", B10="Nueva", D10="Si",
                                           A11=12, D11="quizás"))
    assert [f["socio"] for f in salida["socios"]] == [95]
    # La fecha se muestra como fecha, no como el número de serie que guarda Excel.
    assert salida["sin_reconocer"] == [
        "fila 8: 43 | Modif. pendiente | 15/06/2026 | Si",
        "fila 10: cuarenta | Nueva |  | Si",
        "fila 11: 12 |  |  | quizás",
    ]


def test_una_nota_al_costado_de_un_socio_queda_a_la_vista(sigb, tmp_path) -> None:
    salida = leer(sigb, tmp_path, planilla(F9="llamar a la cooperativa"))
    assert [f["socio"] for f in salida["socios"]] == [43, 95]
    assert salida["sin_reconocer"] == ["llamar a la cooperativa (F9)"]


def test_el_al_dia_como_verdadero_o_falso(sigb, tmp_path) -> None:
    salida = leer(sigb, tmp_path, planilla(D8=False, D9=True))
    assert [f["al_dia"] for f in salida["socios"]] == [False, True]


def test_un_socio_dos_veces_con_datos_distintos(sigb, tmp_path) -> None:
    salida = leer(sigb, tmp_path, planilla(A10=95, B10="Renovación", D10="No"))
    assert [f["socio"] for f in salida["socios"]] == [43]
    assert len(salida["sin_reconocer"]) == 2


def test_un_socio_dos_veces_igual_no_molesta(sigb, tmp_path) -> None:
    salida = leer(sigb, tmp_path, planilla(A10=95, B10="nueva", D10="no"))
    assert [f["socio"] for f in salida["socios"]] == [43, 95]
    assert salida["sin_reconocer"] == []


def test_una_planilla_sin_socios(sigb, tmp_path) -> None:
    sin_renglones = planilla(**dict.fromkeys(["A8", "B8", "C8", "D8", "A9", "B9", "D9"]))
    assert leer(sigb, tmp_path, sin_renglones)["socios"] == []
    sin_tabla = {k: v for k, v in sin_renglones.items() if not k.endswith("7")}
    salida = leer(sigb, tmp_path, sin_tabla)
    assert salida["socios"] == [] and salida["fecha_solicitud"] == "2026-11-20"


# ----------------------------------------------------------- el calculador


@pytest.mark.parametrize(
    ("texto", "codigo"),
    [
        ("FIDE 1 USUARIOS AHP (U090)", "2225"),
        ("fide 1 usuarios", "2225"),
        ("FIDE 1 PROPIETARIOS (U090 U091)", "2224"),
        ("U091", "2224"),
        ("Reglamento 1994 Convenio 2008", "2223"),
        ("Convenio 2008", "2223"),
        ("Reglamento 2008 2011 y 2015", "2222"),
        ("Reglamento 2008", "2222"),
        ("2225", "2225"),
        ("FIDE 1 Usuarios AHP U090 (2225)", "2225"),
        ("FIDE 1", None),
        ("U090", None),
        ("Usuarios", None),
        ("FIDE 1 usuarios y propietarios", None),
        ("2224 FIDE usuarios", None),
    ],
)
def test_el_calculador_sin_ambiguedad(sigb, texto, codigo) -> None:
    assert sigb.codigo_calculador(texto) == codigo


@pytest.mark.parametrize(
    ("de_la_planilla", "carpeta", "misma"),
    [
        ("COOPERATIVA EJEMPLO", "COOPERATIVA EJEMPLO (DEPARTAMENTO)", True),
        ("Cooperativa Ejemplo", "COOPERATIVA EJEMPLO (DEPARTAMENTO)", True),
        ("Cooperativa de Vivienda Ejemplo 12", "EJEMPLO 12 (DEPARTAMENTO)", True),
        ("EJEMPLO12", "EJEMPLO 12 (DEPARTAMENTO)", True),
        ("EJEMPLO 1", "EJEMPLO 12 (DEPARTAMENTO)", False),
        ("OTRA", "EJEMPLO 12 (DEPARTAMENTO)", False),
    ],
)
def test_la_cooperativa_contra_la_carpeta(sigb, de_la_planilla, carpeta, misma) -> None:
    assert sigb.misma_cooperativa(de_la_planilla, carpeta) is misma


# ------------------------------------------------------------- reconocerla


def test_lo_que_no_es_la_planilla(sigb, tmp_path) -> None:
    # Un Cuadro de División: tiene socios y cuotas, pero ninguna etiqueta de SIGB.
    cuadro = {"A1": "Cuota total:", "B1": 223.99, "A3": "Socio", "B3": "Vivienda", "C3": "Cuota resultante",
              "A4": 43, "B4": 1, "C4": 12.5}
    assert not sigb.es_sigb(armar_xlsx(tmp_path / "cuadro.xlsx", cuadro))
    # Una etiqueta sola no alcanza.
    assert not sigb.es_sigb(armar_xlsx(tmp_path / "nota.xlsx", {"A1": "Cuota préstamo sigb:", "B1": 3}))
    roto = tmp_path / "roto.xlsx"
    roto.write_text("no soy un zip", encoding="utf-8")
    assert not sigb.es_sigb(roto)
    with pytest.raises(ValueError):
        sigb.celdas_xlsx(roto)
    assert not sigb.es_sigb(armar_xlsx(tmp_path / "~$Planilla Sigb.xlsx", planilla()))


def test_con_la_planilla_y_el_docx_gana_la_planilla(sigb, tmp_path) -> None:
    raiz = tmp_path / "paquete"
    armar_xlsx(raiz / "Planilla Sigb.xlsx", planilla())
    armar_docx(raiz / "SIGB.docx", EJEMPLO)
    hallados = sigb.buscar(raiz)
    assert sorted(p.name for p in hallados) == ["Planilla Sigb.xlsx", "SIGB.docx"]
    elegido, avisos = sigb.elegir(hallados)
    assert elegido.name == "Planilla Sigb.xlsx"
    assert len(avisos) == 1 and "SIGB.docx" in avisos[0]
    r = subprocess.run([sys.executable, str(HERRAMIENTAS / "parsear-sigb.py"), str(raiz)],
                       capture_output=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["origen"] == "Planilla Sigb.xlsx"
    assert "SIGB.docx" in r.stderr


def test_dos_planillas_no_se_elige_una(sigb, tmp_path) -> None:
    armar_xlsx(tmp_path / "a.xlsx", planilla())
    armar_xlsx(tmp_path / "b.xlsx", planilla())
    elegido, avisos = sigb.elegir(sigb.buscar(tmp_path))
    assert elegido is None and avisos[0].startswith("Hay 2 planillas")


def test_lee_un_script_la_aparta_del_area_de_lectura(herramienta, tmp_path) -> None:
    armar_xlsx(tmp_path / "Planilla Sigb.xlsx", planilla())
    armar_xlsx(tmp_path / "DOCS" / "Cuadro.xlsx", {"A1": "Cuota total:", "B1": 223.99})
    hallados = herramienta("lee-un-script").buscar(tmp_path)
    assert [(p.name, clave) for p, clave in hallados] == [("Planilla Sigb.xlsx", "sigb")]
