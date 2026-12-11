"""Lo que no es parte del análisis se aparta a `Fuera del análisis/`, sin borrar ni pisar.

Todo con paquetes inventados en `tmp_path`: archivos de unos bytes, nunca datos reales.
"""

from __future__ import annotations

import json
import pathlib

import sintetico as s
from comun import CARPETA_APARTADOS, cargar_herramienta, en_area_de_lectura, leer_apartados

AP = cargar_herramienta("apartar-sobrantes")
PREP = cargar_herramienta("preparar-paquete")
VAL = cargar_herramienta("validar")
EP = cargar_herramienta("estado-paquete")

FUERA = CARPETA_APARTADOS
COMPLETO = "nada: el paquete está completo"


def poner(raiz: pathlib.Path, ruta: str, contenido: bytes) -> None:
    """Un archivo de prueba."""
    p = raiz / ruta
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(contenido)


def paquete(raiz: pathlib.Path) -> pathlib.Path:
    """Un paquete con un duplicado, un PDF repetido con sus renders y un recaudo de cooperativa copiado."""
    poner(raiz, "95/acta-0001.jpg", b"acta")
    poner(raiz, "95/acta-copia.jpg", b"acta")  # duplicado exacto del anterior
    poner(raiz, "95/f21.pdf", b"%PDF uno")
    poner(raiz, "95/f21-0001.jpg", b"render 1")
    poner(raiz, "95/f21-0002.jpg", b"render 2")
    poner(raiz, "95/f21_copia.pdf", b"%PDF uno")  # mismo PDF, otro nombre
    poner(raiz, "95/f21_copia-0001.jpg", b"render 1 bis")
    poner(raiz, "95/f21_copia-0002.jpg", b"render 2 bis")
    poner(raiz, "DOCS/f20-0001.jpg", b"f20")
    poner(raiz, "95/f20-0001.jpg", b"f20")  # recaudo de la cooperativa en la carpeta de un socio
    poner(raiz, "96/compartida.jpg", b"compartida")  # la misma en dos socios distintos
    poner(raiz, "97/compartida.jpg", b"compartida")
    poner(raiz, "95/blanca.jpg", b"blanca")
    poner(raiz, "95/borrosa.jpg", b"borrosa")
    poner(raiz, "95/ticket.jpg", b"ticket")
    poner(raiz, "95/unica.jpg", b"unica")
    s.escribir(raiz / "db/paquete.json", {"identificacion": s.IDENT, "inventario": {"socios": [95, 96, 97]}})
    s.escribir(
        raiz / "db/manifiesto.json",
        {
            "archivos": [],
            "sin_clasificar": [
                {"ruta": "95/blanca.jpg", "motivo": "hoja en blanco"},
                {"ruta": "95/borrosa.jpg", "motivo": "ilegible: hoja casi en blanco, no se lee nada"},
                {"ruta": "95/ticket.jpg", "motivo": "ticket de Redpagos; el catálogo no declara este documento"},
            ],
        },
    )
    return raiz


def existe(raiz: pathlib.Path, ruta: str) -> bool:
    return (raiz / ruta).exists()


def apartar(raiz: pathlib.Path, *args: str):
    r = s.correr("apartar-sobrantes", str(raiz), *args)
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def estado(raiz: pathlib.Path) -> set[str]:
    """Todos los archivos del paquete, relativos y con barras, fuera de `db/`."""
    todos = (p.relative_to(raiz) for p in raiz.rglob("*") if p.is_file())
    return {r.as_posix() for r in todos if r.parts[0] != "db"}


# --- duplicados ------------------------------------------------------------------


def test_el_duplicado_se_aparta_y_el_original_queda(tmp_path) -> None:
    paquete(tmp_path)
    apartar(tmp_path, "--aplicar", "--solo", "duplicados")
    assert existe(tmp_path, "95/acta-0001.jpg")
    assert not existe(tmp_path, "95/acta-copia.jpg")
    assert existe(tmp_path, f"{FUERA}/95/acta-copia.jpg")


def test_el_pdf_repetido_se_va_con_sus_renders_y_el_original_los_conserva(tmp_path) -> None:
    paquete(tmp_path)
    apartar(tmp_path, "--aplicar", "--solo", "duplicados")
    # «f21_copia.pdf» se ordena después de «f21.pdf»: queda el primero.
    for r in ("95/f21.pdf", "95/f21-0001.jpg", "95/f21-0002.jpg"):
        assert existe(tmp_path, r)
    for r in ("95/f21_copia.pdf", "95/f21_copia-0001.jpg", "95/f21_copia-0002.jpg"):
        assert not existe(tmp_path, r)
        assert existe(tmp_path, f"{FUERA}/{r}")
    filas = {x["ruta_original"]: x for x in leer_apartados(tmp_path)}
    assert filas["95/f21_copia-0001.jpg"]["parte_de"] == "95/f21_copia.pdf"


def test_el_recaudo_de_la_cooperativa_copiado_en_un_socio_deja_el_de_docs(tmp_path) -> None:
    paquete(tmp_path)
    apartar(tmp_path, "--aplicar", "--solo", "duplicados")
    assert existe(tmp_path, "DOCS/f20-0001.jpg")
    assert not existe(tmp_path, "95/f20-0001.jpg")
    fila = next(x for x in leer_apartados(tmp_path) if x["ruta_original"] == "95/f20-0001.jpg")
    assert "cooperativa" in fila["detalle"]


def test_la_misma_pagina_en_dos_socios_distintos_no_se_toca(tmp_path) -> None:
    paquete(tmp_path)
    apartar(tmp_path, "--aplicar", "--solo", "duplicados")
    assert existe(tmp_path, "96/compartida.jpg")
    assert existe(tmp_path, "97/compartida.jpg")


def test_un_duplicado_que_una_ficha_ya_cita_se_queda(tmp_path) -> None:
    paquete(tmp_path)
    s.escribir(tmp_path / "db/socio-95.json", s.lectura_f21(archivo="95/acta-copia.jpg"))
    apartar(tmp_path, "--aplicar", "--solo", "duplicados")
    assert existe(tmp_path, "95/acta-copia.jpg")


# --- hojas en blanco -------------------------------------------------------------


def test_se_apartan_la_hoja_en_blanco_y_el_ticket_y_la_ilegible_se_queda(tmp_path) -> None:
    paquete(tmp_path)
    r = apartar(tmp_path, "--aplicar", "--solo", "en-blanco")
    assert not existe(tmp_path, "95/blanca.jpg")
    assert existe(tmp_path, f"{FUERA}/95/blanca.jpg")
    # El ticket no es ningún documento del catálogo: tampoco es parte del análisis.
    assert not existe(tmp_path, "95/ticket.jpg")
    assert existe(tmp_path, f"{FUERA}/95/ticket.jpg")
    # La ilegible se queda: se observa, no sobra.
    assert existe(tmp_path, "95/borrosa.jpg")
    assert "ilegible" in r.stdout
    assert "papel(es) que no son" in r.stdout


def test_la_clase_del_motivo_va_por_el_lado_de_no_mover() -> None:
    assert AP.clase_del_motivo("hoja en blanco") == "en_blanco"
    assert AP.clase_del_motivo("Página vacía, sin contenido") == "en_blanco"
    assert AP.clase_del_motivo("reverso en blanco") == "en_blanco"
    assert AP.clase_del_motivo("hoja en blanco, ilegible") == "ilegible"
    assert AP.clase_del_motivo("formulario en blanco, sin completar") == "otro"
    assert AP.clase_del_motivo("documento escaneado en blanco y negro") == "otro"
    assert AP.clase_del_motivo("ticket de Redpagos") == "otro"
    assert AP.clase_del_motivo(None) == "otro"


def test_sin_manifiesto_las_hojas_en_blanco_esperan(tmp_path) -> None:
    paquete(tmp_path)
    (tmp_path / "db/manifiesto.json").unlink()
    r = apartar(tmp_path, "--aplicar", "--solo", "en-blanco")
    assert existe(tmp_path, "95/blanca.jpg")
    assert "derivar-manifiesto" in r.stdout


# --- simulación, idempotencia, destino ocupado, devolver --------------------------


def test_la_simulacion_no_mueve_nada(tmp_path) -> None:
    paquete(tmp_path)
    antes = estado(tmp_path)
    r = apartar(tmp_path)
    assert estado(tmp_path) == antes
    assert "apartaría" in r.stdout
    assert not (tmp_path / FUERA).exists()


def test_correrlo_dos_veces_no_mueve_nada_la_segunda(tmp_path) -> None:
    paquete(tmp_path)
    apartar(tmp_path, "--aplicar")
    despues = estado(tmp_path)
    registro = leer_apartados(tmp_path)
    r = apartar(tmp_path, "--aplicar")
    assert estado(tmp_path) == despues
    assert leer_apartados(tmp_path) == registro
    assert "nada que apartar" in r.stdout


def test_si_el_destino_existe_no_se_pisa(tmp_path) -> None:
    paquete(tmp_path)
    poner(tmp_path, f"{FUERA}/95/acta-copia.jpg", b"otra cosa que puso alguien")
    r = apartar(tmp_path, "--aplicar", "--solo", "duplicados")
    assert existe(tmp_path, "95/acta-copia.jpg")
    assert (tmp_path / FUERA / "95/acta-copia.jpg").read_bytes() == b"otra cosa que puso alguien"
    assert "no se toca ninguno" in r.stdout


def test_devolver_restituye_el_archivo_y_lo_saca_del_registro(tmp_path) -> None:
    paquete(tmp_path)
    apartar(tmp_path, "--aplicar", "--solo", "duplicados")
    apartar(tmp_path, "--aplicar", "--devolver", "95/acta-copia.jpg")
    assert existe(tmp_path, "95/acta-copia.jpg")
    assert not existe(tmp_path, f"{FUERA}/95/acta-copia.jpg")
    assert "95/acta-copia.jpg" not in {x["ruta_original"] for x in leer_apartados(tmp_path)}
    assert "acta-copia" not in (tmp_path / FUERA / "LEEME.txt").read_text(encoding="utf-8")


def test_devolver_un_pdf_devuelve_sus_renders(tmp_path) -> None:
    paquete(tmp_path)
    apartar(tmp_path, "--aplicar", "--solo", "duplicados")
    apartar(tmp_path, "--aplicar", "--devolver", f"{FUERA}/95/f21_copia.pdf")
    for r in ("95/f21_copia.pdf", "95/f21_copia-0001.jpg", "95/f21_copia-0002.jpg"):
        assert existe(tmp_path, r)


def test_devolver_no_pisa_lo_que_esta_en_su_lugar(tmp_path) -> None:
    paquete(tmp_path)
    apartar(tmp_path, "--aplicar", "--solo", "duplicados")
    poner(tmp_path, "95/acta-copia.jpg", b"alguien puso otra cosa")
    r = apartar(tmp_path, "--aplicar", "--devolver", "95/acta-copia.jpg")
    assert (tmp_path / "95/acta-copia.jpg").read_bytes() == b"alguien puso otra cosa"
    assert existe(tmp_path, f"{FUERA}/95/acta-copia.jpg")
    assert "no se devuelve" in r.stdout


def test_devolver_todo_deja_el_paquete_como_estaba_y_sin_carpeta(tmp_path) -> None:
    paquete(tmp_path)
    antes = estado(tmp_path)
    apartar(tmp_path, "--aplicar")
    apartar(tmp_path, "--aplicar", "--devolver-todo")
    assert estado(tmp_path) == antes
    assert not (tmp_path / FUERA).exists()


# --- el registro --------------------------------------------------------------------


def test_el_registro_y_el_leeme_dicen_lo_mismo(tmp_path) -> None:
    paquete(tmp_path)
    apartar(tmp_path, "--aplicar")
    filas = leer_apartados(tmp_path)
    assert filas
    leeme = (tmp_path / FUERA / "LEEME.txt").read_text(encoding="utf-8")
    renglones = [x for x in leeme.splitlines() if "  ->  " in x and not x.startswith("Fecha")]
    assert len(renglones) == len(filas)
    for x in filas:
        assert x["ruta_nueva"] == f"{FUERA}/{x['ruta_original']}"
        assert (tmp_path / x["ruta_nueva"]).is_file()
        assert x["md5"] and x["fecha"] and x["motivo"] and x["detalle"]
        assert any(x["ruta_original"] in r and x["fecha"][:10] in r for r in renglones)
    assert not (tmp_path / "db" / "apartados.json").exists()  # el registro no va en db/


# --- la carpeta no es área de lectura -------------------------------------------------


def test_en_area_de_lectura() -> None:
    assert en_area_de_lectura("95/a.jpg")
    assert en_area_de_lectura(pathlib.Path("DOCS/a.pdf"))
    assert not en_area_de_lectura("db/paquete.json")
    assert not en_area_de_lectura(f"{FUERA}/95/a.jpg")
    assert not en_area_de_lectura(pathlib.PureWindowsPath(FUERA, "95", "a.jpg"))


def test_el_inventario_y_los_guardias_no_cuentan_lo_apartado(tmp_path) -> None:
    paquete(tmp_path)
    antes = {r for r in VAL.renders_del_paquete(tmp_path)}
    apartar(tmp_path, "--aplicar")
    despues = VAL.renders_del_paquete(tmp_path)
    assert not any(r.startswith(FUERA) for r in despues)
    assert despues == {r for r in antes if existe(tmp_path, r)}
    assert not any(r.startswith(FUERA) for r in VAL.originales_del_paquete(tmp_path))
    assert not any(p.relative_to(tmp_path).parts[0] == FUERA for p in PREP.interesantes(tmp_path))
    inv, _ = PREP.inventariar(tmp_path)
    assert not any(FUERA in r for d in inv["duplicados"] for r in d["rutas"])


def test_el_inventario_de_paquete_json_queda_de_acuerdo_con_el_disco(tmp_path) -> None:
    paquete(tmp_path)
    inv, _ = PREP.inventariar(tmp_path)
    s.escribir(tmp_path / "db/paquete.json", {"identificacion": s.IDENT, "inventario": inv})
    assert EP.inventario_al_dia(tmp_path, inv) == []
    apartar(tmp_path, "--aplicar")
    nuevo = s.leer(tmp_path / "db/paquete.json")["inventario"]
    assert nuevo["paginas"] < inv["paginas"]
    assert EP.inventario_al_dia(tmp_path, nuevo) == []
    assert not any(FUERA in r for d in nuevo["duplicados"] for r in d["rutas"])
    # y volver a preparar da lo mismo que dejó el script
    de_cero, _ = PREP.inventariar(tmp_path)
    assert (de_cero["paginas"], de_cero["pdf"]) == (nuevo["paginas"], nuevo["pdf"])


def test_un_paquete_con_apartados_llega_a_completo(tmp_path) -> None:
    s.analizado(tmp_path)
    s.correr("estado-paquete", str(tmp_path), "--liberar")
    # Llega una copia exacta de la página que la ficha ya leyó: nadie la nombra.
    poner(tmp_path, "99/f21-copia.jpg", (tmp_path / "99/f21-0001.jpg").read_bytes())
    r = s.correr("estado-paquete", str(tmp_path))
    assert COMPLETO not in r.stdout
    apartar(tmp_path, "--aplicar", "--solo", "duplicados")
    assert existe(tmp_path, f"{FUERA}/99/f21-copia.jpg")
    r = s.correr("estado-paquete", str(tmp_path))
    assert COMPLETO in r.stdout, r.stdout
    # y el manifiesto se deriva igual, con la carpeta ahí
    r = s.correr("derivar-manifiesto", str(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    r = s.correr("validar", "--estricto", str(tmp_path / "db/cooperativa.json"), str(tmp_path / "db/socio-99.json"))
    assert "✗" not in r.stdout, r.stdout


def test_el_manifiesto_sigue_nombrando_lo_apartado_sin_quejarse(tmp_path) -> None:
    s.analizado(tmp_path)
    poner(tmp_path, "99/blanca.jpg", b"blanca")
    lectura = s.lectura_f21()
    lectura["sin_clasificar"] = [{"ruta": "99/blanca.jpg", "motivo": "hoja en blanco"}]
    s.escribir(tmp_path / "db/extraido/socio-99/lectura.json", lectura)
    r = s.correr("derivar-manifiesto", str(tmp_path), "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    apartar(tmp_path, "--aplicar", "--solo", "en-blanco")
    assert existe(tmp_path, f"{FUERA}/99/blanca.jpg")
    r = s.correr("derivar-manifiesto", str(tmp_path), "--aplicar")
    assert r.returncode == 0, r.stdout + r.stderr
    man = json.loads((tmp_path / "db/manifiesto.json").read_text(encoding="utf-8"))
    fila = next(x for x in man["sin_clasificar"] if x["ruta"] == "99/blanca.jpg")
    assert fila["md5"]  # el md5 sale del registro, el archivo ya no está en su lugar
