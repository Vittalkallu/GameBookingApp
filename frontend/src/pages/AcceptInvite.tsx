import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router";

import { api, errorMessage, unwrap } from "@/api/client";
import { ME_KEY, useMe } from "@/auth/useMe";
import { Alert, Button, Card, PageTitle } from "@/components/ui";

export function AcceptInvitePage() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const { data: me } = useMe();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const accept = useMutation({
    mutationFn: () => unwrap(api.POST("/facility-invites/accept", { body: { token } })),
    onSuccess: async (res) => {
      await qc.invalidateQueries({ queryKey: ME_KEY });
      navigate(`/manage/${res.facility_id}`);
    },
  });

  return (
    <div className="mx-auto flex max-w-lg flex-col gap-4">
      <PageTitle>Join a facility team</PageTitle>
      {!token ? (
        <Alert>This invite link is incomplete. Open the link from your email again.</Alert>
      ) : (
        <Card>
          <p className="text-slate-800">
            You&apos;re signed in as <strong>{me?.email}</strong>. The invite must have been sent to
            this address.
          </p>
          {accept.error && (
            <div className="mt-4">
              <Alert>{errorMessage(accept.error)}</Alert>
            </div>
          )}
          <div className="mt-4 flex flex-wrap gap-3">
            <Button loading={accept.isPending} onClick={() => accept.mutate()}>
              Accept invite
            </Button>
            <Link
              to="/"
              className="inline-flex min-h-11 items-center px-2 font-semibold text-green-800 underline"
            >
              Not now
            </Link>
          </div>
        </Card>
      )}
    </div>
  );
}
