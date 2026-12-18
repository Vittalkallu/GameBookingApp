import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { api, errorMessage, unwrap } from "@/api/client";
import { useMe, useSetMe } from "@/auth/useMe";
import { Alert, Button, Card, PageLoading, PageTitle, TextField } from "@/components/ui";

export function TwoStepPage() {
  const { data: me } = useMe();
  const [codes, setCodes] = useState<string[] | null>(null);
  if (!me) return <PageLoading />;
  return (
    <div className="mx-auto flex max-w-xl flex-col gap-6">
      <PageTitle lead="Protect your account with a code from an authenticator app (such as Aegis, 2FAS, Google Authenticator or 1Password).">
        Two-step verification
      </PageTitle>
      {codes ? (
        <RecoveryCodes codes={codes} />
      ) : me.mfa_enabled ? (
        <ManageMfa onNewCodes={setCodes} hasPassword={me.has_password} />
      ) : (
        <EnrolMfa onEnabled={setCodes} />
      )}
      <Link to="/account" className="text-green-800 underline">
        Back to account
      </Link>
    </div>
  );
}

function EnrolMfa({ onEnabled }: { onEnabled: (codes: string[]) => void }) {
  const setMe = useSetMe();
  const [code, setCode] = useState("");
  const setup = useMutation({ mutationFn: () => unwrap(api.POST("/auth/mfa/setup")) });
  const enable = useMutation({
    mutationFn: () => unwrap(api.POST("/auth/mfa/enable", { body: { code } })),
    onSuccess: (res) => {
      setMe(res.user);
      onEnabled(res.recovery_codes);
    },
  });

  if (!setup.data) {
    return (
      <Card>
        {setup.isError && <Alert>{errorMessage(setup.error)}</Alert>}
        <Button loading={setup.isPending} onClick={() => setup.mutate()}>
          Start setup
        </Button>
      </Card>
    );
  }

  return (
    <Card>
      <ol className="flex list-decimal flex-col gap-4 pl-5">
        <li>
          Scan this QR code with your authenticator app.
          <img
            src={setup.data.qr_svg}
            alt="QR code for your authenticator app"
            className="mt-3 size-48 rounded-lg bg-white ring-1 ring-slate-200"
          />
          <p className="mt-2 text-sm text-slate-700">
            Can't scan? Enter this key instead:{" "}
            <code className="rounded bg-slate-100 px-1 font-mono break-all">
              {setup.data.secret}
            </code>
          </p>
        </li>
        <li>
          <form
            className="flex flex-col gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              enable.mutate();
            }}
          >
            {enable.isError && <Alert>{errorMessage(enable.error)}</Alert>}
            <TextField
              label="Enter the 6-digit code from the app"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              required
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
            />
            <div>
              <Button type="submit" loading={enable.isPending} disabled={code.length !== 6}>
                Turn on
              </Button>
            </div>
          </form>
        </li>
      </ol>
    </Card>
  );
}

function RecoveryCodes({ codes }: { codes: string[] }) {
  const text = codes.join("\n");
  const download = () => {
    const url = URL.createObjectURL(new Blob([text + "\n"], { type: "text/plain" }));
    const a = Object.assign(document.createElement("a"), {
      href: url,
      download: "courtbook-recovery-codes.txt",
    });
    a.click();
    URL.revokeObjectURL(url);
  };
  return (
    <Card>
      <Alert tone="success" title="Two-step verification is on" />
      <h2 className="mt-5 text-lg font-semibold">Save your recovery codes</h2>
      <p className="text-slate-700">
        Each code works once if you lose your phone. This is the only time they're shown.
      </p>
      <ul className="mt-3 grid grid-cols-2 gap-2 font-mono" aria-label="Recovery codes">
        {codes.map((c) => (
          <li key={c} className="rounded bg-slate-100 px-2 py-1">
            {c}
          </li>
        ))}
      </ul>
      <div className="mt-4 flex flex-wrap gap-3">
        <Button variant="secondary" onClick={download}>
          Download
        </Button>
        <Button variant="secondary" onClick={() => void navigator.clipboard.writeText(text)}>
          Copy
        </Button>
      </div>
    </Card>
  );
}

function ManageMfa({
  onNewCodes,
  hasPassword,
}: {
  onNewCodes: (c: string[]) => void;
  hasPassword: boolean;
}) {
  const setMe = useSetMe();
  const [regenCode, setRegenCode] = useState("");
  const [password, setPassword] = useState("");
  const [disableCode, setDisableCode] = useState("");
  const regen = useMutation({
    mutationFn: () => unwrap(api.POST("/auth/mfa/recovery-codes", { body: { code: regenCode } })),
    onSuccess: (r) => onNewCodes(r.recovery_codes),
  });
  const disable = useMutation({
    mutationFn: () =>
      unwrap(api.POST("/auth/mfa/disable", { body: { password, code: disableCode } })),
    onSuccess: (me) => setMe(me),
  });

  return (
    <>
      <Card>
        <h2 className="mb-3 text-lg font-semibold">New recovery codes</h2>
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            regen.mutate();
          }}
        >
          {regen.isError && <Alert>{errorMessage(regen.error)}</Alert>}
          <TextField
            label="Authenticator code"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={6}
            required
            value={regenCode}
            onChange={(e) => setRegenCode(e.target.value.replace(/\D/g, ""))}
          />
          <div>
            <Button
              type="submit"
              variant="secondary"
              loading={regen.isPending}
              disabled={regenCode.length !== 6}
            >
              Generate new codes
            </Button>
          </div>
        </form>
      </Card>
      {hasPassword && (
        <Card>
          <h2 className="mb-3 text-lg font-semibold">Turn off</h2>
          <form
            className="flex flex-col gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              disable.mutate();
            }}
          >
            {disable.isError && <Alert>{errorMessage(disable.error)}</Alert>}
            <TextField
              label="Password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            <TextField
              label="Authenticator code"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              required
              value={disableCode}
              onChange={(e) => setDisableCode(e.target.value.replace(/\D/g, ""))}
            />
            <div>
              <Button
                type="submit"
                variant="danger"
                loading={disable.isPending}
                disabled={!password || disableCode.length !== 6}
              >
                Turn off two-step verification
              </Button>
            </div>
          </form>
        </Card>
      )}
    </>
  );
}
