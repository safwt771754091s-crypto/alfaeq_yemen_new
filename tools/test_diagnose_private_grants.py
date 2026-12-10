#!/usr/bin/env python3
"""Checks the private-grant diagnostic's guard and its counting."""

from __future__ import annotations

import io
import re
import pathlib
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import diagnose_private_grants as diag  # noqa: E402

class ReadOnlyGuardTest(unittest.TestCase):
    def test_accepts_a_plain_select(self):
        diag.assert_read_only("select 1")

    def test_rejects_a_read_only_cte(self):
        with self.assertRaises(ValueError):
            diag.assert_read_only("with x as (select 1) select * from x")

    def test_rejects_a_data_modifying_cte(self):
        with self.assertRaises(ValueError):
            diag.assert_read_only(
                "with changed as (delete from public.orders returning *) select * from changed"
            )

    def test_rejects_merge_cte(self):
        with self.assertRaises(ValueError):
            diag.assert_read_only(
                "with changed as (update public.orders set status='paid' returning *) select * from changed"
            )

    def test_rejects_a_write(self):
        for sql in (
            "update public.orders set status = 'paid'",
            "delete from public.orders",
            "drop table public.orders",
            "grant execute on function private.x() to authenticated",
        ):
            with self.subTest(sql=sql):
                with self.assertRaises(ValueError):
                    diag.assert_read_only(sql)

    def test_rejects_a_write_hidden_after_a_select(self):
        with self.assertRaises(ValueError):
            diag.assert_read_only("select 1; delete from public.orders")

    def test_does_not_reject_innocent_column_names(self):
        # Substring matching on "create " would reject this; the guard must not.
        diag.assert_read_only("select created_at, updated_by from public.orders")

class CountingTest(unittest.TestCase):
    def run_main(self, blocked, critical):
        with mock.patch.object(diag, "run_sql", side_effect=[blocked, critical, [], []]), \
             mock.patch.object(sys, "argv", ["diag"]), \
             mock.patch.dict("os.environ", {"SUPABASE_ACCESS_TOKEN": "t"}):
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = diag.main()
        return code, buffer.getvalue()

    def test_one_wrapper_calling_two_blocked_functions_counts_once(self):
        blocked = [
            {"wrapper": "create_order", "args": "", "blocked_target": "a", "callable_by": ["authenticated"], "reachable_overloads": 0, "target_security_definer": True},
            {"wrapper": "create_order", "args": "", "blocked_target": "b", "callable_by": ["authenticated"], "reachable_overloads": 0, "target_security_definer": True},
        ]
        critical = [{"proname": "create_order", "authenticated_can_execute": True, "security_definer": False}]
        code, out = self.run_main(blocked, critical)
        self.assertEqual(code, 0)
        self.assertIn("fail on a private grant: 1", out)
        self.assertIn("private.a", out)
        self.assertIn("private.b", out)

    def test_critical_path_is_reported_blocked(self):
        blocked = [{"wrapper": "create_order", "args": "", "blocked_target": "x", "callable_by": ["anon"], "reachable_overloads": 0, "target_security_definer": True}]
        critical = [{"proname": "create_order", "authenticated_can_execute": True, "security_definer": False}]
        _, out = self.run_main(blocked, critical)
        self.assertIn("create_order: BROKEN", out)

    def test_absent_critical_function_is_named(self):
        _, out = self.run_main([], [])
        self.assertIn("create_order: MISSING", out)

    def test_healthy_function_is_not_reported_blocked(self):
        critical = [{"proname": "create_order", "authenticated_can_execute": True, "security_definer": False}]
        _, out = self.run_main([], critical)
        self.assertIn("create_order: ok", out)

    def test_security_definer_wrapper_is_not_reported_broken(self):
        # A SECURITY DEFINER wrapper runs as its owner, so a missing grant on
        # the private target does not stop it. Counting it would overstate the
        # outage and bury the entry points that really fail.
        blocked = [
            {"wrapper": "create_order_paid", "args": "", "blocked_target": "x",
             "callable_by": ["authenticated"], "security_definer": True, "reachable_overloads": 0, "target_security_definer": True},
        ]
        critical = [{"proname": "create_order_paid", "authenticated_can_execute": True, "security_definer": True}]
        _, out = self.run_main(blocked, critical)
        self.assertIn("fail on a private grant: 0", out)
        self.assertIn("not affected, SECURITY DEFINER: 1", out)
        self.assertIn("create_order_paid: ok", out)

    def test_granted_overload_means_the_wrapper_is_not_broken(self):
        # private.create_order_internal has several arities and only one may be
        # granted. Accusing the wrapper by name alone would report a working
        # entry point as broken.
        blocked = [
            {"wrapper": "create_order", "args": "", "blocked_target": "create_order_internal",
             "callable_by": ["authenticated"], "security_definer": False, "reachable_overloads": 1, "target_security_definer": True},
        ]
        critical = [{"proname": "create_order", "authenticated_can_execute": True, "security_definer": False}]
        _, out = self.run_main(blocked, critical)
        self.assertIn("fail on a private grant: 0", out)
        self.assertIn("not affected, a granted overload exists: 1", out)
        self.assertIn("create_order: ok", out)

    def test_invoker_target_is_flagged_as_unsafe_to_grant(self):
        # Granting EXECUTE on a wrapper whose target is SECURITY INVOKER would
        # run the private body with the caller's own privileges, which is how
        # the wallet minting hole happened. The report must name it.
        blocked = [
            {"wrapper": "wallet_credit", "args": "", "blocked_target": "wallet_credit_internal",
             "callable_by": ["authenticated"], "security_definer": False,
             "reachable_overloads": 0, "target_security_definer": False},
        ]
        critical = []
        _, out = self.run_main(blocked, critical)
        self.assertIn("targets that are NOT security definer (do not grant): 1", out)
        self.assertIn("private.wallet_credit_internal", out)

    def test_an_open_money_path_fails_the_run(self):
        open_debit = [{"proname": "wallet_debit", "args": "", "anon_can_execute": False,
                       "authenticated_can_execute": True, "acl": "x"}]
        with mock.patch.object(diag, "run_sql", side_effect=[[], [], [], open_debit]), \
             mock.patch.object(sys, "argv", ["diag"]), \
             mock.patch.dict("os.environ", {"SUPABASE_ACCESS_TOKEN": "t"}):
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = diag.main()
        self.assertEqual(code, 1)
        self.assertIn("wallet_debit", buffer.getvalue())

    def test_a_closed_money_path_passes(self):
        closed = [
            {"proname": "wallet_credit", "args": "", "anon_can_execute": False,
             "authenticated_can_execute": False, "acl": "x"},
            {"proname": "wallet_debit", "args": "", "anon_can_execute": False,
             "authenticated_can_execute": False, "acl": "x"},
        ]
        with mock.patch.object(diag, "run_sql", side_effect=[[], [], [], closed]), \
             mock.patch.object(sys, "argv", ["diag"]), \
             mock.patch.dict("os.environ", {"SUPABASE_ACCESS_TOKEN": "t"}):
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = diag.main()
        self.assertEqual(code, 0)
        self.assertIn("wallet_debit", buffer.getvalue())

    def test_server_outage_is_reported_separately_from_the_client_one(self):
        # service_role losing EXECUTE breaks edge functions and triggers even
        # when no customer is involved, so it must not be folded into the
        # client count or hidden behind it.
        with mock.patch.object(diag, "run_sql", side_effect=[[], [], [{"proname": "settle_order_to_merchant", "args": "p_order_id text"}], []]), \
             mock.patch.object(sys, "argv", ["diag"]), \
             mock.patch.dict("os.environ", {"SUPABASE_ACCESS_TOKEN": "t"}):
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                diag.main()
        out = buffer.getvalue()
        self.assertIn("fail on a private grant: 0", out)
        self.assertIn("private functions service_role cannot execute: 1", out)
        self.assertIn("settle_order_to_merchant", out)


class ProjectRefTest(unittest.TestCase):
    def test_fallback_ref_matches_the_other_workflows(self):
        # A 15-character ref survived here for weeks because nothing compared
        # it to the 20-character one the working workflows use. The failure it
        # caused ("Invalid project ref") only appeared at run time.
        repo = pathlib.Path(__file__).resolve().parent.parent
        capture = (repo / ".github/workflows/capture-baseline-schema.yml").read_text()
        expected = re.search(r"SUPABASE_PROJECT_REF \|\| '([^']*)'", capture).group(1)
        self.assertEqual(len(expected), 20)
        self.assertEqual(diag.DEFAULT_REF, expected)

if __name__ == "__main__":
    unittest.main(verbosity=2)
