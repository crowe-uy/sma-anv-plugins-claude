"""El parser del `.docx` donde la analista anotaba lo que consultó en SIGB.

Es la forma anterior a la planilla (ver `test_planilla_sigb.py`) y se sigue
leyendo: los campos que sólo trae la planilla salen en null.

Los `.docx` se arman acá mismo con `zipfile`, con una cooperativa inventada.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import zipfile
from xml.sax.saxutils import escape

import pytest
from conftest import HERRAMIENTAS

NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
)
TIPOS_CONTENIDO = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)
RELACIONES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/>'
    "</Relationships>"
)
# Un párrafo con sólo un dibujo, como la captura de pantalla que viene abajo.
CAPTURA = "<w:p><w:r><w:drawing/></w:r></w:p>"

EJEMPLO = [
    "COVIPRUEBA: usuario",
    "Cuota préstamo sigb: 324,78",
    "Al día con cuota?: SI",
    "Tipo de subs: MODIFICACIÓN",
]


def fila(socio: int | None, tipo: str | None, al_dia: bool | None) -> dict:
    """Un renglón de `socios`: el `.docx` no trae la fecha de la última modificación."""
    return {"socio": socio, "tipo": tipo, "fecha_ultima_modificacion": None, "al_dia": al_dia}


# Lo que sólo trae la planilla, en null.
SOLO_PLANILLA = {"cooperativa": None, "tipo_calculador": None, "fecha_solicitud": None, "mes_carga": None}


def _corrida(texto: str) -> str:
    """Una corrida de Word; cada `\\n` del texto es un salto de línea dentro del párrafo."""
    partes = [f'<w:t xml:space="preserve">{escape(t)}</w:t>' for t in texto.split("\n")]
    return "<w:r>" + "<w:br/>".join(partes) + "</w:r>"


def armar_docx(ruta: pathlib.Path, parrafos: list[str | list[str]], captura: bool = True) -> pathlib.Path:
    """Un `.docx` mínimo con esos párrafos. Un párrafo dado como lista son varias corridas."""
    cuerpo = "".join(
        "<w:p>" + "".join(_corrida(c) for c in ([p] if isinstance(p, str) else p)) + "</w:p>" for p in parrafos
    )
    documento = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<w:document {NS}><w:body>{cuerpo}{CAPTURA if captura else ''}</w:body></w:document>"
    )
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", TIPOS_CONTENIDO)
        z.writestr("_rels/.rels", RELACIONES)
        z.writestr("word/document.xml", documento)
    return ruta


@pytest.fixture(scope="module")
def sigb(herramienta):
    return herramienta("parsear-sigb")


def correr(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(HERRAMIENTAS / "parsear-sigb.py"), *args],
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )


# ------------------------------------------------------------------ el formato


def test_formato_del_ejemplo(sigb, tmp_path) -> None:
    docx = armar_docx(tmp_path / "SIGB COVIPRUEBA.docx", EJEMPLO)
    assert sigb.es_sigb(docx)
    assert sigb.parsear(docx) == {
        **SOLO_PLANILLA,
        "regimen": "usuarios",
        "cuota_prestamo": 324.78,
        "socios": [fila(None, "modificacion", True)],
        "sin_reconocer": [],
        "origen": "SIGB COVIPRUEBA.docx",
    }


def test_word_parte_un_renglon_en_varias_corridas(sigb, tmp_path) -> None:
    docx = armar_docx(tmp_path / "a.docx", [["COVI", "PRUEBA: usu", "ario"], ["Cuota préstamo ", "sigb: 324,", "78"]])
    assert sigb.parsear(docx)["cuota_prestamo"] == 324.78
    assert sigb.parsear(docx)["regimen"] == "usuarios"


def test_un_salto_de_linea_separa_renglones(sigb, tmp_path) -> None:
    docx = armar_docx(tmp_path / "a.docx", ["\n".join(EJEMPLO)])
    assert sigb.renglones_docx(docx) == EJEMPLO
    assert sigb.parsear(docx)["sin_reconocer"] == []


@pytest.mark.parametrize(
    ("renglon", "campo", "esperado"),
    [
        ("COVIPRUEBA: Usuarios", "regimen", "usuarios"),
        ("COVIPRUEBA: PROPIETARIOS", "regimen", "propietarios"),
        ("Covi Prueba 12: propietario", "regimen", "propietarios"),
        ("Régimen: de usuarios", "regimen", "usuarios"),
        ("CUOTA PRESTAMO SIGB: 324,78", "cuota_prestamo", 324.78),
        ("Cuota del préstamo SIGB: 324,78 UR", "cuota_prestamo", 324.78),
        ("¿Al dia con cuota?: Sí", "socios", [fila(None, None, True)]),
        ("Al día con cuota?: si", "socios", [fila(None, None, True)]),
        ("AL DÍA CON CUOTA?: NO", "socios", [fila(None, None, False)]),
        ("Al día con cuota?: no.", "socios", [fila(None, None, False)]),
    ],
)
def test_variantes_de_mayusculas_tildes_y_plural(sigb, renglon, campo, esperado) -> None:
    salida = sigb.parsear_renglones([renglon])
    assert salida[campo] == esperado
    assert salida["sin_reconocer"] == []


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [("NUEVA", "nueva"), ("nuevo", "nueva"), ("Renovacion", "renovacion"), ("RENOVACIÓN", "renovacion"),
     ("modificacion", "modificacion"), ("Modificación.", "modificacion")],
)  # fmt: skip
def test_variantes_del_tipo(sigb, valor, esperado) -> None:
    for etiqueta in ("Tipo de subs", "TIPO DE SUBSIDIO", "tipo subs"):
        salida = sigb.parsear_renglones([f"{etiqueta}: {valor}"])
        assert salida["socios"] == [fila(None, esperado, None)]


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("324,78", 324.78),
        ("324", 324.0),
        ("1.324,78", 1324.78),
        ("1.234.567,8", 1234567.8),
        ("1.234", 1234.0),
        ("324.78", 324.78),
        ("UR 324,78", 324.78),
        ("324,78 U.R.", 324.78),
    ],
)
def test_coma_decimal_y_punto_de_miles(sigb, valor, esperado) -> None:
    assert sigb.parsear_renglones([f"Cuota préstamo sigb: {valor}"])["cuota_prestamo"] == pytest.approx(esperado)


@pytest.mark.parametrize("valor", ["$ 324,78", "1,234.56", "324,78,1", "trescientos", ""])
def test_una_cuota_que_no_se_entiende_no_se_adivina(sigb, valor) -> None:
    renglon = f"Cuota préstamo sigb: {valor}"
    salida = sigb.parsear_renglones([renglon])
    assert salida["cuota_prestamo"] is None
    assert salida["sin_reconocer"] == [renglon]


# ------------------------------------------------------------- lo que sobra


def test_un_renglon_desconocido_va_a_sin_reconocer(sigb, tmp_path) -> None:
    raros = ["Observación: llamar a la cooperativa", "Datos de SIGB al 01/12"]
    docx = armar_docx(tmp_path / "a.docx", [EJEMPLO[0], raros[0], *EJEMPLO[1:], raros[1]])
    salida = sigb.parsear(docx)
    assert salida["sin_reconocer"] == raros
    assert salida["regimen"] == "usuarios"
    assert salida["socios"][0]["al_dia"] is True


@pytest.mark.parametrize(
    "renglon",
    ["Al día con cuota?: no corresponde", "Tipo de subs: no es renovación", "Tipo de subs: 95 NUEVA, 96 MODIFICACIÓN"],
)
def test_un_valor_con_algo_alrededor_no_se_adivina(sigb, renglon) -> None:
    salida = sigb.parsear_renglones([renglon])
    assert salida["socios"] == []
    assert salida["sin_reconocer"] == [renglon]


def test_un_dato_repetido_y_distinto_no_se_elige(sigb) -> None:
    renglones = [*EJEMPLO, "Al día con cuota?: NO"]
    salida = sigb.parsear_renglones(renglones)
    assert salida["socios"] == [fila(None, "modificacion", None)]
    assert salida["sin_reconocer"] == ["Al día con cuota?: SI", "Al día con cuota?: NO"]


def test_un_dato_repetido_e_igual_no_molesta(sigb) -> None:
    salida = sigb.parsear_renglones([*EJEMPLO, "Al dia con cuota: si"])
    assert salida["socios"] == [fila(None, "modificacion", True)]
    assert salida["sin_reconocer"] == []


# ------------------------------------------------------------ un renglón por socio


def test_un_renglon_por_socio(sigb) -> None:
    salida = sigb.parsear_renglones(
        [
            "Socio 95: MODIFICACIÓN",
            "Tipo de subs socio 07: nueva",
            "Socio Nº 12: Renovación",
            "Tipo de subs (socio 40): renovacion",
        ]
    )
    assert salida["socios"] == [
        fila(95, "modificacion", None),
        fila(7, "nueva", None),
        fila(12, "renovacion", None),
        fila(40, "renovacion", None),
    ]
    assert salida["sin_reconocer"] == []


def test_un_socio_con_dos_tipos_queda_a_la_vista(sigb) -> None:
    salida = sigb.parsear_renglones(["Socio 95: NUEVA", "Socio 96: NUEVA", "Socio 95: RENOVACIÓN"])
    assert salida["socios"] == [fila(96, "nueva", None)]
    assert salida["sin_reconocer"] == ["Socio 95: NUEVA", "Socio 95: RENOVACIÓN"]


POR_SOCIO = [
    "COVIPRUEBA: usuario",
    "Cuota préstamo sigb: 324,78",
    "Socio 43: MODIFICACIÓN, al día SI",
    "Socio 95: NUEVA, al día NO",
]


def test_formato_acordado_un_renglon_por_socio(sigb, tmp_path) -> None:
    docx = armar_docx(tmp_path / "SIGB COVIPRUEBA.docx", POR_SOCIO)
    assert sigb.es_sigb(docx), "el formato nuevo no trae las etiquetas de tipo ni de al día"
    assert sigb.parsear(docx) == {
        **SOLO_PLANILLA,
        "regimen": "usuarios",
        "cuota_prestamo": 324.78,
        "socios": [
            fila(43, "modificacion", True),
            fila(95, "nueva", False),
        ],
        "sin_reconocer": [],
        "origen": "SIGB COVIPRUEBA.docx",
    }


@pytest.mark.parametrize(
    ("renglon", "esperado"),
    [
        ("Socio 43: Modificación, Al Día: Sí", fila(43, "modificacion", True)),
        ("socio nº 7: al dia no, renovacion", fila(7, "renovacion", False)),
        ("Socio 43: al día SI", fila(43, None, True)),
        ("Al día socio 43: NO", fila(43, None, False)),
    ],
)
def test_variantes_del_renglon_de_socio(sigb, renglon, esperado) -> None:
    assert sigb.parsear_renglones([renglon])["socios"] == [esperado]


@pytest.mark.parametrize(
    "renglon",
    [
        "Socio 43: MODIFICACIÓN, al día quizás",
        "Socio 43: MODIFICACIÓN, NUEVA",
        "Socio 43: al día SI, al día NO",
        "Socio 43:",
    ],
)
def test_un_renglon_de_socio_que_no_se_entiende_entero(sigb, renglon) -> None:
    salida = sigb.parsear_renglones([renglon])
    assert salida["socios"] == []
    assert salida["sin_reconocer"] == [renglon]


def test_los_dos_formatos_juntos_no_se_mezclan(sigb) -> None:
    # Un «al día» de todo el documento no se le pega a un socio: queda aparte.
    salida = sigb.parsear_renglones(["Al día con cuota?: SI", "Socio 43: NUEVA"])
    assert salida["socios"] == [
        fila(None, None, True),
        fila(43, "nueva", None),
    ]


# ------------------------------------------------------------- reconocerlo


def test_un_docx_que_no_es_sigb(sigb, tmp_path) -> None:
    # Lo que tipea la analista en el Word de GAPEV: ninguna etiqueta de SIGB.
    gapev = armar_docx(
        tmp_path / "SIGB.docx", ["Régimen: Usuarios", "Fin de Actuación de las Autoridades: 01/01/2027", "Socio 7:"]
    )
    assert not sigb.es_sigb(gapev)
    # Una etiqueta sola no alcanza: cualquier nota puede hablar de una cuota.
    assert not sigb.es_sigb(armar_docx(tmp_path / "nota.docx", ["Cuota préstamo sigb: 324,78"]))


def test_lo_que_no_es_un_docx(sigb, tmp_path) -> None:
    roto = tmp_path / "roto.docx"
    roto.write_text("no soy un zip", encoding="utf-8")
    assert not sigb.es_sigb(roto)
    assert not sigb.es_sigb(tmp_path / "no-existe.docx")
    with pytest.raises(ValueError):
        sigb.renglones_docx(roto)
    pdf = armar_docx(tmp_path / "consulta.pdf", EJEMPLO)
    assert not sigb.es_sigb(pdf)


def test_alcanzan_dos_etiquetas_de_tres(sigb, tmp_path) -> None:
    docx = armar_docx(
        tmp_path / "a.docx", ["Cuota prestamo sigb: 324,78", "Socio 95: NUEVA", "Tipo de subs socio 96: NUEVA"]
    )
    assert sigb.es_sigb(docx)


# ---------------------------------------------------------- dentro de un paquete


def _paquete(raiz: pathlib.Path) -> pathlib.Path:
    """Un paquete con un SIGB que no se llama SIGB, y otros `.docx` alrededor."""
    armar_docx(raiz / "consulta.docx", EJEMPLO)
    armar_docx(raiz / "SIGB viejo.docx", ["Régimen: Usuarios"])
    armar_docx(raiz / "~$consulta.docx", EJEMPLO)  # el candado de Word
    armar_docx(raiz / "db" / "copia.docx", EJEMPLO)
    (raiz / "07").mkdir()
    (raiz / "07" / "pagina-0001.jpg").write_bytes(b"")
    return raiz


def test_la_busqueda_en_una_carpeta_va_por_contenido(sigb, tmp_path) -> None:
    raiz = _paquete(tmp_path / "paquete")
    assert [p.name for p in sigb.buscar(raiz)] == ["consulta.docx"]


def test_la_busqueda_entra_a_las_subcarpetas(sigb, tmp_path) -> None:
    raiz = tmp_path / "paquete"
    armar_docx(raiz / "DOCS" / "sigb.docx", EJEMPLO)
    armar_docx(raiz / "sigb.docx", EJEMPLO)
    assert [p.relative_to(raiz).as_posix() for p in sigb.buscar(raiz)] == ["sigb.docx", "DOCS/sigb.docx"]


def test_linea_de_comandos_con_la_carpeta(tmp_path) -> None:
    r = correr(str(_paquete(tmp_path / "paquete")))
    assert r.returncode == 0, r.stderr
    salida = json.loads(r.stdout)
    assert salida["origen"] == "consulta.docx"
    assert salida["socios"] == [fila(None, "modificacion", True)]


def test_linea_de_comandos_con_el_docx(tmp_path) -> None:
    r = correr(str(armar_docx(tmp_path / "a.docx", EJEMPLO)))
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["cuota_prestamo"] == 324.78


def test_linea_de_comandos_no_escribe_nada(tmp_path) -> None:
    raiz = _paquete(tmp_path / "paquete")
    antes = sorted(p.relative_to(raiz) for p in raiz.rglob("*"))
    assert correr(str(raiz)).returncode == 0
    assert sorted(p.relative_to(raiz) for p in raiz.rglob("*")) == antes


@pytest.mark.parametrize(
    ("armar", "dice"),
    [
        (lambda raiz: armar_docx(raiz / "SIGB.docx", ["Régimen: Usuarios"]) and raiz, "No encontré un documento SIGB"),
        (lambda raiz: armar_docx(raiz / "SIGB.docx", ["Régimen: Usuarios"]), "no parece un documento SIGB"),
        (lambda raiz: armar_docx(raiz / "a.docx", EJEMPLO) and armar_docx(raiz / "b.docx", EJEMPLO) and raiz, "Hay 2"),
        (lambda raiz: raiz / "no-existe", "No existe"),
    ],
    ids=["carpeta-sin-sigb", "docx-que-no-es", "dos-sigb", "ruta-inexistente"],
)
def test_linea_de_comandos_sin_documento_sigb(tmp_path, armar, dice) -> None:
    raiz = tmp_path / "paquete"
    raiz.mkdir()
    r = correr(str(armar(raiz)))
    assert r.returncode != 0
    assert dice in r.stderr
    assert r.stdout == ""
