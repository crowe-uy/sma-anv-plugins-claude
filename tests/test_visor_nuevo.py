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


def test_escribe_los_dos_por_defecto(paquete: pathlib.Path) -> None:
    r = generar(str(paquete))
    assert r.returncode == 0, r.stderr
    assert (paquete / "index.html").exists()
    assert (paquete / "index-nuevo.html").exists()


@pytest.mark.parametrize("visor,esperados", [("actual", {"index.html"}), ("nuevo", {"index-nuevo.html"}),
                                              ("ambos", {"index.html", "index-nuevo.html"})])
def test_visor_respeta_la_eleccion(paquete: pathlib.Path, visor: str, esperados: set[str]) -> None:
    assert generar(str(paquete), "--visor", visor).returncode == 0
    assert {p.name for p in paquete.glob("index*.html")} == esperados


def test_salida_con_ambos_pone_sufijo_al_nuevo(paquete: pathlib.Path, tmp_path: pathlib.Path) -> None:
    destino = tmp_path / "afuera" / "X.html"
    destino.parent.mkdir()
    assert generar(str(paquete), "--salida", str(destino)).returncode == 0
    assert destino.exists() and (destino.parent / "X-nuevo.html").exists()
    assert not (paquete / "index.html").exists()


def test_el_nuevo_embebe_fichas_y_catalogo(paquete: pathlib.Path) -> None:
    generar(str(paquete))
    nuevo, actual = datos_embebidos(paquete / "index-nuevo.html"), datos_embebidos(paquete / "index.html")
    assert nuevo["fichas"][0]["identificacion"]["socio"] == 99
    assert nuevo["fichas"][0]["_archivo"] == "socio-99.json"
    assert "S01" in nuevo["catalogo"] and "cede_a" in nuevo["catalogo"]["S02"]
    assert "cede_a" not in actual["catalogo"]["S02"], "el visor actual recibe el catálogo de siempre"


def test_los_dos_se_enlazan(paquete: pathlib.Path) -> None:
    generar(str(paquete))
    assert datos_embebidos(paquete / "index.html")["enlaceOtro"]["href"] == "index-nuevo.html"
    assert datos_embebidos(paquete / "index-nuevo.html")["enlaceOtro"]["href"] == "index.html"


def test_anonimizar_sigue_andando_en_el_nuevo(paquete: pathlib.Path) -> None:
    assert generar(str(paquete), "--anonimizar", "--visor", "nuevo").returncode == 0
    assert datos_embebidos(paquete / "index-nuevo.html")["anonimizado"] is True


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
    assert pasos[-1].HASTA == "1.3" and pasos[-1].DESDE == "1.2"
    ficha = {"schema_version": "1.2"}
    version, cambios = migrar.migrar_ficha(ficha, pasos)
    assert version == "1.3" and ficha["schema_version"] == "1.3" and cambios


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
