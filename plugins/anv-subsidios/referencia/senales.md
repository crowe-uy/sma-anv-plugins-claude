# Lo que los scripts te pueden decir, y qué hacer con cada cosa

Cada renglón de acá salió de una corrida real que salió mal. No son hipótesis.

El orden es el del pipeline. Si un script no dijo nada de esto, no hay nada que hacer.

---

## `preparar-paquete.py`

### `✗ N PDF con ANOTACIONES`

**Lo más importante de esta lista.** Una anotación de PDF no está en el papel: se dibuja
encima y se puede quitar. Pero el render la imprime como si fuera tinta, y **todo lo que
lee este pipeline son renders**. Mirando la imagen es indetectable.

En P4 el F20 llegó con una `X` puesta en «Situación de Novación» **el día
después** de que los socios firmaran, y la planilla casa–socio con 27 trazos a mano
tapando cuatro nombres y cuadros de texto encima con otros nombres. Los originales
seguían vivos en la capa de texto porque nadie los borró: sólo los taparon. El F20 es
declaración jurada.

**Qué hacer:** pasáselo al lector de esa unidad, con página y tipo de anotación, y
decíselo al analista al final. **No lo resuelvas vos** — si es corrección legítima o
adulteración lo decide él.

Es raro: 1 de los 558 PDF del corpus. Por eso vale, nadie lo iba a mirar a mano.

### `N archivo(s) que lee un script, no el agente`

**No hay nada que hacer: ya está resuelto.** El padrón social es la impresión de un
sistema externo y entra al análisis por su propio ramal: el script le saca la tabla entera
de la capa de texto —gratis y exacto— y escribe `documentos.gapev` en la ficha de la
cooperativa y en la de cada socio. Con eso, ocho controles que antes le preguntaban algo a
la analista —C03, C04, C05, C10, C18, S05, S09, S10— pasan a resolverse contra datos.

**El archivo se queda donde vos lo dejaste.** Antes se lo movía a `db/gapev-fuente/` para
sacarlo del área de lectura, y desaparecía de donde lo habías puesto. Ahora lo que lo
excluye es lo que declara: `lee: script` en `catalogo/documentos.yml`. No se renderiza y
el lector no lo abre.

Está acá porque la señal es informativa y conviene entender qué dice: **el padrón sí se
lee, con la herramienta que lo lee bien.** Mientras estuvo en el área de lectura, un lector
le gastó 38 páginas de visión —unos 129k tokens— para escribir 38 veces «esto es GAPEV, no
es un recaudo», y ese paquete además nunca se había parseado.

Se detecta por **contenido**, no por nombre: un paquete del corpus lo trajo dos veces, una
como `GAPEV.pdf` y otra dentro de `DOCS/` con el nombre de un documento del catálogo.

### `✗ este paquete no tiene ni una página para leer`

Llegó el padrón y nada más: los recaudos todavía no están. **No lances ningún lector** —no
hay nada que leer— y decíselo al analista. Pasó: un paquete del corpus tiene 17 páginas en
disco y las 17 son el padrón.

### `nota  hay N impresiones del padrón; uso la primera`

Dos o más PDF del paquete son el padrón de GAPEV, con contenido distinto. Se usa el
primero por orden alfabético y se avisa. **Mirá cuál vale**: si el bueno no es el primero,
pasale la ruta a mano con `cargar-gapev.py "<paquete>" "<el PDF que vale>" --aplicar`.

Ya no existe el aviso de que «en `db/gapev-fuente/` ya hay otro archivo con ese nombre»:
nada se mueve ahí, así que no hay dos archivos peleando por un nombre.

### `planilla de SIGB: …` y sus `!`

De la planilla salen la fecha de solicitud, el mes de carga y el régimen. Lo que puede
decir, y qué hacer:

- **`la línea de comandos dice X y la planilla Y — manda la línea de comandos`**, o
  **`paquete.json tiene X y la planilla dice Y — queda X`**: hay dos valores de la misma
  analista y el script no elige el de la planilla. **Preguntale cuál vale** y, si es el
  de la planilla, pasalo con la opción que el aviso nombra. El régimen importa más que
  nada: decide si el Cuadro de División se evalúa.
- **`la planilla dice «…» y la carpeta es «…»`**: puede ser la planilla de otro paquete
  copiada de más. Es un aviso, no un error: confirmalo con ella antes de evaluar.
- **`N renglón(es) de la planilla no se entendieron`**: algo que no se lee entero —una
  fecha imposible, un «al día» que no es Si ni No— no se adivina. Ese dato queda sin
  cargar y el control le pide el dato a mano; si es un socio entero, decíselo para que
  corrija la planilla.
- **`también está X.docx, el .docx de antes`**: hay planilla y documento viejo; vale la
  planilla.
- **`sin planilla de SIGB`**: no vino. Se sigue como antes: la fecha y el mes se piden y
  C11, C19, S03 y S30 quedan con el dato para cargar a mano.

### `N documento(s) repetido(s)` · `N recaudo(s) de cooperativa dentro de la carpeta de un socio`

Se detecta por MD5, o sea que es el **mismo archivo**, no uno parecido. Pasáselo al
lector de esa carpeta para que no lea dos veces lo mismo, y al analista.

Ojo con el segundo: sólo detecta **copias byte a byte** de algo que está en `DOCS/`. Un
recaudo de cooperativa que sólo existe dentro de la carpeta de un socio —el Acta de una
ronda 2, por ejemplo— no lo ve ningún script. Lo decide el lector, y su contrato ya lo
dice: *el nivel lo decide qué documento ES, no en qué carpeta está*.

---

## `derivar-manifiesto.py`

Estas señales salen al final, cuando ya se leyó todo. Las tres primeras las atrapa además
`validar.py --extraccion` sobre el fragmento, o sea **antes** de entregar, con las páginas
todavía abiertas: si llegan hasta acá es porque alguien se salteó ese chequeo.

### `✗ N archivo(s) con una clave que el diccionario declara SIN páginas`

**Volvé a leer esa unidad.** No es cosmético: `bps` es un cuadro de control —qué respaldo
presentó cada mayor de 18— y **no tiene dónde poner una página**. Un archivo ruteado ahí
pierde su contenido.

Pasó en P8 y volvió a pasar en P4, en dos unidades a la vez. Los dos
extractores lo corrigieron a mano citando al diccionario; si uno no lo hubiera hecho, una
Liquidación Presuntiva de seguro de paro se perdía entera.

Y ahora es peor que antes, por eso el chequeo se mudó al fragmento: el lector no sólo
rutea a `bps`, **extrae** ahí — y entonces `cobertura-datos.py` cuenta el documento como
presentado y dice que la extracción alcanza, con el papel perdido.

El papel del BPS va en `bps_hln`, `bps_negativo` o `bps_consulta_actividad`, y un recibo
de pago del BPS —jubilación, pensión, asignación familiar— **es un ingreso y va en
`recibos`**.

### `✗ N PDF reclamado(s) que tiene(n) sus renders al lado`

Es el PDF del que salieron los `.jpg`. Antes el script lo descartaba solo; ahora falla,
porque con la lectura y la extracción fundidas el mismo documento no se lee dos veces: se
**extrae** dos veces, y las dos copias caen en el mismo tipo — que es un choque que corta
la fusión sin explicar por qué. Aparece cuando el paquete deja el PDF suelto en `DOCS/` en
vez de `PDFsORI/`.

### `✗ N página(s) del paquete que NADIE nombró`

Falta leer esa unidad. Relanzá el lector.

Es el invariante que más importa de todo el pipeline: una página que llegó y que nadie
nombró **desaparece**, y la ficha va a decir que ese documento no llegó. Se compara contra
el disco, no contra lo que dijo un agente, justamente para que no haya forma de que el
chequeo se apague solo.

Una página apartada no cuenta como perdida: `sin_clasificar` —el catálogo no la declara— y
`diferidos` —la va a leer la pasada cara— son respuestas, no omisiones.

### `N página(s) repetida(s) byte a byte`

**Puede ser un mes faltante o puede no serlo.** No concluyas vos: pasáselo al lector,
que tiene las páginas.

- En P8 **sí faltaba**: la hoja de detalle de setiembre de ANTEL no estaba y en su
  lugar venía repetida la de agosto.
- En P4 **no faltaba**: eran las hojas anexas «Conceptos Facturados», que no
  llevan ni fecha ni número y salen idénticas cuando el importe de dos meses coincide.
  Las facturas de verdad tenían cada una su serie, número, período y CAE.

### Páginas en `sin_clasificar`

Documentos que el catálogo no declara. **Que nadie los fuerce a una clave que no les
corresponde** — eso corrompe la ficha en silencio.

Decíselos al analista con el `motivo` que dejó el lector, que es lo único que describe
qué son: la ruta no dice nada. En P4 fueron
una «Planilla de Nuevas Autoridades» del MVOT y tres tickets de Redpagos de pago de cuota
a la ANV. Los tickets están bien afuera: el procedimiento dice que no se aceptan como
comprobante. La planilla, en cambio, puede ser un documento de autoridades que el
catálogo sí declara — vale una segunda mirada del lector antes de darla por fuera.

---

## `apartar-sobrantes.py`

Mueve a `Fuera del análisis/` los duplicados exactos y las hojas en blanco, y deja el registro
en `LEEME.txt` y `apartados.json` de esa carpeta. No borra nada; lo que movió se devuelve con
`--devolver "<ruta>"`.

### `N página(s) ilegible(s) NO se apartan`

Una página que no se lee no sobra: se observa (S02). Se queda donde está.

### `N papel(es) sin clasificar que no son hojas en blanco se quedan`

Un ticket, una planilla, una carta: el catálogo no los declara pero son papeles de verdad, y
la analista los ve en el informe con el `motivo` del lector. Sólo se aparta lo que el lector
dijo que es una hoja en blanco o vacía.

### `se deja, no es una copia que sobre: A = B`

El mismo archivo en carpetas de socios distintos. Puede ser un documento que dos socios
comparten de verdad —apartar uno le dejaría a un socio sin él—, así que no se toca. Si es un
error de armado, la analista lo ve y decide.

### `! <ruta>: ya hay algo en Fuera del análisis/…`

El destino está ocupado. No se pisa: no se mueve ni uno ni otro.

### `todavía no hay db/manifiesto.json`

Las hojas en blanco salen de `sin_clasificar`, así que se apartan después de
`derivar-manifiesto.py`. Los duplicados no esperan: van antes de leer.

---

## `fusionar-extraido.py`

### `✗ no valida: cedula ... el digito verificador no cierra` · `formato ... y el declarado es ...`

**Corré `normalizar-vocabulario.py` antes de dar la extracción por mala.** Repara la
cédula cuando el propio paquete tiene la buena: busca una canónica de la que los dígitos
leídos sean prefijo, y sólo la escribe si el verificador cierra.

En P4 reparó 3 de 3 contra las cédulas escaneadas del mismo socio: una venía
partida como si fuera una cédula vieja de seis dígitos, y otra tenía cuatro dígitos.
Hasta correrlo, la ficha no validaba.

Si después de normalizar sigue sin cerrar, ahí sí es un dato para el analista: el
verificador descarta lecturas malas pero no dice cuál era la buena.

### `✗ ... YA ESTÁ EVALUADA`

La ficha ya está hecha. Si de verdad querés rehacerla, `--forzar`: descarta lo del
evaluador —se regenera desde `db/evaluado/`— y **conserva lo que tocó la analista**:
los datos que corrigió, los campos de GAPEV/SIGB que cargó, los controles que decidió,
las observaciones que aceptó, editó, descartó o ya envió, sus observaciones libres —con
la fecha en que salieron— y el `anulado`. Leé antes la sección de re-análisis de la
skill.

### `la relectura no trae dónde poner N dato(s) que corrigió la analista`

Un dato que corrigió la analista vale por el **papel** de donde salió, no por el número
de versión: va a la versión de la relectura que trae ese papel (`evidencia.archivo`),
aunque la relectura la haya renumerado. No tiene lugar cuando ninguna versión lo trae,
cuando el papel cambió de contenido (otro md5 con el mismo nombre) o, si el dato no dice
de qué papel salió, cuando los papeles de su versión cambiaron. Pegarlo ahí sería pegarlo
en otro documento.

La ficha no se escribe: mirá por qué la relectura lo nombró distinto. Si la relectura
está bien —la cooperativa reemplazó la página, por ejemplo—, **`--apartar`** escribe la
ficha y guarda esos datos en `db/sin-lugar/<unidad>.json` con su documento, versión,
campo, valor y motivo. No se pierden: `estado-paquete.py` no da el paquete por completo
hasta que la analista los vuelve a cargar en el visor. Y te lo dice antes de refundir,
así que no hay que descubrirlo por el rechazo.

Va a un archivo al lado y no adentro de la ficha porque el esquema no tiene dónde:
`archivos_sin_ubicar` es de S01, `bitacora` no guarda valores, `observaciones_libres` es
lo que se le manda a la cooperativa y `avisos` tiene un vocabulario cerrado.

---

## `cargar-sigb.py`

### `socio-NN.json: la planilla no trae al socio NN`

Ese socio no tiene renglón en la planilla: sus S03 y S30 le piden el dato a la analista
como siempre. Si sí solicita, que lo sume a la planilla y volvé a correr el script.

### `la planilla cambió (…) y la ficha ya está evaluada: no se pisa sin --forzar`

La analista corrigió la planilla después de evaluar. Si el cambio vale, `--forzar` y
**volver a evaluar** los controles que nombra: el veredicto que hay se hizo con el dato
viejo. Mientras tanto la ficha queda coherente con el dato anterior.

### `S30: la analista ya cargó el dato a mano — manda lo suyo`

Lo cargó en el visor antes de que llegara la planilla. Se respeta: ese control no usa
la planilla. Si quiere que la use, que borre lo que cargó.

---

## `estado-paquete.py`

### `✗ falta fundir: N ficha(s) con una lectura que no tienen`

Alguien volvió a correr un lector **después** de fundir, y lo que corrigió no está en
la ficha. **No se nota solo**: las dos cosas validan, cada una por su lado.

Pasó en P4: un extractor reabrió el F20, descubrió que la `X` estaba agregada
sobre el escaneo y lo escribió en su fragmento; el evaluador leyó la ficha vieja y dijo,
con razón, que ese dato no estaba.

Se compara **contenido**, no fechas: `fusionar-extraido.py` deja en
`db/evaluado/<unidad>/fundido.json` la huella de los fragmentos que fundió. Copiar el
paquete sin preservar las fechas no dispara esto. Las fichas fundidas antes de que
existiera `fundido.json` se miran por fecha, con diez minutos de margen.

Se arregla sin perder nada, porque las capas están separadas:

```bash
python "<plugin>/herramientas/fusionar-extraido.py" "<paquete>" --unidad <u> --forzar --aplicar
python "<plugin>/herramientas/cargar-gapev.py"      "<paquete>" --aplicar
# si estaba evaluada: su juicio es de la lectura anterior, así que se evalúa de nuevo
python "<plugin>/herramientas/preevaluar.py"        "<paquete>" --unidad <u> --aplicar
# el agente evaluador
python "<plugin>/herramientas/fusionar-evaluado.py" "<paquete>" --unidad <u> --aplicar
```

**No fundas el juicio que había**: es de la lectura anterior, y la ficha quedaría
«completa» con veredictos viejos. `fusionar-evaluado.py` lo rechaza, y `preevaluar.py`
lo aparta a `juicio-anterior.json` al abrir la ronda nueva. Lo que decidió la analista
no se pisa en ningún paso. Si la ficha todavía no estaba evaluada, alcanza con los dos
primeros, sin `--forzar`.

### `evaluar de nuevo N unidad(es): su juicio no se puede fundir`

Hay un `juicio.json` que la ficha no tiene, pero fundirlo estaría mal:

- **choca con `mecanico.json`**: el agente resolvió un control que ya había resuelto el
  script —no era de su `para_el_agente`—;
- **se hizo sobre otra lectura**: la ficha se volvió a fundir después de abrir la ronda.

`fusionar-evaluado.py` no lo funde —antes el choque no escribía, el juicio seguía ahí y
el estado repetía «falta fundir» sin salida—. Se abre otra ronda: `preevaluar.py`, el
agente evaluador y `fusionar-evaluado.py`.

La ronda dice sobre qué lectura se hizo sin pedírselo al agente: `preevaluar.py` anota
la huella en `mecanico.json` (`lectura`), y el `juicio.json` que el agente escribe al
lado es de esa ronda.

### `✗ falta fundir: N ficha(s) con un juicio del evaluador que no tienen`

El evaluador terminó y no se corrió `fusionar-evaluado.py` —la sesión se cortó en el
medio—. **No relances el evaluador**: su trabajo está en el disco, y es de la lectura que
tiene la ficha.

```bash
python "<plugin>/herramientas/fusionar-evaluado.py" "<paquete>" --unidad <u> --aplicar
```

Si `mecanico.json` es de antes de que la analista cargara un dato de GAPEV/SIGB, el
control no vuelve a `pendiente_dato`: queda en revisión humana, como lo deja el visor
cuando ella lo carga, y el fusionador lo canta. Para que lo juzgue el evaluador hace
falta otra ronda.

### `regenerar el visor`

Todas las fichas están evaluadas, pero `index.html` lleva adentro una versión anterior
de alguna —se refundió, se evaluó de nuevo—. La analista vería la de antes, y guardar
desde ahí pisaría lo nuevo. `generar-ficha.py` lo pone al día.

### `pedirle a la analista que vuelva a cargar … db/sin-lugar/<unidad>.json`

Una relectura dejó sin lugar datos que ella había corregido, y se refundió con
`--apartar`. Cada dato del archivo dice de qué documento, versión y campo era, el valor y
por qué no tuvo lugar. Cuando ella lo vuelve a cargar en el visor —el mismo valor, en ese
documento— deja de contar solo. Si decide que no va, se borra el archivo.

### `con avisos, que no bloquean`

Un aviso no es un error: un `hallazgo` vacío, un valor fuera del vocabulario.
`validar.py --avisos <ficha>` los lista. Lo que sí deja una ficha sin terminar es un
**problema**, y ahí el estado dice `corregir las fichas que no validan`.

La excepción es `cobertura` —la ficha no trae un control que el catálogo le exige—:
`validar.py` la dice como aviso, pero el estado **nunca da «completo» con un control
aplicable sin evaluar**. Separa dos casos por lo que dice `mecanico.json` de la unidad:

### `evaluados a medias` · `evaluar N socio(s) cuya evaluación quedó a medias`

Faltan controles que la ronda de la unidad abarcaba —`preevaluar.py` los resolvió o se
los dejó al agente—: el juicio vino incompleto. Se evalúa la unidad de nuevo.

### `evaluar sólo los controles que el catálogo sumó después de evaluar`

La unidad se evaluó entera y el catálogo sumó controles después: su ronda no los conocía.
Es S31 en las fichas de antes de 0.5.0. **No se rehace la unidad**: se abre una ronda
sólo con esos.

```bash
python "<plugin>/herramientas/preevaluar.py" "<paquete>" --unidad <u> --solo S31 --aplicar
# el agente evaluador, que ve sólo esos en `para_el_agente`
python "<plugin>/herramientas/fusionar-evaluado.py" "<paquete>" --unidad <u> --aplicar
```

Una ficha sin `mecanico.json` —de antes de `db/evaluado/`— no tiene ronda que diga qué
abarcó: todo lo que le falta cae en este caso, que evalúa justo eso.

### `pedirle a la analista: fecha_solicitud…`

Mientras falten unidades por leer, el pedido va **junto** con la tanda de lectura: leer
no usa la fecha. Recién bloquea cuando la lectura terminó, porque la ficha no se puede
fundir sin ella —el esquema la exige— ni evaluar.

Por lo mismo, `validar.py --extraccion` sobre un **fragmento** no la reclama: si
`paquete.json` todavía no tiene `fecha_solicitud` o `mes_carga`, lo dice como `nota`
(`-v`) y el fragmento valida. No es del lector ni lo puede corregir.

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

Usalo siempre que corrijas una extracción sobre una unidad ya evaluada. En P4
dijo que al F20 lo miran cuatro —C12, C13, C14 y C15— y el evaluador volvió sólo por esos.

---

## Lo que ningún script detecta y conviene mirar

- **El evaluador enumerando mal un criterio.** En P4 resolvió S19 como
  `no_exigible` enumerando tres de las cuatro categorías que el criterio lista, y se
  saltó justo la que aplicaba. Lo encontró `comparar-fichas.py` contra la corrida
  anterior; sin eso pasaba.
- **Una contradicción interna de la ficha.** Un campo en `true` y su propia `nota`
  diciendo lo contrario. El evaluador tiene que reportarlo, no abrir el PDF para
  resolverlo.
