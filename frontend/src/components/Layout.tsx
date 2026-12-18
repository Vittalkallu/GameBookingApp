import { useEffect, useRef } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";

import { useLogout, useMe } from "@/auth/useMe";

import { Alert } from "./ui";

function navClass({ isActive }: { isActive: boolean }) {
  return [
    "rounded-md px-3 py-2 font-medium",
    "focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-white",
    isActive ? "bg-green-900 text-white" : "text-green-50 hover:bg-green-800",
  ].join(" ");
}

export function Layout() {
  const { data: me } = useMe();
  const logout = useLogout();
  const navigate = useNavigate();
  const location = useLocation();
  const mainRef = useRef<HTMLElement>(null);

  // Move focus to main content on route change so screen readers announce the new page.
  useEffect(() => {
    mainRef.current?.focus();
  }, [location.pathname]);

  return (
    <div className="flex min-h-dvh flex-col bg-slate-50">
      <a
        href="#main"
        className="sr-only z-50 rounded bg-white p-3 text-green-900 focus:not-sr-only focus:absolute focus:top-2 focus:left-2"
      >
        Skip to content
      </a>
      <header className="bg-green-700 text-white">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-2 px-4 py-3">
          <Link
            to="/"
            className="text-xl font-bold tracking-tight focus-visible:outline-3 focus-visible:outline-white"
          >
            CourtBook
          </Link>
          <nav aria-label="Main" className="flex flex-wrap items-center gap-1">
            <NavLink to="/search" className={navClass}>
              Find a court
            </NavLink>
            {me ? (
              <>
                <NavLink to="/bookings" className={navClass}>
                  My bookings
                </NavLink>
                {me.platform_role === "owner" && (
                  <NavLink to="/admin/facilities" className={navClass}>
                    Admin
                  </NavLink>
                )}
                <NavLink to="/manage" className={navClass}>
                  {me.facility_roles.length > 0 ? "Manage" : "List your facility"}
                </NavLink>
                <NavLink to="/account" className={navClass}>
                  Account
                </NavLink>
                <button
                  type="button"
                  className="rounded-md px-3 py-2 font-medium text-green-50 hover:bg-green-800 focus-visible:outline-3 focus-visible:outline-white"
                  onClick={() => logout.mutate(undefined, { onSettled: () => navigate("/login") })}
                >
                  Sign out
                </button>
              </>
            ) : (
              <>
                <NavLink to="/login" className={navClass}>
                  Sign in
                </NavLink>
                <NavLink to="/signup" className={navClass}>
                  Create account
                </NavLink>
              </>
            )}
          </nav>
        </div>
      </header>

      {me?.mfa_enrollment_required && location.pathname !== "/account/two-step" && (
        <div className="mx-auto w-full max-w-5xl px-4 pt-4">
          <Alert tone="warning" title="Two-step verification required">
            Your role requires two-step verification.{" "}
            <Link to="/account/two-step" className="font-semibold underline">
              Set it up now
            </Link>
          </Alert>
        </div>
      )}

      <main
        id="main"
        ref={mainRef}
        tabIndex={-1}
        className="mx-auto w-full max-w-5xl flex-1 px-4 py-6 outline-none sm:py-10"
      >
        <Outlet />
      </main>

      <footer className="border-t border-slate-200 bg-white">
        <div className="mx-auto flex max-w-5xl flex-wrap gap-4 px-4 py-4 text-sm text-slate-700">
          <span>© CourtBook</span>
          <Link to="/legal/terms" className="underline">
            Terms
          </Link>
          <Link to="/legal/privacy" className="underline">
            Privacy
          </Link>
          <Link to="/legal/waiver" className="underline">
            Waiver
          </Link>
        </div>
      </footer>
    </div>
  );
}
