"""El informe del paquete, sobre una ficha sintética."""

from __future__ import annotations

import json
import subprocess
import sys

from conftest import HERRAMIENTAS


def test_las_consultas_salen_del_catalogo(tmp_path) -> None:
    (tmp_path / "db").mkdir()
    ficha = {"tipo": "socio", "controles": {
        "S03": {"estado": "pendiente_dato", "hallazgo": "Falta el dato de SIGB."},
        "S30": {"estado": "pendiente_dato", "hallazgo": "Falta el dato de SIGB."},
        "S21": {"estado": "revision_humana", "hallazgo": "Diferencia a criterio."},
    }}
    (tmp_path / "db/socio-99.json").write_text(json.dumps(ficha), encoding="utf-8")
    r = subprocess.run([sys.executable, str(HERRAMIENTAS / "informe-paquete.py"), str(tmp_path)],
                       capture_output=True, timeout=60, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert "## Consultas a cargar: 2" in r.stdout
    assert "- **SIGB**: 2" in r.stdout
    # Lo que espera un dato de afuera no se confunde con lo que hay que mirar.
    mirar = r.stdout.split("## Lo que tiene que mirar el analista")[1].split("##")[0]
    assert "S21" in mirar
    assert "S03" not in mirar
