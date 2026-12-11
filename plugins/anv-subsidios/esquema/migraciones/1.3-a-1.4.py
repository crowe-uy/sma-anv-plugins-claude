"""1.3 -> 1.4

Agrega `apartado` en el documento: la marca con que el evaluador dice que ese
papel, válido en el catálogo, a esa persona no se le pide, y que
`apartar-sobrantes.py --solo no-pedidos` mueve a `Fuera del análisis/`. Es
aditivo y opcional: las fichas 1.3 siguen siendo válidas y no hay nada que
transformar — sólo se registra el salto.
"""
DESDE = "1.3"
HASTA = "1.4"
DESCRIPCION = "apartado en el documento (aditivo)"


def migrar(ficha):
    return []
