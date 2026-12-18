import { useQuery } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";

/** Shown only when the server has Google sign-in enabled. */
export function GoogleButton({ label, next = "/" }: { label: string; next?: string }) {
  const providers = useQuery({
    queryKey: ["auth-providers"],
    queryFn: () => unwrap(api.GET("/auth/providers")),
    staleTime: Infinity,
  });
  if (!providers.data?.google) return null;
  return (
    <a
      href={`/api/v1/auth/google/start?next=${encodeURIComponent(next)}`}
      className="inline-flex min-h-11 items-center justify-center rounded-lg bg-white px-4 py-2 font-semibold text-slate-900 ring-1 ring-slate-300 ring-inset hover:bg-slate-50 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-green-600"
    >
      {label}
    </a>
  );
}
