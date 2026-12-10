"""El catálogo se puede leer y tiene lo que la documentación dice que tiene."""

from __future__ import annotations

from collections.abc import Callable
from types import ModuleType

import pytest
import yaml

Herramienta = Callable[[str], ModuleType]


def _cargar(plugin, nombre: str) -> dict:
    return yaml.safe_load((plugin / "catalogo" / nombre).read_text(encoding="utf-8"))


def test_controles(plugin) -> None:
    controles = _cargar(plugin, "controles.yml")["controles"]
    ids = [c["id"] for c in controles]
    assert len(ids) == len(set(ids)), "hay un id de control repetido"
    assert sum(i.startswith("C") for i in ids) == 25
    assert sum(i.startswith("S") for i in ids) == 31


def test_documentos(plugin) -> None:
    documentos = _cargar(plugin, "documentos.yml")["documentos"]
    # 27 desde que `sigb` es un documento (09/12/2026).
    assert len(documentos) == 27
    alias = [d["alias"] for d in documentos.values() if d.get("alias")]
    assert len(alias) == len(set(alias)), "dos documentos comparten alias"


def test_todo_control_nombra_un_documento_que_existe(plugin) -> None:
    controles = _cargar(plugin, "controles.yml")["controles"]
    documentos = _cargar(plugin, "documentos.yml")["documentos"]
    huerfanos = {c["id"]: c["documento"] for c in controles if c["documento"] not in documentos}
    assert not huerfanos


# --- el cruce de los dos catálogos ---------------------------------------------
#
# Se resuelve acá, contra el YAML, y no preguntándole a `catalogo_coherente()`:
# si el guardia de `validar.py` se afloja, estos tests tienen que seguir
# mordiendo. De `validar.py` se usa sólo `resolver_entrada`, que es quien decide
# qué es cada prefijo —alias, `paquete`, los bloques de `estructura`, GAPEV y
# SIGB—, porque es la misma traducción que hace el evaluador.


def _por_que_no_resuelve(val: ModuleType, docs: dict, entrada: str) -> str | None:
    """Por qué `entrada` no resuelve contra documentos.yml, o None si resuelve."""
    clase, doc, campo = val.resolver_entrada(entrada)
    if clase is None:
        return "el prefijo no es un documento, un alias ni un bloque declarado"
    if clase == "paquete":
        dueno, campos = "paquete", docs["paquete"]
    elif clase == "estructura":
        dueno, campos = f"estructura.{doc}", docs["estructura"][doc]["campos"]
    elif doc in docs["documentos"]:
        dueno, campos = doc, docs["documentos"][doc].get("campos") or {}
    else:
        return f"'{doc}' no es un documento declarado"
    if not campo or campo in campos:
        return None
    raiz, _, columna = campo.partition(".")
    if raiz not in campos:
        return f"'{raiz}' no es un campo de {dueno}"
    if columna and columna not in ((campos[raiz] or {}).get("columnas") or {}):
        return f"'{columna}' no es una columna de {dueno}.{raiz}"
    return None


def test_toda_entrada_resuelve_contra_documentos(plugin, herramienta: Herramienta) -> None:
    val = herramienta("validar")
    controles = _cargar(plugin, "controles.yml")["controles"]
    docs = _cargar(plugin, "documentos.yml")
    rotas = {
        f"{c['id']} {e}": motivo
        for c in controles
        for e in c.get("entradas") or []
        if (motivo := _por_que_no_resuelve(val, docs, str(e)))
    }
    assert not rotas, rotas


def test_todo_campo_de_control_existe_en_su_documento(plugin) -> None:
    controles = _cargar(plugin, "controles.yml")["controles"]
    documentos = _cargar(plugin, "documentos.yml")["documentos"]
    rotos = {
        c["id"]: f"{c['documento']}.{c['campo']}"
        for c in controles
        if c.get("campo") and c["campo"] not in ((documentos.get(c["documento"]) or {}).get("campos") or {})
    }
    assert not rotos, rotos


def test_todo_remedia_con_es_un_documento_que_subsana(plugin) -> None:
    """`remedia_con` es lo que llega a remediar, no lo que el control exige.

    Por eso el documento tiene que declarar `subsana`, y lo que subsana tiene que
    existir. S31 nombraba a la Liquidación Presuntiva, que es lo que exige.
    """
    controles = _cargar(plugin, "controles.yml")["controles"]
    documentos = _cargar(plugin, "documentos.yml")["documentos"]
    rotos = {}
    for c in controles:
        remedio = c.get("remedia_con")
        if not remedio:
            continue
        if remedio not in documentos:
            rotos[c["id"]] = f"{remedio} no es un documento declarado"
        elif documentos[remedio].get("subsana") not in documentos:
            rotos[c["id"]] = f"{remedio} subsana {documentos[remedio].get('subsana')!r}"
    assert not rotos, rotos


# --- el guardia de validar.py --------------------------------------------------


def test_el_guardia_de_validar_da_limpio(herramienta: Herramienta) -> None:
    assert herramienta("validar").catalogo_coherente() == []


@pytest.mark.parametrize(
    "entrada",
    [
        "sigb.historial_subsidios",  # un documento que carga un script
        "gapev.cantidad_socios.vigentes",  # una columna que no existe
        "correo.inventado",  # un documento `alcance: previo`
        "paquete.inventado",
        "historico.inventado",
        "acta.inventado",  # por alias
        "inexistente.algo",
    ],
)
def test_el_guardia_canta_una_entrada_que_no_resuelve(
    herramienta: Herramienta, monkeypatch: pytest.MonkeyPatch, entrada: str
) -> None:
    val = herramienta("validar")
    monkeypatch.setattr(val, "CATALOGO", {"S99": {"documento": "ninguno", "entradas": [entrada]}})
    problemas = val.catalogo_coherente()
    assert len(problemas) == 1 and entrada in problemas[0], problemas


def test_el_guardia_canta_un_remedia_con_que_no_subsana(
    herramienta: Herramienta, monkeypatch: pytest.MonkeyPatch
) -> None:
    val = herramienta("validar")
    monkeypatch.setattr(
        val, "CATALOGO", {"S99": {"documento": "liquidacion_presuntiva", "remedia_con": "liquidacion_presuntiva"}}
    )
    problemas = val.catalogo_coherente()
    assert len(problemas) == 1 and "subsana" in problemas[0], problemas


def test_el_guardia_canta_un_campo_que_no_existe(herramienta: Herramienta, monkeypatch: pytest.MonkeyPatch) -> None:
    val = herramienta("validar")
    monkeypatch.setattr(val, "CATALOGO", {"C99": {"documento": "gapev", "campo": "cert_inventado"}})
    problemas = val.catalogo_coherente()
    assert len(problemas) == 1 and "cert_inventado" in problemas[0], problemas
