"""Exercise the installed core/server pair without the checkout on sys.path."""

from importlib import import_module
from pathlib import Path
import sys

from fastapi import FastAPI

from core.r42_database import MIGRATIONS_DIR, migrate_sqlite, sqlite_connection
from core.r42_features import FEATURES
from deeptutor.api.r42_routes import mount_r42_routes


def run() -> None:
    if not sys.flags.isolated or not __debug__:
        raise RuntimeError("Use python -I with assertions enabled")
    root = Path(__file__).resolve().parents[2]
    assert MIGRATIONS_DIR.resolve().is_relative_to(Path(sys.prefix).resolve())
    sources = sorted((root / "db/migrations").glob("*.sql"))
    assert len(sources) >= 18
    for script in sources:
        assert (MIGRATIONS_DIR / script.name).read_bytes() == script.read_bytes(), script.name
    conn = sqlite_connection(":memory:")
    try:
        migrate_sqlite(conn)
        assert conn.execute("SELECT COUNT(*) FROM r42_schema").fetchone()[0] == len(sources)
    finally:
        conn.close()

    expected = {p.stem for p in (root / "deeptutor/api/routers").glob("r42_f*.py")}
    assert expected <= {spec.module for spec in FEATURES.values()}
    failures = []
    for module in sorted(expected):
        try:
            route = import_module("deeptutor.api.routers." + module)
        except ModuleNotFoundError as exc:
            failures.append(f"{module} requires missing module {exc.name}")
        else:
            assert Path(route.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    if failures:
        raise RuntimeError("Incomplete server installation:\n" + "\n".join(failures))
    app = FastAPI()
    mount_r42_routes(app)
    assert "/api/v2/r42/catalog" in app.openapi()["paths"]
    print(
        f"Installed server imports {len(expected)} feature routers and applies {len(sources)} migrations"
    )


if __name__ == "__main__":
    run()
