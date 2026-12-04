"""1.1 -> 1.2

Agrega `corroborado` al dato: con qué se verificó una lectura manuscrita que
quedó con confianza alta. Es aditivo y opcional, así que las fichas 1.1 siguen
siendo válidas y no hay nada que transformar — sólo se registra el salto.

Lo que cambia es la exigencia hacia adelante: una lectura manuscrita a 0,85 o
más tiene que decir con qué se corroboró. La medición que lo motivó está en
`catalogo/hallazgos-corrida-2026-12-01.md`.
"""
DESDE = "1.1"
HASTA = "1.2"
DESCRIPCION = "corroborado en el dato (aditivo)"


def migrar(ficha):
    return []
