import { Navigate, Outlet, useLocation } from "react-router";

import { Alert, PageLoading } from "@/components/ui";

import { onboardingPath, useMe } from "./useMe";

/** Signed-in users only; sends others to /login?next=... and unfinished accounts to onboarding. */
export function RequireAuth() {
  const { data: me, isPending, isError } = useMe();
  const location = useLocation();
  if (isPending) return <PageLoading />;
  if (isError)
    return <Alert title="We couldn't load your account.">Please refresh the page.</Alert>;
  if (!me) {
    const next = encodeURIComponent(location.pathname + location.search);
    return <Navigate to={`/login?next=${next}`} replace />;
  }
  const onboarding = onboardingPath(me);
  if (onboarding && location.pathname !== onboarding) return <Navigate to={onboarding} replace />;
  return <Outlet />;
}

/** Platform owner only. The server enforces this too; this just avoids a useless screen. */
export function RequireOwner() {
  const { data: me } = useMe();
  if (me?.platform_role !== "owner") {
    return <Alert title="Not available">This page is for the platform owner.</Alert>;
  }
  if (me.mfa_enrollment_required) return <Navigate to="/account/two-step" replace />;
  return <Outlet />;
}

/** Signed-out users only (login/signup pages). */
export function RequireGuest() {
  const { data: me, isPending } = useMe();
  if (isPending) return <PageLoading />;
  if (me) return <Navigate to="/" replace />;
  return <Outlet />;
}
