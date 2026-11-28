import "jsr:@supabase/functions-js/edge-runtime.d.ts";
import { createClient } from "jsr:@supabase/supabase-js@2";

const supabaseUrl = Deno.env.get("SUPABASE_URL")!;
const serviceRole = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const admin = createClient(supabaseUrl, serviceRole);

const STAFF_ROLES = new Set(["owner", "admin", "developer", "finance", "support"]);

function isOwner(profile: Record<string, unknown>) {
  return profile.owner === true || profile.role === "owner";
}

async function caller(req: Request) {
  const auth = req.headers.get("Authorization") ?? "";
  const token = auth.replace(/^Bearer\s+/i, "");
  if (!token) throw new Error("missing_auth");
  const { data, error } = await admin.auth.getUser(token);
  if (error || !data.user) throw new Error("invalid_auth");
  const { data: profile } = await admin
    .from("users")
    .select("uid,role,admin,owner,developer,access_level,email,name,metadata,phone")
    .eq("uid", data.user.id)
    .maybeSingle();
  if (!profile || !(isOwner(profile) || profile.admin === true || profile.role === "admin")) {
    throw new Error("forbidden");
  }
  return { user: data.user, profile };
}

async function targetProfile(uid: string) {
  const { data, error } = await admin
    .from("users")
    .select("uid,role,admin,owner,developer")
    .eq("uid", uid)
    .maybeSingle();
  if (error) throw error;
  if (!data) throw new Error("user_not_found");
  return data;
}

async function ensureOwnerOnlyForTarget(callerProfile: Record<string, unknown>, target: Record<string, unknown>) {
  if (isOwner(target) && !isOwner(callerProfile)) throw new Error("owner_only");
}

Deno.serve(async (req) => {
  if (req.method !== "POST") {
    return new Response(JSON.stringify({ error: "method_not_allowed" }), {
      status: 405,
      headers: { "content-type": "application/json" },
    });
  }

  try {
    const { user, profile } = await caller(req);
    const body = await req.json();
    const action = String(body.action ?? "");

    if (action === "list") {
      const page = Math.max(1, Math.min(10000, Number(body.page ?? 1) || 1));
      const perPage = Math.max(1, Math.min(100, Number(body.perPage ?? 100) || 100));
      const { data, error } = await admin.auth.admin.listUsers({ page, perPage });
      if (error) throw error;

      const ids = data.users.map((u) => u.id);
      const { data: profiles, error: profilesError } = ids.length
        ? await admin.from("users")
            .select("uid,email,name,phone,role,admin,owner,developer,access_level,metadata,updated_at")
            .in("uid", ids)
        : { data: [], error: null };
      if (profilesError) throw profilesError;

      const byId = new Map((profiles ?? []).map((p) => [p.uid, p]));
      return Response.json({
        currentUser: profile,
        users: data.users.map((u) => {
          const p = byId.get(u.id) ?? {};
          return {
            uid: u.id,
            email: u.email,
            emailVerified: u.email_confirmed_at != null,
            disabled: u.banned_until != null && new Date(u.banned_until).getTime() > Date.now(),
            createdAt: u.created_at,
            lastSignInAt: u.last_sign_in_at,
            lastSeen: u.last_sign_in_at,
            displayName: p.name ?? "",
            phoneNumber: p.phone ?? "",
            ...p,
          };
        }),
      });
    }

    const uid = String(body.uid ?? "").trim();
    if (!uid) throw new Error("missing_uid");

    if (action === "set_role") {
      const role = String(body.role ?? "customer");
      if (!["customer", "merchant", "driver", "finance", "support", "developer", "admin", "owner"].includes(role)) {
        throw new Error("invalid_role");
      }
      const target = await targetProfile(uid);
      await ensureOwnerOnlyForTarget(profile, target);
      if (STAFF_ROLES.has(role) && !isOwner(profile)) throw new Error("owner_only");
      if (uid === user.id && role !== "owner") throw new Error("cannot_demote_self");
      const { error } = await admin.from("users").update({
        role,
        admin: role === "admin" || role === "owner",
        owner: role === "owner",
        developer: role === "developer" || role === "admin" || role === "owner",
        updated_at: new Date().toISOString(),
      }).eq("uid", uid);
      if (error) throw error;
      return Response.json({ ok: true });
    }

    if (action === "set_permissions") {
      if (!isOwner(profile)) throw new Error("owner_only");
      const permissions = Array.isArray(body.permissions) ? body.permissions : [];
      const { error } = await admin.from("users")
        .update({ metadata: { permissions }, updated_at: new Date().toISOString() })
        .eq("uid", uid);
      if (error) throw error;
      return Response.json({ ok: true });
    }

    if (action === "set_disabled") {
      const target = await targetProfile(uid);
      await ensureOwnerOnlyForTarget(profile, target);
      if (uid === user.id && body.disabled === true) throw new Error("cannot_disable_self");
      const disabled = body.disabled === true;
      const { error } = await admin.auth.admin.updateUserById(uid, {
        ban_duration: disabled ? "876000h" : "none",
      });
      if (error) throw error;
      return Response.json({ ok: true });
    }

    if (action === "revoke_sessions") {
      const target = await targetProfile(uid);
      await ensureOwnerOnlyForTarget(profile, target);
      const { error } = await admin.auth.admin.signOut(uid, "global");
      if (error) throw error;
      return Response.json({ ok: true });
    }

    throw new Error("unknown_action");
  } catch (e) {
    const message = e instanceof Error ? e.message : "request_failed";
    const status = ["missing_auth", "invalid_auth"].includes(message)
      ? 401
      : ["forbidden", "owner_only"].includes(message)
        ? 403
        : 400;
    return Response.json({ error: message }, { status });
  }
});
