import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate } from "react-router";
import { z } from "zod";

import { api, unwrap } from "@/api/client";
import { GoogleButton } from "@/components/GoogleButton";
import { Alert, Button, Card, PageLoading, PageTitle, TextField } from "@/components/ui";
import { applyServerError, PASSWORD_HINT } from "@/lib/forms";

export function isAdult(dob: string, today = new Date()): boolean {
  const [y, m, d] = dob.split("-").map(Number);
  if (!y || !m || !d) return false;
  const age =
    today.getFullYear() -
    y -
    (today.getMonth() + 1 < m || (today.getMonth() + 1 === m && today.getDate() < d) ? 1 : 0);
  return age >= 18;
}

const schema = z.object({
  full_name: z.string().trim().min(1, "Enter your name.").max(120),
  email: z.email("Enter a valid email address."),
  password: z.string().min(10, "Use at least 10 characters.").max(128),
  date_of_birth: z
    .string()
    .min(1, "Enter your date of birth.")
    .refine((v) => isAdult(v), "You must be at least 18 years old to use CourtBook."),
  accept: z.literal(true, { error: "You must accept the Terms and Privacy Policy." }),
});
type FormValues = z.infer<typeof schema>;

export function SignupPage() {
  const navigate = useNavigate();
  const [formError, setFormError] = useState<string | null>(null);
  const legal = useQuery({ queryKey: ["legal"], queryFn: () => unwrap(api.GET("/legal")) });
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({ resolver: zodResolver(schema) });

  if (legal.isPending) return <PageLoading />;
  if (legal.isError)
    return <Alert title="We couldn't load the sign-up form.">Please refresh.</Alert>;
  const version = (kind: string) => legal.data.find((d) => d.kind === kind)?.version ?? "";

  const onSubmit = async (v: FormValues) => {
    setFormError(null);
    try {
      await unwrap(
        api.POST("/auth/signup", {
          body: {
            full_name: v.full_name,
            email: v.email,
            password: v.password,
            date_of_birth: v.date_of_birth,
            accept_terms_version: version("terms"),
            accept_privacy_version: version("privacy"),
          },
        }),
      );
      navigate(`/check-email?email=${encodeURIComponent(v.email)}`);
    } catch (e) {
      setFormError(
        applyServerError(e, setError, ["full_name", "email", "password", "date_of_birth"]),
      );
      if (e instanceof Error && "code" in e && e.code === "legal_version_outdated") {
        await legal.refetch();
      }
    }
  };

  return (
    <div className="mx-auto max-w-md">
      <PageTitle lead="Book courts in seconds. You must be 18 or older.">
        Create your account
      </PageTitle>
      <Card>
        <form noValidate onSubmit={handleSubmit(onSubmit)} className="flex flex-col gap-4">
          {formError && <Alert>{formError}</Alert>}
          <TextField
            label="Full name"
            autoComplete="name"
            required
            error={errors.full_name?.message}
            {...register("full_name")}
          />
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
            autoComplete="new-password"
            required
            hint={PASSWORD_HINT}
            error={errors.password?.message}
            {...register("password")}
          />
          <TextField
            label="Date of birth"
            type="date"
            autoComplete="bday"
            required
            error={errors.date_of_birth?.message}
            {...register("date_of_birth")}
          />
          <div>
            <div className="flex items-start gap-3">
              <input
                id="accept"
                type="checkbox"
                className="mt-1 size-5 accent-green-700"
                aria-invalid={errors.accept ? true : undefined}
                aria-describedby={errors.accept ? "accept-error" : undefined}
                {...register("accept")}
              />
              <label htmlFor="accept" className="text-slate-800">
                I agree to the{" "}
                <Link
                  to="/legal/terms"
                  target="_blank"
                  className="font-medium text-green-800 underline"
                >
                  Terms of Service
                </Link>{" "}
                and{" "}
                <Link
                  to="/legal/privacy"
                  target="_blank"
                  className="font-medium text-green-800 underline"
                >
                  Privacy Policy
                </Link>
                .
              </label>
            </div>
            {errors.accept && (
              <p id="accept-error" className="mt-1 text-sm font-medium text-red-700">
                {errors.accept.message}
              </p>
            )}
          </div>
          <Button type="submit" loading={isSubmitting}>
            Create account
          </Button>
          <GoogleButton label="Sign up with Google" />
          <p className="text-center text-slate-700">
            Already have an account?{" "}
            <Link to="/login" className="font-semibold text-green-800 underline">
              Sign in
            </Link>
          </p>
        </form>
      </Card>
    </div>
  );
}
