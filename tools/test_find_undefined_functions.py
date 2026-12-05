#!/usr/bin/env python3
"""Checks the undefined-function finder against a synthetic migration set."""

from __future__ import annotations

import io
import pathlib
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import find_undefined_functions as finder  # noqa: E402

DEFINED = """
create or replace function public.alpha() returns void language sql as $$ select 1 $$;
create or replace function private.beta() returns void language sql as $$ select 1 $$;
"""

CALLER = """
create or replace function public.gamma() returns void language sql
as $$ select private.beta(); select public.missing_fn(); $$;
"""

TABLE = """
create table if not exists public.widgets (id text);
create or replace function public.delta() returns void language sql
as $$ select count(*) from widgets; $$;
"""

COMMENT_NOISE = """
-- this paragraph mentions filter( and coalesce( in prose
create or replace function public.epsilon() returns void language sql as $$ select 1 $$;
"""


class ScanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        (root / "supabase" / "migrations").mkdir(parents=True)
        self.migrations = root / "supabase" / "migrations"
        for name, body in [
            ("20260101000000_a.sql", DEFINED),
            ("20260102000000_b.sql", CALLER),
            ("20260103000000_c.sql", TABLE),
            ("20260104000000_d.sql", COMMENT_NOISE),
        ]:
            (self.migrations / name).write_text(body)
        self.patch = mock.patch.object(finder, "MIGRATIONS", self.migrations)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def run_tool(self, *argv):
        buffer = io.StringIO()
        with mock.patch.object(sys, "argv", ["finder", *argv]), redirect_stdout(buffer):
            finder.main()
        return buffer.getvalue()

    def test_reports_only_the_missing_qualified_call(self):
        rows = self.run_tool().strip().splitlines()
        names = {row.split("\t")[0] for row in rows}
        self.assertEqual(names, {"public.missing_fn"})

    def test_defined_functions_are_not_reported(self):
        names = {row.split("\t")[0] for row in self.run_tool().strip().splitlines()}
        self.assertNotIn("private.beta", names)
        self.assertNotIn("public.alpha", names)

    def test_table_names_are_not_reported(self):
        names = {row.split("\t")[0] for row in self.run_tool().strip().splitlines()}
        self.assertNotIn("widgets", names)

    def test_prose_in_comments_does_not_create_entries(self):
        names = {row.split("\t")[0] for row in self.run_tool().strip().splitlines()}
        self.assertNotIn("filter", names)
        self.assertNotIn("coalesce", names)

    def test_call_sites_are_reported(self):
        row = self.run_tool().strip().splitlines()[0]
        self.assertIn("20260102000000_b.sql", row)


if __name__ == "__main__":
    unittest.main(verbosity=2)
