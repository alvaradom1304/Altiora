# Orca 1.4.324 frente a 1.4.310 · 2026-12-27

**Recomendación: esperar.** Orca no se instaló, actualizó ni abrió. Fuente: notas oficiales de las versiones 1.4.311 a 1.4.324 y sus PR.

## Qué mejora para PREAMBRA

- **Aprobaciones (la más útil):** si el coordinador consulta al fundador, la pregunta del trabajador queda abierta; antes Orca le decía «decídelo tú» ([#68851](https://github.com/stablyai/orca/pull/68851), desde 1.4.311). La 1.4.324 la conserva también al reemplazar el Home Chat ([#84368](https://github.com/stablyai/orca/pull/84368)).
- **Control visual:** logo de la IA en cada trabajador (1.4.321) e insignias naranja de solicitudes pendientes (1.4.324).

## Por qué esperar

- [#86989](https://github.com/stablyai/orca/issues/86989), abierto y reportado en Windows con 1.4.324: los avisos `worker_done` a un chat de Codex pueden quedar en cola si cambia el modo rápido. Afecta justo a la coordinación Claude–Codex.
- La 1.4.324 se publicó hoy, y Orca no estaba en ejecución: la mejora no desbloquea ninguna entrega actual.

## Prueba de compatibilidad

`npm run orca:compat` compara, en solo lectura, 8 comandos con sus banderas: los 6 que invoca `scripts/orca-dispatch.py` y 2 que usa el operador (`status` y `worktree create`). En 1.4.310: **CONTRACT_OK**. En 1.4.324: **NOT_RUN**, porque exige descargar el binario y eso requiere autorización.

1. Con autorización, descargar `orca-windows-setup.exe` de la versión oficial y comprobar SHA-256 `1d3471e78a89ebb2cb3aa6a0990fdc835322b3edb01a1ecf2ee6d1340eece095`.
2. Extraerlo en una carpeta aislada, sin instalar, y ejecutar `python scripts/orca-compat.py --bin <ruta>\orca.exe`.
3. Si pasa: cerrar Orca, copiar su carpeta de datos e instalar.
4. Probar un encargo de solo lectura con un trabajador Codex y otro Claude: pregunta retenida, `worker_done` recibido y worktree intacto.

## Rollback

El instalador de 1.4.310 ya está en `%LOCALAPPDATA%\orca-updater\installer.exe`; su SHA-256 coincide con el oficial (`fb2d15e75e3670ba01ad70788a11a6ced160fa9abe00b97507bfceed746a852d`). **Copiarlo a otra carpeta antes de actualizar**, porque el actualizador puede reemplazarlo. Para volver: cerrar Orca, reinstalar 1.4.310, restaurar la copia de datos y ejecutar `npm run orca:compat`. La vuelta atrás **no se ha ensayado**; sin la copia de datos no hay garantía de que 1.4.310 lea datos escritos por 1.4.324.
