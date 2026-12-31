from pathlib import Path

import pytest
from pydantic import ValidationError

from logo_vectorization.product.settings import load_settings


def test_reads_existing_variable_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENV", raising=False)
    monkeypatch.delenv("DB_POOL_MIN", raising=False)
    monkeypatch.delenv("DB_POOL_MAX", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h/db")
    monkeypatch.setenv("VECTORIZATION_PUBLIC_ORIGIN", "https://editor.example.test")
    s = load_settings()
    assert s.database_url == "postgresql://u:p@h/db"
    assert s.hosted_origin == "https://editor.example.test"
    assert (s.env, s.db_pool_min, s.db_pool_max) == ("dev", 1, 10)


def test_vercel_url_is_fallback_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VECTORIZATION_PUBLIC_ORIGIN", raising=False)
    monkeypatch.setenv("VERCEL_URL", "preview-abc.vercel.app")
    assert load_settings().hosted_origin == "https://preview-abc.vercel.app"


def test_rejects_unknown_env_and_inverted_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENV", "production")
    with pytest.raises(ValidationError):
        load_settings()
    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setenv("DB_POOL_MIN", "5")
    monkeypatch.setenv("DB_POOL_MAX", "2")
    with pytest.raises(ValidationError):
        load_settings()


def test_no_environment_reads_outside_settings() -> None:
    product_root = (
        Path(__file__).resolve().parents[2] / "src" / "logo_vectorization" / "product"
    )
    offenders: list[str] = []
    for path in sorted(product_root.rglob("*.py")):
        if path.name == "settings.py" and path.parent == product_root:
            continue
        text = path.read_text(encoding="utf-8")
        if "environ" in text or "getenv" in text:
            offenders.append(str(path.relative_to(product_root)))
    assert offenders == []
