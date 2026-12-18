import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate } from "react-router";
import { z } from "zod";

import { api, errorMessage, unwrap, type Me, type Schemas } from "@/api/client";
import { useMe, useSetMe } from "@/auth/useMe";
import { Alert, Button, Card, PageLoading, PageTitle, TextField } from "@/components/ui";
import { applyServerError, PASSWORD_HINT } from "@/lib/forms";

const SPORTS = [
  ["pickleball", "Pickleball"],
  ["badminton", "Badminton"],
  ["tennis", "Tennis"],
  ["squash", "Squash"],
  ["table_tennis", "Table tennis"],
  ["padel", "Padel"],
] as const;
const LEVELS = ["beginner", "intermediate", "advanced", "pro"] as const;

export function AccountPage() {
  const { data: me } = useMe();
  if (!me) return <PageLoading />;
  return (
    <div className="flex flex-col gap-6">
      <PageTitle lead={me.email}>Your account</PageTitle>
      <ProfileCard me={me} />
      <SecurityCard me={me} />
      <PrivacyCard me={me} />
    </div>
  );
}

const profileSchema = z.object({
  full_name: z.string().trim().min(1, "Enter your name.").max(120),
  phone: z
    .string()
    .trim()
    .refine((v) => v === "" || /^\+?[0-9 ()\-.]{7,20}$/.test(v), "Enter a valid phone number."),
  city: z.string().trim().max(120),
  sports: z.array(z.string()),
  skill_level: z.enum([...LEVELS, ""]),
});
type ProfileValues = z.infer<typeof profileSchema>;

function ProfileCard({ me }: { me: Me }) {
  const setMe = useSetMe();
  const [status, setStatus] = useState<{ tone: "success" | "error"; msg: string } | null>(null);
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<ProfileValues>({
    resolver: zodResolver(profileSchema),
    defaultValues: {
      full_name: me.full_name,
      phone: me.profile?.phone ?? "",
      city: me.profile?.city ?? "",
      sports: me.profile?.sports ?? [],
      skill_level: me.profile?.skill_level ?? "",
    },
  });

  const onSubmit = async (v: ProfileValues) => {
    setStatus(null);
    try {
      if (v.full_name !== me.full_name) {
        await unwrap(api.PATCH("/me", { body: { full_name: v.full_name } }));
      }
      const updated = await unwrap(
        api.PUT("/me/profile", {
          body: {
            phone: v.phone || null,
            city: v.city || null,
            sports: v.sports,
            skill_level: (v.skill_level || null) as Schemas["SkillLevel"] | null,
          },
        }),
      );
      setMe(updated);
      setStatus({ tone: "success", msg: "Profile saved." });
    } catch (e) {
      const msg = applyServerError(e, setError, ["full_name", "phone", "city"]);
      if (msg) setStatus({ tone: "error", msg });
    }
  };

  return (
    <Card>
      <h2 className="mb-4 text-xl font-semibold">Profile</h2>
      <form noValidate onSubmit={handleSubmit(onSubmit)} className="grid gap-4 sm:grid-cols-2">
        {status && (
          <div className="sm:col-span-2">
            <Alert tone={status.tone}>{status.msg}</Alert>
          </div>
        )}
        <TextField
          label="Full name"
          autoComplete="name"
          required
          error={errors.full_name?.message}
          {...register("full_name")}
        />
        <TextField
          label="Phone"
          type="tel"
          autoComplete="tel"
          error={errors.phone?.message}
          {...register("phone")}
        />
        <TextField
          label="City"
          autoComplete="address-level2"
          error={errors.city?.message}
          {...register("city")}
        />
        <div className="flex flex-col gap-1">
          <label htmlFor="skill_level" className="font-medium text-slate-900">
            Skill level
          </label>
          <select
            id="skill_level"
            className="min-h-11 rounded-lg border border-slate-400 bg-white px-3 py-2"
            {...register("skill_level")}
          >
            <option value="">Prefer not to say</option>
            {LEVELS.map((l) => (
              <option key={l} value={l}>
                {l[0]?.toUpperCase() + l.slice(1)}
              </option>
            ))}
          </select>
        </div>
        <fieldset className="sm:col-span-2">
          <legend className="font-medium text-slate-900">Sports you play</legend>
          <div className="mt-2 flex flex-wrap gap-3">
            {SPORTS.map(([value, label]) => (
              <label
                key={value}
                className="flex min-h-11 items-center gap-2 rounded-lg px-3 ring-1 ring-slate-300"
              >
                <input
                  type="checkbox"
                  value={value}
                  className="size-5 accent-green-700"
                  {...register("sports")}
                />
                {label}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="sm:col-span-2">
          <Button type="submit" loading={isSubmitting}>
            Save profile
          </Button>
        </div>
      </form>
    </Card>
  );
}

const pwSchema = z.object({
  current_password: z.string().min(1, "Enter your current password."),
  new_password: z.string().min(10, "Use at least 10 characters.").max(128),
});

function SecurityCard({ me }: { me: Me }) {
  const [status, setStatus] = useState<{ tone: "success" | "error"; msg: string } | null>(null);
  const {
    register,
    handleSubmit,
    reset,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<z.infer<typeof pwSchema>>({ resolver: zodResolver(pwSchema) });

  const onSubmit = async (v: z.infer<typeof pwSchema>) => {
    setStatus(null);
    try {
      const res = await unwrap(api.POST("/auth/change-password", { body: v }));
      reset();
      setStatus({ tone: "success", msg: res.message });
    } catch (e) {
      const msg = applyServerError(e, setError, ["current_password", "new_password"]);
      if (msg) setStatus({ tone: "error", msg });
    }
  };

  return (
    <Card>
      <h2 className="mb-4 text-xl font-semibold">Security</h2>
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-slate-50 p-4">
        <div>
          <p className="font-medium">Two-step verification</p>
          <p className="text-slate-700">
            {me.mfa_enabled
              ? "On: you'll enter a code from your authenticator app when signing in."
              : "Off."}
            {me.mfa_enrollment_required && " Required for your role."}
          </p>
        </div>
        <Link
          to="/account/two-step"
          className="inline-flex min-h-11 items-center rounded-lg px-4 font-semibold text-green-900 ring-1 ring-slate-300 hover:bg-white"
        >
          {me.mfa_enabled ? "Manage" : "Set up"}
        </Link>
      </div>
      {me.has_password ? (
        <form noValidate onSubmit={handleSubmit(onSubmit)} className="flex max-w-md flex-col gap-4">
          <h3 className="font-semibold">Change password</h3>
          {status && <Alert tone={status.tone}>{status.msg}</Alert>}
          <TextField
            label="Current password"
            type="password"
            autoComplete="current-password"
            required
            error={errors.current_password?.message}
            {...register("current_password")}
          />
          <TextField
            label="New password"
            type="password"
            autoComplete="new-password"
            required
            hint={PASSWORD_HINT}
            error={errors.new_password?.message}
            {...register("new_password")}
          />
          <div>
            <Button type="submit" loading={isSubmitting}>
              Change password
            </Button>
          </div>
        </form>
      ) : (
        <p className="text-slate-700">
          You sign in with Google. To add a password, use{" "}
          <Link to="/forgot-password" className="text-green-800 underline">
            reset password
          </Link>
          .
        </p>
      )}
    </Card>
  );
}

function PrivacyCard({ me }: { me: Me }) {
  const navigate = useNavigate();
  const setMe = useSetMe();
  const [confirm, setConfirm] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const deleteAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await unwrap(
        api.DELETE("/me", { body: { confirm, password: me.has_password ? password : null } }),
      );
      setMe(null);
      navigate("/", { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <h2 className="mb-4 text-xl font-semibold">Your data</h2>
      <p className="mb-3 text-slate-700">Download a copy of everything we hold about you.</p>
      <a
        href="/api/v1/me/export"
        download
        className="inline-flex min-h-11 items-center rounded-lg px-4 font-semibold text-green-900 ring-1 ring-slate-300 hover:bg-slate-50"
      >
        Download my data
      </a>

      <form
        onSubmit={deleteAccount}
        className="mt-8 flex max-w-md flex-col gap-4 border-t border-slate-200 pt-6"
      >
        <h3 className="font-semibold text-red-800">Delete account</h3>
        <p className="text-slate-700">
          This removes your personal details and signs you out everywhere. It can't be undone.
          Records we must keep by law (like payments) are kept without your contact details.
        </p>
        {error && <Alert>{error}</Alert>}
        {me.has_password && (
          <TextField
            label="Password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        )}
        <TextField
          label='Type "DELETE" to confirm'
          required
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
          autoComplete="off"
        />
        <div>
          <Button type="submit" variant="danger" loading={busy} disabled={confirm !== "DELETE"}>
            Delete my account
          </Button>
        </div>
      </form>
    </Card>
  );
}
