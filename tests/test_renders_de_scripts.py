"""El PDF que lee un script no deja imágenes en la carpeta de la analista."""

from __future__ import annotations


def _carpeta(tmp_path):
    (tmp_path / "padron.pdf").write_bytes(b"%PDF-1.4")
    for n in (1, 2, 3):
        (tmp_path / f"padron-{n:04d}.jpg").write_bytes(b"jpg")
    (tmp_path / "padron-foto.jpg").write_bytes(b"jpg")  # no es un render
    (tmp_path / "acta-0001.jpg").write_bytes(b"jpg")  # es de otro documento
    return tmp_path / "padron.pdf"


def test_reconoce_solo_los_renders_de_ese_pdf(herramienta, tmp_path) -> None:
    pdf = _carpeta(tmp_path)
    nombres = [p.name for p in herramienta("preparar-paquete").renders_de(pdf)]
    assert nombres == ["padron-0001.jpg", "padron-0002.jpg", "padron-0003.jpg"]


def test_en_simulacion_no_borra(herramienta, tmp_path) -> None:
    pdf = _carpeta(tmp_path)
    assert herramienta("preparar-paquete").borrar_renders_de_scripts([pdf], tmp_path, aplicar=False) == 3
    assert (tmp_path / "padron-0001.jpg").exists()


def test_al_aplicar_borra_los_renders_y_nada_mas(herramienta, tmp_path) -> None:
    pdf = _carpeta(tmp_path)
    assert herramienta("preparar-paquete").borrar_renders_de_scripts([pdf], tmp_path, aplicar=True) == 3
    quedan = sorted(p.name for p in tmp_path.iterdir())
    assert quedan == ["acta-0001.jpg", "padron-foto.jpg", "padron.pdf"]


def test_un_nombre_con_corchetes_no_confunde_al_patron(herramienta, tmp_path) -> None:
    pdf = tmp_path / "GAPEV [copia].pdf"
    pdf.write_bytes(b"%PDF-1.4")
    (tmp_path / "GAPEV [copia]-0001.jpg").write_bytes(b"jpg")
    assert len(herramienta("preparar-paquete").renders_de(pdf)) == 1
