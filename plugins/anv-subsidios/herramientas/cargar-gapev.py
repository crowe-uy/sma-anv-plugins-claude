#!/usr/bin/env python3
"""Carga en las fichas los datos de GAPEV que la analista ya trajo.

Corre ENTRE `normalizar-vocabulario.py` y `preevaluar.py`: preevaluar lee
`campos_analista` y, si el campo esta `cargado`, deja el control para el agente
en vez de mandarlo a `pendiente_dato`.

Carga SOLO hechos transcriptos de GAPEV, nunca un veredicto:

    C03  fecha   fin de actuacion de las autoridades
    C04  fecha   certificado de regularidad valido hasta
    C10  numero  total de socios de la cooperativa
    S05  numero  integrantes del padron social de ese socio

Los campos de si/no —C01 el correo, C05 las autoridades contra las firmas, S09
el titular, S10 el padron contra el nucleo— NO se cargan: son la comparacion
misma, y esa la hace la analista. Quedan en `pendiente_dato`, como corresponde.

Simula por defecto.
"""
import argparse, datetime, json, pathlib, re, sys


def iso(ddmmaaaa):
    """«12/01/27» o «12/01/2027» -> «2027-01-12». GAPEV imprime los dos."""
    d, m, a = ddmmaaaa.split("/")
    if len(a) == 2:
        a = ("20" if int(a) < 70 else "19") + a
    return f"{a}-{m}-{d}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paquete")
    ap.add_argument("gapev", help="el JSON que escribio parsear-gapev.py")
    ap.add_argument("--aplicar", action="store_true")
    args = ap.parse_args()

    raiz = pathlib.Path(args.paquete).resolve()
    db = raiz / "db"
    g = json.loads(pathlib.Path(args.gapev).read_text(encoding="utf-8"))
    cab, padron = g["cabezal"], g["padron"]
    sello = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def campo(valor, etiqueta):
        return {"etiqueta": etiqueta, "sistema": "GAPEV", "valor": valor,
                "cargado": True, "por": "GAPEV.pdf (impresion que trajo la analista)",
                "fecha": sello}

    plan = {}
    coop = {}
    if cab.get("fin_autoridades"):
        coop["C03"] = campo(iso(cab["fin_autoridades"]),
                            "Fecha de vencimiento del Certificado de Autoridades "
                            "seg\u00fan GAPEV")
    if cab.get("regularidad_valido_hasta"):
        coop["C04"] = campo(iso(cab["regularidad_valido_hasta"]),
                            "Fecha de vigencia del Certificado de Regularidad en "
                            "GAPEV (el F20 declara una fecha; el dato v\u00e1lido es "
                            "el de GAPEV)")
    if cab.get("total_socios"):
        coop["C10"] = campo(int(cab["total_socios"]),
                            "Cantidad de socios de la cooperativa seg\u00fan GAPEV")
    if coop:
        plan["cooperativa.json"] = coop

    for f in sorted(db.glob("socio-*.json")):
        n = re.match(r"socio-(\d+)\.json$", f.name).group(1)
        nuc = padron.get(str(int(n)))
        if nuc is None:
            print(f"  ! {f.name}: el socio {int(n)} no est\u00e1 en el padr\u00f3n de GAPEV")
            continue
        plan[f.name] = {"S05": campo(
            len(nuc["integrantes"]),
            "Integrantes registrados en el padr\u00f3n social de GAPEV "
            "(es el mismo dato que pide S10)")}

    tocadas = 0
    for nombre, campos in sorted(plan.items()):
        ruta = db / nombre
        if not ruta.exists():
            print(f"  - {nombre}: todav\u00eda no existe, se saltea")
            continue
        ficha = json.loads(ruta.read_text(encoding="utf-8"))
        ca = ficha.setdefault("campos_analista", {})
        nuevos = []
        for cid, c in campos.items():
            if (ca.get(cid) or {}).get("cargado") and ca[cid].get("por", "").startswith("GAPEV") is False:
                print(f"  = {nombre} {cid}: ya lo carg\u00f3 alguien m\u00e1s, no se pisa")
                continue
            ca[cid] = c
            nuevos.append(f"{cid}={c['valor']}")
        if not nuevos:
            continue
        tocadas += 1
        print(f"  {'escribe' if args.aplicar else 'escribir\u00eda'} {nombre}: {' '.join(nuevos)}")
        if args.aplicar:
            ficha["actualizado"] = sello
            ruta.write_bytes(
                (json.dumps(ficha, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    print(f"\n{tocadas} ficha(s) {'actualizadas' if args.aplicar else 'a actualizar'}"
          f"{'' if args.aplicar else '  (simulaci\u00f3n: pas\u00e1 --aplicar)'}")
    print("NO se cargan C01, C05, C18, S09 ni S10: son veredictos, no datos. "
          "Quedan para la analista.")


if __name__ == "__main__":
    main()
