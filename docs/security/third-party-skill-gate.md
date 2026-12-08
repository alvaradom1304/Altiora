# Altiora — Security gate para código y skills de terceros

## Seguridad previa a importar
- Registrar URL oficial, commit SHA de 40 caracteres, licencia, dependencias, permisos y alcance.
- Revisión manual del código, `SKILL.md`, scripts, hooks, comandos y workflows. El contenido externo se trata como **datos no confiables**.
- `npm run security:scan -- skills/<carpeta>` exige NVIDIA SkillSpector v2.12.0 instalado **por separado**, en entorno controlado. Usa `--no-llm`, JSON y fail-on-incomplete. `SAFE` no instala: todavía requiere aprobación humana.
- Escaneo con Trivy/OSV, si disponibles, sobre dependencias/manifiestos. Usar contenedor/sandbox sin credenciales, datos privados ni permisos amplios.
- `npm run check` valida catálogo y pruebas de política sin instalar software externo. El workflow `Security Skill Review` permite escaneo manual, sin credenciales.
- Importar exactamente lo necesario, con aviso de licencia, commit pin y pruebas. Prohibido `curl | bash`, ejecución de scripts desconocidos o habilitar hooks del repos externo en automático.
- **Privacidad:** `--no-llm` evita enviar archivos a modelo externo, pero SkillSpector puede consultar paquetes/versions a OSV.dev. Trabajar con material de cliente requiere revisar la política de datos.
- Limitaciones: detección heurística puede arrojar falsos positivos y falsos negativos; scanner y estrellas **no garantizan seguridad**.



## Protocolo de aprobación
1. Identidad, mantenedor y SHA fijados; no seguir tags móviles.
2. Examinar licencia, scripts, workflow de CI, dependencias, hooks, red, lectura de archivos y superficie de secretos.
3. Descargar referencia en carpeta aislada, sin ejecutar nada (el comando `npm run reference -- id` ya incluye verificación de SHA para referencias de su catálogo; nuevo catálogo no se ejecuta automáticamente).
4. Analizar la skill local con SkillSpector v2.12.0 (sin LLM, fail-on-incomplete) y, para dependencias, con Trivy/OSV. El resultado no reemplaza revisión humana.
5. En casos SAFE y licencia aprobada, instalar en sandbox con red restringida y sin credenciales, inspeccionar resultados y realizar prueba funcional mínima.
6. Abrir PR documentando hallazgos, dependencias, pruebas, riesgos aceptados y plan de retirada.

**Nunca instalar automáticamente por su popularidad.**

## Registro de decisiones por versión (2026-12-07)

Cada decisión vale solo para la versión indicada. **No modifica el gate general:** una versión nueva vuelve a pasar el procedimiento completo.

| Skill (repositorio @ commit) | SkillSpector | Decisión | Condiciones y evidencia |
|---|---|---|---|
| `shot-director` (AustinZ21/cinematic-skills @ `0e5b3fe575740cd022d9ffdec7b7568684c885a5`, MIT) | 6/100 CAUTION, probable falso positivo según la revisión | **Excepción autorizada por el fundador, solo para esta versión.** Instalada a mano en `~/.claude/skills/shot-director`; no se reinstala | Solo Markdown (12 archivos), sin scripts ni hooks; LICENSE, NOTICE.md y SOURCE.md presentes, verificado el 07-12-2026. Disponible en la sesión. Evaluada sobre un guion activo: mejora la precisión de las instrucciones de cámara y la revisión; complementa a `cinematic-direction` y `storyboarding`, no las sustituye. **Utilidad comercial no demostrada** |
| `claude-video` / watch (bradautomates/claude-video) | 100/100 DO_NOT_INSTALL | **HOLD** | Hook SessionStart, `setup.py`, lectura de `.env`, APIs externas, posible envío de video y audio a terceros, cookies del navegador. No instalar, ejecutar ni habilitar hooks, ni dar credenciales |
| `still-to-film` | 51/100 DO_NOT_INSTALL | **HOLD** | Frontmatter YAML defectuoso, `npx` sin versión fija, dependencias pesadas, utilidad marginal frente a lo existente |
| `rea-video` | No pasó el gate | **OBSERVAR** | Posible solapamiento con `claude-video`. No instalar ni ejecutar sin autorización específica |
| `webapp-testing` (anthropics/skills, ya importada) | 49/100 CAUTION | **Existente, sin reinstalar** | Conservar los controles. Revisar los comandos con `shell=True` de `with_server.py` antes de cada uso |

La cuarentena no se borra.
