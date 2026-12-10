# Cómo se trabaja en el visor nuevo

El visor nuevo (`index-nuevo.html`) convive con el actual (`index.html`) para que
la analista pruebe los dos sobre el mismo paquete. Leen y escriben **la misma
ficha**: lo que decidís en uno lo ves en el otro al recargar. Arriba hay un
enlace discreto para pasar de uno a otro.

Abrilo con `python abrir-paquete.py "<paquete>"`: imprime las dos direcciones. Si
lo abrís con doble clic (`file://`) no hay servidor y **nada se guarda**; el
visor lo dice arriba, en rojo.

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
