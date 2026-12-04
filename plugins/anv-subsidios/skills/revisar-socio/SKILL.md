---
name: revisar-socio
description: >-
  Analiza los recaudos de un socio de una cooperativa de vivienda para el subsidio a la cuota
  de la ANV y escribe su ficha JSON con los controles S01–S30. Usala cuando pidan "revisar el
  socio 43", "analizá la carpeta del socio", "hacé la ficha de este socio" o similar, sobre
  una carpeta de un paquete de subsidios.
argument-hint: "<socio> [carpeta del paquete]"
---


# Revisar un socio

Produce `<paquete>/db/socio-NN.json`: los datos de los recaudos extraídos al vocabulario
del diccionario, y los 30 controles S01–S30 resueltos.

**Es el mismo pipeline que `analizar-paquete`, acotado a una unidad.** No hay un camino
corto distinto: clasificar → extraer → evaluar, con `--unidad socio-NN` en cada script.
Lo que cambia es el alcance, no el método.

No analices nada en esta conversación: leer páginas con visión le arruina el contexto a
todo lo demás.

## Lo que hace falta antes de lanzar

Corré el estado, que te dice todo de una:

```bash
python "<plugin>/herramientas/estado-paquete.py" "<paquete>"
```

Si sale con error diciendo que **otra sesión tiene el paquete**, pará: el
límite de tokens es por cuenta y dos sesiones suman contra el mismo techo.
El candado de `db/.sesion` se vence solo a los 25 minutos; si estás seguro de
que la otra ya no existe, `--liberar`.

Si falta `db/paquete.json`, corré primero `preparar-paquete.py "<paquete>" --aplicar`:
renderiza los PDF que no tengan `.jpg` —sin eso el agente no puede leer nada—, detecta
duplicados y archivos de otro socio por MD5, y arma el archivo. No gasta tokens.

Los datos del paquete salen de `db/paquete.json`. Si alguno falta, **preguntáselo al
analista** — no lo inventes:

| dato | para qué | de dónde sale |
|---|---|---|
| `fecha_solicitud` | **el que más pesa**: es la referencia de S14, S16, S17 y S18, y su efecto está medido — con la fecha como supuesto, S28 derivó a revisión en 23 de 34 socios, S23 en 19 y S17 en 18 | el día del correo con que la cooperativa manda la solicitud |
| `mes_carga` | obligatorio en la ficha | el mes en que se aplicará el subsidio, `AAAA-MM` |
| `cooperativa` y `departamento` | obligatorios en la ficha | `paquete.json`; es el nombre de la carpeta |
| `regimen` | no gatilla ningún control de socio, pero va en la ficha | lo fija el cabezal, no el analista |

Si la fecha figura como supuesto —`fecha_solicitud_confirmada: false`— **decíselo a los
agentes**: van a resolver los controles sensibles a la ventana dejando constancia de qué
cambiaría con otra fecha, en vez de afirmar de más.

**El cabezal tiene que estar hecho.** `db/cooperativa.json` fija el régimen y deja
resueltas discrepancias entre el Acta y el F20 que le ahorran falsos positivos al socio.
Si no está, usá `revisar-cooperativa` primero.

**Si la carpeta del socio tiene una subcarpeta `Obs/`, pará.** Es un reenvío: el esquema
y el visor lo soportan —pestañas de versión, diff— pero todavía no hay quién produzca esa
versión nueva. El procedimiento está escrito en `$PLUGIN/referencia/ficha-json.md`,
sección «Cómo se revalida un reenvío». Decíselo al analista y no lances nada: si lanzás,
el agente se detiene a mitad por indicación del protocolo, después de leer páginas al
pedo.

## Las tres etapas, sobre esta unidad

```bash
# 1. clasificar — un agente clasificador (sonnet) sobre la carpeta del socio
python "<plugin>/herramientas/validar.py" --estricto "<paquete>/db/manifiesto/socio-NN.json"
python "<plugin>/herramientas/fusionar-manifiesto.py" "<paquete>" --aplicar

# 2. extraer — un agente extractor por modelo que el manifiesto haya asignado
python "<plugin>/herramientas/fusionar-extraido.py" "<paquete>" --unidad socio-NN --aplicar
python "<plugin>/herramientas/normalizar-vocabulario.py" "<paquete>" --aplicar
python "<plugin>/herramientas/cobertura-datos.py"   "<paquete>" --detalle     # la compuerta

# 3. evaluar
python "<plugin>/herramientas/preevaluar.py" "<paquete>" --unidad socio-NN --aplicar
#    un agente evaluador (sonnet), que NO abre documentos
python "<plugin>/herramientas/fusionar-evaluado.py" "<paquete>" --unidad socio-NN --aplicar
```

**Ojo con `fusionar-manifiesto.py`**: funde el paquete entero y se queja de las unidades
que nadie clasificó. Con una sola unidad eso es esperable — lo que importa es que la suya
esté, y el trozo se valida solo con `validar.py --estricto` sobre
`db/manifiesto/socio-NN.json`.

### Qué pasarles en el prompt

- **`$PLUGIN`** resuelto, no la variable: el agente corre en otro contexto y puede no
  expandirla. **`$PAQUETE`** en absoluto. Y **la unidad**, `socio-NN`.
- Al **extractor**: nada del contenido —el manifiesto ya dice qué archivo es qué—, pero sí
  la fecha de solicitud y si es supuesta, y lo que el inventario encontró para esa
  carpeta: duplicados, archivos de otro socio, recaudos de cooperativa copiados ahí.
- Al **evaluador**: que lea `$PAQUETE/db/cooperativa.json`, porque hay controles de socio
  que se alimentan del cabezal —`acta.categorizacion` entra en S03—. Y lo que la
  extracción dejó dicho: datos flojos, documentos que no llegaron, cosas raras. **No le
  repitas de memoria lo que está en la ficha**: si tu resumen y la ficha discrepan, gana
  la ficha, y pasó de verdad más de una vez.

**El modelo no lo elegís vos**: sale de la tabla `modelos` del diccionario, por tipo de
documento, y el clasificador puede apartarse con una `excepcion` escrita. Esa tabla está
calibrada midiendo 970 archivos: tenerla en un lugar auditable es el punto.

Pero **sí tenés que aplicarla**, pasándole `model: "opus"` al agente del grupo opus en la
llamada. El de sonnet ya lo trae por defecto. Si te olvidás no se nota —el extractor
hereda tu modelo, el caro, y el trabajo sale bien igual—, sólo que pagás opus por
archivos que no lo necesitan.

## Al volver

1. Validar —los agentes ya deberían haberlo hecho, pero se verifica:

   ```bash
   python "<plugin>/herramientas/validar.py" --estricto "<paquete>/db/socio-NN.json"
   ```

   Si marca `confianza`, hay controles que concluyeron sobre datos por debajo de 0,85:
   eso no se deja pasar, porque una observación apoyada en una lectura floja le cuesta a
   la cooperativa una ronda entera.

2. Si avisa `cobertura`, el catálogo tiene controles que la ficha no evaluó: suele
   significar que el catálogo se actualizó después del análisis.

3. Regenerar el visor:

   ```bash
   python "<plugin>/herramientas/generar-ficha.py" "<paquete>"
   ```

4. Contarle al analista **qué quedó observado y por qué**, **qué derivó a revisión humana
   y cuál de esos fue por confianza baja** —ahí tiene que mirar la página—, y las cinco
   consultas de GAPEV/SIGB que todo socio deja pendientes. No le pegues el informe entero
   del agente: quedate con lo que cambia lo que tiene que hacer.

## Cuando un script se queje

Está en `$PLUGIN/referencia/senales.md`: qué significa cada aviso de `preparar-paquete.py`,
`fusionar-manifiesto.py`, `fusionar-extraido.py`, `estado-paquete.py` y `cobertura-datos.py`,
y qué hacer con cada uno. Todos salieron de una corrida real que salió mal.
