#!/usr/bin/env python3
"""Checks the replay ordering used by tools/apply_migrations.py.

The baseline is generated from the live catalog, so its filename version is
recent even though the tables it creates predate every migration. A plain
filename sort therefore runs it after the migrations that need those tables.
These checks pin the ordering so that cannot regress.

    python3 tools/test_apply_migrations_order.py
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "apply_migrations.py"

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    if ok:
        print(f"PASS  {name}")
    else:
        print(f"FAIL  {name}" + (f"\n        {detail}" if detail else ""))
        failures.append(name)


def load_tool():
    spec = importlib.util.spec_from_file_location("apply_migrations", TOOL)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def main() -> int:
    tool = load_tool()
    P = pathlib.Path

    baseline = P("supabase/migrations/20261204000000_baseline_core_schema_v1.sql")
    early = P("supabase/migrations/20260922190300_production_rpc_hardening.sql")
    late = P("supabase/migrations/20261203003527_restrict_ai_and_automation_internal_rpcs_v1.sql")

    result = tool.ordered([late, baseline, early])
    check(
        "baseline is applied first",
        result[0] == baseline,
        f"order was {[p.name for p in result]}",
    )
    check(
        "non-baseline files keep filename order",
        result[1:] == [early, late],
        f"order was {[p.name for p in result[1:]]}",
    )

    two_baselines = [P("b/20261205000000_baseline_two.sql"), P("a/20260101000000_baseline_one.sql")]
    result = tool.ordered(two_baselines)
    check(
        "multiple baselines stay in filename order among themselves",
        result == sorted(two_baselines, key=lambda p: p.name),
        f"order was {[p.name for p in result]}",
    )

    real = tool.ordered(list(tool.MIGRATIONS.glob("*.sql")))
    baseline_positions = [i for i, p in enumerate(real) if "baseline" in p.name]
    check(
        "the real migrations directory applies its baseline before any other file",
        bool(baseline_positions) and baseline_positions == list(range(len(baseline_positions))),
        f"baseline positions {baseline_positions[:5]}",
    )
    check(
        "every migration is kept exactly once",
        len(real) == len(set(real)) and len(real) == len(list(tool.MIGRATIONS.glob("*.sql"))),
        f"{len(real)} ordered vs {len(list(tool.MIGRATIONS.glob('*.sql')))} on disk",
    )

    print()
    if failures:
        print(f"{len(failures)} check(s) failed")
        return 1
    print("all ordering checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
