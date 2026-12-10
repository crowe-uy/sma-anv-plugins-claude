"""Paquetes sintéticos para probar los fusionadores y `estado-paquete.py`.

Todo lo de acá se inventa en el momento: nada sale de `casos/`. Lo que hace
falta con forma de ficha real sale de `referencia/ejemplo-socio.json`, que está
anonimizado.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

from conftest import HERRAMIENTAS

IDENT = {"cooperativa": "COOPERATIVA EJEMPLO (DEPARTAMENTO)", "departamento": "DEPARTAMENTO",
         "regimen": "propietarios", "mes_carga": "2026-12", "fecha_solicitud": "2026-11-20"}


def escribir(ruta: pathlib.Path, datos: dict, mtime: float | None = None) -> None:
    """JSON a disco, con la fecha de modificación que se pida."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    if mtime is not None:
        os.utime(ruta, (mtime, mtime))


def leer(ruta: pathlib.Path) -> dict:
    """JSON de disco."""
    return json.loads(ruta.read_text(encoding="utf-8"))


def correr(script: str, *args: str) -> subprocess.CompletedProcess:
    """Una herramienta, como la corre la skill."""
    return subprocess.run([sys.executable, str(HERRAMIENTAS / f"{script}.py"), *args],
                          capture_output=True, timeout=300, encoding="utf-8", errors="replace")


def ficha(catalogo: dict, unidad: str, sin: tuple[str, ...] = (), evaluada: bool = True) -> dict:
    """Una ficha mínima que valida: todos los controles del nivel, en revisión."""
    nivel = "C" if unidad == "cooperativa" else "S"
    ident = dict(IDENT, **({} if nivel == "C" else {"socio": int(unidad.split("-")[1])}))
    controles = {cid: {"estado": "revision_humana", "efecto": c.get("efecto"),
                       "decide": c.get("decide"), "hallazgo": "Sintético."}
                 for cid, c in catalogo.items() if cid.startswith(nivel) and cid not in sin}
    return {"schema_version": "1.2", "tipo": "cooperativa" if nivel == "C" else "socio",
            "generado": "2026-12-01T00:00:00Z", "actualizado": "2026-12-01T00:00:00Z",
            "identificacion": ident, "estado": {"resultado": "en_analisis", "ronda": 1},
            "documentos": {}, "controles": controles if evaluada else {}}


def mecanico_de(catalogo: dict, unidad: str, sin: tuple[str, ...] = ()) -> dict:
    """Un `mecanico.json` que le deja todo al agente, salvo lo que se pida sacar."""
    nivel = "C" if unidad == "cooperativa" else "S"
    return {"controles": {}, "campos_analista": {},
            "para_el_agente": [cid for cid in sorted(catalogo)
                               if cid.startswith(nivel) and cid not in sin]}


def paquete(raiz: pathlib.Path, ident: dict | None = None, leidas: tuple[str, ...] = ()) -> pathlib.Path:
    """`db/paquete.json` con un socio, y la lectura hecha de las unidades que se pidan."""
    escribir(raiz / "db/paquete.json",
             {"identificacion": IDENT if ident is None else ident, "inventario": {"socios": [99]}})
    for u in leidas:
        escribir(raiz / f"db/extraido/{u}/lectura.json", {"documentos": {}, "diferidos": []}, 1000)
    return raiz


# --- una unidad leída de verdad, para correr el pipeline de punta a punta ---

def dato(valor, archivo: str, confianza: float = 0.95) -> dict:
    """Un dato extraído, con su evidencia."""
    return {"valor": valor, "confianza": confianza, "origen": "extraido",
            "evidencia": {"archivo": archivo, "pagina": 1}}


def lectura_f21(total: int = 1000, archivo: str = "99/f21-0001.jpg") -> dict:
    """Un fragmento de lectura de socio con un F21 de una página."""
    return {"documentos": {"f21": {"estado": "revision_humana", "versiones": [{
        "v": 1, "recibido": "2026-11-20",
        "archivos": [{"ruta": archivo, "paginas": [1], "naturaleza": "escaneado",
                      "nivel": "socio", "socio": int(archivo.split("/")[0])}],
        "datos": {"egresos": dato({"alimentacion": total, "total": total}, archivo)},
    }]}}, "diferidos": []}


def poner_paginas(raiz: pathlib.Path, lectura: dict) -> None:
    """Las páginas que nombra un fragmento, en disco."""
    for doc in lectura["documentos"].values():
        for v in doc["versiones"]:
            for a in v.get("archivos") or []:
                p = raiz / a["ruta"]
                p.parent.mkdir(parents=True, exist_ok=True)
                if not p.exists():
                    p.write_bytes(f"página sintética {a['ruta']}".encode())


def leido(raiz: pathlib.Path, unidad: str, lectura: dict) -> None:
    """Lo que deja el lector: las páginas en disco y su fragmento."""
    poner_paginas(raiz, lectura)
    escribir(raiz / f"db/extraido/{unidad}/lectura.json", lectura)


def juicio_del_agente(raiz: pathlib.Path, unidad: str, hallazgo: str = "Sintético: lo mira la analista.") -> dict:
    """Lo que escribiría el evaluador: un veredicto por cada control de `para_el_agente`."""
    mec = leer(raiz / f"db/evaluado/{unidad}/mecanico.json")
    juicio = {"controles": {cid: {"estado": "revision_humana", "hallazgo": hallazgo}
                            for cid in mec.get("para_el_agente") or []}}
    escribir(raiz / f"db/evaluado/{unidad}/juicio.json", juicio)
    return juicio


def paquete_leido(raiz: pathlib.Path, total: int = 1000) -> pathlib.Path:
    """Un paquete de un socio con la lectura hecha del cabezal y del socio."""
    paquete(raiz)
    leido(raiz, "cooperativa", {"documentos": {}, "diferidos": []})
    leido(raiz, "socio-99", lectura_f21(total))
    return raiz


def evaluar(raiz: pathlib.Path, *unidades: str) -> None:
    """`preevaluar.py`, el agente sintético y `fusionar-evaluado.py`, unidad por unidad."""
    for u in unidades:
        r = correr("preevaluar", str(raiz), "--unidad", u, "--aplicar")
        assert r.returncode == 0, r.stdout + r.stderr
        juicio_del_agente(raiz, u)
        r = correr("fusionar-evaluado", str(raiz), "--unidad", u, "--aplicar")
        assert r.returncode == 0, r.stdout + r.stderr


def analizado(raiz: pathlib.Path, total: int = 1000) -> pathlib.Path:
    """Un paquete de punta a punta: leído, fundido, evaluado y con el visor."""
    paquete_leido(raiz, total)
    r = correr("fusionar-extraido", str(raiz), "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    r = correr("derivar-manifiesto", str(raiz), "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    evaluar(raiz, "cooperativa", "socio-99")
    r = correr("generar-ficha", str(raiz))
    assert r.returncode == 0, r.stdout + r.stderr
    return raiz
