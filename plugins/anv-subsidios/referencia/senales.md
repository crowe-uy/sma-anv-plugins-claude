# Lo que los scripts te pueden decir, y qué hacer con cada cosa

Cada renglón de acá salió de una corrida real que salió mal. No son hipótesis.

El orden es el del pipeline. Si un script no dijo nada de esto, no hay nada que hacer.

---

## `preparar-paquete.py`

### `✗ N PDF con ANOTACIONES`

**Lo más importante de esta lista.** Una anotación de PDF no está en el papel: se dibuja
encima y se puede quitar. Pero el render la imprime como si fuera tinta, y **todo lo que
lee este pipeline son renders**. Mirando la imagen es indetectable.

En COVIDECO 1 el F20 llegó con una `X` puesta en «Situación de Novación» **el día
después** de que los socios firmaran, y la planilla casa–socio con 27 trazos a mano
tapando cuatro nombres y cuadros de texto encima con otros nombres. Los originales
seguían vivos en la capa de texto porque nadie los borró: sólo los taparon. El F20 es
declaración jurada.

**Qué hacer:** pasáselo al extractor de esa unidad, con página y tipo de anotación, y
decíselo al analista al final. **No lo resuelvas vos** — si es corrección legítima o
adulteración lo decide él.

Es raro: 1 de los 558 PDF del corpus. Por eso vale, nadie lo iba a mirar a mano.

### `N documento(s) repetido(s)` · `N recaudo(s) de cooperativa dentro de la carpeta de un socio`

Se detecta por MD5, o sea que es el **mismo archivo**, no uno parecido. Pasáselo al
extractor de esa carpeta para que no lea dos veces lo mismo, y al analista.

Ojo con el segundo: sólo detecta **copias byte a byte** de algo que está en `DOCS/`. Un
recaudo de cooperativa que sólo existe dentro de la carpeta de un socio —el Acta de una
ronda 2, por ejemplo— no lo ve ningún script. Lo decide el clasificador, y su contrato ya
lo dice: *el nivel lo decide qué documento ES, no en qué carpeta está*.

---

## `fusionar-manifiesto.py`

### `✗ N archivo(s) clasificado(s) con una clave que el diccionario declara SIN páginas`

**Reclasificá esa unidad.** No es cosmético: `bps` es un cuadro de control —qué respaldo
presentó cada mayor de 18— y **no tiene dónde poner una página**. Un archivo ruteado ahí
pierde su contenido.

Pasó en COVIMA 90 y volvió a pasar en COVIDECO 1, en dos unidades a la vez. Los dos
extractores lo corrigieron a mano citando al diccionario; si uno no lo hubiera hecho, una
Liquidación Presuntiva de seguro de paro se perdía entera.

El papel del BPS va en `bps_hln`, `bps_negativo` o `bps_consulta_actividad`, y un recibo
de pago del BPS —jubilación, pensión, asignación familiar— **es un ingreso y va en
`recibos`**.

### `⚠ N PDF original(es) clasificado(s) como documento, descartado(s)`

No hay nada que hacer: el script ya lo sacó. Es el PDF del que salieron los `.jpg`, y si
quedaba, el extractor leía el mismo documento dos veces. Aparece cuando el paquete deja
el PDF suelto en `DOCS/` en vez de `PDFsORI/`.

### `✗ N página(s) del paquete que NADIE clasificó`

Falta correr el clasificador sobre esa unidad. Relanzalo.

### `N página(s) repetida(s) byte a byte`

**Puede ser un mes faltante o puede no serlo.** No concluyas vos: pasáselo al extractor,
que tiene las páginas.

- En COVIMA 90 **sí faltaba**: la hoja de detalle de setiembre de ANTEL no estaba y en su
  lugar venía repetida la de agosto.
- En COVIDECO 1 **no faltaba**: eran las hojas anexas «Conceptos Facturados», que no
  llevan ni fecha ni número y salen idénticas cuando el importe de dos meses coincide.
  Las facturas de verdad tenían cada una su serie, número, período y CAE.

### Páginas en `sin_clasificar`

Documentos que el catálogo no declara. **Que nadie los fuerce a una clave que no les
corresponde** — eso corrompe la ficha en silencio.

Decíselos al analista con la descripción que dejó el clasificador. En COVIDECO 1 fueron
una «Planilla de Nuevas Autoridades» del MVOT y tres tickets de Redpagos de pago de cuota
a la ANV. Los tickets están bien afuera: el procedimiento dice que no se aceptan como
comprobante. La planilla, en cambio, puede ser un documento de autoridades que el
catálogo sí declara — vale una segunda mirada del clasificador antes de darla por fuera.

---

## `fusionar-extraido.py`

### `✗ no valida: cedula ... el digito verificador no cierra` · `formato ... y el declarado es ...`

**Corré `normalizar-vocabulario.py` antes de dar la extracción por mala.** Repara la
cédula cuando el propio paquete tiene la buena: busca una canónica de la que los dígitos
leídos sean prefijo, y sólo la escribe si el verificador cierra.

En COVIDECO 1 reparó 3 de 3 contra las cédulas escaneadas del mismo socio: una venía
partida como si fuera una cédula vieja de seis dígitos, y otra tenía cuatro dígitos.
Hasta correrlo, la ficha no validaba.

Si después de normalizar sigue sin cerrar, ahí sí es un dato para el analista: el
verificador descarta lecturas malas pero no dice cuál era la buena.

### `✗ ... ya tiene controles evaluados`

La ficha ya está hecha. Si de verdad querés rehacerla, `--forzar` — pero leé antes la
sección de re-análisis de la skill.

---

## `estado-paquete.py`

### `✗ N ficha(s) con el fragmento extraído más nuevo`

Alguien volvió a correr un extractor **después** de fundir, y lo que corrigió no está en
la ficha. **No se nota solo**: las dos cosas validan, cada una por su lado.

Pasó en COVIDECO 1: un extractor reabrió el F20, descubrió que la `X` estaba agregada
sobre el escaneo y lo escribió en su fragmento; el evaluador leyó la ficha vieja y dijo,
con razón, que ese dato no estaba.

Se arregla sin perder nada, porque las capas están separadas:

```bash
python "<plugin>/herramientas/fusionar-extraido.py" "<paquete>" --unidad <u> --forzar --aplicar
python "<plugin>/herramientas/fusionar-evaluado.py" "<paquete>" --unidad <u> --aplicar
```

El juicio del evaluador vive en `db/evaluado/<unidad>/` y vuelve a aplicarse entero.

---

## `cobertura-datos.py`

### `N hueco(s): el documento está y le falta el campo`

Más de 2 en una ficha: rehacé esa extracción antes de gastar un evaluador.

Si el hueco es **del documento** —un F21 que declara sólo líquidos y S08 pide nominales—
rehacer no lo va a llenar, y el script te lo dice. La línea de base del repo son 10 huecos
reales en 47 fichas.

---

## Cuando un dato cambia después de evaluar

```bash
python "<plugin>/herramientas/reevaluar.py" "<paquete>" --unidad <u> --documento <tipo>
```

Da **exactamente qué controles miran ese documento**, por el índice inverso del catálogo.
El resto no lo mira y su veredicto sigue valiendo: no los vuelvas a resolver.

Usalo siempre que corrijas una extracción sobre una unidad ya evaluada. En COVIDECO 1
dijo que al F20 lo miran cuatro —C12, C13, C14 y C15— y el evaluador volvió sólo por esos.

---

## Lo que ningún script detecta y conviene mirar

- **El evaluador enumerando mal un criterio.** En COVIDECO 1 resolvió S19 como
  `no_exigible` enumerando tres de las cuatro categorías que el criterio lista, y se
  saltó justo la que aplicaba. Lo encontró `comparar-fichas.py` contra la corrida
  anterior; sin eso pasaba.
- **Una contradicción interna de la ficha.** Un campo en `true` y su propia `nota`
  diciendo lo contrario. El evaluador tiene que reportarlo, no abrir el PDF para
  resolverlo.
