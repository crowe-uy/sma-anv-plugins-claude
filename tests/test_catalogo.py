"""El catálogo se puede leer y tiene lo que la documentación dice que tiene."""

from __future__ import annotations

import copy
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
    # 27 desde que `sigb` es un documento (09/12/2026). 31 desde que se
    # declararon los cuatro que subsanan C06/C09/C11, S19, S25 y S29. 30 desde el
    # 11/12/2026: el Acta que refrenda es una versión nueva de `acta_asamblea` y
    # `acta_refrendo` se fue.
    # 29 desde que salió la «DJ por Pensión Alimenticia», que no existe (11/12/2026).
    assert len(documentos) == 29
    assert "acta_refrendo" not in documentos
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


def test_los_documentos_que_subsanan_remedian_su_control(plugin) -> None:
    """Los documentos de remedio que el catálogo nombraba en prosa."""
    controles = {c["id"]: c for c in _cargar(plugin, "controles.yml")["controles"]}
    remedios = {
        # 11/12/2026: el Negativo de Actividad subsana la Historia Laboral.
        "S16": "bps_negativo",
        "S19": "constancia_egreso",
        "S25": "constancia_sueldo",
        "S29": "comprobante_titularidad_servicio",
    }
    assert {cid: controles[cid].get("remedia_con") for cid in remedios} == remedios
    # 11/12/2026: lo que remedia el Acta es otra Acta, y es una versión nueva de
    # `acta_asamblea`: C06, C09 y C11 ya no tienen documento aparte.
    assert {cid for cid, c in controles.items() if c.get("remedia_con") == "acta_refrendo"} == set()
    assert all("remedia_con" not in controles[c] for c in ("C06", "C09", "C11"))


def test_el_acta_que_refrenda_es_una_version_de_acta_asamblea(plugin) -> None:
    """Se descarta la anterior y a la nueva se le aplican los controles del Acta."""
    documentos = _cargar(plugin, "documentos.yml")["documentos"]
    acta = documentos["acta_asamblea"]
    assert acta["versionable"] is True
    assert "11/12/2026" in acta["nota"] and "versión nueva" in acta["nota"]
    controles = {c["id"]: c for c in _cargar(plugin, "controles.yml")["controles"]}
    delActa = {cid for cid, c in controles.items() if c["documento"] == "acta_asamblea"}
    assert {"C06", "C07", "C08", "C09", "C11"} <= delActa


def test_el_negativo_subsana_la_historia_laboral(plugin) -> None:
    documentos = _cargar(plugin, "documentos.yml")["documentos"]
    assert documentos["bps_negativo"]["subsana"] == "bps_hln"
    exig = _cargar(plugin, "documentos.yml")["exigibilidad"]
    piso = exig["situaciones"]["mayor_18"]["exige"]
    # La Historia Laboral se pide siempre; el Negativo ya no es un «uno de».
    assert piso == [{"documento": "bps_hln", "cantidad": 1, "lo_observa": "S16", "se_subsana_con": ["bps_negativo"]}]
    assert exig["situaciones"]["sin_actividad"]["exige"][0]["se_subsana_con"] == ["bps_negativo"]


# --- requiere y cede_a ---------------------------------------------------------


def _con_paginas(documentos: dict, clave: str) -> bool:
    return clave in documentos and not documentos[clave].get("sin_paginas")


def test_todo_control_declara_requiere_con_documentos_que_llegan(plugin) -> None:
    controles = _cargar(plugin, "controles.yml")["controles"]
    documentos = _cargar(plugin, "documentos.yml")["documentos"]
    sin_requiere = [c["id"] for c in controles if not isinstance(c.get("requiere"), list)]
    assert not sin_requiere
    rotos = {c["id"]: d for c in controles for d in c["requiere"] if not _con_paginas(documentos, d)}
    assert not rotos, rotos


def test_requiere_no_nombra_lo_que_el_control_observa(plugin) -> None:
    """La distinción del encabezado de controles.yml, con sus dos ejemplos."""
    controles = {c["id"]: c for c in _cargar(plugin, "controles.yml")["controles"]}
    assert "cedulas" not in controles["S13"]["requiere"]
    assert "f21" in controles["S13"]["requiere"]
    assert set(controles["S21"]["requiere"]) == {"bps_hln", "recibos"}


def test_cede_a_nombra_otro_control_y_dice_la_falta(plugin) -> None:
    controles = {c["id"]: c for c in _cargar(plugin, "controles.yml")["controles"]}
    rotos = {
        cid: c
        for cid, cat in controles.items()
        for c in cat.get("cede_a") or []
        if c.get("control") not in controles or c["control"] == cid or not str(c.get("falta") or "").strip()
    }
    assert not rotos, rotos


def _ciclo(grafo: dict[str, set[str]]) -> list[str] | None:
    hechos: set[str] = set()

    def visitar(nodo: str, camino: list[str]) -> list[str] | None:
        for otro in sorted(grafo.get(nodo, ())):
            if otro in camino:
                return camino[camino.index(otro) :] + [otro]
            if otro not in hechos and (hallado := visitar(otro, camino + [otro])):
                return hallado
        hechos.add(nodo)
        return None

    for nodo in sorted(grafo):
        if nodo not in hechos and (hallado := visitar(nodo, [nodo])):
            return hallado
    return None


def test_cede_a_no_tiene_ciclos(plugin) -> None:
    controles = _cargar(plugin, "controles.yml")["controles"]
    grafo = {c["id"]: {x["control"] for x in c.get("cede_a") or []} for c in controles}
    assert _ciclo(grafo) is None


def test_cada_falta_que_veian_dos_controles_tiene_un_dueno(plugin) -> None:
    """Las faltas que observaban dos controles a la vez, y a quién se le cedió cada una."""
    controles = _cargar(plugin, "controles.yml")["controles"]
    cedidas = {(c["id"], x["control"]) for c in controles for x in c.get("cede_a") or []}
    esperadas = {
        ("S02", "S24"),  # tickets de Abitab y capturas de transferencia
        ("S02", "S15"),  # el reverso de la cédula sin chip
        ("S13", "S02"),  # la cédula ilegible o recortada
        ("S13", "S15"),
        ("S05", "S10"),  # el núcleo contra el padrón
        ("S12", "S11"),  # quitar un integrante en el reenvío
        ("S18", "S20"),  # actividad del Negativo que el F21 no declara
        ("S23", "S22"),  # comprobantes que cubre el Certificado, que observa S22
        ("S27", "S22"),  # la DJ de informales que no corresponde: va el Certificado
        ("S23", "S27"),  # comprobantes que cubre la DJ
        ("S23", "S31"),  # comprobantes que sustituye la Presuntiva
        ("S23", "S16"),  # sin Historia Laboral no se decide 3 o 6: lo observa S16
    }
    assert cedidas == esperadas


def test_lo_que_respondio_la_analista_el_11_de_diciembre(plugin) -> None:
    """Las siete respuestas que cerraron celdas `a_validar` de exigibilidad."""
    controles = {c["id"]: c for c in _cargar(plugin, "controles.yml")["controles"]}
    exig = _cargar(plugin, "documentos.yml")["exigibilidad"]
    sit = exig["situaciones"]
    # No queda ninguna celda en duda.
    assert "a_validar" not in str(exig)
    # 1 · el F21 que no llegó lo observa S04, que por eso no puede requerirlo.
    f21 = next(e for e in exig["hogar"] if e["documento"] == "f21")
    assert f21["lo_observa"] == "S04" and controles["S04"]["requiere"] == []
    assert controles["S04"]["observacion"].lstrip().startswith("[No se presentó el Formulario F21 del socio [N]")
    # 3 · el vínculo abierto cuenta dentro del último año, y sólo si el F21 no lo declara.
    senal = next(s for s in sit["consulta_actividad"]["se_reconoce_por"] if s["campo"] == "bps_hln.vinculos.sin_egreso")
    assert senal["ventana"] == "hln" and "estado" not in senal and "F21 no declara" in senal["condicion"]
    # 4 · lo que muestran los recibos no alcanza para decidir 3 o 6.
    assert all(s["campo"] != "recibos.actividad.variable" for s in sit["ingreso_variable"]["se_reconoce_por"])
    # 5 · el vínculo 13 es variable.
    trece = next(s for s in sit["ingreso_variable"]["se_reconoce_por"] if s.get("valores") == [13])
    assert "estado" not in trece
    # 6 · la pensión alimenticia se comprueba con la DJ de Ingresos Informales.
    pension = sit["pension_alimenticia"]
    assert pension["estado"] == "validado"
    assert [e["documento"] for e in pension["exige"]] == ["declaracion_informales"]
    assert "declaracion_pension_alimenticia" not in _cargar(plugin, "documentos.yml")["documentos"]
    # La Historia Laboral del dependiente ya no es una pregunta.
    assert next(e for e in sit["dependiente_fijo"]["exige"] if e["documento"] == "bps_hln")["lo_observa"] == "S16"


def test_lo_que_respondio_la_analista(plugin) -> None:
    """Las respuestas del 09/12/2026 que cambian datos, no sólo texto."""
    controles = {c["id"]: c for c in _cargar(plugin, "controles.yml")["controles"]}
    sigb = _cargar(plugin, "documentos.yml")["documentos"]["sigb"]["campos"]
    assert controles["S10"]["efecto"] == "observa"
    assert controles["S30"]["entradas"] == ["sigb.socios"]
    assert controles["S04"]["entradas"] == ["f21.encabezado.cooperativa", "f21.encabezado.numero_socio"]
    assert "sigb.socios" in controles["C11"]["entradas"] and "sigb.socios" in controles["S03"]["entradas"]
    # 11/12/2026: la planilla suma la fecha de la última modificación, que S03
    # necesita para contar los 3 meses.
    assert set(sigb["socios"]["columnas"]) == {"socio", "tipo", "fecha_ultima_modificacion", "al_dia"}
    assert "al_dia" not in sigb and "tipo_subsidio" not in sigb


# --- exigibilidad --------------------------------------------------------------
#
# Igual que el cruce de arriba: se resuelve contra el YAML, sin preguntarle al
# guardia. De `validar.py` se usa sólo `resolver_entrada`.


def _exigencias(exig: dict):
    """(dónde, exigencia) del hogar y de cada situación."""
    for i, e in enumerate(exig["hogar"]):
        yield f"hogar[{i}]", e
    for sid, s in exig["situaciones"].items():
        for i, e in enumerate(s["exige"]):
            yield f"{sid}.exige[{i}]", e


def _senales(exig: dict):
    """(dónde, señal) de todo lo que nombra un campo: lo que reconoce y lo que exceptúa."""
    for sid, s in exig["situaciones"].items():
        for i, x in enumerate(s["se_reconoce_por"]):
            yield f"{sid}.se_reconoce_por[{i}]", x
    for donde, e in _exigencias(exig):
        for clave in ("presentado_si", "no_lo_sustituye", "salvo"):
            for i, x in enumerate(e.get(clave) or []):
                yield f"{donde}.{clave}[{i}]", x


def _columna(val: ModuleType, docs: dict, campo: str) -> dict | None:
    clase, doc, resto = val.resolver_entrada(campo)
    if clase in (None, "paquete", "estructura"):
        return None
    raiz, _, col = resto.partition(".")
    decl = docs["documentos"][doc]["campos"].get(raiz) or {}
    if col:
        return (decl.get("columnas") or {}).get(col)
    return decl if decl.get("forma") == "escalar" else None


_DEL_TIPO = {
    "numero": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "booleano": lambda v: isinstance(v, bool),
    "texto": lambda v: isinstance(v, str),
}


def _valores_rotos(val: ModuleType, docs: dict, campo: str, valores: list) -> list:
    spec = _columna(val, docs, campo)
    if spec is None:
        return ["no baja a una columna"]
    canon = spec.get("valores")
    return [v for v in valores if (v not in canon if canon else not _DEL_TIPO[spec.get("tipo", "texto")](v))]


def test_toda_senal_de_exigibilidad_resuelve_contra_el_diccionario(plugin, herramienta: Herramienta) -> None:
    val = herramienta("validar")
    docs = _cargar(plugin, "documentos.yml")
    exig = docs["exigibilidad"]
    rotas = {}
    for donde, s in _senales(exig):
        if motivo := _por_que_no_resuelve(val, docs, s["campo"]):
            rotas[donde] = motivo
        elif "valores" in s and (malos := _valores_rotos(val, docs, s["campo"], s["valores"])):
            rotas[donde] = f"{s['campo']} no admite {malos}"
        elif "valores" not in s and not s.get("condicion"):
            rotas[donde] = "no dice qué la dispara"
        elif s.get("ventana") and s["ventana"] not in exig["ventanas"]:
            rotas[donde] = f"ventana {s['ventana']}"
    assert not rotas, rotas


def test_todo_documento_de_exigibilidad_existe(plugin, herramienta: Herramienta) -> None:
    val = herramienta("validar")
    docs = _cargar(plugin, "documentos.yml")
    documentos, exig = docs["documentos"], docs["exigibilidad"]
    rotos = {}
    for donde, e in _exigencias(exig):
        nombrados = [e["documento"]] if "documento" in e else e["uno_de"]
        if malos := [d for d in nombrados if not _con_paginas(documentos, d)]:
            rotos[donde] = malos
        if "tipo_comprobante" in e and (malos := _valores_rotos(
                val, docs, "recibos.comprobante.tipo", e["tipo_comprobante"])):
            rotos[f"{donde} tipo_comprobante"] = malos
        if "servicio" in e and (malos := _valores_rotos(val, docs, "servicios.facturas.servicio", [e["servicio"]])):
            rotos[f"{donde} servicio"] = malos
        if e.get("ventana") and e["ventana"] not in exig["ventanas"]:
            rotos[f"{donde} ventana"] = e["ventana"]
    for sid, s in exig["situaciones"].items():
        deja = s.get("deja_de_pedirse")
        if isinstance(deja, list) and (malos := [d for d in deja if not _con_paginas(documentos, d)]):
            rotos[f"{sid} deja_de_pedirse"] = malos
    assert not rotos, rotos


def test_lo_observa_es_un_control_que_no_requiere_lo_que_observa(plugin) -> None:
    controles = {c["id"]: c for c in _cargar(plugin, "controles.yml")["controles"]}
    exig = _cargar(plugin, "documentos.yml")["exigibilidad"]
    rotos = {}
    for donde, e in _exigencias(exig):
        dueno = e.get("lo_observa")
        nombrados = [e["documento"]] if "documento" in e else e["uno_de"]
        if dueno == "a_validar":
            continue
        if dueno not in controles:
            rotos[donde] = f"lo_observa {dueno!r}"
        elif ciegos := [d for d in nombrados if d in controles[dueno]["requiere"]]:
            rotos[donde] = f"{dueno} requiere {ciegos}: no los vería faltar"
    assert not rotos, rotos


def test_todo_segun_nombra_un_control(plugin) -> None:
    controles = {c["id"] for c in _cargar(plugin, "controles.yml")["controles"]}
    exig = _cargar(plugin, "documentos.yml")["exigibilidad"]
    filas = [*exig["ventanas"].values(), *exig["situaciones"].values(), *(e for _, e in _exigencias(exig))]
    assert all(s.get("segun") for s in exig["situaciones"].values()), "una situación no dice de dónde sale"
    rotos = [i for f in filas for i in f.get("segun") or [] if i not in controles]
    assert not rotos, rotos


def test_las_situaciones_se_nombran_entre_si_sin_ciclos(plugin) -> None:
    situaciones = _cargar(plugin, "documentos.yml")["exigibilidad"]["situaciones"]
    rotos = {
        f"{sid}.{clave}": otra
        for sid, s in situaciones.items()
        for clave in ("dentro_de", "salvo_si")
        for otra in ([s[clave]] if isinstance(s.get(clave), str) else s.get(clave) or [])
        if otra not in situaciones or otra == sid
    }
    assert not rotos, rotos
    dentro = {sid: {s["dentro_de"]} for sid, s in situaciones.items() if s.get("dentro_de")}
    assert _ciclo(dentro) is None
    assert {s["unidad"] for s in situaciones.values()} <= {"integrante", "renglon_f21"}


def test_toda_celda_a_validar_dice_que_preguntar(plugin) -> None:
    exig = _cargar(plugin, "documentos.yml")["exigibilidad"]
    filas = [
        *((sid, s) for sid, s in exig["situaciones"].items()),
        *_exigencias(exig),
        *_senales(exig),
    ]
    mudas = [
        donde
        for donde, f in filas
        if (f.get("estado") == "a_validar" or "a_validar" in f.values()) and not str(f.get("nota") or "").strip()
    ]
    assert not mudas, mudas


# --- el guardia de validar.py --------------------------------------------------


def test_el_guardia_de_validar_da_limpio(herramienta: Herramienta) -> None:
    assert herramienta("validar").catalogo_coherente() == []


def _con_control(val: ModuleType, control: dict) -> dict:
    """El catálogo real más un control de prueba: el resto tiene que seguir limpio."""
    return {**val.CATALOGO, "S99": {"requiere": [], **control}}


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
    monkeypatch.setattr(val, "CATALOGO", _con_control(val, {"documento": "ninguno", "entradas": [entrada]}))
    problemas = val.catalogo_coherente()
    assert len(problemas) == 1 and entrada in problemas[0], problemas


def test_el_guardia_canta_un_remedia_con_que_no_subsana(
    herramienta: Herramienta, monkeypatch: pytest.MonkeyPatch
) -> None:
    val = herramienta("validar")
    monkeypatch.setattr(
        val,
        "CATALOGO",
        _con_control(val, {"documento": "liquidacion_presuntiva", "remedia_con": "liquidacion_presuntiva"}),
    )
    problemas = val.catalogo_coherente()
    assert len(problemas) == 1 and "subsana" in problemas[0], problemas


def test_el_guardia_canta_un_campo_que_no_existe(herramienta: Herramienta, monkeypatch: pytest.MonkeyPatch) -> None:
    val = herramienta("validar")
    monkeypatch.setattr(val, "CATALOGO", _con_control(val, {"documento": "gapev", "campo": "cert_inventado"}))
    problemas = val.catalogo_coherente()
    assert len(problemas) == 1 and "cert_inventado" in problemas[0], problemas


@pytest.mark.parametrize(
    ("control", "se_queja_de"),
    [
        ({"documento": "ninguno", "requiere": None}, "requiere"),
        ({"documento": "ninguno", "requiere": ["inventado"]}, "inventado"),
        ({"documento": "ninguno", "requiere": ["bps"]}, "'bps'"),  # sin páginas: nunca llega
        ({"documento": "ninguno", "cede_a": [{"control": "S98", "falta": "algo"}]}, "S98"),
        ({"documento": "ninguno", "cede_a": [{"control": "S99", "falta": "algo"}]}, "S99"),
        ({"documento": "ninguno", "cede_a": [{"control": "S23"}]}, "qué falta"),
        ({"documento": "ninguno", "cede_a": [{"control": "S23", "falta": "algo"}]}, "ciclo"),
    ],
)
def test_el_guardia_canta_un_requiere_o_un_cede_a_roto(
    herramienta: Herramienta, monkeypatch: pytest.MonkeyPatch, control: dict, se_queja_de: str
) -> None:
    # El último arma S99 -> S23 -> S22, y para el ciclo S22 cede a S99.
    val = herramienta("validar")
    catalogo = _con_control(val, control)
    if se_queja_de == "ciclo":
        catalogo["S22"] = {**catalogo["S22"], "cede_a": [{"control": "S99", "falta": "algo"}]}
    monkeypatch.setattr(val, "CATALOGO", catalogo)
    problemas = val.catalogo_coherente()
    assert len(problemas) == 1 and se_queja_de in problemas[0], problemas


def _romper(exig: dict, como: str) -> str:
    """Rompe `exig` de una forma, y devuelve qué tiene que nombrar la queja."""
    sit = exig["situaciones"]
    if como == "campo":
        sit["mayor_18"]["se_reconoce_por"][0]["campo"] = "cedulas.listado.inventada"
        return "inventada"
    if como == "vocabulario":
        sit["consulta_actividad"]["se_reconoce_por"][0]["valores"] = ["jubilada"]
        return "jubilada"
    if como == "tipo":
        sit["independiente_societario"]["se_reconoce_por"][0]["valores"] = ["04"]
        return "'04'"
    if como == "ventana":
        sit["seguro_desempleo"]["exige"][0]["presentado_si"][0]["ventana"] = "trimestre"
        return "trimestre"
    if como == "documento":
        sit["ingreso_informal"]["deja_de_pedirse"] = ["recibos_de_sueldo"]
        return "recibos_de_sueldo"
    if como == "tipo_comprobante":
        sit["otros_subsidios_bps"]["exige"][0]["tipo_comprobante"] = ["comprobante_bps", "ticket_abitab"]
        return "ticket_abitab"
    if como == "ciego":
        sit["ingreso_informal"]["exige"][1]["lo_observa"] = "S18"  # S18 requiere el Negativo
        return "nunca lo"
    if como == "muda":
        sit["mayor_18"]["estado"] = "a_validar"
        del sit["mayor_18"]["nota"]
        return "qué preguntar"
    if como == "subsana":
        sit["mayor_18"]["exige"][0]["se_subsana_con"] = ["bps"]  # sin páginas: nunca llega
        return "'bps'"
    if como == "salvo_si":
        sit["ingreso_informal"]["salvo_si"] = ["unipersonal"]
        return "unipersonal"
    if como == "dentro_de":
        sit["mayor_18"]["dentro_de"] = "sin_actividad"
        return "ciclo"
    if como == "clave":
        exig["hogar"][0]["lo_observan"] = "S13"
        return "lo_observan"
    raise AssertionError(como)


@pytest.mark.parametrize(
    "como",
    [
        "campo",
        "vocabulario",
        "tipo",
        "ventana",
        "documento",
        "tipo_comprobante",
        "ciego",
        "muda",
        "salvo_si",
        "dentro_de",
        "clave",
        "subsana",
    ],
)
def test_el_guardia_canta_una_exigibilidad_rota(
    herramienta: Herramienta, monkeypatch: pytest.MonkeyPatch, como: str
) -> None:
    val = herramienta("validar")
    docs = copy.deepcopy(val._DOCS)
    se_queja_de = _romper(docs["exigibilidad"], como)
    monkeypatch.setattr(val, "_DOCS", docs)
    problemas = val.catalogo_coherente()
    assert len(problemas) == 1 and se_queja_de in problemas[0], problemas
