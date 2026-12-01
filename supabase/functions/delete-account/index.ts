// delete-account — permanent self-service account deletion.
//
// Google Play requires every app that supports account creation to offer
// in-app deletion *and* a public web URL that does the same. Both routes end
// here so a single code path owns the deletion contract.
//
// Only the caller's own account can be deleted: the target is derived from the
// verified JWT, never from the request body. The master owner is refused so the
// platform cannot be orphaned, and the outcome is recorded in
// public.account_deletions because auth.users cascades away every other trace.

import "jsr:@supabase/functions-js/edge-runtime.d.ts";
import { createClient } from "npm:@supabase/supabase-js@2";

const SUPABASE_URL = Deno.env.get("SUPABASE_URL") ?? "";
const SERVICE_ROLE_KEY = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
const ANON_KEY = Deno.env.get("SUPABASE_ANON_KEY") ?? "";

const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

function json(body: unknown, status = 200) {
  return Response.json(body, { status, headers: corsHeaders });
}

Deno.serve(async (req: Request) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: corsHeaders });
  if (req.method !== "POST") return json({ error: "method_not_allowed" }, 405);

  if (!SUPABASE_URL || !SERVICE_ROLE_KEY || !ANON_KEY) {
    return json({ error: "service_unavailable" }, 503);
  }

  const authorization = req.headers.get("Authorization") ?? "";
  const token = authorization.replace(/^Bearer\s+/i, "").trim();
  if (!token) return json({ error: "missing_token" }, 401);

  // Resolve the caller from the token instead of trusting a client-supplied id.
  const caller = createClient(SUPABASE_URL, ANON_KEY, {
    global: { headers: { Authorization: `Bearer ${token}` } },
    auth: { persistSession: false, autoRefreshToken: false },
  });
  const { data: authData, error: authError } = await caller.auth.getUser(token);
  const user = authData?.user;
  if (authError || !user) return json({ error: "invalid_token" }, 401);

  const admin = createClient(SUPABASE_URL, SERVICE_ROLE_KEY, {
    auth: { persistSession: false, autoRefreshToken: false },
  });

  // Role and ownership live in the profile row, which is authoritative here:
  // auth metadata is user-editable through the client.
  const { data: profile, error: profileError } = await admin
    .from("users")
    .select("uid,role,owner")
    .eq("uid", user.id)
    .maybeSingle();
  if (profileError) return json({ error: "profile_lookup_failed" }, 500);

  const isOwner =
    profile?.owner === true || String(profile?.role ?? "").toLowerCase() === "owner";
  if (isOwner) {
    return json(
      { error: "owner_account_protected", message: "The platform owner account cannot be deleted from this endpoint." },
      409,
    );
  }

  // Record the intent before deleting: once auth.users cascades, this row is the
  // only trace that the account ever existed. A missing table must not block a
  // deletion the user is entitled to, but it must not disappear silently either:
  // without this log the endpoint reports success and leaves no record at all.
  const { error: auditError } = await admin.from("account_deletions").insert({
    uid: user.id,
    email: user.email ?? null,
    requested_via: "self_service",
    deleted_at: new Date().toISOString(),
  });
  if (auditError) {
    console.error("account_deletions insert failed; deletion proceeding without an audit row", {
      uid: user.id,
      code: auditError.code,
      message: auditError.message,
    });
  }

  const { error: deleteError } = await admin.auth.admin.deleteUser(user.id);
  if (deleteError) return json({ error: "delete_failed" }, 500);

  // The profile row and everything cascading from it belong to the deleted
  // account. Migration 20261201020000 installs a trigger that removes it, but a
  // deletion must not depend on that trigger being deployed: without it the
  // account is gone from auth while its profile, orders and wallet rows survive.
  // Remove it explicitly. A failure here is reported, not fatal: the auth row is
  // already gone, so answering 500 would tell the user the deletion failed when
  // it did not, and their token no longer works to retry.
  const { error: profileDeleteError } = await admin
    .from("users")
    .delete()
    .eq("uid", user.id);
  if (profileDeleteError) {
    console.error("profile delete after account deletion failed", {
      uid: user.id,
      code: profileDeleteError.code,
      message: profileDeleteError.message,
    });
    return json({ ok: true, deleted: true, profile_removed: false });
  }

  return json({ ok: true, deleted: true, profile_removed: true });
});
// deploy canary: proves the push trigger deploys functions
