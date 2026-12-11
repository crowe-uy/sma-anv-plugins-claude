---
name: analizar-paquete
description: >-
  Analiza un paquete de subsidio entero de la ANV, de punta a punta — prepara los documentos,
  lee y nombra las páginas, extrae los datos, resuelve los controles y deja el visor armado.
  Usala cuando pidan "analizá el paquete X", "revisá esta cooperativa entera", "procesá
  COVIEJEMPLO 12" o le den una carpeta de paquete sin decir qué hacer con ella. Es reanudable: si
  se corta, volver a invocarla retoma donde estaba.
argument-hint: "<carpeta del paquete>"
---

# Analizar un paquete entero

La puerta de entrada. Lleva un paquete desde la carpeta que llegó por correo hasta el
visor que abre el analista, delegando cada etapa en sus propios subagentes.

**No analices nada en esta conversación.** Tu trabajo es decidir qué falta, pedirle al
analista lo que sólo él sabe, lanzar los agentes y resumir. Leer documentos con visión
le arruina el contexto a la orquestación, que es justo lo que no puede perderse.

## La regla

**El estado vive en el disco, no en tu cabeza.** No lleves la cuenta de qué lanzaste:
preguntale al disco cada vez.

```bash
python "<plugin>/herramientas/estado-paquete.py" "<paquete>"
```

Devuelve, entre otras cosas, un renglón `siguiente:` que dice qué hacer ahora. Hacé
eso, volvé a correrlo, repetí. Cuando diga «nada: el paquete está completo», terminaste.

Esto importa de verdad: una corrida de P3 perdió 18 agentes en vuelo cuando se
acabó la sesión, y sobrevivieron sólo las fichas ya escritas. Si llevaras la cuenta en
tu contexto, ese corte habría costado el paquete entero. Así, volver a invocar la skill
retoma exactamente donde estaba.

## Una sola sesión por paquete

`estado-paquete.py` toma un candado en `db/.sesion` y **sale con error si otra
sesión está trabajando en el mismo paquete**. No lo esquives.

El límite de tokens es **por cuenta**, no por sesión. Dos sesiones sobre el mismo
paquete no se estorban en el disco —cada una escribe lo suyo— pero suman contra
el mismo techo, y no hay ninguna señal de que está pasando hasta que no queda
nada. Medido: de 3.142 M de tokens gastados en un paquete, **2.262 M —el 72%— los
puso una segunda sesión que nadie sabía que estaba corriendo**.

El candado se vence solo a los 25 minutos sin refrescarse, así que una sesión que
se cortó no deja el paquete bloqueado. Si estás seguro de que la otra ya no
existe:

```bash
python "<plugin>/herramientas/estado-paquete.py" "<paquete>" --liberar
```

Y si el paquete es grande, **decíselo al analista antes de empezar**: un paquete
de 40 socios no entra en una sesión junto con otra cosa.

## Esperar no consume turnos

**Entre lanzar una tanda y recibir su última notificación: cero llamadas de
herramienta y cero mensajes de texto.** Las notificaciones te despiertan solas.
No hay nada que hacer en el medio, y hacer algo cuesta.

Lo que está **prohibido** mientras una tanda está en vuelo, y es prohibido porque
se hizo:

- `sleep` en Bash como reloj —incluso compuesto, `sleep 590; <algo>`—;
- sondear el disco —`find | wc -l`, `ls`, volver a correr `estado-paquete.py`—
  para ver si ya terminaron;
- `ListAgents` para ver si siguen vivos;
- y sobre todo **escribir «Esperando.»**, que parece gratis.

No es gratis, y esto está medido sobre el transcript de la corrida que agotó el
límite diario y semanal de una cuenta:

| | |
|---|---|
| tokens de la sesión | **840,9 M** en 1h30 |
| de eso, **leído de caché** | 838,1 M |
| de eso, **salida** | 1,0 M — el **0,12%** |
| turnos | 1.723 |
| **mediana por turno** | **491,8 k** |
| turnos de más de 400k | 1.112 — el **82% del total** |
| `sleep 590` | **320 veces** |
| «Esperando.» | **317 veces** |
| `ListAgents` | 79 |
| llamadas a `Agent` | **100**, para 40 socios |

Leelo dos veces: **los agentes no fueron el problema.** Cien llamadas para 40
unidades es un reparto sano. Lo que costó la sesión fueron ~640 turnos de espera,
cada uno re-leyendo medio millón de tokens de contexto para no hacer nada.

Un turno **no cuesta lo que responde**: cuesta el contexto entero que arrastra.
La salida de toda la sesión fue el 0,12% del gasto.

Si una tanda parece colgada, la respuesta no es sondear: es esperar la
notificación. Si de verdad se cortó, la próxima invocación de la skill lo ve en
el disco y relanza sólo lo que falta.

## El trabajo va en dos etapas

**Leer → evaluar**, y la frontera entre ellas es el punto del diseño: leer dice qué es cada
página y escribe lo que dicen los documentos, evaluar resuelve los controles leyendo esos
datos **sin volver a abrir una página**. Si un control sale mal, casi siempre es porque un
dato no se guardó, no porque alguien razonara mal.

Eran tres. La primera era clasificar, una pasada propia que sólo reconocía formularios para
decidir con qué modelo leerlos después, y se fundió con la segunda: era mirar cada página
dos veces con visión —el clasificador recibía los `.jpg`, no los PDF, así que era visión
por construcción— para producir un ruteo medido en 91,7% sonnet y 6,6% opus, que la pasada
siguiente contradecía en 15 archivos de 946. Ahora el ruteo no es una precondición sino un **diferimiento**: el lector nombra
mientras lee, y lo que no le toca lo pasa con el nombre puesto.

Y **nada que pueda decidir un script llega a un agente**: el ruteo de modelos sale de la
tabla `modelos` del diccionario, el andamiaje de las fichas lo ponen los fusionadores, y
`preevaluar.py` resuelve sin agente los controles que no necesitan criterio —13 de los 25
del cabezal, 7 de los 30 de cada socio—.

**Cuando un script te diga algo raro, está en `$PLUGIN/referencia/senales.md`**: qué
significa cada aviso y qué hacer con él. Todos salieron de una corrida que salió mal.

---

## 1. Preparar

```bash
python "<plugin>/herramientas/preparar-paquete.py" "<paquete>" --aplicar
```

Renderiza los PDF que no tengan `.jpg` al lado —un paquete que llega sólo en PDF es
ilegible para visión hasta que eso pasa—, busca duplicados y archivos mal ubicados por
MD5, **revisa si algún PDF trae anotaciones**, **aparta la impresión del padrón de GAPEV
y la carga**, **toma la fecha de solicitud, el mes de carga y el régimen de la planilla
de SIGB** si está, y escribe `db/paquete.json`. No gasta tokens y es idempotente.

Lo del padrón importa y está medido: no es un recaudo, su dato lo saca un script de la
capa de texto, y mientras estuvo en el área de lectura un lector le gastó **38 páginas de
visión** —unos 129k tokens— para escribir 38 veces «esto es GAPEV, no es un recaudo».
Ese paquete además nunca se había parseado, así que pagó la lectura cara y no cobró el
beneficio: C03, C04, C10 y S05 seguían sin dato con el PDF ahí desde el principio.

### Apartar los duplicados exactos

```bash
python "<plugin>/herramientas/apartar-sobrantes.py" "<paquete>" --aplicar --solo duplicados
```

Mueve a `Fuera del análisis/` —sin borrar— las copias exactas que `preparar-paquete.py` encontró,
dejando un ejemplar. Va **antes de leer**, así ningún lector gasta una página en un duplicado. No
pide confirmación: guarda un `LEEME.txt` y un `apartados.json` en esa carpeta, y el visor no los
muestra. Guardate el resumen que imprime: se lo contás a la analista al final.

Contale al analista lo que encontró. Y si aparece **`✗ N PDF con ANOTACIONES`**, leé
`$PLUGIN/referencia/senales.md` antes de seguir: es texto o trazos dibujados encima del
documento que el render imprime como si fueran tinta, y es lo único de esta etapa que
puede cambiar el veredicto de un control.

## 2. Pedir lo que sólo sabe el analista — y leer mientras contesta

`fecha_solicitud` y `mes_carga` no salen de lo que manda la cooperativa: los anota la
analista en la **planilla de SIGB** (ver abajo), y el paso 1 ya los tomó de ahí. **Si
`preparar-paquete.py` dijo `planilla de SIGB: …` y no dijo `falta cargar`, no le
preguntes nada: ya están.** Lo que sigue es para cuando la planilla no vino o no los
trae.

**Preguntá y seguí: no te quedes esperando la respuesta.** Leer no usa la fecha
para nada, así que la etapa 3 puede arrancar en el mismo mensaje en que preguntás.
La fecha recién hace falta para evaluar.

Medido sobre una corrida real: **42 de los 115 minutos** que tardó el paquete
fueron la sesión esperando que el analista contestara la fecha, con el disco
quieto. El pipeline tardó 43; la espera, 42.

**La fecha de solicitud es el dato de mejor rendimiento de todo el proceso.** Medido
sobre 34 socios: mientras fue un supuesto, S28 quedó en revisión humana en 23 casos,
S23 en 19 y S17 en 18. Confirmarla descarga decenas de controles de un saque.

Si el analista no la tiene a mano, se sigue igual con un supuesto, pero **dejándolo
dicho**. Para cargarla:

```bash
python "<plugin>/herramientas/preparar-paquete.py" "<paquete>" --aplicar \
       --fecha-solicitud 2026-11-07 --mes-carga 2026-12
```

El **régimen** no se lo pidas: sale de la planilla de SIGB, y sin planilla lo lee el
cabezal del F20 y lo escribe un script en el paso 4. Pedírselo invita a que diga uno y
el documento diga otro.

### La planilla de SIGB

La analista completa `plantillas/Planilla Sigb.xlsx` —la que viaja con el plugin— y la
deja **en `DOCS/`, con los documentos de la cooperativa** (también se encuentra si queda en la raíz). Trae la cooperativa, el régimen, la cuota del préstamo,
el calculador, la fecha de solicitud, el mes de carga y un renglón por socio con el tipo
de trámite, la fecha de la última modificación y si está al día. Se reconoce por
contenido, no por nombre, y el `.docx` de antes se sigue leyendo; si están los dos, gana
la planilla.

Con ella, C19 y S30 los resuelve `preevaluar.py` y C11 y S03 el evaluador, en vez de
quedar en «falta el dato de SIGB». **Si no vino, se sigue igual**: la fecha y el mes se
piden como arriba, y esos cuatro controles le piden el dato a la analista en el visor,
como siempre. Si llega a mitad de camino, volvé a correr el paso 1 —con `--propagar` si
ya hay fichas— y después `cargar-sigb.py "<paquete>" --aplicar`.

Lo que se pase por línea de comandos manda sobre la planilla, y lo que ya estaba en
`paquete.json` también; si difieren, el script lo dice. **Si el F20 dice otro régimen que
la planilla, no lo pises: decíselo a la analista.**

### El padrón de GAPEV

Es el dato que descarga más controles después de la fecha de solicitud, y **ya no
hay que pedirlo ni acordarse de correrlo**: si el PDF está en el paquete,
`preparar-paquete.py` lo detecta por contenido, lo parsea y lo carga. Era manual
y opcional, y por eso no pasaba.

**El PDF se queda donde esté.** No se mueve ni se renderiza: lo excluye del área
de lectura `lee: script`, que `gapev` declara en `catalogo/documentos.yml`, y no
su ubicación. Antes se lo apartaba a `db/gapev-fuente/` y desaparecía de donde la
analista lo había dejado.

Si llega después —la analista lo trae a mitad de camino— alcanza con volver a
correr el paso 1, que es idempotente. Y a mano, si hace falta, un solo comando:

```bash
python "<plugin>/herramientas/cargar-gapev.py" "<paquete>" --aplicar
```

Busca el PDF en el paquete **por contenido**, lo parsea y escribe
`documentos.gapev`: el cabezal, las autoridades, el correo oficial, los
certificados y el total de socios en la ficha de la cooperativa, y el núcleo de
cada socio en la suya. Si hay más de un padrón, o si querés uno en particular,
pasale la ruta como segundo argumento.

El parser **canta cualquier renglón que no sepa leer** —no adivina—, y lo que
canta queda de `nota` del documento, que el visor dibuja arriba de la sección.

Tiene que correr **después de `fusionar-extraido.py` y antes de `preevaluar.py`**
—el porqué del «después de fundir» está más abajo, en el paso 4—. Con el
documento escrito, ocho controles —C03, C04, C05, C10, C18, S05, S09, S10— dejan
de ser preguntas para la analista y los resuelve el evaluador cruzando datos.
**C01 sigue siendo pregunta**: necesita de qué casilla *llegó* el correo, y eso
vive en Outlook, no en el paquete.

**Un paquete puede traer el padrón más de una vez, y con otro nombre.** En uno del
corpus llegó dos veces: como `GAPEV.pdf` y, dentro de `DOCS/`, con el nombre de un
documento del catálogo y md5 distinto. Por eso la detección es por contenido —tres
cadenas de la página 1, las mismas que el parser necesita— y no por nombre ni por
«cuál fue el archivo que alguien pasó». Medido: 5 de 948 PDF del corpus, cero
falsos positivos.

**Si el padrón llegó como Word con capturas de pantalla**, no hay tabla que
transcribir y en esta máquina no hay OCR. Hay un conversor que hace la mitad
determinista —saca el cabezal del texto y rotula cada captura con su socio,
verificando el rótulo contra el inventario— y deja la lectura para una tanda con
visión:

```bash
python "<plugin>/herramientas/convertir-docx-gapev.py" "<paquete>" --aplicar
```

**Carga sólo hechos transcriptos, nunca un veredicto.** La fecha de fin de
actuación de las autoridades, la vigencia del certificado, el total de socios y
los integrantes del padrón de cada socio. Lo que es una **comparación** —si el
correo salió de la casilla oficial, si las autoridades coinciden con las firmas,
si el padrón coincide con el núcleo— no se carga: esa la hace la analista, y
queda en `pendiente_dato` como corresponde.

## 3. Leer — un agente por unidad

```
python "<plugin>/herramientas/estado-paquete.py" "<paquete>"   # lista las tandas
agente lector (sonnet), uno por unidad  ->  db/extraido/<unidad>/lectura.json
```

**Un lector mira una unidad, no el paquete.** Leer una página con visión cuesta unos 3,4k
tokens: las 285 de P8 no entran en la ventana de un agente. Así que van el cabezal
por un lado y cada socio por el suyo.

El lector **nombra y extrae en el mismo acto**: abre cada página una vez, dice qué
documento es y escribe sus datos. Antes eran dos pasadas —un clasificador que reconocía y
un extractor que leía— y eso era mirar cada página dos veces con visión, porque el
clasificador no recibía PDF sino los `.jpg` renderizados. Lo que la primera pasada producía
era el ruteo de modelos, medido en 91,7% sonnet y 6,6% opus —casi constante—, y la segunda
lo contradecía: en un paquete de 946 páginas hubo **15 archivos** donde el extractor, que
leyó el contenido, nombró otro documento que el clasificador, que había ojeado.

## 4. Los diferidos — sólo lo manuscrito, con el modelo caro

```
python "<plugin>/herramientas/estado-paquete.py" "<paquete>"   # dice qué unidades difirieron
agente lector con model=opus  ->  db/extraido/<unidad>/diferidos.json
python "<plugin>/herramientas/fusionar-extraido.py"      "<paquete>" --aplicar
python "<plugin>/herramientas/cargar-gapev.py"           "<paquete>" --aplicar   # el padrón, DESPUÉS de fundir
python "<plugin>/herramientas/cargar-sigb.py"            "<paquete>" --aplicar   # la planilla de SIGB, ídem
python "<plugin>/herramientas/normalizar-vocabulario.py" "<paquete>" --aplicar
python "<plugin>/herramientas/derivar-manifiesto.py"     "<paquete>" --aplicar
```

**`cargar-gapev.py` va después de fundir, siempre.** En un análisis de cero el paso 1
corre antes de que exista ninguna ficha, así que el padrón no tiene dónde cargarse y se
saltea. Sin esta línea los ocho controles que se resuelven contra él —C03, C04, C05, C10,
C18, S05, S09, S10— quedan sin dato. Es idempotente: si ya está cargado, no lo pisa.
**`cargar-sigb.py` va al lado, por lo mismo**: sin él C11, C19, S03 y S30 siguen
pidiéndole a la analista lo que ella ya escribió en la planilla.

El lector no lee lo manuscrito: lo **difiere**, con el documento ya nombrado. Esta tanda
lee sólo eso —del orden del 7% de las páginas— y es lo que hace que el modelo caro se
pague por las páginas que lo necesitan y no por el tipo de documento, que era un proxy.

**Esta tanda se lanza sólo para las unidades que difirieron algo**, y no hay que
adivinarlo: el fragmento de lectura declara `diferidos` siempre, vacío incluido, y
`estado-paquete.py` genera la tanda sólo cuando no está vacío. Una unidad sin manuscritos
no espera a nadie. Con el ruteo predicho eso no se podía expresar — el grupo
`<unidad>/opus` existía o no según lo que un clasificador hubiera adivinado.

**El `model: opus` hay que pasárselo al agente al lanzarlo**, en el parámetro `model` de
la llamada. Esto es fácil de olvidar y **no se nota**: un agente sin `model` hereda el del
orquestador y el trabajo sale bien igual — sólo que leyendo con un modelo que la tabla no
eligió. Pasó: una corrida entera de P4 se hizo así. La tabla del diccionario no se
aplica sola.

**`normalizar-vocabulario.py` no es opcional.** Lleva los valores al vocabulario que
declara el diccionario y repara las cédulas mal escritas **contra las buenas del propio
paquete** — sólo cuando el verificador cierra, nunca adivinando. En P4 reparó 3
de 3 y hasta entonces la ficha de ese socio no validaba.

**Después de `derivar-manifiesto.py`**, las hojas en blanco:

```bash
python "<plugin>/herramientas/apartar-sobrantes.py" "<paquete>" --aplicar --solo en-blanco
```

Aparta lo que los lectores dejaron en `sin_clasificar` como hoja en blanco. Una página **ilegible no
se aparta**: se observa. Guardate también este resumen.

**`derivar-manifiesto.py` va al final**, cuando ya se leyó todo: proyecta
`db/manifiesto.json` desde los fragmentos y chequea lo que un fragmento solo no puede ver
—que ninguna página del disco quede sin nombrar, que ninguna se lea dos veces, y que dos
páginas no sean la misma byte a byte—. Si se queja, no sigas: **volvé a leer la unidad que
marca.** Los avisos y qué hacer con cada uno están en `$PLUGIN/referencia/senales.md`.

**El cabezal va en la MISMA tanda que los socios, no antes.** Fija el régimen, del
que dependen C16–C19 y C20, pero eso se necesita para *evaluar*, no para leer:
nada de lo que lee un lector de socio depende del cabezal.

Dejarlo para después cuesta reloj y está medido: en una corrida el cabezal se
extrajo **19 minutos tarde** porque hubo que reclasificarlo, y como la etapa
termina cuando termina el último, esos 19 minutos se los comió el paquete entero.

Cuando vuelva, escribí el régimen —**sólo si la planilla de SIGB no lo trajo**:
`estado-paquete.py` y `paquete.json` dicen si ya está—:

```bash
python "<plugin>/herramientas/preparar-paquete.py" "<paquete>" --aplicar \
       --regimen propietarios --propagar
```

### La compuerta, antes de evaluar

```bash
python "<plugin>/herramientas/cobertura-datos.py" "<paquete>" --detalle
```

Dice si los datos extraídos alcanzan para resolver los controles, y distingue **el hueco
real** —el documento está y le falta el campo— **de la ausencia**, que es una respuesta.
Si marca más de 2 huecos en una ficha, conviene rehacer esa extracción antes de gastar un
evaluador.

## 5. Evaluar — sin agente lo que se pueda, y un evaluador por unidad

```bash
python "<plugin>/herramientas/preevaluar.py" "<paquete>" --aplicar
```

Resuelve sin gastar un token lo que no necesita criterio: lo que el régimen excluye, lo
que compara contra una versión que no existe, y lo que depende de un dato de GAPEV que la
analista todavía no cargó. Y arma los `campos_analista` para que el visor dibuje dónde
cargarlos.

**Un socio sin Formulario F21 no se sigue analizando**: `preevaluar.py` deja a S04 observado
—«No se presentó el Formulario F21 del socio N»— y a todos los demás controles del socio sin
evaluar (`no_exigible`: «No se evalúa: falta el Formulario F21, que se observa»). Lo mismo
vale, control por control, para un documento que el control `requiere` y no llegó. Cuando a
una unidad no le queda nada en `para_el_agente`, `preevaluar.py` deja un `juicio.json` vacío
y **no hace falta lanzar un evaluador**: va directo a `fusionar-evaluado.py`.

```
agente evaluador (sonnet), uno por unidad  ->  db/evaluado/<unidad>/juicio.json
python "<plugin>/herramientas/fusionar-evaluado.py" "<paquete>" --aplicar
```

El evaluador **no abre un solo documento**: lee la ficha. El fusionador deriva `efecto`,
`decide`, `confianza` y `evaluado_en` —no se los pide al agente, que los calculaba a mano
y los erraba en la mitad de los casos— y recalcula por su cuenta C06, C17 y S08, cantando
si el agente concluyó otra cosa.

**Después de fundir, lo que no se le pide.** Si el evaluador marcó `documentos_que_sobran` —un papel válido
del catálogo que a esa persona no le corresponde—, el fusionador deja la marca `apartado` en la ficha y
este paso mueve los archivos, sin confirmación. Va **antes de generar el visor**, que ya no lo muestra:

```bash
python "<plugin>/herramientas/apartar-sobrantes.py" "<paquete>" --aplicar --solo no-pedidos
```

Las rutas de la ficha pasan a apuntar a `Fuera del análisis/…`, así que nada queda roto, y la observación
que menciona el papel (S22) sale igual. Guardate el resumen: se lo contás a la analista al final.

**Si el catálogo sumó controles después de evaluar** —S31 en las fichas de antes de
0.5.0—, `estado-paquete.py` lo dice y los nombra: no rehagas la unidad, evaluá sólo esos.

```bash
python "<plugin>/herramientas/preevaluar.py" "<paquete>" --unidad <u> --solo S31 --aplicar
# el agente evaluador: en `para_el_agente` ve sólo esos
python "<plugin>/herramientas/fusionar-evaluado.py" "<paquete>" --unidad <u> --aplicar
```

`fusionar-evaluado.py` lee la ronda `solo` en `mecanico.json` y deja el resto de la ficha
como estaba. Distinto es **una evaluación a medias** —le faltan controles que su propia
ronda abarcaba—: ahí sí se evalúa la unidad.

**Si corregís una extracción después de evaluar**, no relances el evaluador entero:

```bash
python "<plugin>/herramientas/reevaluar.py" "<paquete>" --unidad <u> --documento <tipo>
```

Da exactamente qué controles miran ese documento. El resto sigue valiendo.

## 6. El visor

```bash
python "<plugin>/herramientas/generar-ficha.py" "<paquete>"
python "<plugin>/herramientas/abrir-paquete.py" "<paquete>"
```

Lo segundo lo sirve desde localhost, que es lo que le permite al visor **escribir las
fichas solo**, sin pedir carpeta ni descargar nada.

El visor queda en `db/index.html`, no en la raíz: ahí la analista lo abría con doble clic, y
así no guarda. En la raíz queda **`Abrir visor.cmd`**, que hace lo mismo que el segundo comando.
**Decíselo a la analista al terminar**: para volver a abrir el paquete más tarde, doble clic en
`Abrir visor.cmd`; no hace falta pedírselo a Claude.

El visor lleva las fichas adentro. Si alguna cambia después de generarlo —se refundió,
se evaluó de nuevo—, `siguiente:` dice **«regenerar el visor»** y no «completo»: guardar
desde uno viejo pisaría lo nuevo.

**Una lectura nueva sobre una ficha ya evaluada** se refunde y se **evalúa de nuevo**
—`siguiente:` lo dice entero—: su juicio era de la lectura anterior, y
`fusionar-evaluado.py` no lo funde. Si la relectura deja sin lugar un dato que corrigió
la analista, `siguiente:` pide `--apartar`, y el dato queda en `db/sin-lugar/<unidad>.json`
hasta que ella lo vuelve a cargar.

---

## Re-analizar un paquete ya hecho

El estado se deriva del disco, así que mientras las fichas viejas estén ahí el renglón
`siguiente:` dice «completo» y no hay nada que lanzar.

```bash
python "<plugin>/herramientas/preparar-paquete.py" "<paquete>" --rehacer --aplicar
```

Archiva —no borra— fichas, manifiesto y fragmentos en `db/anterior-<sello>/`, y conserva
`db/paquete.json`, que es identificación y no producto del análisis.

**Cuando termines, compará contra lo archivado:**

```bash
python "<plugin>/herramientas/comparar-fichas.py" "<vieja>.json" "<nueva>.json"
```

Compara **por juicio** —qué observa, qué deriva, qué cumple—, no por texto, porque la
extracción no es determinística y un diff de texto no sirve para nada. En P4
encontró que el evaluador nuevo se había salteado una de las cuatro categorías de un
criterio. Sin eso, esa regresión pasaba.

## Los agentes devuelven una línea

**Un agente te contesta `listo`, o `no pude — <qué pasó>`. Nada más.**

No le pidas un resumen, ni los totales, ni qué le llamó la atención. Todo lo que
encontró ya está en la ficha o en el manifiesto —`hallazgo`, `nota`,
`corroborado`, `motivo_baja`, `sin_clasificar[].motivo`— y el informe final lo
arma un script leyendo eso.

**Vos no le crees: verificás.** Después de cada tanda, `validar.py` sobre lo que
escribieron y `estado-paquete.py` para saber qué sigue. Es el mismo principio de
arriba: el estado vive en el disco. La palabra de un agente sobre si su trabajo
validó es peor que el chequeo.

La única excepción es un renglón `falta: <documento>.<campo> (<tipo>) — <para
qué>`, cuando el documento declara un dato que el diccionario no puede guardar.
Eso no tiene dónde escribirse, por definición. Juntalos y pasámelos al final.

Esto es la mitad del problema de costo: un informe de agente queda en tu contexto
para siempre y cada turno posterior lo arrastra. Con 87 informes adentro, cada
turno costaba medio millón de tokens.

## Lanzá la tanda en un solo mensaje

`estado-paquete.py` lista **todos** los grupos pendientes de una etapa de una
vez. Lanzalos **en un único mensaje, con varias llamadas a la vez** — no uno por
turno.

```bash
python "<plugin>/herramientas/estado-paquete.py" "<paquete>" --json
```

Te da el array `grupos` con `unidad`, `modelo` y `hecho`. Los que tengan
`hecho: false` son independientes entre sí: van juntos.

Por qué importa, medido: una corrida lanzó 13 agentes de uno en uno, 3 segundos
aparte, **gastando 13 turnos en lanzar**. Los agentes quedaron concurrentes
igual —eso no cambia— pero a 89 k el turno son 1,16 M sólo en el acto de
lanzar, y a 491 k serían 6,4 M. Agrupados en 3 turnos: 270 k.

Y vale para todo, no sólo para los agentes: **dos comandos que no dependen uno
del otro van en el mismo mensaje.** Medido sobre una sesión entera: 582 llamadas
a herramienta en 582 turnos, exactamente 1,00 por turno, con medio millón de
costo fijo cada uno. Es el ahorro más grande que queda y no requiere cambiar
nada del diseño.

**Lo que NO se agrupa son las etapas.** El lector de diferidos necesita el fragmento
fundido y el evaluador la ficha extraída: eso es una dependencia real. Dentro de
una etapa, todo junto.

## Las tandas

**Lanzá 5 o 6 a la vez, no 18.** El tope técnico es 20, pero eso no es la razón
para usarlo.

Dieciocho agentes en paralelo **no cambian el total** de tokens: el trabajo es el
mismo. Lo que hacen es dos cosas malas. Concentran todo el gasto en una ventana
corta, así que el límite de la cuenta se agota antes de que el paquete termine. Y
se estorban entre sí: la primera tanda de 18 tardó **horas de reloj** para el
mismo trabajo que después hicieron tandas de 6 en mucho menos.

Es una regla de ritmo, no de costo.

Las tandas van **dentro de cada etapa**, nunca mezcladas: el lector de diferidos necesita el
manifiesto fundido, y el evaluador la ficha extraída.

Entre tanda y tanda, volvé a correr el estado. Si algo no quedó, aparece ahí y se relanza
sólo eso.

**Si una carpeta de socio tiene `Obs/`, salteala y decilo.** Es un reenvío: el esquema y
el visor lo soportan —pestañas de versión, diff, alertas de cambio no pedido— pero todavía
no hay quién produzca esa versión nueva. Lanzarlo igual hace que el agente lea páginas y
se detenga a mitad.

## Qué contarle al analista al final

```bash
python "<plugin>/herramientas/informe-paquete.py" "<paquete>"
```

**No lo armes de memoria.** El script lo arma leyendo **las fichas y el
manifiesto**, que es donde están los datos. Hasta ahora lo reconstruía el
orquestador sobre decenas de informes de agente leídos muchos turnos antes: era
la pieza más frágil del proceso entero, y es justo la única que el analista
recibe.

Lo que el script no sabe y vos sí, agregalo a mano. Lo que importa es esto:

- **el régimen y la fecha de solicitud** que se usaron, y si la fecha era un supuesto;
- **qué socios quedaron observados y por qué** — una línea cada uno;
- **las consultas de GAPEV y SIGB**, que el estado lista separadas entre las del cabezal y
  las de cada socio. **Son muchas más de las que parecen**: en un paquete de 9 socios son
  7 del cabezal más 5 por socio, 52 en total. Es el trabajo concreto que le queda;
- qué quedó en revisión humana y por qué — sobre todo lo que derivó **por confianza baja**,
  que es donde tiene que mirar la página;
- **lo que apareció dibujado encima de un documento**, si lo hubo: qué dice, en qué página
  y cuándo se agregó. Es lo único de todo el análisis que puede ser una adulteración, y la
  decisión es suya;
- lo raro que encontró el inventario: duplicados, páginas repetidas byte a byte, carpetas
  con el número equivocado, documentos de un socio en la carpeta de otro;
- los socios salteados por tener `Obs/`;
- **lo que se apartó**, con su motivo, tal como lo imprimieron los dos pasos de `apartar-sobrantes.py`:
  qué archivo, por qué salió (duplicado exacto de cuál, hoja en blanco, o papel que no es ningún
  documento del catálogo) y que quedó en `Fuera del análisis/`. **Y los documentos que sobran**
  —el paso `--solo no-pedidos`—: cuál era, de quién y el motivo que escribió el evaluador («presentó
  una DJ de ingresos informales por un ingreso de monotributo»); la observación que lo menciona sigue
  saliendo. La analista no tuvo que confirmar
  nada, así que tiene que enterarse acá. Decile también que puede abrir esa carpeta, y que si un
  papel apartado resulta ser un documento válido alcanza con que lo pida: se devuelve a su lugar con
  `apartar-sobrantes.py "<paquete>" --aplicar --devolver "<ruta>"` y se vuelve a leer la unidad a la
  que pertenece.

## Si algo se corta

Volvé a invocar la skill sobre el mismo paquete. El estado se deriva del disco: lo
hecho no se rehace, lo que falta se retoma. No hace falta pasarle nada especial ni
recordar dónde iba.
