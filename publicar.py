#!/usr/bin/env python3
"""Lleva el plugin de donde se desarrolla al repo que se publica.

Uso:  python publicar.py            simula
      python publicar.py --aplicar  copia
      python publicar.py --version 0.2.0 --aplicar

El desarrollo pasa en `~/.claude/skills/anv-subsidios/`, que Claude Code carga
solo como `anv-subsidios@skills-dir`: se edita y se prueba sin publicar nada.
Este script es el único camino de ahí al repo, para que no haya una copia que
quedó atrás ni un archivo que alguien movió a mano.

Lo importante que hace, además de copiar: **no deja salir datos de nadie.**
Revisa archivo por archivo antes de escribir, y si encuentra algo que parece una
cédula, un mail o una ruta de caso real, se planta y no publica.
"""
import argparse
import json
import pathlib
import re
import shutil
import sys

ORIGEN = pathlib.Path.home() / ".claude/skills/anv-subsidios"
REPO = pathlib.Path(__file__).resolve().parent
DESTINO = REPO / "plugins/anv-subsidios"

# No se copia: artefactos, resultados de pruebas, nada generado.
EXCLUIR_DIR = {"__pycache__", ".git", "node_modules", "results", "evals"}
EXCLUIR_SUF = {".pyc", ".pyo", ".log"}

# Una cédula uruguaya con puntos y guión. El ejemplo que sí viaja usa cédulas
# sintéticas (1.234.567-0 y siguientes), así que se permiten explícitamente.
CEDULA = re.compile(r"\b\d{1,3}\.\d{3}\.\d{3}-\d\b")
CEDULAS_OK = {f"{n}.234.567-{n-1}" for n in range(1, 10)}
# Y las dos que usan `validar.py` y `normalizar-vocabulario.py` para explicar el
# digito verificador: 9.876.543-8 es valida y 9.876.543-1 es el contraejemplo
# —bien formada e imposible—. Verificado contra el corpus: cero coincidencias.
CEDULAS_OK |= {"9.876.543-8", "9.876.543-1"}
MAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.\w{2,}\b")
MAILS_OK = {"correo@ejemplo.uy"}
# Una ruta de caso real delata el paquete del que salió.
CASO = re.compile(r"casos[/\\]20\d\d-")

REVISABLES = {".md", ".json", ".yml", ".yaml", ".py", ".html", ".txt"}


def revisar(p: pathlib.Path):
    """Devuelve los motivos por los que este archivo no debería publicarse."""
    if p.suffix.lower() not in REVISABLES:
        return []
    try:
        s = p.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return []
    motivos = []
    ci = {c for c in CEDULA.findall(s)} - CEDULAS_OK
    if ci:
        motivos.append(f"cédulas que no son las del ejemplo: {sorted(ci)[:4]}")
    mails = {m for m in MAIL.findall(s)} - MAILS_OK
    if mails:
        motivos.append(f"mails: {sorted(mails)[:3]}")
    if CASO.search(s):
        motivos.append("una ruta a un caso real (casos/AAAA-mes/...)")
    return motivos


def archivos(raiz):
    for p in sorted(raiz.rglob("*")):
        if not p.is_file():
            continue
        if any(x in EXCLUIR_DIR for x in p.relative_to(raiz).parts[:-1]):
            continue
        if p.suffix.lower() in EXCLUIR_SUF:
            continue
        yield p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--version", help="además, fija la versión en plugin.json")
    args = ap.parse_args()

    if not ORIGEN.is_dir():
        sys.exit(f"No encuentro el plugin en {ORIGEN}")

    manifiesto = json.loads((ORIGEN / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    if args.version:
        manifiesto["version"] = args.version
        if args.aplicar:
            (ORIGEN / ".claude-plugin/plugin.json").write_text(
                json.dumps(manifiesto, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{manifiesto['name']} {manifiesto['version']}  ->  {DESTINO}")

    todos = list(archivos(ORIGEN))
    problemas = {}
    for p in todos:
        m = revisar(p)
        if m:
            problemas[p.relative_to(ORIGEN).as_posix()] = m

    if problemas:
        print("\nNO SE PUBLICA. Hay archivos con datos que no pueden salir:")
        for ruta, motivos in problemas.items():
            print(f"  {ruta}")
            for x in motivos:
                print(f"      {x}")
        print("\nSi alguno es un falso positivo, agregalo a las excepciones de este")
        print("script a propósito — no lo publiques 'por esta vez'.")
        return 1

    print(f"  {len(todos)} archivos revisados, ninguno con datos personales")
    if not args.aplicar:
        print("  (simulación: pasá --aplicar para copiar)")
        return 0

    if DESTINO.exists():
        shutil.rmtree(DESTINO)
    for p in todos:
        d = DESTINO / p.relative_to(ORIGEN)
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, d)
    print(f"  copiados {len(todos)} archivos")
    print("\n  Siguiente: claude plugin validate --strict ./plugins/anv-subsidios")
    print("             git add -A && git commit && claude plugin tag --push")
    return 0


if __name__ == "__main__":
    sys.exit(main())
