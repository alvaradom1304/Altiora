## A. Lista de cambios

**VERIFICADO** mediante lectura de los tres archivos disponibles. `medium` ya utiliza Astra. El parche conserva ese valor.

- `scripts/lean_run.py` — `parser`: incorpora `--accept-codex-write-limits`.
- `scripts/lean_run.py` — `codex_write_blocks`: centraliza las condiciones de autorización y el inventario de archivos protegidos.
- `scripts/lean_run.py` — `preflight`: valida la escritura sobre el proveedor efectivo y muestra el binario y su versión.
- `scripts/lean_run.py` — `codex_binary`, `codex_version` y `codex_version_block`: resuelven el ejecutable y comprueban su compatibilidad.
- `scripts/lean_run.py` — `build_command`: utiliza el binario seleccionado.
- `scripts/lean_run.py` — `main`: revalida la autorización antes de cada intento, controla la versión en respaldos y conserva la auditoría de integridad.
- `scripts/lean_run.py` — `save_raw`: conserva cada evidencia mediante fecha UTC y creación exclusiva.
- `team/profiles/profiles.json` — `security` y `models.codex`: actualiza permisos, versión mínima, evidencia fechada y modelos.
- `scripts/test_lean_run.py` — `pf`, pruebas existentes y `CodexUpdateTest`: incorpora dobles para la versión, autorización, integridad, modelos, resolución del binario y conservación de evidencia.

## B. Parche unified diff

```diff
diff --git a/scripts/lean_run.py b/scripts/lean_run.py
--- a/scripts/lean_run.py
+++ b/scripts/lean_run.py
@@ -230,7 +230,7 @@
 
 def build_command(provider: str, prof: dict, cfg: dict, cwd: str, add_dirs: list[str], mcp_configs: list[str],
                   allow_write: bool = False, allow_exec: bool = False, interactive: bool = False,
-                  det_cmd: str | None = None) -> list[str]:
+                  det_cmd: str | None = None, codex_bin: str | None = None) -> list[str]:
     eff, sec = prof["effort"], cfg["security"]
     if provider == "det":
         return split_cmd(det_cmd or "")
@@ -257,7 +257,7 @@
         flags = list(prof.get("codex_flags", []))
         if "--ignore-user-config" in flags and sys.platform == "win32" and sec.get("codex_windows_sandbox"):
             flags += ["-c", f"windows.sandbox={sec['codex_windows_sandbox']}"]
-        return ["codex", "exec", "-s", sandbox, "--skip-git-repo-check", "--ephemeral", "--json",
+        return [codex_bin or codex_binary(cfg), "exec", "-s", sandbox, "--skip-git-repo-check", "--ephemeral", "--json",
                 *flags, "-m", model, "-c", f"model_reasoning_effort={eff}", "-C", cwd, "-"]
     if provider == "agy":
         mode = sec["agy_mode_write"] if allow_write else sec["agy_mode"]
@@ -454,8 +454,96 @@
     return "T-" + time.strftime("%Y%m%d%H%M%S") + "-" + hashlib.sha256(task.encode("utf-8")).hexdigest()[:6]
 
 
+def codex_binary(cfg: dict, env: dict | None = None) -> str:
+    source = os.environ if env is None else env
+    return (source.get("PREAMBRA_CODEX_BIN", "").strip()
+            or cfg["security"].get("codex_bin", "").strip() or "codex")
+
+
+def codex_version(exe: str) -> str | None:
+    try:
+        proc = subprocess.run([exe, "--version"], capture_output=True, text=True,
+                              encoding="utf-8", errors="replace", timeout=10)
+    except (OSError, subprocess.TimeoutExpired):
+        return None
+    if proc.returncode != 0:
+        return None
+    match = re.fullmatch(r"(?:codex(?:-cli)?\s+)?(\d+\.\d+\.\d+(?:-[\w.-]+)?(?:\+[\w.-]+)?)",
+                         proc.stdout.strip(), re.IGNORECASE)
+    return match.group(1) if match else None
+
+
+def codex_version_block(model: str, version: str | None, cfg: dict) -> str | None:
+    if not model.startswith("gpt-6.3"):
+        return None
+    minimum = cfg["security"].get("codex_min_version", "0.177.0")
+    if not isinstance(minimum, str) or not re.fullmatch(r"\d+\.\d+\.\d+", minimum):
+        return "security.codex_min_version invalida: se exige una version X.Y.Z"
+    required = tuple(map(int, minimum.split(".")))
+    if version:
+        release = version.split("+", 1)[0]
+        core, sep, _ = release.partition("-")
+        actual = tuple(map(int, core.split(".")))
+        if actual > required or (actual == required and not sep):
+            return None
+    return (f"{model} requiere codex-cli >= {minimum}; version detectada: "
+            f"{version or 'ilegible'}. Configure PREAMBRA_CODEX_BIN o security.codex_bin.")
+
+
+def codex_write_blocks(a, provider: str, root: Path | None, cfg: dict) -> list[str]:
+    if not a.allow_write:
+        return []
+    accepted = getattr(a, "accept_codex_write_limits", False)
+    prefix = f"--allow-write bloqueado para {provider} (proveedor efectivo)"
+    if provider == "agy":
+        return [f"{prefix}: Agy no puede denegar rutas protegidas"]
+    if provider != "codex":
+        return [f"{prefix}: la autorizacion de Codex solo cubre codex"] if accepted else []
+    if not accepted:
+        return [f"{prefix}: requiere --accept-codex-write-limits"]
+    blocks = []
+    if a.context_file:
+        blocks.append(f"{prefix}: incompatible con --context-file")
+    if not getattr(a, "no_fallback", False):
+        blocks.append(f"{prefix}: requiere --no-fallback")
+    if getattr(a, "interactive", False):
+        blocks.append(f"{prefix}: incompatible con --interactive")
+    if root is None or not root.is_dir():
+        blocks.append(f"{prefix}: raiz del proyecto no disponible")
+    if blocks:
+        return blocks
+    names = [n.lower() for n in cfg["security"]["protected_names"]]
+    matches = []
+
+    def fail(exc):
+        raise RuntimeError(f"inventario de escritura incompleto: {exc}")
+
+    try:
+        for base, dirs, files in os.walk(root, onerror=fail, followlinks=False):
+            dirs[:] = [d for d in dirs if d not in {".git", "node_modules"}]
+            for filename in files:
+                if any(fnmatch.fnmatchcase(filename.lower(), pattern) for pattern in names):
+                    matches.append((Path(base) / filename).relative_to(root).as_posix())
+    except (OSError, RuntimeError) as exc:
+        blocks.append(f"{prefix}: {exc}")
+    if matches:
+        blocks.append(f"{prefix}: archivos protegidos: " + ", ".join(sorted(matches)))
+    return blocks
+
+
+def save_raw(directory: Path, task_id: str, attempt: int, provider: str, output: str) -> Path:
+    directory.mkdir(parents=True, exist_ok=True)
+    stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
+    stem = f"{task_id}-{attempt}-{provider}-{stamp}"
+    index = 0
+    while True:
+        path = directory / (stem + (f"-{index}" if index else "") + ".jsonl")
+        try:
+            with path.open("x", encoding="utf-8") as stream:
+                stream.write(output)
+            return path
+        except FileExistsError:
+            index += 1
+
+
 def preflight(a, cfg: dict, which=None, git=None, env: dict | None = None) -> dict:
     which, git = which or shutil.which, git or git_info
     chain = chain_from_env(env)
     a.add_dir = [str((Path(a.cwd) / d).resolve()) for d in a.add_dir]  # mismo cwd para validar y para el proveedor
     prof, blocks = resolve_profile(a.profile, a.effort, a.reason, cfg)
@@ -472,9 +560,6 @@
     signals = risk_signals(task) if task else []
     if signals and not a.approved_risk:
         blocks.append(f"riesgo critical en la tarea {signals}: requiere aprobacion humana (--approved-risk)")
-    if a.allow_write and (chosen_pre := next((p for p in ([a.provider] if a.provider else []) + list(prof["providers"])
-                                              if which(p)), None)) in ("codex", "agy"):
-        blocks.append("--allow-write bloqueado para codex/agy (proveedor efectivo): su sandbox no puede denegar rutas protegidas")
     if (a.det_cmd or a.verify_cmd) and not a.accept_script_risk:
         blocks.append("--det-cmd/--verify-cmd ejecutan codigo del proyecto SIN sandbox (red y escritura externa no se "
                       "pueden impedir en esta plataforma): exige --accept-script-risk")
@@ -481,7 +566,11 @@
     if a.allow_exec and signals:
         blocks.append("--allow-exec no se combina con tareas de riesgo critical: los scripts escapan a las reglas por herramienta")
     known = cfg.get("known_providers", ["claude", "codex", "agy"])
-    available = {p: bool(which(p)) for p in known}
+    requested_bin = codex_binary(cfg, env)
+    codex_exe = resolve_exe(requested_bin, which)
+    version = None
+    available = {p: bool(codex_exe) if p == "codex" else bool(which(p)) for p in known}
     installed = dict(available)  # diagnostico: instalado != habilitado (agy queda en False sin aceptacion)
     if a.det_cmd:
         order = ["det"]
@@ -516,8 +605,14 @@
         if not getattr(a, "no_fallback", False):
             blocks.append(f"ningun proveedor disponible en {order}")
     else:
+        blocks += codex_write_blocks(a, chosen, root, cfg)
+        if chosen == "codex":
+            version = codex_version(codex_exe)
+            model = model_for(chosen, prof["effort"], cfg)
+            if problem := codex_version_block(model, version, cfg):
+                blocks.append(problem)
         cmd = build_command(chosen, prof, cfg, a.cwd, a.add_dir, a.mcp_config, a.allow_write, a.allow_exec,
-                            getattr(a, "interactive", False), a.det_cmd)
+                            getattr(a, "interactive", False), a.det_cmd, codex_bin=codex_exe)
         blocks += security_check(cmd, chosen, cfg, getattr(a, "interactive", False))
         if a.context_file:
             blocks += check_context_files(a.context_file, root, cfg)
@@ -523,7 +618,7 @@
             blocks += check_context_files(a.context_file, root, cfg)
         blocks += check_script_cmd(a.det_cmd, root, cfg, "--det-cmd", Path(a.cwd))
         blocks += check_script_cmd(a.verify_cmd, root, cfg, "--verify-cmd", Path(a.cwd))
-        if chosen != "det" and not resolve_exe(cmd[0], which):
+        if chosen not in ("det", "codex") and not resolve_exe(cmd[0], which):
             blocks.append(f"ejecutable de {chosen} no es un binario nativo resoluble: se rechaza shell para evitar inyeccion")
         if getattr(a, "interactive", False) and not getattr(a, "accept_interactive_limits", False):
             blocks.append("modo interactivo sin presupuesto, registro ni integridad posterior: exige --accept-interactive-limits")
@@ -533,6 +628,7 @@
     return {
         "status": "BLOCKED" if blocks else "READY", "blocks": blocks, **proj, "task_id": a.task_id,
         "profile": prof["name"], "provider_order": order, "providers_available": available,
+        "codex_bin": codex_exe or requested_bin, "codex_version": version,
         "providers_installed": installed,
         "agy_gate": "ACEPTADO (--accept-agy-limits)" if getattr(a, "accept_agy_limits", False)
                     else "BLOQUEADO: requiere autorizacion explicita del fundador (--accept-agy-limits)",
@@ -671,7 +767,9 @@
     ap.add_argument("--effort")
     ap.add_argument("--reason")
     ap.add_argument("--approved-risk", action="store_true", help="El fundador aprobo el riesgo detectado.")
-    ap.add_argument("--allow-write", action="store_true", help="Codex workspace-write / Agy accept-edits.")
+    ap.add_argument("--allow-write", action="store_true", help="Solicita escritura. Agy permanece bloqueado.")
+    ap.add_argument("--accept-codex-write-limits", action="store_true",
+                    help="El fundador acepta que workspace-write de Codex no puede denegar rutas protegidas.")
     ap.add_argument("--allow-exec", action="store_true", help="Claude: anade exec_tools del perfil (Bash(python *)).")
     ap.add_argument("--context-file", action="append", default=[],
                     help="Codex/Agy: copia solo estos archivos (relativos al proyecto) a una carpeta neutra y trabaja alli.")
@@ -751,8 +849,15 @@
     if a.no_fallback:  # solo el proveedor elegido en el preflight; nunca un respaldo
         candidates = [report["provider"]] if report["provider"] else []
     for provider in candidates:
-        if a.allow_write and provider in ("codex", "agy"):
-            continue  # tampoco como respaldo
+        if a.allow_write and provider == "agy":
+            continue
+        if provider == "codex" and report["provider"] != "codex":
+            if a.allow_write:
+                continue  # Codex nunca recibe escritura como respaldo
+            version = codex_version(report["codex_bin"])
+            if problem := codex_version_block(model_for(provider, prof["effort"], cfg), version, cfg):
+                print(json.dumps({"status": "BLOCKED", "blocks": [problem]}, ensure_ascii=False))
+                return 2
         run_cwd, run_task = a.cwd, task
         if a.context_file and provider in ("codex", "agy") and root:
             run_cwd = str(neutral_workspace(a.task_id, a.context_file, root))
@@ -760,7 +865,7 @@
             run_task = task + "\n\n[Lanzador] Archivos disponibles, rutas relativas a la carpeta de trabajo: " + \
                 ", ".join(Path(f).as_posix() for f in a.context_file) + ". No hay otros archivos del proyecto."
         cmd = build_command(provider, prof, cfg, run_cwd, a.add_dir, a.mcp_config, a.allow_write, a.allow_exec,
-                            False, a.det_cmd)
+                            False, a.det_cmd, codex_bin=report["codex_bin"])
         if security_check(cmd, provider, cfg):  # el respaldo pasa los mismos controles
             continue
         # Code Mode es experimental y solo para la sesion interactiva del piloto: un trabajador delegado no lo hereda
@@ -769,6 +874,7 @@
         tries = 1 if a.no_retry else cfg["limits"]["max_retries"] + 1
         for n in range(tries):
             again = check_limits(a, prof, cfg, chain, provider, read_log(Path(a.log)))
+            again += codex_write_blocks(a, provider, root, cfg)
             if again:  # presupuesto, coordinacion y duplicados se revalidan antes de cada intento y respaldo
                 print(json.dumps({"status": "BLOCKED", "task_id": a.task_id, "blocks": again}, ensure_ascii=False))
                 return 2
@@ -787,8 +893,7 @@
             stats = parse_stream(proc.stdout.splitlines()) if provider != "det" else {
                 **parse_stream([]), "resultado": proc.stdout.strip()[:200], "ok": True}
             if a.raw_dir:
-                Path(a.raw_dir).mkdir(parents=True, exist_ok=True)
-                (Path(a.raw_dir) / f"{a.task_id}-{attempt}-{provider}.jsonl").write_text(proc.stdout, encoding="utf-8")
+                save_raw(Path(a.raw_dir), a.task_id, attempt, provider, proc.stdout)
             stats["segundos"] = stats["segundos"] or round(time.time() - t0)
             ok = proc.returncode == 0 and stats["ok"]
             calidad = ""
diff --git a/team/profiles/profiles.json b/team/profiles/profiles.json
--- a/team/profiles/profiles.json
+++ b/team/profiles/profiles.json
@@ -64,6 +64,8 @@
       "bypassPermissions",
       "--allow-dangerously-skip-permissions"
     ],
+    "codex_bin": "",
+    "codex_min_version": "0.177.0",
     "codex_sandbox": "read-only",
     "codex_sandbox_write": "workspace-write",
     "agy_mode": "plan",
@@ -90,7 +92,8 @@
     "note_hooks": "Los hooks fallan abiertos al agotar tiempo (Claude Code). Los controles obligatorios son reglas nativas (--disallowedTools / permissions.deny) y la verificacion de integridad del lanzador, no hooks.",
     "codex_windows_sandbox": "elevated",
     "note_codex": "--ignore-user-config descarta [windows] sandbox; sin el, Codex no ejecuta comandos en Windows (piloto V31-T5). El lanzador lo reinyecta con -c.",
-    "note_write": "Codex workspace-write y Agy accept-edits no pueden denegar rutas protegidas: --allow-write queda BLOQUEADO para ellos hasta decision del fundador.",
+    "note_codex_astra": "2026-12-12: gpt-6.3-astra figura en el catalogo de Codex. Con cuenta ChatGPT, codex-cli 0.167.0-alpha.3.2 (npm, PATH) lo rechaza y 0.177.1 (app de escritorio) lo ejecuta. Umbral operativo configurado: 0.177.0.",
+    "note_write": "Codex workspace-write no puede denegar rutas protegidas. Exige --allow-write, --accept-codex-write-limits y --no-fallback, sin --context-file ni archivos que coincidan con protected_names en el proyecto (salvo .git y node_modules). Se audita la integridad antes y despues. Agy sigue bloqueado para escritura.",
     "script_runners": [
       "python",
       "node"
@@ -107,8 +110,8 @@
     "codex": {
       "low": "gpt-6.1-sol",
       "medium": "gpt-6.3-astra",
-      "high": "gpt-6.1-sol",
-      "xhigh": "gpt-6.1-sol"
+      "high": "gpt-6.3-astra",
+      "xhigh": "gpt-6.3-astra"
     },
     "agy": {
       "low": "gemini-4-hydrogen",
diff --git a/scripts/test_lean_run.py b/scripts/test_lean_run.py
--- a/scripts/test_lean_run.py
+++ b/scripts/test_lean_run.py
@@ -7,6 +7,7 @@
 import tempfile
 import unittest
 from pathlib import Path
+from unittest.mock import patch
 
 ROOT = Path(__file__).resolve().parents[1]
 SPEC = importlib.util.spec_from_file_location("lean_run", ROOT / "scripts" / "lean_run.py")
@@ -44,13 +45,15 @@
     base = dict(profile="lean", project="altiora", task_file=tmp.name, cwd=str(REPO), add_dir=[],
                 allow_external_dir=False, mcp_config=[], provider=None, effort=None, reason=None,
                 approved_risk=False, allow_write=False, allow_exec=False, task_id=None, role="worker", log=None,
+                accept_codex_write_limits=False, no_fallback=False,
                 det_cmd=None, depends_on=[], interactive=False, context_file=[], verify_cmd=None, accept_interactive_limits=False, accept_script_risk=True)
     base.update(kw)
     return argparse.Namespace(**base)
 
 
-def pf(a, which=lambda p: f"/bin/{p}", git=git_altiora, env=None, cfg=CFG):
-    return lean.preflight(a, cfg, which=which, git=git, env=env or {})
+def pf(a, which=lambda p: f"/bin/{p}", git=git_altiora, env=None, cfg=CFG, version="0.177.1"):
+    with patch.object(lean, "codex_version", return_value=version):
+        return lean.preflight(a, cfg, which=which, git=git, env=env or {})
 
 
 class ArranqueLeanTest(unittest.TestCase):
@@ -176,7 +179,7 @@
         r = pf(args(provider="claude"), cfg=cfg)
         self.assertEqual((r["provider"], r["fallback_used"], r["status"]), ("codex", True, "READY"))
         self.assertIn("claude", r["retired_skipped"])
-        cfg["retired_models"]["gpt-6.1-sol"] = {"date": "2000-01-01"}
+        cfg["retired_models"][r["model_planned"]] = {"date": "2000-01-01"}
         self.assertEqual(pf(args(), cfg=cfg)["status"], "BLOCKED")  # sin proveedor vigente: bloquea
         ret = {"retired_models": {"gemini-4-argon": {"date": "2000-01-01"}}}
         self.assertTrue(lean.retired_reason("gemini-4-argon-high", ret))  # variante con sufijo de esfuerzo
@@ -360,6 +363,7 @@
             self.assertIsNone(lean.resolve_exe("x", which=lambda p: "C:/npm/x.CMD"))
         self.assertEqual(lean.resolve_exe("x", which=lambda p: "C:/npm/x.EXE"), "C:/npm/x.EXE")
 
+    @patch.object(lean, "codex_version", return_value="0.177.1", new_callable=None)
-    def test_context_file_paths_announced_to_neutral_worker(self):
+    def test_context_file_paths_announced_to_neutral_worker(self, _version):
         with tempfile.TemporaryDirectory() as d:
             (Path(d) / ".lean-ctx").mkdir()
             (Path(d) / ".lean-ctx" / "extractos.md").write_text("x", encoding="utf-8")
@@ -386,7 +390,8 @@
             self.assertIn(".lean-ctx/extractos.md", seen["task"])
             self.assertTrue((Path(seen["cwd"]) / ".lean-ctx" / "extractos.md").is_file())  # la ruta anunciada existe
 
-    def test_limits_rechecked_before_each_attempt(self):
+    @patch.object(lean, "codex_version", return_value="0.177.1")
+    def test_limits_rechecked_before_each_attempt(self, _version):
         with tempfile.TemporaryDirectory() as d:
             log = Path(d) / "log.csv"
             task = Path(d) / "t.txt"
@@ -416,7 +421,7 @@
 
     def test_allow_write_blocked_for_effective_provider(self):
         only_codex = lambda p: "/bin/codex" if p == "codex" else None
-        r = pf(args(allow_write=True), which=only_codex)
+        r = pf(args(allow_write=True, accept_codex_write_limits=False), which=only_codex)
         self.assertTrue(any("proveedor efectivo" in b for b in r["blocks"]))
 
     def test_script_runner_must_be_bare_name_and_relative_script(self):
@@ -517,10 +522,149 @@
 
     def test_codex_read_only_and_write_blocked(self):
         self.assertIn("read-only", pf(args(provider="codex"))["command"])
-        r = pf(args(provider="codex", allow_write=True))
+        r = pf(args(provider="codex", allow_write=True, no_fallback=True))
         self.assertTrue(any("--allow-write bloqueado" in b for b in r["blocks"]))
 
 
+class CodexUpdateTest(unittest.TestCase):
+    def setUp(self):
+        tmp = tempfile.TemporaryDirectory()
+        self.addCleanup(tmp.cleanup)
+        self.root = Path(tmp.name).resolve()
+
+    def project(self, _cwd):
+        return self.root, "https://github.com/alvaradom1304/Altiora.git"
+
+    def write_args(self, **kw):
+        options = dict(provider="codex", cwd=str(self.root), allow_write=True,
+                       accept_codex_write_limits=True, no_fallback=True)
+        options.update(kw)
+        return args(**options)
+
+    def test_models(self):
+        self.assertEqual(lean.model_for("codex", "low", CFG), "gpt-6.1-sol")
+        for effort in ("medium", "high", "xhigh"):
+            self.assertEqual(lean.model_for("codex", effort, CFG), "gpt-6.3-astra")
+
+    def test_authorized_write_and_read_only_default(self):
+        r = pf(self.write_args(), git=self.project)
+        self.assertEqual(r["status"], "READY", r["blocks"])
+        self.assertIn("workspace-write", r["command"])
+        r = pf(self.write_args(allow_write=False), git=self.project)
+        self.assertIn("read-only", r["command"])
+
+    def test_write_requires_all_conditions(self):
+        for kw, expected in [
+            ({"accept_codex_write_limits": False}, "--accept-codex-write-limits"),
+            ({"no_fallback": False}, "--no-fallback"),
+            ({"context_file": ["t.txt"]}, "--context-file"),
+            ({"interactive": True}, "--interactive"),
+            ({"provider": "claude"}, "solo cubre codex"),
+            ({"profile": "standard", "provider": "agy", "accept_agy_limits": True}, "Agy"),
+        ]:
+            with self.subTest(kw=kw):
+                r = pf(self.write_args(**kw), git=self.project)
+                self.assertEqual(r["status"], "BLOCKED")
+                self.assertIn(expected, " ".join(r["blocks"]))
+
+    def test_protected_names_only_skip_git_and_node_modules(self):
+        for folder in (".git", "node_modules"):
+            (self.root / folder).mkdir()
+            (self.root / folder / ".env").write_text("x", encoding="utf-8")
+        self.assertEqual(pf(self.write_args(), git=self.project)["status"], "READY")
+        names = ["dist/a.PEM", "build/b.key", ".env.example", "src/.env.local"]
+        for name in names:
+            path = self.root / name
+            path.parent.mkdir(parents=True, exist_ok=True)
+            path.write_text("x", encoding="utf-8")
+        r = pf(self.write_args(), git=self.project)
+        self.assertEqual(r["status"], "BLOCKED")
+        for name in names:
+            self.assertIn(name, " ".join(r["blocks"]))
+
+    def test_write_inventory_error_blocks(self):
+        with patch.object(lean.os, "walk", side_effect=PermissionError("denegado")):
+            r = pf(self.write_args(), git=self.project)
+        self.assertEqual(r["status"], "BLOCKED")
+        self.assertIn("denegado", " ".join(r["blocks"]))
+
+    def test_binary_precedence_and_report(self):
+        cfg = copy.deepcopy(CFG)
+        cfg["security"]["codex_bin"] = "configured.exe"
+        for env, configured, expected in [
+            ({"PREAMBRA_CODEX_BIN": "desktop.exe"}, "configured.exe", "desktop.exe"),
+            ({}, "configured.exe", "configured.exe"),
+            ({}, "", "codex"),
+        ]:
+            cfg["security"]["codex_bin"] = configured
+            r = pf(args(provider="codex"), env=env, cfg=cfg)
+            self.assertEqual(r["codex_bin"], f"/bin/{expected}")
+            self.assertEqual(r["command"][0], r["codex_bin"])
+            self.assertEqual(r["codex_version"], "0.177.1")
+
+    def test_missing_explicit_binary_does_not_use_path_codex(self):
+        r = pf(args(provider="codex", no_fallback=True),
+               env={"PREAMBRA_CODEX_BIN": "missing.exe"},
+               which=lambda p: None if p == "missing.exe" else f"/bin/{p}")
+        self.assertEqual(r["status"], "BLOCKED")
+        self.assertFalse(r["providers_available"]["codex"])
+
+    def test_version_gate(self):
+        for version in ("0.167.0-alpha.3.2", "0.176.99", "0.177.0-alpha.1", None):
+            r = pf(args(provider="codex"), version=version)
+            self.assertEqual(r["status"], "BLOCKED")
+            self.assertIn("0.177.0", " ".join(r["blocks"]))
+            self.assertEqual(pf(args(provider="codex", effort="low"), version=version)["status"], "READY")
+        for version in ("0.177.0", "0.177.1", "0.180.0", "1.0.0"):
+            self.assertEqual(pf(args(provider="codex"), version=version)["status"], "READY")
+
+    def test_version_probe_without_real_cli(self):
+        with patch.object(lean.subprocess, "run") as run:
+            for value in ("0.177.1", "0.167.0-alpha.3.2"):
+                run.return_value = lean.subprocess.CompletedProcess([], 0, f"codex-cli {value}\n", "")
+                self.assertEqual(lean.codex_version("desktop.exe"), value)
+                self.assertEqual(run.call_args.args[0], ["desktop.exe", "--version"])
+                self.assertEqual(run.call_args.kwargs["timeout"], 10)
+            run.return_value = lean.subprocess.CompletedProcess([], 0, "desconocida", "")
+            self.assertIsNone(lean.codex_version("desktop.exe"))
+            run.side_effect = lean.subprocess.TimeoutExpired("codex", 10)
+            self.assertIsNone(lean.codex_version("desktop.exe"))
+
+    def test_raw_same_second_is_exclusive(self):
+        fixed = lean.datetime.datetime(2026, 12, 12, 14, 16, 22, tzinfo=lean.datetime.UTC)
+        with patch.object(lean.datetime, "datetime") as clock:
+            clock.now.return_value = fixed
+            first = lean.save_raw(self.root, "TASK", 1, "codex", "primera")
+            second = lean.save_raw(self.root, "TASK", 1, "codex", "segunda")
+            clock.now.assert_called_with(lean.datetime.UTC)
+        self.assertEqual(first.name, "TASK-1-codex-20261212T141622Z.jsonl")
+        self.assertNotEqual(first, second)
+        self.assertEqual(first.read_text(encoding="utf-8"), "primera")
+        self.assertEqual(second.read_text(encoding="utf-8"), "segunda")
+
+    def test_authorized_execution_integrity_and_raw(self):
+        def fake_run(cmd, provider, task, cwd, env):
+            self.assertEqual(provider, "codex")
+            self.assertIn("workspace-write", cmd)
+            self.assertEqual(Path(cwd), self.root)
+            (self.root / ".mcp.json").write_text("{}", encoding="utf-8")
+            return lean.subprocess.CompletedProcess(cmd, 0, "\n".join(CODEX), "")
+
+        raw = self.root / "raw"
+        rc = AntigravityTest._main(None, str(self.root), fake_run, "--provider", "codex",
+                                   "--allow-write", "--accept-codex-write-limits", "--no-fallback",
+                                   "--task-id", "TW", "--raw-dir", str(raw))
+        self.assertEqual(rc, 3)
+        files = list(raw.glob("TW-1-codex-*.jsonl"))
+        self.assertEqual(len(files), 1)
+        self.assertEqual(files[0].read_text(encoding="utf-8"), "\n".join(CODEX))
+
+
 class EconomiaTest(unittest.TestCase):
     def test_parse_claude_and_log(self):
         s = lean.parse_stream(STREAM)
@@ -605,7 +749,7 @@
         lean.run_provider = fake_run
         lean.git_info = lambda _c: (Path(d).resolve(), "https://github.com/alvaradom1304/Altiora.git")
         lean.shutil.which = lambda p: f"/bin/{p}"
-        try:
+        try:
-            return lean.main(["--project", "altiora", "--cwd", d, "--task-file", str(task), "--log",
-                              str(Path(d) / "l.csv"), "--profile", "standard", "--accept-agy-limits", *extra])
+            with patch.object(lean, "codex_version", return_value="0.177.1"):
+                return lean.main(["--project", "altiora", "--cwd", d, "--task-file", str(task), "--log",
+                                  str(Path(d) / "l.csv"), "--profile", "standard", "--accept-agy-limits", *extra])
         finally:
             lean.run_provider, lean.git_info, lean.shutil.which = orig_run, orig_git, orig_which
 
```

## C. Riesgos residuales

- **VERIFICADO por lectura.** `workspace-write` carece de exclusión preventiva de rutas protegidas. La comparación posterior detecta modificaciones, pero no las revierte.
- **SUPUESTO.** `0.177.0` se adopta como umbral operativo. La versión compatible confirmada por usted es `0.177.1`.
- **VERIFICADO por lectura.** El inventario existente de integridad omite directorios adicionales. El nuevo control previo de escritura únicamente excluye `.git` y `node_modules`.
- **SUPUESTO.** Ante dos evidencias del mismo segundo se utiliza un sufijo incremental para conservar ambas.
- **NO SÉ** si el parche supera `git apply --check` y la suite completa. No ejecuté comprobaciones, pruebas ni modificaciones. La revisión fue exclusivamente de lectura, sin skills externas.