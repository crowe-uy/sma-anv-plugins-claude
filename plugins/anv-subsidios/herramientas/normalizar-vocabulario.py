#!/usr/bin/env python3
"""Lleva los valores de las fichas al vocabulario que declara el diccionario.

Uso:  python analisis/normalizar-vocabulario.py "casos"
      python analisis/normalizar-vocabulario.py "casos" --aplicar
      python analisis/normalizar-vocabulario.py "<un paquete>" --aplicar

Un evaluador determinista sigue las `entradas` de un control hasta un valor
concreto. Si el mismo concepto se escribe de varias formas, el control falla en
silencio o deriva a revisión humana sin motivo. Medido sobre las 47 fichas:

  servicio   12 grafías. **Tres fichas escriben `ute`/`ose` en minúscula y no
             tienen ninguna fila `UTE`/`OSE`**: presentaron las 6 facturas y S28
             las observaría por faltar los dos servicios obligatorios.
  rol        «socio titular» de 4 formas en 41 fichas; sólo 8 usan
             `socio_titular`. S09 diría «no firmó el titular» en 33.
  regimen    `Propietario` y `Usuario` sueltos. Gatea C16-C19 enteros.
  ci         8 filas sin formato en una ficha, que no cruza en S13 ni S16.

**Las rutas son completas, nunca el nombre de columna suelto.** `cargo` son dos
conceptos distintos: en `f20.firmas_autoridades` es presidente/secretario y se
enumera; en `recibos.actividad` son 31 cargos laborales (`Cajera`, `CHOFER A3`,
`Peón Gral. Cocina`) y es texto libre. Normalizar por nombre lo destruiría.

Las columnas a normalizar **no se listan acá**: salen de las que declaran
`valores` en el diccionario. Declarar una columna nueva la incorpora sola.

Simula por defecto.
"""
import argparse
import collections
import json
import pathlib
import re
import sys

import yaml

RAIZ = pathlib.Path(__file__).resolve().parents[1]
CI_OK = re.compile(r"^\d\.\d{3}\.\d{3}-\d$")

# Variante -> canónico, por vocabulario. Se aplica a toda columna cuyo `valores`
# declarado sea ese conjunto. No es una regla de minúsculas: `Secretaria` ->
# `secretario` es una decisión —se pierde el género y no importa, porque la
# persona está en `nombre`— y conviene que esté escrita como tal.
VARIANTES = {
    ("ute", "ose", "telefonia", "otro"): {
        "UTE": "ute", "ute": "ute",
        "OSE": "ose", "ose": "ose",
        "ANTEL": "telefonia", "ANTEL fijo": "telefonia",
        "ANTEL móvil": "telefonia", "ANTEL movil": "telefonia",
        "ANTEL recarga móvil": "telefonia",
        "telefonía móvil": "telefonia", "Telefonía móvil - Tigo": "telefonia",
        "DIRECTV": "otro",
    },
    ("presidente", "vicepresidente", "secretario", "tesorero",
     "integrante", "socio_titular", "socio"): {
        "Presidente": "presidente", "presidente": "presidente",
        "Vicepresidente": "vicepresidente",
        "Secretario": "secretario", "secretario": "secretario",
        "Secretaria": "secretario", "secretaria": "secretario",
        "Tesorero": "tesorero", "tesorero": "tesorero",
        "Integrante": "integrante", "integrante": "integrante",
        "socio titular": "socio_titular", "Socio titular": "socio_titular",
        "socio_titular": "socio_titular", "titular": "socio_titular",
        "socio": "socio",
    },
    ("usuarios", "propietarios"): {
        "usuarios": "usuarios", "Usuario": "usuarios", "Usuarios": "usuarios",
        "propietarios": "propietarios", "Propietario": "propietarios",
        "Propietarios": "propietarios",
    },
    # Condición de actividad del F21. Un oficio escrito en la casilla de
    # condición —`changador`, `renta accidente`— no se pierde al canonizar: la
    # palabra sigue en `categoria` y en `concepto` de la misma fila. Lo que se
    # gana es que un evaluador pueda preguntar «¿necesita HLN o Negativo?» y
    # obtener una respuesta.
    ("activo", "desocupado", "estudiante", "jubilado", "pensionista", "pasivo",
     "seguro_paro", "ama_de_casa", "menor", "otro"): {
        "Activo": "activo", "ACTIVO": "activo", "activo": "activo",
        "OCUPADO": "activo", "empleado": "activo", "Empleado": "activo",
        "empleada": "activo", "EMPLEADO PÚBLICO": "activo",
        "changador": "activo",
        "Desocupado": "desocupado", "DESOCUPADO": "desocupado",
        "Desocupada": "desocupado", "DESOCUPADA": "desocupado",
        "desocupada": "desocupado",
        "Estudiante": "estudiante", "estudiante": "estudiante",
        "ESTUDIANTE": "estudiante",
        "Jubilada": "jubilado", "Jubilado": "jubilado",
        "Pensionista": "pensionista",
        # `pasivo` es el paraguas del BPS sobre jubilados y pensionistas. No se
        # refina a ninguno de los dos: de una palabra no sale cuál es, y S19
        # pide lo mismo para ambos.
        "pasivo": "pasivo",
        "Seguro de Paro": "seguro_paro", "Seguro de desempleo": "seguro_paro",
        "ama de casa": "ama_de_casa", "Ama de casa": "ama_de_casa",
        "1ª infancia": "menor",
        "renta accidente": "otro",
        # `Asignación` NO está acá a propósito: no es una condición de actividad
        # sino un concepto de ingreso, puesto en la columna equivocada. Sale en
        # `sin_mapear` para que se arregle moviéndolo, no tapándolo con `otro`.
    },
    ("mensual", "quincenal", "semanal", "bimensual", "jornal", "otro"): {
        "Mensual": "mensual", "mensual": "mensual", "MENSUAL": "mensual",
        "30 días": "mensual",
        "15 días": "quincenal", "quincenal": "quincenal",
        "Semanal": "semanal", "semanal": "semanal",
        "Bimensual": "bimensual", "bimensual": "bimensual",
        "JORNAL": "jornal", "Jornal": "jornal", "jornal": "jornal",
        "Diario": "jornal", "diario": "jornal", "jornalero": "jornal",
    },
    ("pesos", "dolares", "unidades_indexadas", "otro"): {
        "pesos uruguayos": "pesos", "Pesos uruguayos": "pesos",
        "Pesos Uruguayos": "pesos", "PESOS URUGUAYOS": "pesos",
        "peso uruguayo": "pesos", "Peso uruguayo": "pesos",
        "uruguayos": "pesos", "Pesos": "pesos", "pesos": "pesos", "$": "pesos",
    },
    # El tipo de comprobante. Separar el recibo del empleador del comprobante de
    # pago del BPS NO es cosmetica: S23 cuenta 3 o 6 comprobantes que pueden
    # venir mezclados de los dos emisores, y S31 exige que para el seguro por
    # desempleo sea la Liquidacion Presuntiva y no el comprobante de pago. El
    # corpus traia 12 grafias para tres cosas, «Detalle del Recibo» entre ellas
    # escrito de cuatro formas, con dos guiones, con parentesis y con raya.
    ("recibo_sueldo", "comprobante_bps", "liquidacion_presuntiva", "otro"): {
        "Recibo de sueldo": "recibo_sueldo", "recibo de sueldo": "recibo_sueldo",
        "Recibo de Sueldo": "recibo_sueldo", "recibo_sueldo": "recibo_sueldo",
        "Recibo de sueldo (electrónico, no requiere firma)": "recibo_sueldo",
        "Liquidación de sueldo": "recibo_sueldo",
        "liquidación de sueldo": "recibo_sueldo",
        "Liquidacion de sueldo": "recibo_sueldo",
        "comprobante_bps": "comprobante_bps",
        "Detalle del Recibo — Sistema de Pagos": "comprobante_bps",
        "Detalle del Recibo -- Sistema de Pagos": "comprobante_bps",
        "Detalle del Recibo - Sistema de Pagos": "comprobante_bps",
        "Detalle del Recibo (Sistema de Pagos)": "comprobante_bps",
        "Detalle del Recibo (Sistema de Pagos BPS)": "comprobante_bps",
        "Detalle del Recibo (Subsidio por Desempleo Legal) - Sistema de Pagos BPS": "comprobante_bps",
        "Detalle del Recibo - Asignacion Familiar": "comprobante_bps",
        "Detalle del Recibo - Asignación Familiar": "comprobante_bps",
        "Detalle del Recibo (AFAM) - Sistema de Pagos BPS": "comprobante_bps",
        "Detalle del Recibo": "comprobante_bps",
        "Detalle del Recibo (Pension)": "comprobante_bps",
        "Detalle del Recibo (Pensión)": "comprobante_bps",
        "Detalle del Recibo (Asignaciones Familiares)": "comprobante_bps",
        # Es un recibo de sueldo en su forma; que sea preliminar o no esté
        # firmado lo juzga S24 con `firmado`, no el tipo.
        "Recibo preliminar de sueldo (a solos efectos de revisión por el trabajador)": "recibo_sueldo",
        # Un alquiler cobrado no es un comprobante de ingreso de trabajo. Va a
        # `otro` para que no cuente como uno de los 3 o 6 de S23.
        "Recibo privado manuscrito de alquiler": "otro",
        "liquidacion_presuntiva": "liquidacion_presuntiva",
        # El titulo REAL del papel que emite BPS. La Liquidacion Presuntiva es
        # una seccion adentro, asi que por el titulo no se la reconoce. Visto
        # en el socio 95 de P6, clasificado como un recibo mas.
        "Detalle de alta de subsidio por desempleo": "liquidacion_presuntiva",
        "Detalle de alta de subsidio por desempleo - BPS": "liquidacion_presuntiva",
        "Liquidación Presuntiva": "liquidacion_presuntiva",
        "Liquidacion Presuntiva": "liquidacion_presuntiva",
        "Liquidación Presuntiva BPS": "liquidacion_presuntiva",
    },
}


def variantes_de_clase_de_partida() -> None:
    """Suma a VARIANTES el vocabulario de `recibos.partidas.clase`.

    Sale del diccionario, no se copia acá: el vocabulario tiene 30 valores y
    una copia se desactualiza en silencio. Se aceptan las formas que un lector
    escribe cuando se olvida del snake_case: `Horas extras`, `HORAS EXTRAS`.
    """
    d = yaml.safe_load((RAIZ / "catalogo/documentos.yml").read_text(encoding="utf-8"))
    spec = d["documentos"]["recibos"]["campos"]["partidas"]["columnas"]["clase"]
    mapa = {}
    for c in spec["valores"]:
        flojo = c.replace("_", " ")
        mapa.update({c: c, flojo: c, flojo.capitalize(): c, flojo.upper(): c})
    VARIANTES[tuple(spec["valores"])] = mapa


variantes_de_clase_de_partida()


def columnas_con_valores():
    """{(documento, campo, columna): (canon, {variante: canónico})} del diccionario.

    Devuelve el canon además del mapa de variantes porque sin él un valor que YA
    es correcto —`telefonia`, `otro`, `vicepresidente`— se reporta como «no está
    en la tabla». Eran 197 líneas de ruido tapando el único hallazgo de verdad.
    """
    d = yaml.safe_load((RAIZ / "catalogo/documentos.yml").read_text(encoding="utf-8"))
    out = {}
    for doc, dv in (d.get("documentos") or {}).items():
        for campo, cv in (dv.get("campos") or {}).items():
            for col, spec in ((cv or {}).get("columnas") or {}).items():
                vals = (spec or {}).get("valores")
                if not vals:
                    continue
                mapa = VARIANTES.get(tuple(vals))
                if mapa:
                    out[(doc, campo, col)] = (set(vals), mapa)
    return out


def filas_de(ficha):
    """(ruta, fila) de cada fila-dict de la ficha, para poder tocarla."""
    for doc, d in (ficha.get("documentos") or {}).items():
        for v in d.get("versiones", []):
            for campo, dato in (v.get("datos") or {}).items():
                if not isinstance(dato, dict):
                    continue
                val = dato.get("valor")
                filas = val if isinstance(val, list) else ([val] if isinstance(val, dict) else [])
                for fila in filas:
                    if isinstance(fila, dict):
                        yield (doc, campo), fila


# El dígito verificador de la cédula uruguaya sale de los otros siete con estos
# pesos. Una cédula con el verificador mal CUMPLE el formato y no existe:
# `9.876.543-1` pasó el regex durante toda una corrida. S13 y S16 cruzan por
# cédula, así que una mal verificada no cruza con nadie y el control concluye
# que falta una persona que sí está.
PESOS_CI = (2, 9, 8, 7, 6, 3, 4)


def verificador(digitos):
    # Las viejas traen seis digitos: se rellenan con un cero a la IZQUIERDA,
    # que no es lo mismo que usar los primeros seis pesos.
    siete = str(digitos).zfill(7)
    return str((10 - sum(int(d) * p for d, p in zip(siete, PESOS_CI)) % 10) % 10)


def ci_valida(ci):
    """Formato Y verificador. Las dos cosas, que es lo que hace a una cédula."""
    if not isinstance(ci, str) or not CI_OK.match(ci):
        return False
    d = re.sub(r"\D", "", ci)
    return verificador(d[:7]) == d[7]


def canonicas_de(fichas):
    """Las cédulas VÁLIDAS del paquete, por sus dígitos.

    Del paquete y no de la ficha: la columna de cédulas del Acta está en
    `cooperativa.json` y las correctas viven en los `socio-NN.json`. Medido, de
    las 10 cédulas con verificador inválido del corpus, 8 están en esa columna.
    """
    out = {}
    for ficha in fichas:
        for (doc, campo), fila in filas_de(ficha):
            ci = fila.get("ci")
            if ci_valida(ci):
                out[re.sub(r"\D", "", ci)] = ci
    return out


def reparar_ci(roto, canonicas):
    """La cédula válida que le corresponde a `roto`, si hay exactamente una.

    Dos casos distintos, y ninguno adivina:

    - **Mal formada** (`9876`, `98765438`): se busca la canónica de la que sus
      dígitos son prefijo. `9876` -> `9.876.543-8` es correcto porque es prefijo
      de una sola cédula del paquete.
    - **Bien formada pero imposible** (`9.876.543-1`): se buscan los SIETE
      primeros dígitos, porque lo que está mal es justamente el octavo.

    Si hay cero candidatas o más de una, se reporta y no se toca. El verificador
    dice que la lectura falló, no cuál era: puede estar mal el octavo dígito o
    pueden estarlo los otros siete, y eso lo resuelve quien mira la página.
    """
    d = re.sub(r"\D", "", roto)
    if not d:
        return None, "sin dígitos"
    if CI_OK.match(roto):
        cand = [c for dig, c in canonicas.items() if dig[:7] == d[:7]]
        motivo = f"verificador inválido, debería ser -{verificador(d[:7])}"
    else:
        cand = [c for dig, c in canonicas.items() if dig.startswith(d)]
        motivo = "mal formada"
    if len(cand) == 1:
        return cand[0], None
    return None, f"{motivo}; {len(cand)} candidatas en el paquete"


def medir(fichas, mapa=None):
    """Los defectos, para poder decir antes y después.

    El primero es genérico y se agranda solo: cuenta las filas cuyo valor no está
    en el `valores` declarado, sobre TODA columna que lo declare. Los otros
    cuatro son específicos y están porque cada uno cuesta una observación falsa.
    """
    fuera_del_canon = 0
    for ficha in fichas:
        for (doc, campo), fila in filas_de(ficha):
            for col, v in fila.items():
                decl = (mapa or {}).get((doc, campo, col))
                if decl and isinstance(v, str) and v not in decl[0]:
                    fuera_del_canon += 1
    sin_servicio = 0
    con_socio_titular = 0
    fuera_regimen = 0
    ci_mal = 0
    socio = 0
    for ficha in fichas:
        servicios = set()
        tiene_rol = False
        for (doc, campo), fila in filas_de(ficha):
            # Comparación EXACTA, no en minúsculas: el defecto es justamente
            # que `UTE` no es `ute` para un evaluador determinista. Medirlo
            # insensible a mayúsculas daba 0 antes y 0 después, y escondía el
            # problema que esto viene a arreglar.
            s = fila.get("servicio")
            if isinstance(s, str):
                servicios.add(s)
            r = fila.get("rol")
            if doc == "f21" and campo == "firmas" and r == "socio_titular":
                tiene_rol = True
            rg = fila.get("regimen")
            if isinstance(rg, str) and rg not in ("usuarios", "propietarios"):
                fuera_regimen += 1
            ci = fila.get("ci")
            if isinstance(ci, str) and not ci_valida(ci):
                ci_mal += 1
        if servicios and not ({"ute", "ose"} & servicios):
            sin_servicio += 1
        if ficha.get("tipo") == "socio":
            socio += 1
            con_socio_titular += tiene_rol
    return {"filas fuera de un canon declarado": fuera_del_canon,
            "fichas sin ute/ose": sin_servicio,
            f"fichas con socio_titular (de {socio})": con_socio_titular,
            "filas de regimen fuera del canon": fuera_regimen,
            "cédulas inválidas (formato o verificador)": ci_mal}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ruta", help="casos/, o un paquete")
    ap.add_argument("--aplicar", action="store_true")
    args = ap.parse_args()

    base = pathlib.Path(args.ruta)
    if not base.is_absolute():
        base = (RAIZ / base).resolve()
    archivos = [f for f in sorted(base.rglob("db/*.json"))
                if f.name not in ("paquete.json", "manifiesto.json")]
    if not archivos:
        sys.exit(f"No encontré fichas bajo {base}")

    mapa = columnas_con_valores()
    print(f"{len(archivos)} ficha(s) · {len(mapa)} columna(s) con vocabulario declarado"
          + ("" if args.aplicar else "   (simulación: pasá --aplicar)"))

    cargadas = [(f, json.loads(f.read_text(encoding="utf-8"))) for f in archivos]
    antes = medir([j for _, j in cargadas], mapa)

    # Las cédulas canónicas se juntan POR PAQUETE: la columna manuscrita del
    # Acta vive en `cooperativa.json` y las cédulas correctas, en los
    # `socio-NN.json` de al lado. Agrupar por `db/` es agrupar por paquete.
    por_paquete = collections.defaultdict(list)
    for f, ficha in cargadas:
        por_paquete[f.parent].append(ficha)
    canonicas_paq = {d: canonicas_de(js) for d, js in por_paquete.items()}

    cambios = collections.Counter()
    sin_mapear = collections.Counter()
    sin_reparar = []
    tocadas = 0

    for f, ficha in cargadas:
        n = 0
        for (doc, campo), fila in filas_de(ficha):
            for col, viejo in list(fila.items()):
                decl = mapa.get((doc, campo, col))
                if not decl or not isinstance(viejo, str):
                    continue
                canon, mv = decl
                nuevo = mv.get(viejo)
                if nuevo is None:
                    # Ya estar en el canon no es «sin mapear»: es estar bien.
                    if viejo not in canon:
                        sin_mapear[f"{doc}.{campo}.{col} = {viejo!r}"] += 1
                elif nuevo != viejo:
                    fila[col] = nuevo
                    cambios[f"{doc}.{campo}.{col}: {viejo!r} -> {nuevo!r}"] += 1
                    n += 1
        canonicas = canonicas_paq[f.parent]
        for (doc, campo), fila in filas_de(ficha):
            ci = fila.get("ci")
            if not isinstance(ci, str) or ci_valida(ci):
                continue
            rep, motivo = reparar_ci(ci, canonicas)
            if rep:
                fila["ci"] = rep
                cambios[f"{doc}.{campo}.ci: {ci!r} -> {rep!r}"] += 1
                n += 1
            else:
                sin_reparar.append(f"{f.stem}: {doc}.{campo}.ci = {ci!r} ({motivo})")
        if n:
            tocadas += 1
            if args.aplicar:
                f.write_bytes((json.dumps(ficha, ensure_ascii=False, indent=2) + "\n")
                              .encode("utf-8"))

    print(f"\n  {sum(cambios.values())} cambio(s) en {tocadas} ficha(s):")
    for k, v in cambios.most_common():
        print(f"      {v:>4}  {k}")
    if sin_mapear:
        print("\n  valores que NO están en la tabla de variantes "
              "—hay que decidirlos a mano—:")
        for k, v in sin_mapear.most_common(10):
            print(f"      {v:>4}  {k}")
    if sin_reparar:
        print()
        print(f"  {len(sin_reparar)} cédula(s) que no se pudieron reparar sin adivinar —hay que mirar la página—:")
        for x in sin_reparar:
            print(f"      {x}")

    despues = medir([j for _, j in cargadas], mapa)
    print(f"\n  {'defecto':<44}{'antes':>7}{'después':>9}")
    for k in antes:
        print(f"      {k:<42}{antes[k]:>7}{despues[k]:>9}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
