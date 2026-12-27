# Caso 2 · Video con personaje: fichas → fotogramas → clips cortos → continuidad

Flujo genérico, sin datos de ninguna persona. El material y las notas de cada caso real se guardan fuera del repositorio.

**No se ha generado ningún clip con este flujo ni se han comprado créditos.**

## Flujo

0. **Puerta antes de generar** (decide el fundador o el cliente): consentimiento escrito para usar imagen, rostro y rasgos; ruta ilustrada o fotorrealista; tope de créditos; derechos de marcas visibles; política de la plataforma sobre el atrezo.
1. **Fichas** de personaje y local, con anclas numeradas: `ROS` rostro, `RAS` rasgos distintivos, `ACC` accesorios, `VES` vestuario, `LOC` local, `LUZ` luz.
2. **Fotograma de referencia por plano**, tomado de las fichas.
3. **Prueba liviana:** clip corto de un solo plano, con el fotograma como entrada y las anclas en el prompt.
4. **QA por toma** con la matriz; la evidencia es un fotograma del clip.
5. **Aprobación** de esa prueba y render 1080p.
6. **Repetición:** solo la toma fallida, máximo 2 reintentos; después se reemplaza el plano. Nunca se regenera la pieza completa por un plano malo.
7. **Montaje y QA** con el [protocolo de postproducción](../../../skills/ai-video-direction/references/postproduction-playbook.md).

`npm run production:shots -- --template` imprime el plan de los pasos 1 a 6 y `-- --plan <ruta.json>` indica el siguiente paso.

## Matriz de continuidad

| Plano | ROS | RAS | ACC | VES | LOC | LUZ | Veredicto | Reintentos |
|---|---|---|---|---|---|---|---|---|
| S01 … | OK / X / NO | | | | | | PASA / REINTENTAR / CAMBIAR PLANO | 0–2 |

`NO` = no observable en el fotograma; no cuenta como aprobado.

## Qué revisar antes de gastar créditos

- Estilo decidido, porque cambia el prompt y el consentimiento necesario.
- Una muda canónica por plano.
- Primeros planos nítidos para anclar la identidad; las capturas de redes no bastan.
- Varios ángulos del local y la luz prevista.

Siguiente paso en [BITACORA.md](BITACORA.md).
