"""Architecture boundary tests for SPEC-14 BE-01 and BE-03."""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = REPO_ROOT / "src"
PACKAGE_ROOT = SRC_ROOT / "logo_vectorization"
PRODUCT_ROOT = PACKAGE_ROOT / "product"

ENGINE = frozenset(
    {
        "core",
        "ingestion",
        "detection",
        "isolation",
        "extraction",
        "tracing",
        "geometry",
        "evaluation",
        "pipeline",
        "exporters",
    }
)
DOMAIN = frozenset(
    {
        "identity",
        "library",
        "processing",
        "delivery",
        "storage",
        "entitlements",
    }
)
PUBLIC_SUBMODULES = frozenset({"service", "models"})
ENGINE_CONSUMERS = frozenset({"library", "processing"})
IDENTITY_FORBIDDEN_DOMAINS = frozenset({"library", "processing", "delivery"})

# Exact allowlist of legacy product modules importing engine packages.
# Shrink this set as modules migrate into library/ and processing/ (removed in BE-08).
LEGACY_ENGINE_IMPORTERS = frozenset(
    {
        "logo_vectorization.product._outline",
        "logo_vectorization.product._print_worker",
        "logo_vectorization.product._strip_png",
        "logo_vectorization.product.api",
        "logo_vectorization.product.application.document_state",
        "logo_vectorization.product.application.errors",
        "logo_vectorization.product.contracts",
        "logo_vectorization.product.database.jobs",
        "logo_vectorization.product.database.workspaces",
        "logo_vectorization.product.http.policy",
        "logo_vectorization.product.inspection",
        "logo_vectorization.product.job_model",
        "logo_vectorization.product.jobs",
        "logo_vectorization.product.printing",
        "logo_vectorization.product.runtime",
        "logo_vectorization.product.selected",
        "logo_vectorization.product.state",
    }
)


def module_name_for_path(
    path: Path, src_root: Path = SRC_ROOT
) -> tuple[str, list[str]]:
    """Return (dotted_module_name, package_parts) for a Python file under src_root."""
    parts = list(path.relative_to(src_root).parts)
    if parts[-1] == "__init__.py":
        package_parts = parts[:-1]
        return ".".join(package_parts), package_parts
    module_parts = [*parts[:-1], parts[-1].removesuffix(".py")]
    return ".".join(module_parts), parts[:-1]


def _resolve_import_from(node: ast.ImportFrom, package_parts: list[str]) -> set[str]:
    """Resolve one ast.ImportFrom node into dotted target names."""
    if node.level == 0:
        if not node.module:
            return set()
        base = node.module
    else:
        up = node.level - 1
        if up > len(package_parts):
            return set()
        anchor = package_parts[: len(package_parts) - up]
        base_parts = [*anchor, *node.module.split(".")] if node.module else anchor
        base = ".".join(base_parts)

    targets: set[str] = {base} if base else set()
    for alias in node.names:
        if alias.name != "*":
            targets.add(f"{base}.{alias.name}" if base else alias.name)
    return targets


def resolve_internal_imports(path: Path, src_root: Path = SRC_ROOT) -> set[str]:
    """Parse a Python file's AST and return resolved logo_vectorization import targets."""
    _, package_parts = module_name_for_path(path, src_root)
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    targets: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            targets.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            targets.update(_resolve_import_from(node, package_parts))

    return {
        target
        for target in targets
        if target == "logo_vectorization" or target.startswith("logo_vectorization.")
    }


def _collect_imports(root: Path) -> dict[str, set[str]]:
    """Map dotted module name to resolved internal imports for all .py files under root."""
    return {
        module_name_for_path(py_file)[0]: resolve_internal_imports(py_file)
        for py_file in sorted(root.rglob("*.py"))
    }


def _target_engine_package(target: str) -> str | None:
    parts = target.split(".")
    if len(parts) >= 2 and parts[0] == "logo_vectorization" and parts[1] in ENGINE:
        return parts[1]
    return None


def _target_product_parts(target: str) -> list[str] | None:
    """Return parts after 'logo_vectorization.product.' if target is inside product."""
    parts = target.split(".")
    if len(parts) >= 3 and parts[0] == "logo_vectorization" and parts[1] == "product":
        return parts[2:]
    return None


def _is_engine_consumer(mod_name: str) -> bool:
    return any(
        mod_name == f"logo_vectorization.product.{consumer}"
        or mod_name.startswith(f"logo_vectorization.product.{consumer}.")
        for consumer in ENGINE_CONSUMERS
    )


def _assert_no_domain_imports(
    subdir: str, forbidden: frozenset[str], message: str
) -> None:
    package_dir = PRODUCT_ROOT / subdir
    assert package_dir.is_dir(), f"Expected product package directory: {package_dir}"
    violations: list[str] = []
    for mod_name, targets in _collect_imports(package_dir).items():
        for target in sorted(targets):
            prod_parts = _target_product_parts(target)
            if prod_parts and prod_parts[0] in forbidden:
                violations.append(f"{mod_name} -> {target}")
    assert not violations, f"{message}: {violations}"


def test_resolver_handles_relative_forms(tmp_path: Path) -> None:
    pkg = tmp_path / "logo_vectorization"
    (pkg / "core").mkdir(parents=True)
    (pkg / "product").mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "core" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "product" / "__init__.py").write_text(
        "from . import sub\n", encoding="utf-8"
    )
    sample = pkg / "product" / "sample.py"
    sample.write_text(
        "\n".join(
            [
                "from ..core import x",
                "from . import y",
                "import logo_vectorization.pipeline as p",
                "import os",
            ]
        ),
        encoding="utf-8",
    )

    assert resolve_internal_imports(sample, src_root=tmp_path) == {
        "logo_vectorization.core",
        "logo_vectorization.core.x",
        "logo_vectorization.product",
        "logo_vectorization.product.y",
        "logo_vectorization.pipeline",
    }
    assert resolve_internal_imports(
        pkg / "product" / "__init__.py", src_root=tmp_path
    ) == {
        "logo_vectorization.product",
        "logo_vectorization.product.sub",
    }


def test_product_packages_exist() -> None:
    expected = sorted({"platform", *DOMAIN})
    missing = [
        name for name in expected if not (PRODUCT_ROOT / name / "__init__.py").is_file()
    ]
    assert not missing, f"Missing product packages: {missing}"
    for name in expected:
        importlib.import_module(f"logo_vectorization.product.{name}")


def test_engine_never_imports_product() -> None:
    violations: list[str] = []
    for engine_pkg in sorted(ENGINE):
        for mod_name, targets in _collect_imports(PACKAGE_ROOT / engine_pkg).items():
            for target in sorted(targets):
                if target == "logo_vectorization.product" or target.startswith(
                    "logo_vectorization.product."
                ):
                    violations.append(f"{mod_name} -> {target}")
    assert not violations, f"Engine modules must not import product: {violations}"


def test_domain_modules_use_only_public_submodules() -> None:
    violations: list[str] = []
    for domain in sorted(DOMAIN):
        for mod_name, targets in _collect_imports(PRODUCT_ROOT / domain).items():
            for target in sorted(targets):
                prod_parts = _target_product_parts(target)
                if not prod_parts:
                    continue
                target_domain = prod_parts[0]
                if target_domain not in DOMAIN or target_domain == domain:
                    continue
                if len(prod_parts) >= 2 and prod_parts[1] not in PUBLIC_SUBMODULES:
                    violations.append(f"{mod_name} -> {target}")
    assert not violations, (
        f"Cross-domain imports must target package or {sorted(PUBLIC_SUBMODULES)}: {violations}"
    )


def test_identity_is_independent() -> None:
    _assert_no_domain_imports(
        "identity",
        IDENTITY_FORBIDDEN_DOMAINS,
        f"identity must not depend on {sorted(IDENTITY_FORBIDDEN_DOMAINS)}",
    )


def test_platform_has_no_domain_dependency() -> None:
    _assert_no_domain_imports(
        "platform",
        DOMAIN,
        "platform must not depend on domain modules",
    )


def test_engine_used_only_by_consumers_and_legacy() -> None:
    violations: list[str] = []
    for mod_name, targets in _collect_imports(PRODUCT_ROOT).items():
        engine_targets = sorted(
            t for t in targets if _target_engine_package(t) is not None
        )
        if (
            engine_targets
            and not _is_engine_consumer(mod_name)
            and mod_name not in LEGACY_ENGINE_IMPORTERS
        ):
            violations.append(f"{mod_name} -> {engine_targets}")
    assert not violations, (
        f"Engine imports in product are restricted to {sorted(ENGINE_CONSUMERS)} "
        f"and legacy allowlist: {violations}"
    )


def test_legacy_allowlist_is_exact() -> None:
    imports_by_module = _collect_imports(PRODUCT_ROOT)
    stale: list[str] = []
    for mod_name in sorted(LEGACY_ENGINE_IMPORTERS):
        if _is_engine_consumer(mod_name):
            stale.append(f"{mod_name} (belongs to ENGINE_CONSUMERS)")
        elif mod_name not in imports_by_module:
            stale.append(f"{mod_name} (file does not exist)")
        elif not any(
            _target_engine_package(t) is not None for t in imports_by_module[mod_name]
        ):
            stale.append(f"{mod_name} (no longer imports engine)")

    assert not stale, f"LEGACY_ENGINE_IMPORTERS contains stale entries: {stale}"
