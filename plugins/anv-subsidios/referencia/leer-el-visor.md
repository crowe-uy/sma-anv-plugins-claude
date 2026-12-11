# Cómo se trabaja en el visor

El visor se abre con **`Abrir visor.cmd`**, el archivo que queda en la carpeta del paquete. Muestra primero
lo que hay que resolver, deja siempre a la vista el texto para la cooperativa y
guarda solo.

Doble clic en `Abrir visor.cmd` y se abre en el navegador. Queda una ventana negra abierta mientras
trabajás: es la que guarda, y se cierra sola un rato después de cerrar el visor. El archivo del visor
en sí está en `db/index.html`; si lo abrís directamente no hay quien guarde, y el visor frena con un
aviso que te manda al lanzador.

Hasta la versión 0.7 el visor era otro. Si hace falta volver a verlo,
`python generar-ficha.py "<paquete>" --visor ambos` lo deja al lado como
`index-anterior.html`; su instructivo es `leer-el-visor-anterior.md`. Los dos
leen y escriben la misma ficha.

## La pantalla

- **A la izquierda**, una columna con el resumen del paquete, el cabezal y los
  socios. El número es lo que queda por resolver; la tilde, que no queda nada.
- **Una unidad** se lee de arriba abajo: *Para resolver*, y plegado, *El
  respaldo* (documentación, lecturas dudosas, en regla, no corresponde).
- **A la derecha**, lo que sale: el texto para la cooperativa y tus notas.

## Para resolver

Cada tarjeta es algo que pide una acción:

| rótulo | qué es | qué hacés |
|---|---|---|
| Para observar | el control no se cumple | revisás el texto; podés editarlo o «No observar» |
| Decidís vos | el criterio admite juicio | «Cumple» o «No cumple: observar» |
| Sin evaluar | nadie lo evaluó (o el catálogo lo agregó después) | lo mismo, mirando el documento |
| Falta un dato | espera algo de GAPEV o SIGB | cargás el dato y después decidís |

Una falta sale una sola vez: si un control cede su falta a otro que ya observa, no
tiene tarjeta propia, y la del dueño lo dice. El texto para la cooperativa es el
que editaste, o el que propuso el control; si marcás «No cumple» sin texto previo,
sale el hallazgo del control.

**Ver el documento**: el enlace de cada tarjeta abre la página a la izquierda y lo
leído a la derecha, con el dato del control resaltado. Con «Corregir» arreglás un
dato mal leído: queda marcado como tuyo. Los controles no se reevalúan solos.

## Lo que sale

- «Copiar» **no** marca nada como enviado.
- «Ya las envié» marca todas las observaciones de la unidad como enviadas.
- «Resumen del paquete» junta todas, con «Socio N — titular» adelante.

## Notas y guardado

Las notas de cada unidad y las del paquete no salen a la cooperativa
(`notas_analista`, y `notas_paquete` en la ficha del cabezal). Todo se guarda solo,
un instante después de cada cambio; arriba dice «Guardado HH:MM», «Guardando…» o el
error. Una ficha de esquema anterior al 1.2 muestra un aviso: hay que reanalizar el
paquete.

Lo que no es parte del análisis —duplicados exactos, hojas en blanco, papeles que no son ningún documento del catálogo y documentos que a esa persona no se le piden— el visor no lo muestra (una observación que menciona un documento apartado sigue saliendo):
queda en la carpeta `Fuera del análisis/` del paquete, con un `LEEME.txt` que dice qué es cada cosa y por qué salió.
