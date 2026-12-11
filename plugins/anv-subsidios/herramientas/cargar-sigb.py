#!/usr/bin/env python3
"""Carga en las fichas lo que la analista trajo de SIGB en su planilla.

Uso:  python cargar-sigb.py "<paquete>"                               simula
      python cargar-sigb.py "<paquete>" --aplicar
      python cargar-sigb.py "<paquete>" "<planilla .xlsx o .docx>" --aplicar
      python cargar-sigb.py "<paquete>" --forzar --aplicar

Corre DESPUÉS de `fusionar-extraido.py` y ANTES de `preevaluar.py`, como
`cargar-gapev.py` y por lo mismo: en un análisis de cero no hay ficha donde
cargar nada hasta que se funde, y `preevaluar.py` necesita el dato puesto para
resolver C19 y S30 sin agente y pasarle C11 y S03 al evaluador en vez de
dejarlos en «falta el dato de SIGB».

Escribe `documentos.sigb`: en la ficha de la cooperativa, todo —régimen, cuota,
calculador, fechas y la tabla de socios—; en la de cada socio, su renglón. Un
socio que la planilla no trae se queda sin `sigb`, y sus controles le piden el
dato a la analista como hasta ahora. Sin planilla no hace nada.

Carga el DATO, nunca el veredicto. Y no pisa lo de la analista:

  - un `campos_analista` de C11, C19, S03 o S30 donde ella ya cargó algo manda
    sobre la planilla, y se avisa;
  - el que `preevaluar.py` dejó armado y ella no tocó se saca cuando la
    planilla trae ese dato: un campo vacío obliga a «falta el dato»;
  - un dato de `sigb` que ella corrigió en el visor (`origen: analista`) se
    conserva;
  - en una ficha ya evaluada, un `sigb` distinto del que tiene no se reescribe
    sin `--forzar`: los controles que lo usaron quedarían diciendo otra cosa.

Es idempotente: correrlo dos veces no cambia nada. Simula por defecto.
"""

from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import re
import sys

from comun import campo_con_trabajo, cargar_herramienta, ficha_evaluada

# Los controles que se resuelven con SIGB, y quién los resuelve con la planilla.
CONTROLES = ("C11", "C19", "S03", "S30")


def _version_vigente(doc: dict | None) -> tuple[int, dict] | None:
    """(índice, versión) de la versión vigente de un documento de la ficha."""
    versiones = (doc or {}).get("versiones") or []
    if not versiones:
        return None
    for i, v in enumerate(versiones):
        if v.get("v") == (doc or {}).get("version_actual"):
            return i, v
    i = max(range(len(versiones)), key=lambda k: versiones[k].get("v") or 0)
    return i, versiones[i]


def datos_de(ficha: dict) -> tuple[dict, str] | None:
    """({campo: valor}, ruta de sus `datos`) del `documentos.sigb` vigente; None si no hay."""
    vigente = _version_vigente((ficha.get("documentos") or {}).get("sigb"))
    if vigente is None:
        return None
    i, version = vigente
    datos = {k: d.get("valor") for k, d in (version.get("datos") or {}).items() if isinstance(d, dict)}
    return (datos, f"documentos.sigb.versiones[{i}].datos") if datos else None


def renglon_de(ficha: dict) -> tuple[dict, str] | None:
    """(renglón, ruta de la tabla) del socio de la ficha en `sigb.socios`; None si no está."""
    hallado = datos_de(ficha)
    if hallado is None:
        return None
    datos, ruta = hallado
    numero = (ficha.get("identificacion") or {}).get("socio")
    for fila in datos.get("socios") or []:
        if isinstance(fila, dict) and fila.get("socio") is not None and fila.get("socio") == numero:
            return fila, f"{ruta}.socios"
    return None


def cubre(ficha: dict) -> set[str]:
    """Los controles de SIGB cuyo dato ya trae la ficha.

    Una Modificación sin la fecha de la última no cubre S03: sin la fecha no
    hay plazo que contar, y eso lo completa la analista.
    """
    hallado = datos_de(ficha)
    if hallado is None:
        return set()
    datos, _ = hallado
    out = set()
    if ficha.get("tipo") == "cooperativa":
        cuota = datos.get("cuota_prestamo")
        if isinstance(cuota, (int, float)) and not isinstance(cuota, bool):
            out.add("C19")
        if any(isinstance(f, dict) and f.get("tipo") for f in datos.get("socios") or []):
            out.add("C11")
        return out
    fila = (renglon_de(ficha) or ({}, ""))[0]
    if isinstance(fila.get("al_dia"), bool):
        out.add("S30")
    if fila.get("tipo") and (fila["tipo"] != "modificacion" or fila.get("fecha_ultima_modificacion")):
        out.add("S03")
    return out


def _dato(valor: object, archivo: str) -> dict:
    return {"valor": valor, "confianza": 1.0, "origen": "externo", "evidencia": {"archivo": archivo, "pagina": 1}}


def documento(datos: dict, archivo: str, nota: str | None = None) -> dict:
    """El `documentos.sigb` de una ficha, con una versión que cita la planilla."""
    version = {
        "v": 1,
        "recibido": datetime.date.today().isoformat(),
        "archivos": [{"ruta": archivo, "naturaleza": "digital"}],
        "datos": {k: _dato(v, archivo) for k, v in datos.items()},
        "observado": False,
    }
    if nota:
        version["nota"] = nota
    return {"estado": "cumple", "version_actual": 1, "controles": {}, "versiones": [version]}


def repartir(salida: dict, socios_con_ficha: list[int]) -> tuple[dict, dict[int, dict], list[str]]:
    """(datos de la cooperativa, {socio: su renglón}, avisos).

    El renglón sin número del formato de un solo socio vale para el único socio
    del paquete; con más de uno no se sabe de quién es y no se le carga a nadie.
    """
    filas = [dict(f) for f in salida.get("socios") or []]
    avisos = []
    sin_numero = [f for f in filas if f.get("socio") is None]
    if sin_numero:
        if len(filas) == 1 and len(socios_con_ficha) == 1:
            filas[0]["socio"] = socios_con_ficha[0]
        else:
            avisos.append(f"{len(sin_numero)} renglón(es) sin número de socio: no se sabe de quién son, "
                          f"no se le cargan a ningún socio")
    coop = {k: salida.get(k) for k in ("cooperativa", "regimen", "cuota_prestamo", "tipo_calculador",
                                       "fecha_solicitud", "mes_carga") if salida.get(k) is not None}
    if filas:
        coop["socios"] = filas
    por_socio = {f["socio"]: f for f in filas if f.get("socio") is not None}
    return coop, por_socio, avisos


def _corto(ruta: pathlib.Path, raiz: pathlib.Path) -> str:
    """La ruta relativa al paquete, o el nombre si el archivo vive afuera."""
    try:
        return ruta.resolve().relative_to(raiz).as_posix()
    except ValueError:
        return ruta.name


def _escribir(ruta: pathlib.Path, ficha: dict) -> None:
    ruta.write_bytes((json.dumps(ficha, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def cargar_en(ficha: dict, nuevo: dict, forzar: bool) -> tuple[str, list[str]]:
    """Pone `nuevo` como `documentos.sigb` de la ficha. (qué pasó, avisos)

    `qué pasó` es `igual`, `escribe` o `no_pisa`. La ficha se toca sólo con
    `escribe`.
    """
    avisos = []
    previo_doc = (ficha.get("documentos") or {}).get("sigb")
    vigente = _version_vigente(previo_doc)
    # Lo que la analista corrigió en el visor se queda.
    if vigente:
        nuevos = nuevo["versiones"][0]["datos"]
        for campo, d in (vigente[1].get("datos") or {}).items():
            if isinstance(d, dict) and d.get("origen") == "analista":
                if campo in nuevos and nuevos[campo]["valor"] != d.get("valor"):
                    avisos.append(f"sigb.{campo}: la analista lo corrigió a {d.get('valor')!r} y la planilla "
                                  f"dice {nuevos[campo]['valor']!r} — queda lo de ella")
                nuevos[campo] = d
    previo = datos_de(ficha)
    valores = {k: d.get("valor") for k, d in nuevo["versiones"][0]["datos"].items()}
    if previo and previo[0] == valores:
        return "igual", avisos
    if previo and ficha_evaluada(ficha) and not forzar:
        cambian = sorted(k for k in set(previo[0]) | set(valores) if previo[0].get(k) != valores.get(k))
        cuales = ", ".join(sorted(cubre(ficha))) or "C11/C19/S03/S30"
        avisos.append(f"la planilla cambió ({', '.join(cambian)}) y la ficha ya está evaluada: no se pisa sin "
                      f"--forzar, y después hay que volver a evaluar {cuales}")
        return "no_pisa", avisos
    ficha.setdefault("documentos", {})["sigb"] = nuevo
    campos = ficha.get("campos_analista") or {}
    for cid in sorted(cubre(ficha) & set(CONTROLES)):
        campo = campos.get(cid)
        if campo is None:
            continue
        if campo_con_trabajo(campo):
            avisos.append(f"{cid}: la analista ya cargó el dato a mano — manda lo suyo, la planilla no lo pisa")
        else:
            campos.pop(cid)
    if ficha_evaluada(ficha) and cubre(ficha):
        avisos.append(f"la ficha ya estaba evaluada: para que {', '.join(sorted(cubre(ficha)))} usen la planilla "
                      f"hay que volver a evaluarlos")
    return "escribe", avisos


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paquete")
    ap.add_argument("planilla", nargs="?",
                    help="la planilla de SIGB (o el .docx de antes). Si no se pasa, se busca en el "
                         "paquete por CONTENIDO")
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--forzar", action="store_true",
                    help="reescribe `documentos.sigb` aunque la ficha ya esté evaluada con otro")
    args = ap.parse_args(argv)
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8")

    raiz = pathlib.Path(args.paquete).resolve()
    db = raiz / "db"
    if not raiz.is_dir():
        print(f"No existe {raiz}", file=sys.stderr)
        return 1
    sigb = cargar_herramienta("parsear-sigb")
    if args.planilla:
        fuente = pathlib.Path(args.planilla).resolve()
        if not sigb.es_sigb(fuente):
            print(f"{fuente.name} no parece la planilla de SIGB.", file=sys.stderr)
            return 1
        avisos_fuente: list[str] = []
    else:
        fuente, avisos_fuente = sigb.elegir(sigb.buscar(raiz))
        if fuente is None and avisos_fuente:
            print(avisos_fuente[0], file=sys.stderr)
            return 1
        if fuente is None:
            print("No hay planilla de SIGB en el paquete: C11, C19, S03 y S30 siguen pidiéndole el dato a "
                  "la analista, como hasta ahora. La plantilla está en plantillas/Planilla Sigb.xlsx.")
            return 0
    try:
        salida = sigb.parsear(fuente)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1

    archivo = _corto(fuente, raiz)
    print(f"{raiz.name}" + ("" if args.aplicar else "   (simulación: pasá --aplicar)"))
    print(f"  planilla de SIGB: {archivo}")
    avisos = list(avisos_fuente)
    if salida.get("cooperativa") and not sigb.misma_cooperativa(salida["cooperativa"], raiz.name):
        avisos.append(f"la planilla dice «{salida['cooperativa']}» y la carpeta es «{raiz.name}»: ¿es la "
                      f"planilla de este paquete?")
    try:
        ident = json.loads((db / "paquete.json").read_text(encoding="utf-8")).get("identificacion") or {}
    except (OSError, ValueError):
        ident = {}
    for clave, opcion in (("fecha_solicitud", "--fecha-solicitud"), ("mes_carga", "--mes-carga"),
                          ("regimen", "--regimen")):
        if salida.get(clave) and ident.get(clave) and salida[clave] != ident[clave]:
            avisos.append(f"{clave}: la planilla dice {salida[clave]} y paquete.json {ident[clave]}. Los "
                          f"controles leen el de paquete.json; si vale la planilla, preparar-paquete.py "
                          f"{opcion} {salida[clave]} --propagar --aplicar")
    no_entendido = salida.get("sin_reconocer") or []
    nota = None
    if no_entendido:
        avisos.append(f"{len(no_entendido)} renglón(es) de la planilla no se entendieron y no se cargan: "
                      + " · ".join(no_entendido[:4]) + (" …" if len(no_entendido) > 4 else ""))
        nota = (f"La planilla tiene {len(no_entendido)} renglón(es) que no se entendieron y no se cargaron: "
                + " · ".join(no_entendido[:6]) + (" …" if len(no_entendido) > 6 else ""))

    fichas_socio = {}
    for q in sorted(db.glob("socio-*.json")) if db.is_dir() else []:
        if m := re.match(r"socio-(\d+)\.json$", q.name):
            fichas_socio[int(m.group(1))] = q
    coop, por_socio, avisos_reparto = repartir(salida, sorted(fichas_socio))
    avisos += avisos_reparto
    plan: dict[str, dict] = {}
    if coop:
        plan["cooperativa.json"] = documento(coop, archivo, nota)
    for n, q in fichas_socio.items():
        if n in por_socio:
            plan[q.name] = documento({"socios": [por_socio[n]]}, archivo)
        else:
            avisos.append(f"{q.name}: la planilla no trae al socio {n} — sus controles de SIGB piden el dato a mano")
    sobran = sorted(set(por_socio) - set(fichas_socio))
    if sobran:
        print(f"  la planilla trae {len(sobran)} socio(s) sin ficha todavía: {' '.join(map(str, sobran))}")

    fus = cargar_herramienta("fusionar-extraido")
    sin_ficha, tocadas = [], 0
    for nombre, nuevo in sorted(plan.items()):
        ruta = db / nombre
        if not ruta.exists():
            sin_ficha.append(nombre)
            continue
        ficha = json.loads(ruta.read_text(encoding="utf-8"))
        que, avisos_ficha = cargar_en(ficha, nuevo, args.forzar)
        for a in avisos_ficha:
            print(f"  ! {nombre}: {a}")
        if que == "igual":
            print(f"  = {nombre}: ya tiene esta planilla")
            continue
        if que == "no_pisa":
            continue
        fus.poner_hash(ficha, raiz)
        fus.poner_version_actual(ficha)
        tocadas += 1
        campos = sorted(nuevo["versiones"][0]["datos"])
        print(f"  {'escribe' if args.aplicar else 'escribiría'} {nombre}: sigb[{', '.join(campos)}]")
        if args.aplicar:
            ficha["actualizado"] = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            _escribir(ruta, ficha)

    for a in avisos:
        print(f"  ! {a}")
    print(f"\n{tocadas} ficha(s) " + ("actualizadas" if args.aplicar else "a actualizar")
          + ("" if args.aplicar else "  (simulación: pasá --aplicar)"))
    if sin_ficha:
        print(f"\n  ⚠ {len(sin_ficha)} ficha(s) no existen todavía: {', '.join(sin_ficha)}. La planilla NO quedó")
        print("    cargada en ellas: hay que volver a correr esto DESPUÉS de fusionar-extraido.py.")
    print("Se carga el DATO, nunca el veredicto: C19 y S30 los resuelve preevaluar.py, C11 y S03 el evaluador.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
