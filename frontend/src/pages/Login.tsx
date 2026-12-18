import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate, useSearchParams } from "react-router";
import { z } from "zod";

import { ApiError, api, unwrap, type Me } from "@/api/client";
import { onboardingPath, useSetMe } from "@/auth/useMe";
import { GoogleButton } from "@/components/GoogleButton";
import { Alert, Button, Card, PageTitle, TextField } from "@/components/ui";

const URL_ERRORS: Record<string, string> = {
  google_failed: "Google sign-in didn't complete. Please try again.",
  account_suspended:
    "This account has been suspended. Contact support if you think this is a mistake.",
};

/** Only allow same-site relative redirects. */
export function safeNext(next: string | null): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.includes("\\")) return "/";
  return next;
}

const credsSchema = z.object({
  email: z.email("Enter a valid email address."),
  password: z.string().min(1, "Enter your password."),
});
type Creds = z.infer<typeof credsSchema>;

export function LoginPage() {
  const [params] = useSearchParams();
  const [step, setStep] = useState<"password" | "mfa">(
    params.get("mfa") === "1" ? "mfa" : "password",
  );
  const navigate = useNavigate();
  const setMe = useSetMe();
  const next = safeNext(params.get("next"));
  const urlError = URL_ERRORS[params.get("error") ?? ""];

  const finish = (me: Me) => {
    setMe(me);
    navigate(onboardingPath(me) ?? next, { replace: true });
  };

  return (
    <div className="mx-auto max-w-md">
      <PageTitle>{step === "password" ? "Sign in" : "Two-step verification"}</PageTitle>
      <Card>
        {urlError && step === "password" && (
          <div className="mb-4">
            <Alert>{urlError}</Alert>
          </div>
        )}
        {step === "password" ? (
          <PasswordStep onMfa={() => setStep("mfa")} onDone={finish} next={next} />
        ) : (
          <MfaStep onDone={finish} onRestart={() => setStep("password")} />
        )}
      </Card>
    </div>
  );
}

function PasswordStep({
  onMfa,
  onDone,
  next,
}: {
  onMfa: () => void;
  onDone: (me: Me) => void;
  next: string;
}) {
  const [error, setError] = useState<ApiError | null>(null);
  const [resent, setResent] = useState(false);
  const {
    register,
    handleSubmit,
    getValues,
    formState: { errors, isSubmitting },
  } = useForm<Creds>({ resolver: zodResolver(credsSchema) });

  const onSubmit = async (v: Creds) => {
    setError(null);
    setResent(false);
    try {
      const res = await unwrap(api.POST("/auth/login", { body: v }));
      if (res.status === "mfa_required") onMfa();
      else if (res.user) onDone(res.user);
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, "unknown", "Something went wrong."));
    }
  };

  const resend = async () => {
    await unwrap(api.POST("/auth/resend-verification", { body: { email: getValues("email") } }));
    setResent(true);
  };

  return (
    <form noValidate onSubmit={handleSubmit(onSubmit)} className="flex flex-col gap-4">
      {error && (
        <Alert>
          {error.message}
          {error.code === "email_not_verified" && (
            <div className="mt-2">
              {resent ? (
                <span>We've sent a new link.</span>
              ) : (
                <Button variant="link" onClick={resend}>
                  Resend the confirmation email
                </Button>
              )}
            </div>
          )}
        </Alert>
      )}
      <TextField
        label="Email"
        type="email"
        autoComplete="email"
        required
        error={errors.email?.message}
        {...register("email")}
      />
      <TextField
        label="Password"
        type="password"
        autoComplete="current-password"
        required
        error={errors.password?.message}
        {...register("password")}
      />
      <div className="text-right">
        <Link to="/forgot-password" className="text-green-800 underline">
          Forgot password?
        </Link>
      </div>
      <Button type="submit" loading={isSubmitting}>
        Sign in
      </Button>
      <GoogleButton label="Continue with Google" next={next} />
      <p className="text-center text-slate-700">
        New to CourtBook?{" "}
        <Link to="/signup" className="font-semibold text-green-800 underline">
          Create an account
        </Link>
      </p>
    </form>
  );
}

function MfaStep({ onDone, onRestart }: { onDone: (me: Me) => void; onRestart: () => void }) {
  const [useRecovery, setUseRecovery] = useState(false);
  const [value, setValue] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => inputRef.current?.focus(), [useRecovery]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const body = useRecovery
        ? { recovery_code: value.trim() }
        : { code: value.replace(/\s/g, "") };
      const res = await unwrap(api.POST("/auth/mfa/challenge", { body }));
      if (res.user) onDone(res.user);
    } catch (err) {
      setError(err instanceof ApiError ? err : null);
      setValue("");
    } finally {
      setBusy(false);
    }
  };

  const expired = error?.code === "mfa_expired";
  return (
    <form noValidate onSubmit={submit} className="flex flex-col gap-4">
      <p className="text-slate-700">
        {useRecovery
          ? "Enter one of the recovery codes you saved when you set up two-step verification."
          : "Enter the 6-digit code from your authenticator app."}
      </p>
      {error && (
        <Alert>
          {error.message}
          {expired && (
            <div className="mt-2">
              <Button variant="link" onClick={onRestart}>
                Start again
              </Button>
            </div>
          )}
        </Alert>
      )}
      <TextField
        ref={inputRef}
        label={useRecovery ? "Recovery code" : "Verification code"}
        inputMode={useRecovery ? "text" : "numeric"}
        autoComplete="one-time-code"
        pattern={useRecovery ? undefined : "[0-9]*"}
        maxLength={useRecovery ? 32 : 6}
        required
        value={value}
        onChange={(e) => setValue(e.target.value)}
      />
      <Button type="submit" loading={busy} disabled={!value}>
        Verify
      </Button>
      <Button
        variant="link"
        onClick={() => {
          setUseRecovery(!useRecovery);
          setValue("");
        }}
      >
        {useRecovery ? "Use an authenticator code instead" : "Use a recovery code instead"}
      </Button>
    </form>
  );
}
