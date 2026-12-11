"""Los dos visores: que se generen, que embeban lo que tienen que embeber y que
el esquema acepte los campos nuevos. Datos sintéticos, a partir del ejemplo."""

from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
import sys

import pytest
from conftest import HERRAMIENTAS, PLUGIN

EJEMPLO = PLUGIN / "referencia/ejemplo-socio.json"


@pytest.fixture
def paquete(tmp_path: pathlib.Path) -> pathlib.Path:
    """Un paquete de un socio, armado con el ejemplo anonimizado."""
    carpeta = tmp_path / "paquete"
    (carpeta / "db").mkdir(parents=True)
    shutil.copy(EJEMPLO, carpeta / "db" / "socio-99.json")
    return carpeta


def generar(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(HERRAMIENTAS / "generar-ficha.py"), *args],
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )


def datos_embebidos(html: pathlib.Path) -> dict:
    m = re.search(r'<script id="datos" type="application/json">(.*?)</script>', html.read_text(encoding="utf-8"), re.S)
    assert m
    return json.loads(m.group(1))


def visores(paquete: pathlib.Path) -> set[str]:
    """Los archivos de visor que hay en el paquete, relativos a su raíz."""
    return {p.relative_to(paquete).as_posix() for p in [*paquete.glob("index*.html"), *paquete.glob("db/index*.html")]}


def test_por_defecto_escribe_solo_el_vigente(paquete: pathlib.Path) -> None:
    r = generar(str(paquete))
    assert r.returncode == 0, r.stderr
    assert visores(paquete) == {"db/index.html"}, "en la raíz no queda ningún index: sólo el lanzador"
    assert "cede_a" in datos_embebidos(paquete / "db/index.html")["catalogo"]["S02"], "es el visor nuevo"
    assert datos_embebidos(paquete / "db/index.html")["raiz"] == "../"


def test_saca_el_index_nuevo_que_dejaron_las_versiones_anteriores(paquete: pathlib.Path) -> None:
    nuestro = '<html><script id="datos" type="application/json">{}</script></html>'
    (paquete / "index-nuevo.html").write_text(nuestro, encoding="utf-8")
    (paquete / "index.html").write_text(nuestro, encoding="utf-8")
    assert generar(str(paquete)).returncode == 0
    assert visores(paquete) == {"db/index.html"}


def test_no_borra_un_index_que_no_es_un_visor(paquete: pathlib.Path) -> None:
    (paquete / "index.html").write_text("<html>una página que dejó la cooperativa</html>", encoding="utf-8")
    assert generar(str(paquete)).returncode == 0
    assert (paquete / "index.html").exists()


@pytest.mark.parametrize("visor,esperados", [("nuevo", {"db/index.html"}), ("anterior", {"index-anterior.html"}),
                                              ("ambos", {"db/index.html", "index-anterior.html"})])
def test_visor_respeta_la_eleccion(paquete: pathlib.Path, visor: str, esperados: set[str]) -> None:
    assert generar(str(paquete), "--visor", visor).returncode == 0
    assert visores(paquete) == esperados


def test_salida_con_ambos_pone_sufijo_al_anterior(paquete: pathlib.Path, tmp_path: pathlib.Path) -> None:
    destino = tmp_path / "afuera" / "X.html"
    destino.parent.mkdir()
    assert generar(str(paquete), "--salida", str(destino), "--visor", "ambos").returncode == 0
    assert destino.exists() and (destino.parent / "X-anterior.html").exists()
    assert not (paquete / "index.html").exists()


def test_el_nuevo_embebe_fichas_y_catalogo(paquete: pathlib.Path) -> None:
    generar(str(paquete), "--visor", "ambos")
    nuevo, actual = datos_embebidos(paquete / "db/index.html"), datos_embebidos(paquete / "index-anterior.html")
    assert nuevo["fichas"][0]["identificacion"]["socio"] == 99
    assert nuevo["fichas"][0]["_archivo"] == "socio-99.json"
    assert "S01" in nuevo["catalogo"] and "cede_a" in nuevo["catalogo"]["S02"]
    assert "cede_a" not in actual["catalogo"]["S02"], "el visor anterior recibe el catálogo de siempre"


def test_los_dos_se_enlazan(paquete: pathlib.Path) -> None:
    generar(str(paquete), "--visor", "ambos")
    assert datos_embebidos(paquete / "db/index.html")["enlaceOtro"]["href"] == "../index-anterior.html"
    assert datos_embebidos(paquete / "index-anterior.html")["enlaceOtro"]["href"] == "db/index.html"


def test_el_vigente_solo_no_enlaza_a_un_visor_que_no_esta(paquete: pathlib.Path) -> None:
    generar(str(paquete))
    assert "enlaceOtro" not in datos_embebidos(paquete / "db/index.html")


def test_anonimizar_sigue_andando_en_el_nuevo(paquete: pathlib.Path) -> None:
    assert generar(str(paquete), "--anonimizar", "--visor", "nuevo").returncode == 0
    assert datos_embebidos(paquete / "db/index.html")["anonimizado"] is True


def test_el_javascript_del_nuevo_tiene_sintaxis_valida(tmp_path: pathlib.Path) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("no hay node")
    html = (HERRAMIENTAS / "plantilla-nueva.html").read_text(encoding="utf-8")
    js = re.findall(r"<script>(.*?)</script>", html, re.S)[0]
    archivo = tmp_path / "visor.js"
    archivo.write_text(js, encoding="utf-8")
    r = subprocess.run([node, "--check", str(archivo)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr


def test_el_nuevo_no_carga_nada_de_afuera() -> None:
    html = (HERRAMIENTAS / "plantilla-nueva.html").read_text(encoding="utf-8")
    assert not re.search(r'(src|href)="https?://', html)


def test_la_migracion_encadena(herramienta) -> None:
    migrar = herramienta("migrar")
    pasos = migrar.cargar()
    assert pasos[-1].HASTA == "1.4" and pasos[-1].DESDE == "1.3"
    ficha = {"schema_version": "1.2"}
    version, cambios = migrar.migrar_ficha(ficha, pasos)
    assert version == "1.4" and ficha["schema_version"] == "1.4" and cambios


def test_una_ficha_con_notas_valida(herramienta) -> None:
    validar = herramienta("validar")
    ficha = json.loads(EJEMPLO.read_text(encoding="utf-8"))
    ficha["notas_analista"] = "Lo llamé por teléfono."
    ficha["notas_paquete"] = "Falta el certificado."
    esquema = json.loads((PLUGIN / "esquema/ficha.schema.json").read_text(encoding="utf-8"))
    assert esquema["properties"]["notas_analista"]["type"] == "string"
    assert esquema["properties"]["notas_paquete"]["type"] == "string"
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.validate(ficha, esquema)
    assert validar is not None


def test_deja_el_lanzador_para_abrir_guardando(paquete: pathlib.Path) -> None:
    assert generar(str(paquete)).returncode == 0
    lanzador = paquete / "Abrir visor.cmd"
    assert lanzador.exists()
    texto = lanzador.read_text(encoding="utf-8")
    assert "abrir-paquete.py" in texto
    assert 'set "PAQUETE=%~dp0."' in texto, "abre la carpeta donde está, no una ruta fija: el paquete se puede mover"
    assert texto.isascii() or "anv-subsidios" in texto, "sólo la ruta del plugin puede traer letras con tilde"
    assert all(ord(c) < 128 for linea in texto.splitlines() if linea.startswith(("echo", "rem")) for c in linea)


def test_con_salida_aparte_no_deja_lanzador(paquete: pathlib.Path, tmp_path: pathlib.Path) -> None:
    destino = tmp_path / "afuera" / "X.html"
    destino.parent.mkdir()
    assert generar(str(paquete), "--salida", str(destino)).returncode == 0
    assert not (destino.parent / "Abrir visor.cmd").exists()
    assert not (paquete / "Abrir visor.cmd").exists()


def test_el_visor_frena_si_lo_abren_con_doble_clic(plugin: pathlib.Path) -> None:
    html = (plugin / "herramientas/plantilla-nueva.html").read_text(encoding="utf-8")
    assert "Abrir visor.cmd" in html
    assert "seguirSinGuardar" in html
