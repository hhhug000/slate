"""Keeps the code's layering from eroding. See the wiki's Architecture Overview."""

import ast
import os
import unittest

SOURCE = os.path.join(os.path.dirname(__file__), "..", "src", "slate")

# Which parts of Slate each part may import from (besides itself).
SHARED = {"constants", "tools"}  # and paths, for the window
ALLOWED = {
    "core": {"constants"},
    "drawing": {"core"},
    "pen": set(),
    "canvas": {"core", "drawing", "pen"},
    "widgets": {"core", "drawing"},
    "window": {"core", "drawing", "pen", "canvas", "widgets", "paths", "__init__"},
}


def modules():
    for folder, _dirs, files in os.walk(SOURCE):
        for name in files:
            if name.endswith(".py"):
                path = os.path.join(folder, name)
                with open(path, encoding="utf-8") as handle:
                    yield os.path.relpath(path, SOURCE), ast.parse(handle.read())


def imports(tree):
    """(module, [names]) for every import statement."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            yield node.module or "", [alias.name for alias in node.names]
        elif isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, []


class ArchitectureTests(unittest.TestCase):
    def test_layers_only_import_downwards(self):
        for path, tree in modules():
            layer = path.split(os.sep)[0]
            if layer not in ALLOWED:
                continue
            for module, names in imports(tree):
                if module != "slate" and not module.startswith("slate."):
                    continue
                parts = module.split(".")[1:] or names
                allowed = ALLOWED[layer] | {layer} | (SHARED if layer != "core" else set())
                for part in parts if module == "slate" else parts[:1]:
                    target = "__init__" if part == "__version__" else part
                    self.assertIn(target, allowed, f"{path} must not import slate.{part}")

    def test_core_is_free_of_gtk(self):
        for path, tree in modules():
            if path.startswith("core"):
                for module, _names in imports(tree):
                    self.assertFalse(module.split(".")[0] in ("gi", "cairo"), f"{path} imports {module}")

    def test_no_unused_imports(self):
        for path, tree in modules():
            if path.endswith("__init__.py"):
                continue
            used = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
            for module, names in imports(tree):
                for name in names or [module.split(".")[0]]:
                    self.assertIn(name, used, f"{path}: {name} is imported but unused")

    def test_every_module_explains_itself(self):
        for path, tree in modules():
            if os.path.basename(path) != "__main__.py":
                self.assertTrue(ast.get_docstring(tree), f"{path} needs a docstring")


if __name__ == "__main__":
    unittest.main()
