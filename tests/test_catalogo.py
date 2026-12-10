"""El catálogo se puede leer y tiene lo que la documentación dice que tiene."""

from __future__ import annotations

import yaml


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
    assert len(documentos) == 26
    alias = [d["alias"] for d in documentos.values() if d.get("alias")]
    assert len(alias) == len(set(alias)), "dos documentos comparten alias"


def test_todo_control_nombra_un_documento_que_existe(plugin) -> None:
    controles = _cargar(plugin, "controles.yml")["controles"]
    documentos = _cargar(plugin, "documentos.yml")["documentos"]
    huerfanos = {c["id"]: c["documento"] for c in controles if c["documento"] not in documentos}
    assert not huerfanos
