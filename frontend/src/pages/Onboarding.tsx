import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, Navigate } from "react-router";

import { api, errorMessage, unwrap } from "@/api/client";
import { onboardingPath, useMe, useSetMe } from "@/auth/useMe";
import { Alert, Button, Card, PageLoading, PageTitle, TextField } from "@/components/ui";

import { isAdult } from "./Signup";

/** Collects what accounts created via Google (or after a policy update) are missing. */
export function OnboardingPage() {
  const { data: me } = useMe();
  const setMe = useSetMe();
  const legal = useQuery({ queryKey: ["legal"], queryFn: () => unwrap(api.GET("/legal")) });
  const [dob, setDob] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!me || legal.isPending) return <PageLoading />;
  if (!onboardingPath(me)) return <Navigate to="/" replace />;
  if (legal.isError) return <Alert>We couldn't load this page. Please refresh.</Alert>;

  const needsDob = me.date_of_birth === null;
  const pending = me.pending_legal;
  const docs = legal.data.filter((d) => pending.includes(d.kind));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (needsDob && !isAdult(dob)) {
      setError("You must be at least 18 years old to use CourtBook.");
      return;
    }
    setBusy(true);
    try {
      let latest = me;
      if (needsDob) latest = await unwrap(api.PATCH("/me", { body: { date_of_birth: dob } }));
      for (const d of docs) {
        latest = await unwrap(
          api.POST("/me/legal-acceptances", { body: { kind: d.kind, version: d.version } }),
        );
      }
      setMe(latest);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-md">
      <PageTitle lead="Just a couple of things before you start.">Finish setting up</PageTitle>
      <Card>
        <form onSubmit={submit} className="flex flex-col gap-4">
          {error && <Alert>{error}</Alert>}
          {needsDob && (
            <TextField
              label="Date of birth"
              type="date"
              autoComplete="bday"
              required
              hint="You must be 18 or older."
              value={dob}
              onChange={(e) => setDob(e.target.value)}
            />
          )}
          {docs.length > 0 && (
            <div className="flex items-start gap-3">
              <input
                id="accept"
                type="checkbox"
                className="mt-1 size-5 accent-green-700"
                checked={accepted}
                onChange={(e) => setAccepted(e.target.checked)}
              />
              <label htmlFor="accept">
                I agree to the{" "}
                {docs.map((d, i) => (
                  <span key={d.kind}>
                    {i > 0 && " and "}
                    <Link
                      to={`/legal/${d.kind}`}
                      target="_blank"
                      className="font-medium text-green-800 underline"
                    >
                      {d.title}
                    </Link>
                  </span>
                ))}
                .
              </label>
            </div>
          )}
          <Button
            type="submit"
            loading={busy}
            disabled={(docs.length > 0 && !accepted) || (needsDob && !dob)}
          >
            Continue
          </Button>
        </form>
      </Card>
    </div>
  );
}
