#!/usr/bin/env python3
"""Compatibilidad de Orca con el despachador PREAMBRA. Solo lectura: no instala, no abre Orca ni lanza agentes.

Comprueba que un binario (o un esquema guardado) conserva los comandos y banderas que usan scripts/orca-dispatch.py y el operador.
  python scripts/orca-compat.py                          # Orca instalado
  python scripts/orca-compat.py --bin <ruta orca.exe>    # otra version, extraida en una carpeta aislada
  python scripts/orca-compat.py --schema nuevo.json      # salida guardada de `orca agent-context --json`
Salida 0 = contrato conservado; 2 = incompatible; 1 = no se pudo comprobar. No certifica mensajes, chats ni interfaz.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

# Seis comandos que invoca orca-dispatch.py (test_orca_compat.py lo vigila) y dos que usa el operador segun
# team/ROUTING.md y el smoke: status y worktree create.
CONTRACT = {
    "status": {"json"},
    "worktree create": {"name", "agent", "prompt", "json"},
    "terminal read": {"terminal", "limit", "json"},
    "agent launch": {"agent", "surface", "prompt", "json"},
    "orchestration run-show": {"id", "json"},
    "orchestration run-list": {"json"},
    "orchestration run-create": {"objective", "json"},
    "orchestration task-create": {"task-title", "spec", "run", "from", "json"},
}


def compare(schema: dict) -> list[str]:
    commands = schema.get("commands") if isinstance(schema, dict) else None
    if not isinstance(commands, list) or not commands:
        raise ValueError("esquema sin lista de comandos")
    if any(isinstance(c, dict) and (not isinstance(c.get("command"), str) or not isinstance(c.get("flags"), list))
           for c in commands):
        raise ValueError("esquema con comandos o banderas de tipo inesperado")
    flags = {c["command"]: set(c.get("flags") or []) for c in commands if isinstance(c, dict) and c.get("command")}
    problems = []
    for command, needed in CONTRACT.items():
        if command not in flags:
            problems.append(f"falta el comando: {command}")
        elif missing := sorted(needed - flags[command]):
            problems.append(f"{command}: faltan banderas {missing}")
    return problems


def from_binary(binary: str) -> tuple[dict, str]:
    def run(*args: str) -> str:
        return subprocess.run([binary, *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=30, check=True).stdout
    return json.loads(run("agent-context", "--json")), run("--version").strip()


def default_binary() -> str:
    import importlib.util
    spec = importlib.util.spec_from_file_location("orca_dispatch", Path(__file__).with_name("orca-dispatch.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.resolve_orca_exe()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = ap.add_mutually_exclusive_group()
    source.add_argument("--bin")
    source.add_argument("--schema")
    a = ap.parse_args(argv)
    try:
        if a.schema:
            schema, version = json.loads(Path(a.schema).read_text(encoding="utf-8")), "NO_OBSERVADA (esquema guardado)"
        else:
            schema, version = from_binary(a.bin or default_binary())
        problems = compare(schema)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "NOT_VERIFIED", "reason": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1
    print(json.dumps({"status": "INCOMPATIBLE" if problems else "CONTRACT_OK", "version": version,
                      "commands_checked": len(CONTRACT), "problems": problems,
                      "scope": "comandos y banderas; no prueba mensajes, chats ni interfaz"}, ensure_ascii=False, indent=2))
    return 2 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
