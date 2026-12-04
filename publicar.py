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

# `.ps1` desde que el plugin trae `instalar.ps1`. Un formato que la guarda no
# revisa es un formato por donde puede salir un dato sin que nadie lo vea.
REVISABLES = {".md", ".json", ".yml", ".yaml", ".py", ".ps1", ".html", ".txt"}

# Un nombre de persona, como viene en los nombres de archivo del corpus:
# «95_Nombre_Apellido_680-0003.jpg». Dos cosas, las dos aprendidas a golpes:
#
#   - ni `\b` adelante ni atras. `_` es caracter de palabra, asi que `\bNombre`
#     NO matchea ahi. Con `\b` esta busqueda devuelve cero contra todos los
#     nombres del corpus, que es exactamente lo que le pasaba a la guarda de
#     `sincronizar-plugin.py`: firmaba en vacio y dejo pasar ocho nombres reales
#     a la documentacion del plugin.
#   - las dos mitades con MAYUSCULA inicial. Es lo que separa a una persona
#     —`Nombre_Apellido`, `DeNombre_Apellido`— de una etiqueta del dominio
#     —`ingresos_informales`, `antel_movil`—, que aca siempre va en snake_case
#     minuscula. Sin eso son 14 falsos positivos por fuga real, que es la forma
#     mas rapida de que alguien apague el chequeo.
LETRA = "A-Za-zÁÉÍÓÚÑáéíóúñ"
MAYUS = "A-ZÁÉÍÓÚÑ"
NOMBRE_ARCHIVO = re.compile(
    f"(?<![{LETRA}])[{MAYUS}][{LETRA}]{{2,}}_[{MAYUS}][{LETRA}]{{2,}}(?![{LETRA}])")
# Rotulos con que alguien separo los PDF del corpus: capitalizados, pero no
# identifican a nadie. Explicitos y uno por uno, no por umbral.
PARES_GENERICOS = {
    "facturas_ute", "historia_laboral", "division_cuotas", "casa_socio",
    "acta_asamblea", "cuadro_division", "declaracion_jurada",
    "certificado_contador", "negativo_actividad", "consulta_actividad",
    "recibo_sueldo", "libreta_matrimonio", "partida_nacimiento", "carne_salud",
}
# Donde esta el corpus. No viaja con este repo —son paquetes reales— asi que la
# ruta se puede cambiar, pero no se puede saltear en silencio.
CORPUS = pathlib.Path.home() / "Desktop/anv-subsidios-v2/casos"


def nombres_del_corpus(casos: pathlib.Path):
    """Los nombres de persona que aparecen en los nombres de archivo del corpus."""
    nombres = set()
    for f in casos.rglob("*"):
        if f.is_dir():
            continue
        for m in NOMBRE_ARCHIVO.findall(f.name):
            if m.lower() not in PARES_GENERICOS:
                nombres.add(m.lower())
    return nombres


def revisar(p: pathlib.Path, nombres=frozenset()):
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
    personas = {m for m in NOMBRE_ARCHIVO.findall(s) if m.lower() in nombres}
    if personas:
        motivos.append(f"el nombre de una persona del corpus: {sorted(personas)[:3]}")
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
    ap.add_argument("--corpus", default=str(CORPUS),
                    help="dónde está casos/, para cruzar nombres de persona")
    ap.add_argument("--sin-corpus", action="store_true",
                    help="publicar SIN cruzar nombres de persona, a sabiendas")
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

    casos = pathlib.Path(args.corpus).expanduser()
    if casos.is_dir():
        nombres = nombres_del_corpus(casos)
        print(f"  corpus: {len(nombres)} nombres de persona para cruzar")
    elif args.sin_corpus:
        nombres = frozenset()
        print(f"  SIN CRUZAR NOMBRES: no existe {casos}")
        print("     Lo pediste con --sin-corpus. Es justo el chequeo que dejó")
        print("     pasar ocho nombres de personas reales a la documentación.")
    else:
        sys.exit(f"No encuentro el corpus en {casos}.\n"
                 "El cruce de nombres de persona no puede correr sin él, y es el\n"
                 "único que atrapa un nombre suelto en un comentario. Pasá\n"
                 "--corpus <ruta>, o --sin-corpus si de verdad querés publicar\n"
                 "sin ese chequeo.")

    todos = list(archivos(ORIGEN))
    problemas = {}
    for p in todos:
        m = revisar(p, nombres)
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

    print(f"  {len(todos)} archivos revisados, ninguno con datos personales"
          + ("" if nombres else " (sin cruzar nombres)"))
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
