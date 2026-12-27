"""Pruebas offline de orca-compat.py: no ejecutan Orca."""
import ast
import importlib.util
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("orca_compat", HERE / "orca-compat.py")
compat = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(compat)


def schema():
    return {"commands": [{"command": c, "flags": sorted(f)} for c, f in compat.CONTRACT.items()]}


class OrcaCompatTest(unittest.TestCase):
    def test_full_contract_passes_and_extra_commands_are_ignored(self):
        data = schema()
        data["commands"].append({"command": "nuevo", "flags": []})
        self.assertEqual(compat.compare(data), [])

    def test_missing_command_or_flag_is_reported(self):
        data = schema()
        data["commands"] = [c for c in data["commands"] if c["command"] != "agent launch"]
        next(c for c in data["commands"] if c["command"] == "orchestration task-create")["flags"].remove("spec")
        problems = compat.compare(data)
        self.assertEqual(len(problems), 2)
        self.assertTrue(any("agent launch" in p for p in problems))
        self.assertTrue(any("spec" in p for p in problems))

    def test_unreadable_schema_is_never_a_pass(self):
        for bad in ({}, {"commands": []}, []):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                compat.compare(bad)

    def test_contract_covers_every_orchestration_command_used_by_dispatch(self):
        source = (HERE / "orca-dispatch.py").read_text(encoding="utf-8")
        used = set(re.findall(r'"orchestration",\s*"([a-z-]+)"', source))
        self.assertTrue(used)
        self.assertEqual({f"orchestration {name}" for name in used} - set(compat.CONTRACT), set())


class DispatchContractTest(unittest.TestCase):
    def test_every_literal_command_and_flag_is_in_the_contract(self):
        tree = ast.parse((HERE / "orca-dispatch.py").read_text(encoding="utf-8"))
        found = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.List) or len(node.elts) < 2:
                continue
            words = [e.value if isinstance(e, ast.Constant) and isinstance(e.value, str) else "" for e in node.elts]
            if words[0] not in {"orchestration", "terminal", "agent", "worktree"} or not re.fullmatch(r"[a-z-]+", words[1]):
                continue
            command = " ".join(words[:2])
            found.add(command)
            self.assertIn(command, compat.CONTRACT)
            self.assertLessEqual({w[2:] for w in words[2:] if w.startswith("--")}, compat.CONTRACT[command])
        self.assertLessEqual({"agent launch", "terminal read", "orchestration task-create"}, found)

    def test_malformed_command_types_are_not_a_pass(self):
        for bad in ({"command": ["x"], "flags": []}, {"command": "status", "flags": 7}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                compat.compare({"commands": [bad]})


if __name__ == "__main__":
    unittest.main()
