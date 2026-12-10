"""1.2 -> 1.3

Agrega `notas_analista` (texto libre de la analista, por unidad) y, en la ficha
de la cooperativa, `notas_paquete` (las notas del paquete entero). Los escribe el
visor nuevo y no salen a la cooperativa. Es aditivo y opcional: las fichas 1.2
siguen siendo válidas y no hay nada que transformar — sólo se registra el salto.
"""
DESDE = "1.2"
HASTA = "1.3"
DESCRIPCION = "notas_analista y notas_paquete (aditivo)"


def migrar(ficha):
    return []
