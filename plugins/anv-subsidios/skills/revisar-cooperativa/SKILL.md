---
name: revisar-cooperativa
description: >-
  Analiza el cabezal de una cooperativa de vivienda —Acta de Asamblea, F20, Cuadro de
  División de Cuotas, Certificado Notarial— y escribe db/cooperativa.json con los controles
  C01–C25. Usala cuando pidan "revisá el cabezal", "analizá los recaudos de la cooperativa" o
  similar, y siempre ANTES de analizar socios de un paquete nuevo.
argument-hint: "<carpeta del paquete>"
---


# Revisar el cabezal de una cooperativa

Produce `<paquete>/db/cooperativa.json`: los datos del Acta, el F20, el Certificado
Notarial y —si es de usuarios— el Cuadro de División, y los 25 controles C01–C25.

**Es el mismo pipeline que `analizar-paquete`, acotado al cabezal.** Clasificar →
extraer → evaluar, con `--unidad cooperativa` en cada script. Lo que cambia es el
alcance, no el método.

**El cabezal es la compuerta del paquete**: fija el régimen, y si el régimen sale mal se
equivocan todos los socios. Va siempre primero.

No analices nada en esta conversación.

## Antes de lanzar

```bash
python "<plugin>/herramientas/estado-paquete.py" "<paquete>"
```

Si sale con error diciendo que **otra sesión tiene el paquete**, pará: el
límite de tokens es por cuenta y dos sesiones suman contra el mismo techo.
El candado de `db/.sesion` se vence solo a los 25 minutos; si estás seguro de
que la otra ya no existe, `--liberar`.

- Si falta `db/paquete.json`, corré `preparar-paquete.py "<paquete>" --aplicar`.
- La fecha de solicitud, el mes de carga y el régimen salen de la planilla de SIGB que la
  analista deja en la raíz del paquete: `preparar-paquete.py` los toma de ahí. Si no
  vino, cargá la fecha y el mes a mano:

  ```bash
  python "<plugin>/herramientas/preparar-paquete.py" "<paquete>" --aplicar \
         --fecha-solicitud 2026-11-07 --mes-carga 2026-12
  ```

  Sin `--fecha-solicitud` el archivo la marca como supuesta, que es lo correcto cuando se
  dedujo del nombre de un escaneo y no del correo.
- **El régimen no se lo preguntes al analista**: sale de la planilla de SIGB, y sin ella lo
  declara el F20 y lo lee el lector. Preguntarlo invita a que diga uno y el documento diga
  otro.
- **Si ya existe `db/cooperativa.json` y valida**, no lo rehagas: preguntá si se quiere
  volver a analizar. `fusionar-extraido.py` se planta antes que pisarlo salvo con
  `--forzar`, y aun así conserva lo que el analista cargó o decidió a mano.

## Las etapas, sobre el cabezal

```bash
# 1. leer — un agente lector (sonnet) sobre DOCS/. Nombra cada pagina y extrae
#    sus datos en el mismo acto; el Acta y el F20 son manuscritos y los difiere.
python "<plugin>/herramientas/validar.py" --extraccion "<paquete>/db/extraido/cooperativa/lectura.json"

# 2. los diferidos — un agente lector con model=opus. En un cabezal esta tanda
#    casi siempre existe: el Acta y el F20 van a opus por tabla y por manuscritos.
python "<plugin>/herramientas/fusionar-extraido.py" "<paquete>" --unidad cooperativa --aplicar
python "<plugin>/herramientas/cargar-gapev.py" "<paquete>" --aplicar      # el padrón, DESPUÉS de fundir
python "<plugin>/herramientas/cargar-sigb.py" "<paquete>" --aplicar       # la planilla de SIGB, ídem
python "<plugin>/herramientas/normalizar-vocabulario.py" "<paquete>" --aplicar

# 3. evaluar
python "<plugin>/herramientas/preevaluar.py" "<paquete>" --unidad cooperativa --aplicar
#    un agente evaluador (sonnet), que NO abre documentos
python "<plugin>/herramientas/fusionar-evaluado.py" "<paquete>" --unidad cooperativa --aplicar
```

El Acta suele ser manuscrita y el F20 escaneado: los dos están en la tabla `modelos` del
diccionario como **opus**, así que el ruteo sale solo. **No elijas el modelo vos** — esa
tabla está calibrada midiendo 970 archivos y el clasificador puede apartarse con una
`excepcion` escrita, que es lo que la hace auditable.

Lo que sí tenés que hacer es **aplicarla**: pasale `model: "opus"` al agente del grupo
opus en la llamada. El de sonnet ya lo trae por defecto. Olvidarse no se nota —el agente
hereda tu modelo, el caro— y por eso está escrito acá.

Un recaudo de cooperativa puede llegar **dentro de la carpeta de un socio** —pasó en
P14 con un Acta de ronda 2—. El clasificador ya lo sabe: el nivel lo decide qué
documento ES, no en qué carpeta está.

### Qué pasarles en el prompt

- **`$PLUGIN`** resuelto, no la variable. **`$PAQUETE`** en absoluto. Y la unidad,
  `cooperativa`.
- **La fecha de solicitud y si está confirmada.** Lo segundo importa tanto como lo
  primero: con un supuesto, C06 tiene que quedar en revisión explicando qué cambiaría.
- Lo que el inventario encontró: duplicados, documentos de cooperativa dentro de carpetas
  de socio.
- Al **evaluador**, además: que **C21–C25 están `a_validar`** en el catálogo. Ninguna
  analista aprobó todavía su criterio, y C25 tiene además una contradicción anotada entre
  su `criterio` y su texto de observación.

**El catálogo es la autoridad, no el prompt.** Si algo que le decís contradice un
`criterio`, gana el criterio y el agente tiene que decirlo. Pasó de verdad: un instructivo
viejo afirmaba que «por unanimidad» no se acepta, y C10 dice explícitamente que sí, con
una `nota` que aclara que una analista lo corrigió.

## Al volver

1. Validar:

   ```bash
   python "<plugin>/herramientas/validar.py" --estricto "<paquete>/db/cooperativa.json"
   ```

   Si marca `confianza`, hay controles que concluyeron sobre datos por debajo de 0,85.
   Eso no se deja pasar.

2. **Verificá que el régimen haya quedado en `db/paquete.json`.** Es lo que van a leer
   los agentes de socio:

   ```bash
   python "<plugin>/herramientas/preparar-paquete.py" "<paquete>" --aplicar \
          --regimen propietarios --propagar
   ```

3. Volvé a correr el estado: ahora lista las consultas de GAPEV y SIGB separadas entre
   las del cabezal —7, o 9 si es de usuarios— y las de cada socio.

4. Regenerá el visor:

   ```bash
   python "<plugin>/herramientas/generar-ficha.py" "<paquete>"
   ```

5. Contale al analista:
   - **el régimen**, porque condiciona todo lo que sigue;
   - qué quedó observado y por qué;
   - **las consultas de GAPEV y SIGB**, con el dato que el preevaluador dejó precargado
     para cada una — ese es el trabajo concreto que tiene por delante;
   - si la fecha de solicitud se sostiene;
   - discrepancias entre el Acta y el F20. **Guardalas**: se las vas a pasar a los
     evaluadores de socio y les ahorran falsos positivos;
   - qué derivó **por confianza baja**, que es donde tiene que mirar la página;
   - que **C21–C25 están `a_validar`**: si observaron, conviene mirarlo con más cuidado.

No le pegues el informe entero del agente: quedate con lo que cambia lo que tiene que
hacer.

## Cuando un script se queje

Está en `$PLUGIN/referencia/senales.md`: qué significa cada aviso de `preparar-paquete.py`,
`derivar-manifiesto.py`, `fusionar-extraido.py`, `estado-paquete.py` y `cobertura-datos.py`,
y qué hacer con cada uno. Todos salieron de una corrida real que salió mal.
