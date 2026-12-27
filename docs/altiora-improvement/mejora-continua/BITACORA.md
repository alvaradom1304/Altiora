# Bitácora de mejora continua de PREAMBRA

Un bloque por ciclo, el más reciente arriba. Cada ciclo entrega **una mejora pequeña y comprobable**, con **máximo dos rondas de corrección**, y separa los estados: **PROBADO**, **SIMULADO**, **NO COMPROBADO** y **LISTO PARA REVISIÓN**.

Reglas fijas: rama aislada desde el `main` vigente; sin merge a main ni publicación en producción sin aprobación; sin compra de créditos; sin instalar herramientas; sin editar proyectos de clientes desde Altiora (solo lectura); sin duplicar agentes (se reutiliza el enrutador del Bibliotecario, `WORK_ROUTER.md` y las skills existentes). Casos: caso 1, recorrido web de un cliente (notas privadas, fuera del repositorio) · caso 2, [Video con personaje](caso-video-personaje.md).

## Ciclo 3 — 2026-12-27

Revisión del ciclo 2 y mejoras pequeñas, con revisión independiente posterior de `qa-reviewer`: **aprobado con observaciones**, sin P1. De sus 6 P2, 5 se reprodujeron como pruebas y se corrigieron. El sexto eran datos de una persona real en el caso 2: por decisión del fundador, el original salió del repositorio, que es público, y aquí queda solo el flujo genérico.

**Segunda ronda de `qa-reviewer`** (sobre el commit local): aprobado con observaciones; los 6 P2 quedaron cerrados. Halló 1 P2 nuevo (una toma con `replaced_by` no se validaba y eludía el tope) y 4 P3. Se corrigieron: solo se reemplaza una toma agotada y válida, y el enrutador distingue «perfil de Google» de Google Ads, Cloud, Sheets o Flow. Los 3 casos de enrutado añadidos fallaban antes. Estas últimas correcciones están probadas, pero sin tercera revisión.

| Estado | Qué |
|---|---|
| **PROBADO** | Enrutador: 30 casos nuevos; de los 23 anteriores, 22 intactos y 1 con la consulta reescrita en términos neutros por privacidad (mismos resultados esperados); ahora pasa **53/53**. El código del ciclo 2 fallaba 6 de los primeros 8 (25/31); la revisión añadió 4 que también fallaban, y «validar» ya no envía estudios de mercado a QA. Corrige singulares («Clip en Flow»), «caja» de producto, `local-seo` y `user-flow` en tareas mixtas, «flujos de caja» y «continuidad operativa». |
| **PROBADO** | Acceso y ejecución real de 10 modelos y [comparación en dos tareas](COMPARATIVA-MODELOS-2026-12-27.md). Sonnet 5.6 frente a 5.5: 82/82 comprobaciones frente a 79/82 (un solo juicio erróneo en 1 de 4 ejecuciones), 27 % menos tiempo y 58 % menos tokens de salida (n=4 por modelo, orientativo). |
| **PROBADO** | Candidata opcional `--model-candidate claude-sonnet-5-6`, con una ejecución real confirmada. `profiles.json` no cambió y sigue siendo el predeterminado. |
| **PROBADO (offline)** | `npm run production:shots`: indica el siguiente paso por toma (fichas → prueba liviana → QA → aprobación → 1080p) y repite solo la toma fallida. Tras la revisión rechaza archivos reutilizados y revocaciones ambiguas; una toma agotada se cierra con `replaced_by` sin perder sus unidades. |
| **DOCUMENTADO** | [Orca 1.4.324](ORCA-1.4.324.md): esperar; prueba de contrato y rollback preparados. |
| **NO COMPROBADO** | Ahorro total de cuota, Opus 5.6 en `high`, cuota de Codex y AGY, ajuste de privacidad de la cuenta Claude, Orca 1.4.324, y el control por toma con videos reales. |

**Pendiente de edición humana:** `team/profiles/candidates/` no está en `protected_paths` de `profiles.json`. El alcance es limitado: una candidata solo puede cambiar ids de modelo.

**Revisión de integración:** otra IA corrigió «Anuncio en Flow con el local de fondo», que traía finanzas y SEO, y añadió 5 casos (**43/43**). Al revisarla se reprodujo una regresión: «Publicidad con flow de caja ajustado» ponía video por delante de finanzas. Se corrigió con un caso que antes fallaba (**44/44**). También se quitaron nombres y cifras de uso individuales de los documentos.

**Última ronda de `qa-reviewer`** (acotada): el commit local quedó sin P1 ni P2. Revisó además la regla ampliada para «Anuncio para Instagram con Flow», que ahora da video y conserva el canal, y halló 1 P2: excluir todo «Flow de…» perdía «Anuncio en Flow de un producto» y dejaba pasar «flow checkout». Se corrigió excluyendo solo procesos concretos (**53/53**). De los 9 casos añadidos, algunos son protecciones que ya pasaban antes. Esta última corrección está probada, sin otra revisión.

**Límites que quedan en el enrutador:** es léxico y admite hasta cinco palabras entre «anuncio» y «con Flow», sin conjunciones ni comas.

- Todavía no reconoce video en «Anuncios para Instagram y TikTok con Flow», «Haz en Flow un anuncio», «Anuncio Flow para Instagram» ni «Anuncio para Instagram, con Flow». «Animación local en Flow» trae finanzas y SEO.
- Pone video de más en procesos descritos con otras palabras, como «Publicidad por email con flow automatizado de bienvenida» o «Anuncio para cobrar en línea con Flow».
- La evaluación es offline: mide recuperación, no la calidad del trabajo ni el ahorro de tokens.

**Siguiente paso:** usar `production:shots` en la próxima pieza real de un proyecto piloto y anotar intentos por toma. El caso 2 sigue bloqueado por la puerta 0 (MC-04).

## Ciclo 2 - 2026-12-27

- **PROBADO:** MC-03: Flow y local se desambiguaron para video; la frase flujo de caja/efectivo tiene coincidencia explicita. No se filtran solicitudes expresas de SEO ni finanzas en encargos mixtos. 19/19 -> **23/23** casos offline, incluida exclusion de `cash-flow-analysis` y `local-seo` en continuidad visual.
- **PROBADO:** todas las suites del `npm run check` verificadas en dos ejecuciones. La primera se detuvo en dos pruebas de enlaces de Windows (EPERM del sandbox); se repitieron con permiso para enlaces temporales, 12/12 PASS, y las suites restantes finalizaron exit 0. Orca smoke es offline. No equivale a ejecucion real multi-IA ni ahorro de tokens.
- **OBSERVADO:** Claude Code 2.1.354, Codex CLI 0.177.1, AGY CLI 1.4.12, Orca 1.4.310. Cache Codex del dia lista Astra 6.3, Sol 6.2 y Terra 6.1; `agy models` no pudo acceder a autenticacion/keyring en la consola restringida. No afirmar que la app esta desconectada.
- **DOCUMENTADO:** matriz multi-IA actualizada con fuentes oficiales del 27-dic: candidatos Sonnet/Opus 5.6, Gemini Helium, Orca v1.4.324 (instalado 1.4.310). Astra 6.3 ya figura en perfiles. No cambiaron puntuaciones historicas ni perfiles activos. Revisar retencion de Claude 5.6 y acceso de cuenta antes de migrar. No se instalaron herramientas ni compraron creditos.
- **PENDIENTE:** preflight autenticado acotado por proveedor; medir calidad, tiempo y consumo en dos encargos comparables; evaluar actualizacion Orca aislada con rollback. Los restantes MC-02/04/05/06/07 siguen sujetos a limites previos. Priorizar valor en los proyectos piloto y medir ventas pagadas y margen real, no ampliar agentes por novedad.
- **LISTO PARA REVISION LOCAL:** rama aislada, sin push, merge ni cambios en clientes. Una sesion por tarea y revision independiente antes de integrar. No hay ahorro de tokens medido.

## Ciclo 1 — 2026-12-18

Rama `mejora-continua/ciclo-01-2026-12-18`, creada desde `origin/main` en `404761b`.

### Mejora entregada

El recuperador del Bibliotecario no encontraba las skills correctas para estos dos encargos reales. Se añadieron **2 casos de evaluación** (`video-continuity-flow`, `scene-walkthrough-qa`) y **5 alias** léxicos en `skills/altiora-bibliotecario/scripts/library.py` (`clips`, `fotogramas`, `personaje`, `continuidad`, `validar`).

| Consulta | Antes (top‑5) | Después (top‑5) |
|---|---|---|
| Caso 2 · flujo ficha → clips en Flow | `cash-flow-analysis`, `local-seo`, `user-flow`, `google-cloud-storage-basics`, `altiora-os-media` | **`ai-video-direction`, `cinematic-direction`, `storyboarding`**, `cash-flow-analysis`, `local-seo` |
| Caso 1 · validar recorrido web | `altiora-os-creative` ×2, `altiora-os-web-3d` ×2, `motion-designer` | `altiora-quality-review`, `creative-quality-assurance`, `aem-autonomous-quality-loop`, `altiora-review`, `brand-quality-assurance` |
| Mejora continua | `ai-economist`, `altiora-ai-economy`, `altiora-os-qa`, `audiovisual-experience-director`, `color-system` | sin cambio |

### Estados

| Estado | Qué |
|---|---|
| **PROBADO** | Evaluación de enrutamiento: **17/19 → 19/19** (los 2 casos nuevos fallaban antes del cambio). 27/27 pruebas unitarias del Bibliotecario. `npm run check` con exit 0 (ejecutado antes de añadir estos documentos). Extracción de 6 fotogramas de referencia de la ficha del caso 2. |
| **SIMULADO** | Matriz de continuidad aplicada a 5 imágenes del caso 2 como sustitutas de clips (revisión visual manual de una persona). |
| **NO COMPROBADO** | Generación de clips en Flow y su continuidad, tiempo y créditos reales. Caso 1 en navegador. Rendimiento 3D en GPU real. Cualquier ahorro de tokens. |
| **LISTO PARA REVISIÓN** | Cambios en la rama local, **sin confirmar (commit) ni publicar** al cierre de este ciclo. Revisión independiente pendiente (`qa-reviewer`). |

### Dos limitaciones que quedan abiertas (no se maquillaron)

1. **Homónimos:** `cash-flow-analysis` y `local-seo` siguen en el top‑5 del caso 2 porque el recuperador es léxico y el *nombre* pesa ×4. El criterio estricto «no deben aparecer» **no se cumple**; el caso se dejó con `forbidden: []` y la limitación escrita en su `constraint`.
2. **Compromiso de «validar»:** el alias `validar` hace que las consultas de validación prioricen QA y saquen del top‑5 a `altiora-os-web-3d` y `motion-designer`. Es lo correcto para validar, no para evaluar 3D.

### Comparación pedida (skills, tokens, tiempo, calidad)

**No hay base comparable.** No existe una ejecución previa equivalente de estos encargos, y repetirlos solo para medir duplicaría el gasto. Este ciclo fija la **línea base** para los siguientes. El «ahorro previo del 20 %» **no aparece como cifra documentada** en `PREAMBRA-LEAN-V3.md`, `CONECTORES-Y-AHORRO.md`, `quality/*.md` ni `continuity/README.md`; el propio evaluador imprime `token savings NOT_MEASURED`. Se trata como señal, no como dato.

| Métrica | Ciclo 1 (línea base) |
|---|---|
| Skills elegidas | Ninguna invocada con `Skill` ni subagente. Se usó lectura directa y medición con FFmpeg/Pillow. Recomendación del enrutador: la de la tabla anterior. |
| Selección de skills | Recuperación offline: 55–58 ms por consulta; catálogo en 1,5 s; coste ₡0. |
| Tokens (hasta redactar esta bitácora) | La lectura repetida de caché dominó el consumo. Las cifras de uso individuales se omiten de esta versión pública. |
| Tiempo | 15,4 min de reloj. |
| Modelo efectivo observado | `claude-sonnet-5-5` (del transcript). Esfuerzo: no observado. |
| Calidad | 19/19 enrutamiento; 27/27 unitarias; `check` exit 0. |

**Lectura (inferencia):** el coste lo domina la caché releída por el contexto largo de esta sesión, que arrastra encargos anteriores. Ejecutar cada ciclo en sesión nueva (regla «una sesión por tarea») es probablemente la palanca mayor, más que cualquier skill. Falta medirlo en el ciclo 2.

### Hallazgos de negocio para decidir (no resueltos)

- **Caso 1:** hallazgos en notas privadas, fuera del repositorio.
- **Caso 2:** antes de generar hay que decidir consentimiento, ruta ilustrada o fotorrealista, tope de créditos, marcas visibles y atrezo.

### Siguiente paso (la revisión semanal toma **uno** de los elegibles)

| ID | Tarea | Costo | Estado |
|---|---|---|---|
| MC-02 | Caso 1: prueba técnica sobre un clip (detalle en notas privadas) | ₡0 | **Elegible** |
| MC-03 | Reducir el ruido de homónimos del recuperador sin romper los 19 casos | ₡0 | **Hecho** (ciclos 2 y 3) |
| MC-04 | Caso 2: puerta 0 (consentimiento, ruta, tope de créditos, marcas, atrezo) antes de cualquier clip en Flow | — | **Bloqueado: decide el fundador** |
| MC-05 | Caso 1: consulta pendiente al cliente (detalle en notas privadas) | — | **Bloqueado: decide el cliente** |
| MC-06 | Caso 1: capturas en navegador (detalle en notas privadas) | ₡0 | **Bloqueado: requiere autorizar un servidor local** |
| MC-07 | Repetir la medición de tokens en sesión nueva y comparar con la línea base | ₡0 | **Elegible en el ciclo 2** |

**Elegible** = costo ₡0, sin decisión humana pendiente, sin tocar proyectos de clientes. Si no hay ninguno, la revisión semanal termina sin gastar ni avisar.
