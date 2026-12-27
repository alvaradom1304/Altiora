"""PREAMBRA OS V3.1 - lanzador por perfil (LEAN / STANDARD / ADVANCED) multi-IA con controles de arranque.

Fuente de perfiles, limites y reglas de seguridad: team/profiles/profiles.json (no duplicar aqui).
No instala nada, no toca configuracion global y no usa red propia. Cada ejecucion pasa un preflight
obligatorio; si un control falla, la accion se bloquea (exit 2) y no se lanza ningun proveedor.
Los controles obligatorios son reglas nativas del cliente (--disallowedTools, sandbox de Codex) y una
verificacion de integridad posterior; no dependen de hooks, que fallan abiertos al agotar su tiempo.

  --check        Proyecto, perfil efectivo, modelo/esfuerzo, herramientas, seguridad y presupuesto (sin consumo).
  --dry-run      Preflight + comando que se ejecutaria (sin consumo).
  --interactive  Abre una sesion interactiva de Claude CLI con el perfil (lanzador para Desktop/terminal).
  (normal)       Preflight -> proveedor con reintentos -> respaldo -> integridad -> registro CSV.
Codigos de salida: 0 ok, 2 bloqueado, 3 violacion de integridad, 4 calidad FAIL, otro = fallo del proveedor.

Uso: python scripts/lean_run.py --project auto --task-file t.txt --log consumo.csv \
        [--profile lean|standard|advanced] [--provider claude|codex|agy|det] [--effort low|medium|high] \
        [--task-id T1 --role worker|reviewer --depends-on T0] [--reason "..."] [--approved-risk] \
        [--allow-exec] [--det-cmd "python render.py"] [--verify-cmd "python validate.py"]
"""
from __future__ import annotations

import argparse
import copy
import re
import tempfile
import csv
import datetime
import fnmatch
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILES_FILE = ROOT / "team" / "profiles" / "profiles.json"
LEAN_PROMPT = ROOT / "team" / "profiles" / "lean.md"
CANDIDATES_DIR = ROOT / "team" / "profiles" / "candidates"
CANDIDATE_KEYS = {"schema_version", "status", "created", "note", "replaces", "models", "evidence"}
CHAIN_ENV = "PREAMBRA_DELEGATION_CHAIN"
CODE_MODE_ENV = "CLAUDE_CODE_EXPERIMENTAL_CODE_MODE"
SKIP_DIRS = {".git", "node_modules", "graphify-out", ".next", "dist", "build", "__pycache__", ".venv", "venv"}
FIELDS = ["fecha", "task_id", "etiqueta", "rol", "intento", "perfil", "proveedor", "modelo", "esfuerzo", "estado",
          "turnos", "segundos", "entrada", "cache_creada", "cache_leida", "salida", "total", "ponderado",
          "costo_nocional_usd", "costo_real", "cuota", "herramientas", "mcp", "skills", "coordinacion", "calidad",
          "motivo"]
# Sondas agy 1.4.12 (2026-11-28): en plan ejecuto 'dir ..' sin aprobacion (decide el modelo, no una regla),
# --sandbox fallo 3/3 y carga los MCP globales (altiora-shared escribe archivos) sin opcion para limitarlos.
AGY_LIMITS = ("agy desactivado por defecto: terminal y MCP globales sin restriccion garantizable "
              "(exige --accept-agy-limits, aceptacion humana explicita)")
# Espera entre reintentos de fallos sin consumo. Sonda agy 2026-11-28: 4 reintentos a 8 s fallaron; a 30 s, exito.
RETRY_BACKOFF_S = (20, 45)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from preambra_v2_routing import risk_signals  # noqa: E402


def load_config(path: Path = PROFILES_FILE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def apply_candidate(cfg: dict, name: str, directory: Path | None = None) -> dict:
    """Copia de cfg con los modelos de una candidata opcional; profiles.json no cambia y sigue siendo el predeterminado.

    Una candidata solo sustituye ids de modelo ya existentes: cualquier otra clave (seguridad, limites, perfiles)
    se rechaza. 'replaces' debe coincidir con el valor vigente, para no aplicar una comparacion caducada."""
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        raise ValueError(f"candidata invalida: {name!r}")
    path = (directory or CANDIDATES_DIR) / f"{name}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(f"candidata no legible: {name} ({type(exc).__name__})") from exc
    if not isinstance(data, dict) or data.get("schema_version") != 1 or data.get("status") != "CANDIDATE":
        raise ValueError(f"candidata {name}: exige schema_version 1 y status CANDIDATE")
    if extra := sorted(set(data) - CANDIDATE_KEYS):
        raise ValueError(f"candidata {name}: claves no permitidas {extra}")
    models, replaces = data.get("models"), data.get("replaces")
    if not isinstance(models, dict) or not models or not isinstance(replaces, dict):
        raise ValueError(f"candidata {name}: faltan models o replaces")
    result = copy.deepcopy(cfg)
    for provider, table in models.items():
        if not isinstance(table, dict) or not table:
            raise ValueError(f"candidata {name}: models.{provider} invalido")
        for effort, model in table.items():
            current = cfg["models"].get(provider, {}).get(effort)
            if current is None or not isinstance(model, str) or not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", model):
                raise ValueError(f"candidata {name}: {provider}.{effort} no existe en profiles.json o su modelo es invalido")
            old = replaces.get(provider)
            if not isinstance(old, dict) or old.get(effort) != current:
                raise ValueError(f"candidata {name} caducada: {provider}.{effort} vigente es {current}")
            result["models"][provider][effort] = model
    return result


def chain_from_env(env: dict | None = None) -> list[str]:
    raw = (env if env is not None else os.environ).get(CHAIN_ENV, "")
    return [p for p in raw.split(",") if p]


def git_info(cwd: Path) -> tuple[Path | None, str | None]:
    def run(*args: str) -> str | None:
        try:
            out = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return out.stdout.strip() if out.returncode == 0 else None
    top = run("rev-parse", "--show-toplevel")
    return (Path(top).resolve() if top else None), run("remote", "get-url", "origin")


def remote_slug(url: str | None) -> str | None:
    if not url:
        return None
    parts = url.rstrip("/").removesuffix(".git").replace(":", "/").split("/")
    return "/".join(parts[-2:]).lower() if len(parts) >= 2 else None


def is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def detect_project(cwd: Path, cfg: dict, git=git_info) -> str | None:
    """Seleccion automatica por el remote del repo; las carpetas sin git no se adivinan."""
    slug = remote_slug(git(cwd)[1])
    return next((pid for pid, p in cfg["projects"].items() if p.get("kind") == "git" and p["remote"].lower() == slug), None)


NESTED_SCAN_DEPTH, NESTED_SCAN_MAX_ENTRIES = 3, 50000


def nested_repo(root: Path, depth: int = NESTED_SCAN_DEPTH, max_entries: int = NESTED_SCAN_MAX_ENTRIES) -> str | None:
    """Primer repositorio git en carpetas descendientes de root hasta 'depth' niveles (root no cuenta).
    Falla cerrado: 'DEMASIADO_AMPLIA' si se enumeran mas de max_entries entradas y 'NO_LEGIBLE: <ruta>' si una
    carpeta no se puede enumerar. Sigue symlinks y junctions (la profundidad acota los ciclos); '.git' sin
    distinguir mayusculas, como archivo (worktree) o carpeta. Devuelve None si no hay ninguno."""
    level, seen = [str(root)], 0
    for n in range(depth + 1):
        nxt: list[str] = []
        for d in level:
            entries = []
            try:
                with os.scandir(d) as it:
                    for e in it:
                        seen += 1
                        if seen > max_entries:
                            return "DEMASIADO_AMPLIA"
                        entries.append(e)
            except OSError:
                return f"NO_LEGIBLE: {d}"
            if n and any(e.name.lower() == ".git" for e in entries):
                return d
            if n == depth:
                continue
            for e in entries:
                if e.name.lower() in SKIP_DIRS:
                    continue
                try:
                    if e.is_dir():
                        nxt.append(e.path)
                except OSError:
                    return f"NO_LEGIBLE: {e.path}"
        level = nxt
    return None


def check_project(project: str, cwd: Path, add_dirs: list[str], allow_external: bool, cfg: dict,
                  git=git_info, find_repo=nested_repo) -> tuple[dict, list[str], Path | None]:
    """Aislamiento: el cwd pertenece al proyecto declarado y no se anaden carpetas de otro proyecto."""
    spec = cfg["projects"].get(project)
    if not spec:
        return {"project": project}, [f"proyecto desconocido o no detectable: {project} (registrar en profiles.json)"], None
    blocks: list[str] = []
    top, url = git(cwd)
    slug = remote_slug(url)
    info = {"project": project, "cwd": str(cwd), "git_root": str(top) if top else None, "remote": slug}
    if spec["kind"] == "git":
        if slug != spec["remote"].lower():
            blocks.append(f"cwd no pertenece a {spec['remote']} (remote observado: {slug})")
        root = top
    else:
        registered = {p["remote"].lower() for p in cfg["projects"].values() if p.get("kind") == "git"}
        if slug in registered:
            blocks.append(f"proyecto carpeta '{project}' dentro del repo registrado {slug}: contexto ajeno")
        elif top is None and (inner := find_repo(cwd)):
            # Una carpeta padre (p. ej. el perfil de usuario) expondria repos de otros clientes como raiz del proyecto.
            blocks.append(f"proyecto carpeta '{project}' con cwd que contiene otro repositorio o no se pudo "
                          f"inspeccionar por completo ({inner}): usar la carpeta propia del proyecto como --cwd")
        root = cwd
    info["writable"] = bool(root) and os.access(root, os.W_OK)
    for d in add_dirs:
        if root is not None and not is_within(Path(d), root):
            if allow_external:
                info.setdefault("external_dirs", []).append(d)
            else:
                blocks.append(f"--add-dir fuera del proyecto: {d} (usar --allow-external-dir si es intencional)")
    return info, blocks, root


def resolve_profile(profile: str, effort: str | None, reason: str | None, cfg: dict) -> tuple[dict, list[str]]:
    prof = cfg["profiles"].get(profile)
    if prof is None:
        raise ValueError(f"perfil desconocido: {profile}")
    blocks: list[str] = []
    eff = effort or prof["default_effort"]
    if eff not in prof["efforts"]:
        blocks.append(f"esfuerzo {eff} no permitido en {profile} {prof['efforts']}: escalar con --profile advanced --reason")
    if prof.get("requires_reason") and not (reason or "").strip():
        blocks.append(f"el perfil {profile} exige --reason (escalamiento justificado)")
    return {**prof, "name": profile, "effort": eff}, blocks


def deny_list(prof: dict, cfg: dict, allow_exec: bool = False) -> list[str]:
    extra = list(prof.get("extra_deny", []))
    if not allow_exec:
        extra.append("Bash")  # sin --allow-exec, ningun comando: acceptEdits aprobaba 'echo > x' aun sin Bash permitido
    return list(cfg["security"]["deny_tools"]) + extra


def scoped_tools(tools: str) -> str:
    """Edit/Write sin ruta autorizan cualquier carpeta: se limitan al directorio de trabajo."""
    return ",".join(f"{t}(./**)" if t in ("Edit", "Write") else t for t in tools.split(","))


def model_for(provider: str, effort: str, cfg: dict) -> str:
    if provider == "det":
        return "determinista"
    table = cfg["models"][provider]
    return table.get(effort) or table["medium"]


RETIRED_SUFFIX = re.compile(r"-(low|medium|high|xhigh|max|\d{8})$")  # variante de esfuerzo o fecha de snapshot


def retired_reason(model: str | None, cfg: dict, today: str | None = None, provider: str | None = None) -> str | None:
    """Motivo si el modelo planeado esta retirado segun profiles.json.

    Coincide el id exacto o el id + sufijo de esfuerzo/fecha. Una entrada con 'providers' solo aplica a esos
    proveedores (p. ej. una retirada de Antigravity no bloquea el mismo modelo en la API de Anthropic).
    Fecha ausente o invalida: falla cerrado (se trata como retirado)."""
    if not model:
        return None
    hoy = datetime.date.fromisoformat(today) if today else datetime.date.today()
    for rid, meta in cfg.get("retired_models", {}).items():
        if not isinstance(meta, dict):
            continue
        if not (model == rid or (model.startswith(rid + "-") and RETIRED_SUFFIX.fullmatch(model[len(rid):]))):
            continue
        if provider and meta.get("providers") and provider not in meta["providers"]:
            continue
        try:
            fecha = datetime.date.fromisoformat(str(meta.get("date")))
        except ValueError:
            return f"{model}: entrada de retirada sin fecha valida ({meta.get('date')!r}); se bloquea por seguridad"
        if fecha <= hoy:
            return f"{model} retirado desde {fecha.isoformat()} ({meta.get('source', 'sin fuente')})"
    return None


def build_command(provider: str, prof: dict, cfg: dict, cwd: str, add_dirs: list[str], mcp_configs: list[str],
                  allow_write: bool = False, allow_exec: bool = False, interactive: bool = False,
                  det_cmd: str | None = None, codex_bin: str | None = None) -> list[str]:
    eff, sec = prof["effort"], cfg["security"]
    if provider == "det":
        return split_cmd(det_cmd or "")
    model = model_for(provider, eff, cfg)
    if provider == "claude":
        tools = scoped_tools(prof["tools"]) + ("," + prof["exec_tools"] if allow_exec and prof.get("exec_tools") else "")
        # Modo default: lo no autorizado pide permiso y en -p se deniega (acceptEdits auto-aprobaba comandos de archivos).
        cmd = ["claude"] + ([] if interactive else ["-p"]) + ["--model", model, "--effort", eff,
               "--permission-mode", "default", "--allowedTools", tools,
               "--disallowedTools", ",".join(deny_list(prof, cfg, allow_exec)), *prof["claude_flags"]]
        if not interactive:  # --max-turns y --max-budget-usd solo existen en modo -p
            cmd += ["--no-session-persistence", "--max-turns", str(prof["max_turns"]),
                    "--max-budget-usd", str(prof["max_budget_usd"]), "--output-format", "stream-json", "--verbose"]
        if prof.get("append_prompt"):
            cmd += ["--append-system-prompt-file", str(ROOT / prof["append_prompt"])]
        if "--strict-mcp-config" in prof["claude_flags"] and "--safe-mode" not in prof["claude_flags"]:
            for c in mcp_configs:
                cmd += ["--mcp-config", c]
        for d in add_dirs:
            cmd += ["--add-dir", d]
        return cmd
    if provider == "codex":
        sandbox = sec["codex_sandbox_write"] if allow_write else sec["codex_sandbox"]
        flags = list(prof.get("codex_flags", []))
        if "--ignore-user-config" in flags and sys.platform == "win32" and sec.get("codex_windows_sandbox"):
            flags += ["-c", f"windows.sandbox={sec['codex_windows_sandbox']}"]
        return [codex_bin or codex_binary(cfg), "exec", "-s", sandbox, "--skip-git-repo-check", "--ephemeral", "--json",
                *flags, "-m", model, "-c", f"model_reasoning_effort={eff}", "-C", cwd, "-"]
    if provider == "agy":
        mode = sec["agy_mode_write"] if allow_write else sec["agy_mode"]
        # agy 1.4.12 aplica --mode plan anteponiendo el slash command '/plan' (sonda 2026-11-28: lastUserInput
        # '/plan ...'); --disable-slash-commands lo elimina y el agente intento write_file/run_command sin plan.
        # En plan no se pasa; la expansion accidental se neutraliza en run_provider (prompt sin '/' inicial).
        cmd = ["agy", "--model", model, "--effort", eff, "--mode", mode,
               *([] if mode == "plan" else ["--disable-slash-commands"]), "--output-format", "json"]
        for d in add_dirs:
            cmd += ["--add-dir", d]
        return cmd + ["-p"]  # el prompt se anade al final
    raise ValueError(f"proveedor desconocido: {provider}")


def security_check(cmd: list[str], provider: str, cfg: dict, interactive: bool = False) -> list[str]:
    """Controles obligatorios sobre el comando final: si alguno falla, se bloquea."""
    blocks = []
    joined = " ".join(cmd)
    for flag in cfg["security"]["forbidden_flags"]:
        if flag in joined:
            blocks.append(f"bandera prohibida: {flag}")
    if provider == "claude":
        if "--disallowedTools" not in cmd or not cmd[cmd.index("--disallowedTools") + 1]:
            blocks.append("faltan reglas de denegacion (--disallowedTools)")
        if "--safe-mode" in cmd and "Write(**/.env*)" not in joined:
            blocks.append("safe-mode apaga los hooks y no hay denegacion sustituta para secretos")
        if not interactive and ("--max-turns" not in cmd or "--max-budget-usd" not in cmd):
            blocks.append("falta presupuesto (--max-turns / --max-budget-usd)")
    if provider == "codex" and "-s" not in cmd:
        blocks.append("codex sin sandbox explicito")
    if provider == "agy":
        mode = cmd[cmd.index("--mode") + 1] if "--mode" in cmd and cmd.index("--mode") + 1 < len(cmd) else None
        if mode is None:
            blocks.append("agy sin --mode explicito")
        elif mode == "plan" and "--disable-slash-commands" in cmd:
            blocks.append("agy: --disable-slash-commands anula --mode plan (se implementa como '/plan')")
    if provider == "det" and not cmd:
        blocks.append("proveedor determinista sin --det-cmd")
    return blocks


def read_log(log: Path | None) -> list[dict]:
    if not log or not log.is_file():
        return []
    with log.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def check_limits(a, prof: dict, cfg: dict, chain: list[str], provider: str, rows: list[dict]) -> list[str]:
    lim, blocks = cfg["limits"], []
    if provider in chain:
        blocks.append(f"ciclo de delegacion: {provider} ya esta en la cadena {chain}")
    if len(chain) >= lim["max_delegation_depth"]:
        blocks.append(f"profundidad de delegacion {len(chain)} >= {lim['max_delegation_depth']}: un trabajador delegado no re-delega")
    mine = [r for r in rows if r.get("task_id") == a.task_id] if a.task_id else []
    if a.role == "reviewer" and sum(r.get("rol") == "reviewer" for r in mine) >= lim["max_review_cycles"]:
        blocks.append(f"ciclos de revision agotados para {a.task_id}: max {lim['max_review_cycles']}")
    if a.role == "worker" and any(r.get("rol") == "worker" and r.get("estado") == "OK" for r in mine):
        blocks.append(f"tarea duplicada: {a.task_id} ya se completo (usar otro --task-id o --role reviewer)")
    used = sum(int(r.get("total") or 0) for r in mine)
    if used >= prof.get("max_task_tokens", float("inf")):
        blocks.append(f"presupuesto de tokens agotado para {a.task_id}: {used} >= {prof['max_task_tokens']}")
    if len(mine) >= lim.get("max_delegations_per_task", float("inf")):
        blocks.append(f"presupuesto de coordinacion agotado para {a.task_id}: {len(mine)} intentos/delegaciones")
    for dep in a.depends_on:
        ok = [r for r in rows if r.get("task_id") == dep and r.get("estado") == "OK" and r.get("calidad") != "FAIL"]
        if not ok:
            blocks.append(f"dependencia no satisfecha: {dep} no tiene resultado OK validado")
    return blocks


def integrity_snapshot(root: Path | None, cfg: dict) -> dict[str, str]:
    """Huella sha256 de archivos protegidos del proyecto: secretos y configuracion."""
    if root is None or not root.is_dir():
        return {}
    sec = cfg["security"]
    names = [n.lower() for n in sec["protected_names"]]
    paths = [p.replace("\\", "/") for p in sec["protected_paths"]]
    snap = {}
    def fail(exc):
        raise RuntimeError(f"inventario de integridad incompleto: {exc}")
    for dirpath, dirnames, filenames in os.walk(root, onerror=fail):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            full = Path(dirpath) / fn
            rel = full.relative_to(root).as_posix()
            low = fn.lower()
            if low in (".env.example", ".env.sample", ".env.template"):
                continue
            if any(fnmatch.fnmatchcase(low, n) for n in names) or any(rel == p or (p.endswith("/") and rel.startswith(p)) for p in paths):
                try:
                    snap[rel] = hashlib.sha256(full.read_bytes()).hexdigest()  # contenido, no mtime/tamano
                except OSError as exc:  # inventario incompleto: nunca declarar integridad valida
                    fail(exc)
    return snap


def integrity_diff(before: dict, after: dict) -> list[str]:
    changed = [k for k in after if k not in before or before[k] != after[k]]
    removed = [k for k in before if k not in after]
    return sorted(changed + removed)


def parse_stream(lines) -> dict:
    """Claude stream-json, Codex --json o Agy json: toma init, result y el ultimo bloque con usage."""
    lines = list(lines)
    try:  # un unico objeto JSON formateado en varias lineas (Agy)
        whole = json.loads("\n".join(lines))
        if isinstance(whole, dict):
            lines = [json.dumps(whole)]
    except ValueError:
        pass
    init, result, usage, last_msg, model_seen, error = {}, {}, {}, "", None, ""
    for line in lines:
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        if obj.get("type") == "system" and obj.get("subtype") == "init":
            init = obj
        if obj.get("type") == "result":
            result = obj
        if isinstance(obj.get("usage"), dict):
            usage = obj["usage"]
        if "type" not in obj and (obj.get("status") == "ERROR" or  # Agy json (Claude/Codex llevan 'type')
                                  (obj.get("status") == "SUCCESS" and {"response", "conversation_id"} & obj.keys())):
            u2 = obj.get("usage") if isinstance(obj.get("usage"), dict) else {}
            # thinking_tokens se factura como salida; antes se omitia del registro.
            usage = {"input_tokens": u2.get("input_tokens", 0),
                     "output_tokens": u2.get("output_tokens", 0) + u2.get("thinking_tokens", 0),
                     "cache_read_input_tokens": u2.get("cache_read_tokens", 0)}
            if obj["status"] == "SUCCESS":
                last_msg = str(obj.get("response", ""))
                result = {**result, "num_turns": obj.get("num_turns", 0),
                          "duration_ms": obj.get("duration_seconds", 0) * 1000}
            else:  # agy sale con 0 aunque falle: el estado manda
                error = str(obj.get("error") or "ERROR sin detalle")
        item = obj.get("item") if isinstance(obj.get("item"), dict) else {}
        if item.get("type") == "agent_message" and item.get("text"):  # Codex --json
            last_msg = item["text"]
        model_seen = obj.get("model") if isinstance(obj.get("model"), str) else model_seen
    u = usage if "usage" not in result else result["usage"]
    creada = u.get("cache_creation_input_tokens", 0)
    if "cached_input_tokens" in u:  # Codex/OpenAI: input_tokens ya incluye los cacheados
        leida = u["cached_input_tokens"]
        entrada = max(u.get("input_tokens", 0) - leida, 0)
    else:
        leida = u.get("cache_read_input_tokens", 0)
        entrada = u.get("input_tokens", 0)
    salida = u.get("output_tokens", 0)
    resultado = str(result.get("result", "") or last_msg)
    ok = ((bool(result) and not result.get("is_error", False)) or (not result and bool(usage))) and bool(resultado.strip()) \
        and not error
    if error:
        resultado = "ERROR: " + error
    return {
        "turnos": result.get("num_turns", 0), "segundos": round(result.get("duration_ms", 0) / 1000),
        "entrada": entrada, "cache_creada": creada, "cache_leida": leida, "salida": salida,
        "total": entrada + creada + leida + salida,
        "ponderado": round(entrada + creada * 1.25 + leida * 0.1 + salida * 5),
        "costo_nocional_usd": round(result.get("total_cost_usd", 0), 3),
        "costo_real": ("SIN_API_KEY_DECLARADA_FACTURA_NO_VERIFICADA" if init.get("apiKeySource") == "none"
                       else "API_VER_FACTURA" if init.get("apiKeySource") else "NO_OBSERVADO"),
        "cuota": "NO_OBSERVADA",
        "herramientas": len(init.get("tools", [])), "mcp": len(init.get("mcp_servers", [])),
        "skills": len(init.get("skills", [])), "modelo_efectivo": init.get("model") or model_seen or "NO_OBSERVADO",
        "resultado": resultado[:200], "ok": ok,
    }


def append_log(path: Path, row: dict) -> None:
    fields = FIELDS
    new = not path.exists() or not path.stat().st_size
    if not new:
        with path.open(encoding="utf-8") as fh:
            fields = next(csv.reader(fh), FIELDS)  # respeta registros previos con otra cabecera
    with path.open("a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow(row)


TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def valid_task_id(task_id: str | None) -> bool:
    return bool(TASK_ID_RE.match(task_id or "")) and ".." not in (task_id or "")


def new_task_id(task: str) -> str:
    return "T-" + time.strftime("%Y%m%d%H%M%S") + "-" + hashlib.sha256(task.encode("utf-8")).hexdigest()[:6]


def codex_binary(cfg: dict, env: dict | None = None) -> str:
    """Binario de Codex de fuente confiable: solo security.codex_bin (profiles.json, protegido) o 'codex' del PATH.
    PREAMBRA_CODEX_BIN se ignora: una variable de entorno la puede fijar cualquier proceso y el preflight ejecuta
    el binario con --version (revision REV-ASTRA-01, P1)."""
    return cfg["security"].get("codex_bin", "").strip() or "codex"


def codex_env_override(env: dict | None = None) -> str:
    """Valor de PREAMBRA_CODEX_BIN si existe; solo para avisar de que se ignora."""
    source = os.environ if env is None else env
    return source.get("PREAMBRA_CODEX_BIN", "").strip()


def codex_needs_version(model: str) -> bool:
    """Solo los modelos con version minima exigen sondear la CLI; el resto no ejecuta nada en el preflight."""
    return model.startswith("gpt-6.3")


def codex_version(exe: str) -> str | None:
    try:
        proc = subprocess.run([exe, "--version"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    match = re.fullmatch(r"(?:codex(?:-cli)?\s+)?(\d+\.\d+\.\d+(?:-[\w.-]+)?(?:\+[\w.-]+)?)",
                         proc.stdout.strip(), re.IGNORECASE)
    return match.group(1) if match else None


def codex_version_block(model: str, version: str | None, cfg: dict) -> str | None:
    if not codex_needs_version(model):
        return None
    minimum = cfg["security"].get("codex_min_version", "0.177.0")
    if not isinstance(minimum, str) or not re.fullmatch(r"\d+\.\d+\.\d+", minimum):
        return "security.codex_min_version invalida: se exige una version X.Y.Z"
    required = tuple(map(int, minimum.split(".")))
    if version:
        release = version.split("+", 1)[0]
        core, sep, _ = release.partition("-")
        actual = tuple(map(int, core.split(".")))
        if actual > required or (actual == required and not sep):
            return None
    return (f"{model} requiere codex-cli >= {minimum}; version detectada: "
            f"{version or 'ilegible'}. Configure security.codex_bin en profiles.json (edicion humana).")


def codex_write_blocks(a, provider: str, root: Path | None, cfg: dict) -> list[str]:
    if not a.allow_write:
        return []
    accepted = getattr(a, "accept_codex_write_limits", False)
    prefix = f"--allow-write bloqueado para {provider} (proveedor efectivo)"
    if provider == "agy":
        return [f"{prefix}: Agy no puede denegar rutas protegidas"]
    if provider != "codex":
        return [f"{prefix}: la autorizacion de Codex solo cubre codex"] if accepted else []
    if not accepted:
        return [f"{prefix}: requiere --accept-codex-write-limits"]
    blocks = []
    if a.context_file:
        blocks.append(f"{prefix}: incompatible con --context-file")
    if not getattr(a, "no_fallback", False):
        blocks.append(f"{prefix}: requiere --no-fallback")
    if getattr(a, "interactive", False):
        blocks.append(f"{prefix}: incompatible con --interactive")
    if root is None or not root.is_dir():
        blocks.append(f"{prefix}: raiz del proyecto no disponible")
    if blocks:
        return blocks
    names = [n.lower() for n in cfg["security"]["protected_names"]]
    matches = []

    def fail(exc):
        raise RuntimeError(f"inventario de escritura incompleto: {exc}")

    linked = []
    try:
        for base, dirs, files in os.walk(root, onerror=fail, followlinks=False):
            dirs[:] = [d for d in dirs if d not in {".git", "node_modules"}]
            for d in dirs:  # os.walk no entra en enlaces ni junctions: su contenido no se inventaria (REV-ASTRA-01, P1)
                full = Path(base) / d
                if os.path.islink(full) or getattr(os.path, "isjunction", lambda _p: False)(full):
                    linked.append(full.relative_to(root).as_posix())
            for filename in files:
                if any(fnmatch.fnmatchcase(filename.lower(), pattern) for pattern in names):
                    matches.append((Path(base) / filename).relative_to(root).as_posix())
    except (OSError, RuntimeError) as exc:
        blocks.append(f"{prefix}: {exc}")
    if matches:
        blocks.append(f"{prefix}: archivos protegidos: " + ", ".join(sorted(matches)))
    if linked:
        blocks.append(f"{prefix}: enlaces de directorio sin inventariar: " + ", ".join(sorted(linked)))
    return blocks


def save_raw(directory: Path, task_id: str, attempt: int, provider: str, output: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
    stem = f"{task_id}-{attempt}-{provider}-{stamp}"
    index = 0
    while True:
        path = directory / (stem + (f"-{index}" if index else "") + ".jsonl")
        try:
            with path.open("x", encoding="utf-8") as stream:
                stream.write(output)
            return path
        except FileExistsError:
            index += 1


def preflight(a, cfg: dict, which=None, git=None, env: dict | None = None) -> dict:
    which, git = which or shutil.which, git or git_info
    chain = chain_from_env(env)
    a.add_dir = [str((Path(a.cwd) / d).resolve()) for d in a.add_dir]  # mismo cwd para validar y para el proveedor
    prof, blocks = resolve_profile(a.profile, a.effort, a.reason, cfg)
    if a.project == "auto":
        a.project = detect_project(Path(a.cwd), cfg, git=git) or "auto"
    proj, pblocks, root = check_project(a.project, Path(a.cwd), a.add_dir, a.allow_external_dir, cfg, git=git)
    blocks += pblocks
    focus, focus_blocks = focused_context(a, root)
    blocks += focus_blocks
    task = Path(a.task_file).read_text(encoding="utf-8") if a.task_file and Path(a.task_file).is_file() else ""
    if not a.task_id and task:
        a.task_id = new_task_id(task)
    if a.task_id and not valid_task_id(a.task_id):
        blocks.append(f"--task-id invalido (solo letras, numeros, . _ -; sin rutas): {a.task_id!r}")
        a.task_id = None
    signals = risk_signals(task) if task else []
    if signals and not a.approved_risk:
        blocks.append(f"riesgo critical en la tarea {signals}: requiere aprobacion humana (--approved-risk)")
    if (a.det_cmd or a.verify_cmd) and not a.accept_script_risk:
        blocks.append("--det-cmd/--verify-cmd ejecutan codigo del proyecto SIN sandbox (red y escritura externa no se "
                      "pueden impedir en esta plataforma): exige --accept-script-risk")
    if a.allow_exec and signals:
        blocks.append("--allow-exec no se combina con tareas de riesgo critical: los scripts escapan a las reglas por herramienta")
    known = cfg.get("known_providers", ["claude", "codex", "agy"])
    requested_bin = codex_binary(cfg, env)
    codex_exe = resolve_exe(requested_bin, which)
    version = None
    available = {p: bool(codex_exe) if p == "codex" else bool(which(p)) for p in known}
    installed = dict(available)  # diagnostico: instalado != habilitado (agy queda en False sin aceptacion)
    if a.det_cmd:
        order = ["det"]
        available["det"] = True
    else:
        order = ([a.provider] if a.provider else []) + [p for p in prof["providers"] if p != a.provider]
    if not getattr(a, "accept_agy_limits", False):
        available["agy"] = False  # ni como respaldo: ver AGY_LIMITS
        if a.provider == "agy":
            blocks.append(AGY_LIMITS)
    retired = {}  # modelo retirado = proveedor no disponible: respaldo explicito y registrado, nunca silencioso
    for p in order:
        if p == "det" or not available.get(p):
            continue
        if p == "agy" and not cfg.get("retired_models"):
            # Sin catalogo no se puede descartar un modelo de agy retirado: falla cerrado solo para agy.
            available[p], retired[p] = False, "agy bloqueado: falta retired_models en profiles.json"
        elif p == "agy" and prof["effort"] not in cfg["models"].get("agy", {}):
            # agy combina --model con --effort (sonda 2026-11-28: gemini-3.8-flash + low -> gemini-3.8-flash-low);
            # sin variante para ese esfuerzo el id resultante no existe: no se degrada en silencio.
            available[p], retired[p] = False, f"agy sin variante de modelo para el esfuerzo {prof['effort']}"
        elif why := retired_reason(model_for(p, prof["effort"], cfg), cfg, provider=p):
            available[p], retired[p] = False, why
    chosen = next((p for p in order if available.get(p)), None)
    if getattr(a, "no_fallback", False) and order and chosen != order[0]:
        # --no-fallback: el proveedor efectivo debe ser el primero del orden; si no esta disponible se bloquea.
        motivo = retired.get(order[0]) or ("no instalado o desactivado" if not available.get(order[0]) else "")
        blocks.append(f"--no-fallback: {order[0]} no disponible ({motivo}); no se cambia de proveedor")
        chosen = None
    cmd: list[str] = []
    if chosen is None:
        if not getattr(a, "no_fallback", False):
            blocks.append(f"ningun proveedor disponible en {order}")
    else:
        blocks += codex_write_blocks(a, chosen, root, cfg)
        model = model_for(chosen, prof["effort"], cfg) if chosen != "det" else ""
        if chosen == "codex" and codex_needs_version(model):
            if blocks:  # ya bloqueado: no se ejecuta ningun binario (REV-ASTRA-01, P1)
                version = None
            else:
                version = codex_version(codex_exe)
                if problem := codex_version_block(model, version, cfg):
                    blocks.append(problem)
        cmd = build_command(chosen, prof, cfg, a.cwd, a.add_dir, a.mcp_config, a.allow_write, a.allow_exec,
                            getattr(a, "interactive", False), a.det_cmd, codex_bin=codex_exe)
        blocks += security_check(cmd, chosen, cfg, getattr(a, "interactive", False))
        if a.context_file:
            blocks += check_context_files(a.context_file, root, cfg)
        blocks += check_script_cmd(a.det_cmd, root, cfg, "--det-cmd", Path(a.cwd))
        blocks += check_script_cmd(a.verify_cmd, root, cfg, "--verify-cmd", Path(a.cwd))
        if chosen not in ("det", "codex") and not resolve_exe(cmd[0], which):
            blocks.append(f"ejecutable de {chosen} no es un binario nativo resoluble: se rechaza shell para evitar inyeccion")
        if getattr(a, "interactive", False) and not getattr(a, "accept_interactive_limits", False):
            blocks.append("modo interactivo sin presupuesto, registro ni integridad posterior: exige --accept-interactive-limits")
        if getattr(a, "interactive", False) and chain:
            blocks.append(f"sesion interactiva pedida desde una delegacion {chain}: un trabajador no abre sesiones")
        blocks += check_limits(a, prof, cfg, chain, chosen, read_log(Path(a.log) if a.log else None))
    return {
        "status": "BLOCKED" if blocks else "READY", "blocks": blocks, **proj, "task_id": a.task_id,
        "profile": prof["name"], "provider_order": order, "providers_available": available,
        **({"context": focus} if focus else {}),
        "codex_bin": codex_exe or requested_bin, "codex_version": version,
        "codex_bin_env_ignorado": bool(codex_env_override(env)),
        "providers_installed": installed,
        "agy_gate": "ACEPTADO (--accept-agy-limits)" if getattr(a, "accept_agy_limits", False)
                    else "BLOQUEADO: requiere autorizacion explicita del fundador (--accept-agy-limits)",
        "retired_skipped": retired,
        "provider": chosen, "fallback_used": bool(chosen and ((a.provider and chosen != a.provider)
                                                          or (retired and chosen != order[0]))),
        "retired_catalog": "PRESENTE" if cfg.get("retired_models") else "AUSENTE (no se excluyen modelos retirados)",
        "no_retry": bool(getattr(a, "no_retry", False)), "no_fallback": bool(getattr(a, "no_fallback", False)),
        "model_candidate": getattr(a, "model_candidate", None),
        "model_planned": model_for(chosen, prof["effort"], cfg) if chosen else None,
        "model_effective": "NO_OBSERVADO (se lee del evento init al ejecutar)",
        "effort": prof["effort"], "tools_allowed": cmd[cmd.index("--allowedTools") + 1] if "--allowedTools" in cmd else None,
        "deny_rules": len(deny_list(prof, cfg, a.allow_exec)), "hooks": prof.get("hooks"),
        "exec": "PERMITIDO (limitacion: scripts no pasan por reglas por herramienta; integridad posterior)" if a.allow_exec else "NO",
        "interactive_limits": ("sin presupuesto ni integridad automaticos (limitacion de la plataforma)"
                               if getattr(a, "interactive", False) else None),
        "budget": {"max_turns": prof["max_turns"], "max_budget_usd_nocional": prof["max_budget_usd"],
                   "max_task_tokens": prof.get("max_task_tokens"), **cfg["limits"]},
        "risk_signals": signals, "delegation_chain": chain, "project_root": str(root) if root else None, "command": cmd,
    }


def focused_context(a, root: Path | None) -> tuple[dict | None, list[str]]:
    """Advisory planning only. Selected skill text becomes reference material, not executable hooks."""
    skills = list(dict.fromkeys(getattr(a, "focus_skill", [])))
    if not getattr(a, "focused_context", False):
        return None, ["--focus-skill requiere --focused-context"] if skills else []
    conflicts = [flag for field, flag in (
        ("allow_write", "--allow-write"), ("allow_exec", "--allow-exec"),
        ("accept_codex_write_limits", "--accept-codex-write-limits"),
        ("add_dir", "--add-dir"), ("mcp_config", "--mcp-config"),
        ("context_file", "--context-file"), ("interactive", "--interactive"),
        ("det_cmd", "--det-cmd"), ("verify_cmd", "--verify-cmd"),
        ("allow_external_dir", "--allow-external-dir"),
    ) if getattr(a, field, False)]
    blocks = [f"--focused-context no se combina con {flag}" for flag in conflicts]
    if a.provider != "codex" or not getattr(a, "no_fallback", False):
        blocks.append("--focused-context requiere --provider codex --no-fallback")
    if root is None:
        blocks.append("--focused-context requiere un proyecto registrado")
    if len(skills) > 3:
        blocks.append("--focused-context admite hasta 3 skills explicitas")
    refs = []
    for name in skills[:3]:
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or len(name) > 64:
            blocks.append(f"--focus-skill invalida: {name!r}")
            continue
        source = root / "skills" / name / "SKILL.md" if root else None
        if source is None or not source.is_file() or source.resolve() != source:
            blocks.append(f"--focus-skill no disponible como referencia local canonica: {name}")
            continue
        size = source.stat().st_size
        if size > 8192 or sum(item["bytes"] for item in refs) + size > 12288:
            blocks.append(f"--focus-skill supera el presupuesto de referencias: {name}")
            continue
        refs.append({"name": name, "bytes": size, "path": f"preambra-referencias/{name}.md"})
    return {"mode": "focused_read_only", "project_policy_bytes": LEAN_PROMPT.stat().st_size,
            "skill_reference_bytes": sum(item["bytes"] for item in refs),
            "skill_references": refs, "native_project_skills": "not mounted",
            "global_context": "unchanged; not measured"}, blocks


def neutral_workspace(task_id: str, files: list[str], root: Path, *, focus: dict | None = None) -> Path:
    """Carpeta neutra: solo los archivos autorizados (rutas relativas al proyecto) y las reglas LEAN como AGENTS.md.
    Evita que Codex cargue AGENTS.md completo y las skills del repo (.agents/skills)."""
    if not valid_task_id(task_id):
        raise ValueError(f"task_id invalido: {task_id!r}")
    base = Path(tempfile.gettempdir()) / "preambra-neutral"
    base.mkdir(exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix=f"{task_id}-", dir=base))  # carpeta nueva y exclusiva; nunca se borra nada
    for rel in files:
        src = (root / rel).resolve()
        target = (dest / rel).resolve()
        if not is_within(target, dest):
            raise ValueError(f"destino fuera de la carpeta neutra: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
    (dest / "AGENTS.md").write_bytes(LEAN_PROMPT.read_bytes())
    if focus:
        for item in focus["skill_references"]:
            source = root / "skills" / item["name"] / "SKILL.md"
            target = dest / item["path"]
            if not source.is_file() or source.resolve() != source:
                raise ValueError("La referencia cambio desde el preflight: " + item["name"])
            payload = source.read_bytes()
            if len(payload) != item["bytes"]:
                raise ValueError("El tamano de la referencia cambio desde el preflight: " + item["name"])
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(payload)
    return dest


SAFE_ENV_KEYS = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "HOME", "LANG")


def clean_env(chain: list[str] | None = None) -> dict:
    """Entorno minimo para scripts (--det-cmd/--verify-cmd): sin tokens, claves ni proxies heredados.
    No bloquea la red ni la escritura externa: eso exige un sandbox que la plataforma no ofrece aqui."""
    env = {k: v for k, v in os.environ.items() if k.upper() in SAFE_ENV_KEYS}
    env[CHAIN_ENV] = ",".join(chain or [])
    return env


def split_cmd(cmd_text: str) -> list[str]:
    return [x.strip("\"'") for x in shlex.split(cmd_text, posix=sys.platform != "win32")]


def check_script_cmd(cmd_text: str | None, root: Path | None, cfg: dict, label: str, cwd: Path | None = None) -> list[str]:
    """--det-cmd / --verify-cmd: solo 'python|node <script versionado> [args]'; el interprete es un nombre desnudo
    (resuelto por PATH), el script se valida y se ejecuta con la MISMA ruta relativa al cwd, sin '..'."""
    if not cmd_text:
        return []
    parts = split_cmd(cmd_text)
    if (not parts or parts[0].lower() not in cfg["security"]["script_runners"] or len(parts) < 2
            or parts[1].startswith("-")):
        return [f"{label} debe ser 'python|node <script del proyecto>' (interprete sin ruta, sin -c/-e): {cmd_text!r}"]
    rel = Path(parts[1])
    if rel.is_absolute() or ".." in rel.parts:
        return [f"{label}: la ruta del script debe ser relativa al cwd y sin '..': {parts[1]}"]
    script = ((cwd or root or Path(".")) / rel) if root else rel
    if root is None or not script.is_file() or not is_within(script, root):
        return [f"{label}: script fuera del proyecto o inexistente: {parts[1]}"]
    if (root / ".git").exists():
        try:
            tracked = subprocess.run(["git", "-C", str(root), "ls-files", "--error-unmatch", str(script.resolve())],
                                     capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            return [f"{label}: el control de git agoto su tiempo (fail-closed)"]
        if tracked.returncode != 0:
            return [f"{label}: el script no esta versionado en git (solo se ejecuta codigo revisado): {parts[1]}"]
    return []


def check_context_files(files: list[str], root: Path | None, cfg: dict) -> list[str]:
    blocks = []
    names = [n.lower() for n in cfg["security"]["protected_names"]]
    for rel in files:
        r = Path(rel)
        src = (root / r) if root else r
        if r.is_absolute() or ".." in r.parts:
            blocks.append(f"--context-file debe ser relativo al proyecto y sin '..': {rel}")
        elif root is None or not src.is_file() or not is_within(src, root):
            blocks.append(f"--context-file invalido o fuera del proyecto: {rel}")
        elif src.is_symlink():
            blocks.append(f"--context-file es un enlace simbolico: {rel}")
        elif any(fnmatch.fnmatchcase(n_, n) for n in names for n_ in (src.name.lower(), src.resolve().name.lower())):
            blocks.append(f"--context-file protegido (secreto): {rel}")
    return blocks


def resolve_exe(name: str, which=None) -> str | None:
    """Ruta absoluta del binario; en Windows solo .exe (un .cmd/.bat obligaria a pasar por cmd.exe)."""
    path = (which or shutil.which)(name)
    if not path:
        return None
    if sys.platform == "win32" and str(path).lower().endswith((".cmd", ".bat")):
        return None
    return str(path)


def run_provider(cmd: list[str], provider: str, task: str, cwd: str, env: dict) -> subprocess.CompletedProcess:
    """Nunca shell=True: la tarea no puede inyectar comandos (hallazgo critico de la revision V31-REV)."""
    exe = resolve_exe(cmd[0])
    if exe is None:
        raise RuntimeError(f"binario no resoluble sin shell: {cmd[0]}")
    cmd = [exe, *cmd[1:]]
    if provider == "agy":
        if task.lstrip().startswith("/"):  # sin --disable-slash-commands, un '/' inicial invocaria un comando
            task = "Tarea: " + task.lstrip()
        cmd, task = cmd + [task], ""  # argumento de proceso, sin interprete de shell
    if provider == "det":
        env = clean_env([x for x in env.get(CHAIN_ENV, "").split(",") if x])  # el script no hereda secretos del entorno
    return subprocess.run(cmd, input=task if provider != "det" else None, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", cwd=cwd, env=env)


def parser(cfg: dict) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", choices=sorted(cfg["profiles"]), default=cfg["default_profile"])
    ap.add_argument("--project", default="auto", help="Id de profiles.json o 'auto' (por el remote del cwd).")
    ap.add_argument("--task-file")
    ap.add_argument("--cwd", default=".")
    ap.add_argument("--add-dir", action="append", default=[])
    ap.add_argument("--allow-external-dir", action="store_true")
    ap.add_argument("--mcp-config", action="append", default=[])
    ap.add_argument("--provider", choices=["claude", "codex", "agy", "det"])
    ap.add_argument("--det-cmd", help="Ejecucion determinista sin IA (se prefiere cuando basta).")
    ap.add_argument("--effort")
    ap.add_argument("--reason")
    ap.add_argument("--model-candidate", metavar="NOMBRE",
                    help="Aplica una candidata de team/profiles/candidates/ solo en esta ejecucion (sin ella: perfiles vigentes).")
    ap.add_argument("--approved-risk", action="store_true", help="El fundador aprobo el riesgo detectado.")
    ap.add_argument("--allow-write", action="store_true", help="Solicita escritura. Agy permanece bloqueado.")
    ap.add_argument("--accept-codex-write-limits", action="store_true",
                    help="El fundador acepta que workspace-write de Codex no puede denegar rutas protegidas.")
    ap.add_argument("--allow-exec", action="store_true", help="Claude: anade exec_tools del perfil (Bash(python *)).")
    ap.add_argument("--context-file", action="append", default=[],
                    help="Codex/Agy: copia solo estos archivos (relativos al proyecto) a una carpeta neutra y trabaja alli.")
    ap.add_argument("--focused-context", action="store_true",
                    help="Codex solo lectura: aplica las reglas LEAN sin montar el proyecto; requiere --no-fallback.")
    ap.add_argument("--focus-skill", action="append", default=[], metavar="NOMBRE",
                    help="Incluye el SKILL.md canonico como referencia de texto (hasta 3); no monta scripts ni plugins.")
    ap.add_argument("--task-id")
    ap.add_argument("--depends-on", action="append", default=[])
    ap.add_argument("--role", choices=["worker", "reviewer"], default="worker")
    ap.add_argument("--label", default="")
    ap.add_argument("--log")
    ap.add_argument("--raw-dir", help="Carpeta donde guardar la salida bruta de cada intento (evidencia).")
    ap.add_argument("--verify-cmd", help="Comprobacion determinista posterior; su exit code fija 'calidad'.")
    ap.add_argument("--accept-script-risk", action="store_true",
                    help="Acepta que los scripts autorizados corren sin sandbox (solo entorno limpio e integridad posterior).")
    ap.add_argument("--no-retry", action="store_true",
                    help="Un solo intento por proveedor: sin reintentos automaticos (ni siquiera los fallos sin consumo).")
    ap.add_argument("--no-fallback", action="store_true",
                    help="Solo el primer proveedor del orden: si no esta disponible o falla, no se pasa a otro.")
    ap.add_argument("--accept-agy-limits", action="store_true",
                    help="Acepta usar Antigravity sabiendo que su terminal y sus MCP globales no se pueden restringir.")
    ap.add_argument("--accept-interactive-limits", action="store_true",
                    help="Acepta que la sesion interactiva no aplica presupuesto ni integridad automaticos.")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--interactive", action="store_true")
    return ap


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # consola cp1252: una respuesta con '→' rompia el resumen (REV-CM-02)
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    cfg = load_config()
    a = parser(cfg).parse_args(argv)
    base_cfg = cfg
    if a.model_candidate is not None:
        try:
            cfg = apply_candidate(cfg, a.model_candidate)
        except ValueError as exc:
            print(json.dumps({"status": "BLOCKED", "blocks": [str(exc)]}, ensure_ascii=False))
            return 2
    a.cwd = str(Path(a.cwd).resolve())
    if a.interactive and a.provider not in (None, "claude"):
        print(json.dumps({"status": "BLOCKED", "blocks": ["--interactive solo esta implementado para Claude CLI"]}))
        return 2
    report = preflight(a, cfg)

    def candidate_applies(provider: str | None) -> bool:
        return provider in cfg["models"] and (model_for(provider, report["effort"], cfg)
                                              != model_for(provider, report["effort"], base_cfg))

    if a.model_candidate is not None and report["provider"] and not candidate_applies(report["provider"]):
        report["status"] = "BLOCKED"
        report["blocks"].append(f"la candidata {a.model_candidate} no se aplica a {report['provider']} con esfuerzo {report['effort']}")
    if a.check or a.dry_run or report["status"] == "BLOCKED":
        if a.check:
            report.pop("command")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2 if report["status"] == "BLOCKED" else 0
    if a.interactive:
        print(json.dumps({k: report[k] for k in ("project", "profile", "model_planned", "effort", "deny_rules", "hooks")},
                         ensure_ascii=False))
        iroot = Path(report["project_root"]) if report["project_root"] else None
        try:
            ibefore = integrity_snapshot(iroot, cfg)
        except RuntimeError as exc:
            print(json.dumps({"status": "BLOCKED", "blocks": [str(exc)]}, ensure_ascii=False))
            return 2
        irc = 1
        try:
            irc = subprocess.call([resolve_exe("claude"), *report["command"][1:]], cwd=a.cwd,
                                  env={**os.environ, CHAIN_ENV: ",".join(chain_from_env() + ["claude"])})
        except KeyboardInterrupt:
            irc = 130
        try:
            ivio = integrity_diff(ibefore, integrity_snapshot(iroot, cfg))
        except RuntimeError as exc:
            ivio = [str(exc)]
        print(json.dumps({"integridad_posterior": "VIOLACION" if ivio else "OK", "violaciones": ivio,
                          "presupuesto": "NO_APLICABLE_EN_INTERACTIVO"}, ensure_ascii=False))
        return 3 if ivio else irc
    if not (a.task_file and a.log):
        print(json.dumps({"status": "BLOCKED", "blocks": ["ejecucion real exige --task-file y --log"]}))
        return 2
    task = Path(a.task_file).read_text(encoding="utf-8")
    chain = chain_from_env()
    prof, _ = resolve_profile(a.profile, a.effort, a.reason, cfg)
    root = Path(report["project_root"]) if report["project_root"] else None
    rc, attempt = 1, 0
    candidates = [p for p in report["provider_order"] if report["providers_available"].get(p)]
    if a.no_fallback:  # solo el proveedor elegido en el preflight; nunca un respaldo
        candidates = [report["provider"]] if report["provider"] else []
    for provider in candidates:
        if a.allow_write and provider == "agy":
            continue
        if provider == "codex" and report["provider"] != "codex":
            if a.allow_write:
                continue  # Codex nunca recibe escritura como respaldo
            fallback_model = model_for(provider, prof["effort"], cfg)
            version = codex_version(report["codex_bin"]) if codex_needs_version(fallback_model) else None
            if problem := codex_version_block(fallback_model, version, cfg):
                print(json.dumps({"status": "BLOCKED", "blocks": [problem]}, ensure_ascii=False))
                return 2
        run_cwd, run_task = a.cwd, task
        if report.get("context") and root:
            focus = report["context"]
            try:
                run_cwd = str(neutral_workspace(a.task_id, [], root, focus=focus))
            except (OSError, ValueError) as exc:
                print(json.dumps({"status": "BLOCKED", "blocks": [str(exc)]}, ensure_ascii=False))
                return 2
            references = ", ".join(item["path"] for item in focus["skill_references"])
            run_task += "\n\n[Lanzador] Contexto de solo lectura: solo reglas LEAN y referencias seleccionadas."
            if references:
                run_task += " Lee estas referencias de trabajo: " + references + "."
            run_task += " Si faltan archivos o dependencias, reportalo sin buscarlos fuera de esta carpeta."
        elif a.context_file and provider in ("codex", "agy") and root:
            run_cwd = str(neutral_workspace(a.task_id, a.context_file, root))
            # CINE01-CDX-01 y EXC-CDX-02 fallaron buscando el archivo en otra ruta: se anuncia la ruta real en la neutra.
            run_task = task + "\n\n[Lanzador] Archivos disponibles, rutas relativas a la carpeta de trabajo: " + \
                ", ".join(Path(f).as_posix() for f in a.context_file) + ". No hay otros archivos del proyecto."
        cmd = build_command(provider, prof, cfg, run_cwd, a.add_dir, a.mcp_config, a.allow_write, a.allow_exec,
                            False, a.det_cmd, codex_bin=report["codex_bin"])
        if security_check(cmd, provider, cfg):  # el respaldo pasa los mismos controles
            continue
        # Code Mode es experimental y solo para la sesion interactiva del piloto: un trabajador delegado no lo hereda
        # aunque el shell lo tenga activo ("0" lo mantiene apagado, docs oficiales).
        env = {**os.environ, CHAIN_ENV: ",".join(chain + [provider]), CODE_MODE_ENV: "0"}
        tries = 1 if a.no_retry else cfg["limits"]["max_retries"] + 1
        for n in range(tries):
            again = check_limits(a, prof, cfg, chain, provider, read_log(Path(a.log)))
            again += codex_write_blocks(a, provider, root, cfg)
            if again:  # presupuesto, coordinacion y duplicados se revalidan antes de cada intento y respaldo
                print(json.dumps({"status": "BLOCKED", "task_id": a.task_id, "blocks": again}, ensure_ascii=False))
                return 2
            attempt += 1
            t0 = time.time()
            try:
                before = integrity_snapshot(root, cfg)
            except RuntimeError as exc:
                print(json.dumps({"status": "BLOCKED", "task_id": a.task_id, "blocks": [str(exc)]}, ensure_ascii=False))
                return 2
            proc = run_provider(cmd, provider, run_task, run_cwd, env)
            try:
                violations = integrity_diff(before, integrity_snapshot(root, cfg))
            except RuntimeError as exc:
                violations = [str(exc)]  # sin inventario posterior no se puede afirmar integridad
            stats = parse_stream(proc.stdout.splitlines()) if provider != "det" else {
                **parse_stream([]), "resultado": proc.stdout.strip()[:200], "ok": True}
            if a.raw_dir:
                save_raw(Path(a.raw_dir), a.task_id, attempt, provider, proc.stdout)
            stats["segundos"] = stats["segundos"] or round(time.time() - t0)
            ok = proc.returncode == 0 and stats["ok"]
            calidad = ""
            if ok and not violations and a.verify_cmd:
                vparts = split_cmd(a.verify_cmd)
                try:
                    vexe = resolve_exe(vparts[0])
                    if vexe is None:
                        raise subprocess.TimeoutExpired(vparts, 0)  # interprete no nativo: FAIL, nunca via shell
                    v = subprocess.run([vexe, *vparts[1:]], cwd=a.cwd, timeout=600,
                                       env=clean_env(chain))
                    calidad = "PASS" if v.returncode == 0 else "FAIL"
                except subprocess.TimeoutExpired:
                    calidad = "FAIL"  # un control que agota su tiempo bloquea, no aprueba
                violations = integrity_diff(before, integrity_snapshot(root, cfg))  # el verificador tambien se audita
            estado = ("VIOLACION_INTEGRIDAD" if violations else "FALLO_CALIDAD" if calidad == "FAIL"
                      else "OK" if ok else f"FALLO_rc{proc.returncode}")
            row = {"fecha": time.strftime("%Y-%m-%d %H:%M"), "task_id": a.task_id, "etiqueta": " ".join(x for x in (a.label, f"candidata:{a.model_candidate}" if candidate_applies(provider) else "") if x),
                   "rol": a.role, "intento": attempt, "perfil": a.profile, "proveedor": provider,
                   "modelo": stats["modelo_efectivo"] if stats["modelo_efectivo"] != "NO_OBSERVADO" else model_for(provider, prof["effort"], cfg) + " (planeado)",
                   "esfuerzo": prof["effort"], "estado": estado, "coordinacion": len(chain) + 1, "calidad": calidad, **stats,
                   "motivo": "" if ok else (("transitorio_sin_consumo" if not stats["total"] else "fallo_con_consumo")
                                            + ": " + (stats["resultado"] or proc.stderr.strip()[:120] or "sin salida")
                                            + ("; sin reintento (--no-retry)" if a.no_retry else "")
                                            + ("; sin respaldo (--no-fallback)" if a.no_fallback else ""))}
            append_log(Path(a.log), row)
            print(json.dumps({**{k: row[k] for k in ("task_id", "proveedor", "modelo", "intento", "estado", "turnos", "total",
                                                    "calidad", "resultado")}, "violaciones": violations}, ensure_ascii=False))
            if violations:
                return 3  # nunca se reintenta ni se pasa a otro proveedor tras una violacion
            if calidad == "FAIL":
                return 4
            if ok:
                return 0
            rc = proc.returncode or 1
            if stats["total"]:
                break  # fallo que ya consumio tokens: repetirlo igual gastaria lo mismo (caso Agy ~103 k); al respaldo
            if n + 1 < tries:  # fallo transitorio sin consumo (p. ej. agy 'empty conversation id'): espera creciente
                time.sleep(RETRY_BACKOFF_S[min(n, len(RETRY_BACKOFF_S) - 1)])
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
