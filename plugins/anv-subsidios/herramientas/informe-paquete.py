#!/usr/bin/env python3
"""Arma el informe del paquete leyendo las fichas y los informes de los agentes.

Uso:  python informe-paquete.py "<paquete>"
      python informe-paquete.py "<paquete>" --salida informe.md

Hasta ahora el informe final al analista lo armaba el orquestador **de memoria**,
sobre decenas de informes de agente que había leído muchos turnos antes. Era la
pieza más frágil del proceso entero, y es justo la única que el analista recibe.

Lee de donde están los datos: **las fichas y el manifiesto**. No hay un canal
paralelo de informes en prosa, y es a propósito — todo lo que un agente
encuentra ya tiene dónde ir:

    lo que el analista tiene que mirar   el `hallazgo` del control
    una salvedad sobre un dato           la `nota` del dato
    por qué se eligió una lectura        el `corroborado` del dato
    un dato flojo y por qué              `confianza` + `motivo_baja`
    un archivo que nadie supo ubicar     `sin_clasificar[].motivo`

Un agente que además escriba un informe en prosa está duplicando eso donde más
cuesta: lo que devuelve queda en el contexto de quien lo lanzó para siempre.

No decide: ordena. Los veredictos salen de las fichas, que son la autoridad, y
se puede volver a generar cuando se quiera.
"""
import argparse
import collections
import json
import pathlib
import re
import sys

from comun import cargar_herramienta

RAIZ = pathlib.Path(__file__).resolve().parents[1]

# El estado importa por lo que le hace hacer al analista, no por su nombre.
PIDE_A_LA_COOPERATIVA = ("observado", "detenido")
LO_MIRA_EL_ANALISTA = ("revision_humana", "pendiente_dato")


def fichas_de(db: pathlib.Path):
    for f in sorted(db.glob("*.json")):
        if f.name in ("paquete.json", "manifiesto.json"):
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d.get("controles"), dict):
            yield f, d


def orden_unidad(nombre: str):
    """cooperativa primero, después los socios por número."""
    if nombre == "cooperativa":
        return (0, 0)
    m = re.search(r"(\d+)", nombre)
    return (1, int(m.group(1)) if m else 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("--salida", help="por defecto, a la pantalla")
    args = ap.parse_args()

    raiz = pathlib.Path(args.paquete).resolve()
    db = raiz / "db"
    if not db.is_dir():
        sys.exit(f"No hay db/ en {raiz}")

    paq = {}
    if (db / "paquete.json").exists():
        paq = json.loads((db / "paquete.json").read_text(encoding="utf-8"))
    ident = paq.get("identificacion") or {}
    inv = paq.get("inventario") or {}

    out = [f"# {raiz.name}", ""]
    fecha = ident.get("fecha_solicitud") or "—"
    supuesta = "" if ident.get("fecha_solicitud_confirmada") else "  **(supuesta)**"
    out += [f"- régimen: **{ident.get('regimen') or '—'}**",
            f"- fecha de solicitud: **{fecha}**{supuesta}",
            f"- mes de carga: {ident.get('mes_carga') or '—'}",
            f"- {inv.get('paginas', '—')} página(s), {len(inv.get('socios') or [])} socio(s)",
            ""]

    # --------------------------------------------------- lo que hay que pedir
    # De qué sistema es cada consulta lo dice el CATÁLOGO: el control de la
    # ficha no trae `sistema`, y buscándolo ahí esta sección no salía nunca.
    catalogo = cargar_herramienta("validar").CATALOGO
    observa, revisa, externos = [], [], collections.Counter()
    totales = collections.Counter()
    for f, d in fichas_de(db):
        unidad = f.stem
        for cid, c in sorted((d.get("controles") or {}).items()):
            est = c.get("estado")
            totales[est] += 1
            if est in PIDE_A_LA_COOPERATIVA:
                txt = ((c.get("observacion") or {}).get("texto")
                       or c.get("hallazgo") or "")
                observa.append((unidad, cid, " ".join(txt.split())))
            elif est in LO_MIRA_EL_ANALISTA:
                sistema = (catalogo.get(cid) or {}).get("sistema") or ""
                if est == "pendiente_dato" and sistema:
                    externos[sistema] += 1
                else:
                    revisa.append((unidad, cid,
                                   " ".join((c.get("hallazgo") or "").split()),
                                   c.get("confianza")))

    out += ["## Lo que hay que pedirle a la cooperativa", ""]
    if not observa:
        out += ["Nada: ningún control quedó observado.", ""]
    else:
        for unidad, cid, txt in sorted(observa, key=lambda x: (orden_unidad(x[0]), x[1])):
            out.append(f"- **{unidad} · {cid}** — {txt[:300]}")
        out.append("")

    # ------------------------------------------- lo que tiene que mirar él
    out += ["## Lo que tiene que mirar el analista", ""]
    bajos = [x for x in revisa if isinstance(x[3], (int, float)) and x[3] < 0.85]
    if bajos:
        out += ["**Por confianza baja — ahí hay que mirar la página:**", ""]
        for unidad, cid, txt, conf in sorted(bajos, key=lambda x: (orden_unidad(x[0]), x[1])):
            out.append(f"- **{unidad} · {cid}** (confianza {conf}) — {txt[:220]}")
        out.append("")
    otros = [x for x in revisa if x not in bajos]
    if otros:
        out += ["**Por criterio o por contradicción entre documentos:**", ""]
        for unidad, cid, txt, _ in sorted(otros, key=lambda x: (orden_unidad(x[0]), x[1])):
            out.append(f"- **{unidad} · {cid}** — {txt[:220]}")
        out.append("")
    if not revisa:
        out += ["Nada derivado a revisión humana.", ""]

    # ------------------------------------------------ las consultas externas
    if externos:
        total = sum(externos.values())
        out += [f"## Consultas a cargar: {total}", "",
                "Es el trabajo concreto que queda, y son muchas más de las que parecen.",
                ""]
        for sis, n in sorted(externos.items(), key=lambda x: -x[1]):
            out.append(f"- **{sis or 'otro'}**: {n}")
        out.append("")

    # ------------------------------------------------------ lo del inventario
    raro = []
    if inv.get("pdf_con_anotaciones"):
        n = len(inv["pdf_con_anotaciones"])
        raro.append(f"**{n} PDF con anotaciones** — texto o trazos dibujados encima "
                    f"del documento, que el render imprime como si fueran tinta. "
                    f"Es lo único del análisis que puede ser una adulteración, y la "
                    f"decisión es suya: " +
                    ", ".join(a["ruta"] for a in inv["pdf_con_anotaciones"][:4]))
    if inv.get("duplicados"):
        raro.append(f"{len(inv['duplicados'])} documento(s) repetido(s), mismo "
                    f"contenido en dos rutas")
    if inv.get("cooperativa_en_carpeta_de_socio"):
        raro.append(f"{len(inv['cooperativa_en_carpeta_de_socio'])} recaudo(s) de "
                    f"cooperativa dentro de la carpeta de un socio")
    man = db / "manifiesto.json"
    if man.exists():
        try:
            m = json.loads(man.read_text(encoding="utf-8"))
            sc = m.get("sin_clasificar") or []
            if sc:
                raro.append(f"{len(sc)} página(s) **sin clasificar**: documentos que "
                            f"el catálogo no declara. Nadie debe forzarlos a una "
                            f"clave que no les corresponde.")
                # El `motivo` es lo UNICO que describe que son: el manifiesto
                # guarda la ruta, y la ruta no dice nada.
                for x in sc[:12]:
                    ruta = x.get("ruta", "?") if isinstance(x, dict) else str(x)
                    mot = (x.get("motivo") or "").strip() if isinstance(x, dict) else ""
                    raro.append(f"    `{ruta}` — {mot or 'sin motivo anotado'}")
                if len(sc) > 12:
                    raro.append(f"    … y {len(sc) - 12} más, en db/manifiesto.json")
        except (OSError, ValueError):
            pass
    if raro:
        out += ["## Lo raro del paquete", ""] + [f"- {x}" for x in raro] + [""]

    out += ["## Cómo quedaron los controles", "",
            "  ".join(f"**{k}** {v}" for k, v in sorted(totales.items(),
                                                        key=lambda x: -x[1])), ""]

    texto = "\n".join(out)
    if args.salida:
        pathlib.Path(args.salida).write_text(texto, encoding="utf-8")
        print(f"escrito {args.salida}  ({len(texto)} bytes)")
    else:
        print(texto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
