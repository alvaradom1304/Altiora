# Acceso y comparación de modelos · 2026-12-27

Dos tareas sintéticas, sin datos de clientes, en esfuerzo `medium`, con las suscripciones actuales y a través de los controles de `scripts/lean_run.py`. Corrección determinista. **T1:** función Python con 30 casos ocultos. **T2:** QA de continuidad de 8 tomas ficticias con reglas y sumas (11 comprobaciones). Dos repeticiones por tarea.

## Acceso

| Modelo | Catálogo o selector | Ejecución real | Modelo efectivo |
|---|---|---|---|
| Opus 5.6 / Sonnet 5.6 | Aceptados por Claude CLI 2.1.354 | 4/4 y 4/4 | **Confirmado** por el evento `init` |
| GPT-6.3 Astra, 6.2 Sol, 6.1 Sol | Caché de Codex del día | 4/4 cada uno | Planeado; Codex no lo devuelve |
| Gemini Helium, Neon, Hydrogen | `agy models` los lista | 3/4 cada uno | Planeado; AGY no lo devuelve |

El fallo de `agy models` anotado en el ciclo 2 era del entorno restringido, no de la cuenta. Con tres llamadas de AGY en paralelo, la primera de cada modelo superó el límite de 150 s y se cortó. Al subirlo a 240 s, otras tres tardaron entre 166 y 186 s de reloj: el arranque de AGY es lento aunque el cliente informe 29–42 s.

**Permiso de AGY:** la ejecución real de Helium y Neon la pidió el fundador en el encargo del 2026-12-27; Hydrogen, que ese encargo no nombraba, se ejecutó como referencia del modelo vigente. Se usó `--accept-agy-limits` en modo plan y carpeta neutra; esa bandera acepta que la terminal y los MCP globales de AGY no se pueden restringir.

**Cuota:** solo suscripciones vigentes, sin créditos extra. Cuota restante de Codex y AGY: **no observada**. Ningún proveedor pasa a READY por esta prueba.

## Resultado

| Modelo | T1 | T2 | Segundos (media) | Tokens de salida (media) | US$ nocional con caché |
|---|---|---|---|---|---|
| Sonnet 5.5 (vigente) | 30/30 ×2 | 11/11 y **8/11** | 22,0 | 1.336 | 0,026 |
| **Sonnet 5.6** | 30/30 ×2 | 11/11 ×2 | **16,0** | **556** | **0,019** |
| Opus 5.5 (vigente) | 30/30 ×2 | 11/11 ×2 | 21,0 | 940 | 0,042 |
| Opus 5.6 | 30/30 ×2 | 11/11 ×2 | 15,8 | 597 | 0,036 |
| GPT-6.1 Sol (vigente en `low`) | 30/30 ×2 | 11/11 ×2 | 60,0 | 384 | no observado |
| GPT-6.2 Sol | 30/30 ×2 | 11/11 ×2 | 61,3 | 332 | no observado |
| GPT-6.3 Astra (vigente) | 30/30 ×2 | 11/11 ×2 | 57,5 | 204 | no observado |
| Hydrogen (vigente) | 30/30 | 11/11 ×2 | 29,3 | 4.510 | no observado |
| Helium | 30/30 | 11/11 ×2 | 32,0 | 5.113 | no observado |
| Neon (vigente en `high`) | 30/30 | 11/11 ×2 | 46,0 | 6.715 | no observado |

**Lectura de 79/82:** los 3 fallos de Sonnet 5.5 salen de un solo juicio erróneo (S03) que arrastra dos campos. Es 1 error en 1 de 4 ejecuciones.

**Límites:** muestra muy pequeña (4 por modelo, 3 en AGY); diferencias orientativas, no estadísticas. Los segundos solo se comparan **dentro** de un proveedor: en Codex incluyen la verificación de integridad del lanzador; en Claude y AGY los informa el cliente. El coste nocional no es un cargo. La columna de coste excluye la primera llamada de cada modelo Claude, que creó la caché.

**Ajuste de T2:** el preflight bloqueó la primera redacción por la palabra «gasto», sin consumo. Se cambió a «unidades» para todos los modelos; no se usó `--approved-risk`.

## Decisión

- **Sonnet 5.6: candidata implementada**, opcional y solo para Claude `medium`: `python scripts/lean_run.py --model-candidate claude-sonnet-5-6 ...`. Los perfiles vigentes siguen siendo el predeterminado. Rollback: quitar la bandera. Si `profiles.json` cambia su modelo base, la candidata se bloquea por caducada; también se bloquea si no se aplicaría al proveedor o esfuerzo elegido.
- **Opus 5.6: no promovida.** Los perfiles usan Opus en `high` o más, y aquí solo se midió `medium`.
- **Helium y Sol 6.2: sin ventaja medida**; se conservan Hydrogen y Sol 6.1.

## Retención de Claude 5.6 (documentación oficial, 2026-12-27)

- [Opus 5.6](https://platform.claude.com/docs/en/models/opus-5-6/overview) exige retención de 30 días en la API, salvo organizaciones elegibles. No encontré esa exigencia en la página de [Sonnet 5.6](https://platform.claude.com/docs/en/models/sonnet-5-6/overview).
- En planes personales, [Claude Code](https://code.claude.com/docs/en/data-usage) conserva 30 días si no se permite usar los datos para mejorar modelos, y **5 años** si se permite. **Ajuste de esta cuenta: no comprobado.** Revisarlo en `claude.ai/settings/data-privacy-controls` antes de enviar datos sensibles.
