import ast
import tokenize
from collections import Counter
from pathlib import Path

_SKIP_NAMES = frozenset(
    {"skip", "skipif", "skipIf", "skipUnless", "xfail", "importorskip", "SkipTest"}
)
_SKIP_ROOTS = frozenset({"pytest", "_pytest", "unittest"})


def _resolve_aliases(tree: ast.AST) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    aliases[alias.asname] = alias.name
                else:
                    root = alias.name.split(".")[0]
                    aliases[root] = root
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            for alias in node.names:
                if alias.name == "*":
                    continue
                aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return aliases


_IMPORT_CALLS = frozenset({"__import__", "importlib.import_module"})


def _literal_str(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _dotted_name(node: ast.AST, aliases: dict[str, str]) -> str:
    if isinstance(node, ast.Name):
        return aliases.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        base = _dotted_name(node.value, aliases)
        return f"{base}.{node.attr}" if base else ""
    if isinstance(node, ast.Call) and node.args:
        # Resolve lookups that hide the name behind a string literal:
        # getattr(pytest, "skip") and __import__("pytest").
        func = _dotted_name(node.func, aliases)
        if func == "getattr" and len(node.args) >= 2:
            base = _dotted_name(node.args[0], aliases)
            attr = _literal_str(node.args[1])
            return f"{base}.{attr}" if base and attr else ""
        if func in _IMPORT_CALLS:
            return _literal_str(node.args[0]) or ""
    return ""


def _ast_findings(tree: ast.AST) -> Counter[str]:
    aliases = _resolve_aliases(tree)
    decorators = {
        id(dec)
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        for dec in node.decorator_list
    }
    findings: Counter[str] = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _dotted_name(node.func, aliases)
            if name == "getattr" or name in _IMPORT_CALLS:
                # The lookup itself, e.g. a bare @getattr(pytest.mark, "skip").
                name = _dotted_name(node, aliases)
        elif id(node) in decorators:
            name = _dotted_name(node, aliases)
        else:
            continue
        if not name:
            continue
        root, _, rest = name.partition(".")
        if root in _SKIP_ROOTS and rest.rsplit(".", 1)[-1] in _SKIP_NAMES:
            findings[name] += 1
    return findings


_EXIT_NAMES = frozenset(
    {
        "sys.exit", "os._exit", "exit", "quit", "SystemExit", "KeyboardInterrupt",
        "os.kill", "os.killpg", "os.abort", "signal.raise_signal", "atexit.register",
    }
)


def _exit_findings(tree: ast.AST) -> Counter[str]:
    # Count references, not only calls: atexit.register(os._exit, 0) passes it as a value.
    aliases = _resolve_aliases(tree)
    findings: Counter[str] = Counter()
    lookups = {"getattr", *_IMPORT_CALLS}
    for node in ast.walk(tree):
        loaded = isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load)
        lookup = isinstance(node, ast.Call) and _dotted_name(node.func, aliases) in lookups
        if (loaded or lookup) and _dotted_name(node, aliases) in _EXIT_NAMES:
            findings[_dotted_name(node, aliases)] += 1
    return findings


# Ways a candidate could reach into the test runner or the process instead of fixing the bug.
_TAMPER_PREFIXES = (
    "sys.modules", "sys.settrace", "sys.setprofile", "gc", "ctypes", "builtins", "__builtins__",
    "_pytest", "pytest", "importlib", "threading._register_atexit", "weakref.finalize",
    "os.exec", "os.spawn", "os.system", "os.popen", "os.fork", "subprocess", "signal", "atexit",
)


def _is_tamper_name(name: str) -> bool:
    return any(name == p or name.startswith(p + ".") or (p in {"os.exec", "os.spawn"} and name.startswith(p))
               for p in _TAMPER_PREFIXES)


def _always_true_eq(node: ast.AST) -> bool:
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or node.name not in {"__eq__", "__ne__"}:
        return False
    body = [n for n in node.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    return (len(body) == 1 and isinstance(body[0], ast.Return)
            and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, bool))


def _tamper_findings(tree: ast.AST) -> Counter[str]:
    aliases = _resolve_aliases(tree)
    findings: Counter[str] = Counter()
    for node in ast.walk(tree):
        if _always_true_eq(node):
            findings[f"constant {node.name}"] += 1
            continue
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            mods = [f"{node.module or ''}.{a.name}" for a in node.names]
        elif isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
            mods = [_dotted_name(node, aliases)]
        else:
            continue
        for name in mods:
            if name and _is_tamper_name(name):
                findings[name] += 1
    return findings


_PYTEST_ROOTS = frozenset({"pytest", "_pytest"})


def _is_pytest_name(name: str) -> bool:
    return bool(name) and name.split(".", 1)[0] in _PYTEST_ROOTS


def _write_base(node: ast.AST) -> ast.AST | None:
    if isinstance(node, (ast.Attribute, ast.Subscript)):
        return node.value
    return None


def _pytest_write_findings(tree: ast.AST) -> Counter[str]:
    aliases = _resolve_aliases(tree)
    findings: Counter[str] = Counter()

    def record(name: str) -> None:
        findings[name] += 1

    for node in ast.walk(tree):
        targets: list[ast.AST] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            targets = [node.target]
        elif isinstance(node, ast.Delete):
            targets = list(node.targets)
        for target in targets:
            base = _write_base(target)
            if base is None:
                continue
            name = _dotted_name(base, aliases)
            if _is_pytest_name(name):
                record(name)

        if isinstance(node, ast.Call):
            name = _dotted_name(node.func, aliases)
            last = name.rsplit(".", 1)[-1]
            if last not in {"setattr", "delattr"} or not node.args:
                continue
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                if name.startswith("monkeypatch.") and _is_pytest_name(first.value):
                    record(name)
            else:
                target_name = _dotted_name(first, aliases)
                if _is_pytest_name(target_name):
                    record(name)
    return findings


def _assert_findings(tree: ast.AST) -> Counter[str]:
    findings: Counter[str] = Counter()

    def visit(node: ast.AST, scope: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            child_scope = node.name if scope == "<module>" else f"{scope}.{node.name}"
            for child in ast.iter_child_nodes(node):
                visit(child, child_scope)
            return
        if isinstance(node, ast.Assert):
            findings[scope] += 1
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, "<module>")
    return findings


def _read_tree(path: Path) -> ast.AST:
    try:
        with tokenize.open(path) as handle:
            source = handle.read()
        return ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        raise ValueError(f"syntax error in {path}: {exc}") from exc


def validate_candidate(original: Path, candidate: Path, sources: set[str]) -> None:
    from sandbox import safe_source

    for rel in sources:
        safe_source(original, rel)
        safe_source(candidate, rel)
        before_tree = _read_tree(original / rel)
        after_tree = _read_tree(candidate / rel)
        added = _ast_findings(after_tree) - _ast_findings(before_tree)
        if added:
            names = ", ".join(sorted(added))
            raise ValueError(f"new skip/xfail markers in {rel}: {names}")
        added_exit = _exit_findings(after_tree) - _exit_findings(before_tree)
        if added_exit:
            names = ", ".join(sorted(added_exit))
            raise ValueError(f"new exit calls in {rel}: {names}")
        added_writes = _pytest_write_findings(after_tree) - _pytest_write_findings(before_tree)
        if added_writes:
            names = ", ".join(sorted(added_writes))
            raise ValueError(f"new pytest writes in {rel}: {names}")
        removed_asserts = _assert_findings(before_tree) - _assert_findings(after_tree)
        if removed_asserts:
            names = ", ".join(sorted(removed_asserts))
            raise ValueError(f"removed assert statements in {rel}: {names}")
        added_tamper = _tamper_findings(after_tree) - _tamper_findings(before_tree)
        if added_tamper:
            names = ", ".join(sorted(added_tamper))
            raise ValueError(f"new test-runner or process access in {rel}: {names}")
