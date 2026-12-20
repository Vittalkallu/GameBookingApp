import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useSearchParams } from "react-router";
import { z } from "zod";

import { api, errorMessage, unwrap } from "@/api/client";
import { Alert, Button, Card, PageLoading, PageTitle, TextField } from "@/components/ui";
import { applyServerError, PASSWORD_HINT } from "@/lib/forms";

export function CheckEmailPage() {
  const [params] = useSearchParams();
  const email = params.get("email") ?? "";
  const resend = useMutation({
    mutationFn: () => unwrap(api.POST("/auth/resend-verification", { body: { email } })),
  });
  return (
    <div className="mx-auto max-w-md">
      <PageTitle>Check your email</PageTitle>
      <Card>
        <div className="flex flex-col gap-4">
          <p className="text-slate-800">
            We sent a confirmation link to <strong>{email || "your inbox"}</strong>. Open it to
            finish creating your account. The link expires in 48 hours.
          </p>
          {resend.isSuccess && <Alert tone="success">We've sent another link.</Alert>}
          {resend.isError && <Alert>{errorMessage(resend.error)}</Alert>}
          {email && (
            <Button variant="secondary" loading={resend.isPending} onClick={() => resend.mutate()}>
              Resend email
            </Button>
          )}
          <Link to="/login" className="text-center text-green-800 underline">
            Back to sign in
          </Link>
        </div>
      </Card>
    </div>
  );
}

export function VerifyEmailPage() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const verify = useMutation({
    mutationFn: () => unwrap(api.POST("/auth/verify-email", { body: { token } })),
  });
  const started = useRef(false);
  const { mutate } = verify;

  useEffect(() => {
    // Run once, even under React StrictMode's double effects (tokens are single-use).
    if (started.current || !token) return;
    started.current = true;
    mutate();
  }, [token, mutate]);

  return (
    <div className="mx-auto max-w-md">
      <PageTitle>Confirm your email</PageTitle>
      <Card>
        {!token && (
          <Alert>This link is missing its token. Open the link from your email again.</Alert>
        )}
        {verify.isPending && <PageLoading />}
        {verify.isError && (
          <div className="flex flex-col gap-4">
            <Alert>{errorMessage(verify.error)}</Alert>
            <p>
              You can request a new link from the{" "}
              <Link to="/login" className="text-green-800 underline">
                sign-in page
              </Link>
              .
            </p>
          </div>
        )}
        {verify.isSuccess && (
          <div className="flex flex-col gap-4">
            <Alert tone="success" title="Email confirmed">
              Your account is ready.
            </Alert>
            <Link
              to="/login"
              className="inline-flex min-h-11 items-center justify-center rounded-lg bg-green-700 px-4 py-2 font-semibold text-white hover:bg-green-800"
            >
              Sign in
            </Link>
          </div>
        )}
      </Card>
    </div>
  );
}

const forgotSchema = z.object({ email: z.email("Enter a valid email address.") });

export function ForgotPasswordPage() {
  const [sent, setSent] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<z.infer<typeof forgotSchema>>({ resolver: zodResolver(forgotSchema) });

  const onSubmit = async (v: z.infer<typeof forgotSchema>) => {
    setFormError(null);
    try {
      await unwrap(api.POST("/auth/forgot-password", { body: v }));
      setSent(true);
    } catch (e) {
      setFormError(errorMessage(e));
    }
  };

  return (
    <div className="mx-auto max-w-md">
      <PageTitle lead="We'll email you a link to choose a new password.">
        Reset your password
      </PageTitle>
      <Card>
        {sent ? (
          <Alert tone="success" title="Check your email">
            If an account exists for that address, a reset link is on its way. It expires in 60
            minutes.
          </Alert>
        ) : (
          <form noValidate onSubmit={handleSubmit(onSubmit)} className="flex flex-col gap-4">
            {formError && <Alert>{formError}</Alert>}
            <TextField
              label="Email"
              type="email"
              autoComplete="email"
              required
              error={errors.email?.message}
              {...register("email")}
            />
            <Button type="submit" loading={isSubmitting}>
              Send reset link
            </Button>
          </form>
        )}
        <p className="mt-4 text-center">
          <Link to="/login" className="text-green-800 underline">
            Back to sign in
          </Link>
        </p>
      </Card>
    </div>
  );
}

const resetSchema = z
  .object({
    new_password: z.string().min(10, "Use at least 10 characters.").max(128),
    confirm: z.string(),
  })
  .refine((v) => v.new_password === v.confirm, {
    path: ["confirm"],
    message: "Passwords don't match.",
  });

export function ResetPasswordPage() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const [done, setDone] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<z.infer<typeof resetSchema>>({ resolver: zodResolver(resetSchema) });

  const onSubmit = async (v: z.infer<typeof resetSchema>) => {
    setFormError(null);
    try {
      await unwrap(
        api.POST("/auth/reset-password", { body: { token, new_password: v.new_password } }),
      );
      setDone(true);
    } catch (e) {
      setFormError(applyServerError(e, setError, ["new_password"]));
    }
  };

  return (
    <div className="mx-auto max-w-md">
      <PageTitle>Choose a new password</PageTitle>
      <Card>
        {done ? (
          <div className="flex flex-col gap-4">
            <Alert tone="success" title="Password updated">
              You've been signed out everywhere. Sign in with your new password.
            </Alert>
            <Link to="/login" className="text-center font-semibold text-green-800 underline">
              Sign in
            </Link>
          </div>
        ) : (
          <form noValidate onSubmit={handleSubmit(onSubmit)} className="flex flex-col gap-4">
            {!token && (
              <Alert>This link is missing its token. Open the link from your email again.</Alert>
            )}
            {formError && <Alert>{formError}</Alert>}
            <TextField
              label="New password"
              type="password"
              autoComplete="new-password"
              required
              hint={PASSWORD_HINT}
              error={errors.new_password?.message}
              {...register("new_password")}
            />
            <TextField
              label="Confirm new password"
              type="password"
              autoComplete="new-password"
              required
              error={errors.confirm?.message}
              {...register("confirm")}
            />
            <Button type="submit" loading={isSubmitting} disabled={!token}>
              Update password
            </Button>
          </form>
        )}
      </Card>
    </div>
  );
}
