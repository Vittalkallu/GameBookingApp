import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, errorMessage, unwrap, type Schemas } from "@/api/client";
import { useMe } from "@/auth/useMe";
import { Alert, Button, Card, PageLoading, SelectField, TextField } from "@/components/ui";

import { useFacility } from "./hooks";

export function TeamPage() {
  const { facility, canEdit } = useFacility();
  const { data: me } = useMe();
  const qc = useQueryClient();
  const key = ["facility", facility.id, "team"];
  const team = useQuery({
    queryKey: key,
    queryFn: () =>
      unwrap(
        api.GET("/facilities/{facility_id}/team", {
          params: { path: { facility_id: facility.id } },
        }),
      ),
  });
  const invalidate = () => qc.invalidateQueries({ queryKey: key });

  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Schemas["FacilityRole"]>("staff");
  const [sent, setSent] = useState<string | null>(null);
  const invite = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/facilities/{facility_id}/invites", {
          params: { path: { facility_id: facility.id } },
          body: { email, role },
        }),
      ),
    onSuccess: (inv) => {
      setSent(inv.email);
      setEmail("");
      void invalidate();
    },
  });
  const revoke = useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.DELETE("/facilities/{facility_id}/invites/{invite_id}", {
          params: { path: { facility_id: facility.id, invite_id: id } },
        }),
      ),
    onSuccess: () => void invalidate(),
  });
  const removeMember = useMutation({
    mutationFn: (userId: string) =>
      unwrap(
        api.DELETE("/facilities/{facility_id}/members/{user_id}", {
          params: { path: { facility_id: facility.id, user_id: userId } },
        }),
      ),
    onSuccess: () => void invalidate(),
  });

  const onInvite = (e: FormEvent) => {
    e.preventDefault();
    setSent(null);
    invite.mutate();
  };
  const err = revoke.error ?? removeMember.error;

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <h2 className="mb-4 text-xl font-semibold">Team</h2>
        {team.isPending ? (
          <PageLoading />
        ) : team.isError ? (
          <Alert>{errorMessage(team.error)}</Alert>
        ) : (
          <>
            <ul className="flex flex-col gap-2" aria-label="Team members">
              {team.data.members.map((m) => (
                <li
                  key={m.user_id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg px-3 py-2 ring-1 ring-slate-200"
                >
                  <span>
                    <span className="font-medium">{m.full_name}</span>
                    {m.user_id === me?.id && " (you)"} · {m.email} ·{" "}
                    {m.role === "manager" ? "Manager" : "Staff"}
                  </span>
                  <Button
                    variant="secondary"
                    loading={removeMember.isPending && removeMember.variables === m.user_id}
                    onClick={() => {
                      if (window.confirm(`Remove ${m.full_name} from ${facility.name}?`))
                        removeMember.mutate(m.user_id);
                    }}
                  >
                    Remove<span className="sr-only"> {m.full_name}</span>
                  </Button>
                </li>
              ))}
            </ul>
            {team.data.invites.length > 0 && (
              <>
                <h3 className="mt-6 mb-2 font-semibold">Pending invites</h3>
                <ul className="flex flex-col gap-2" aria-label="Pending invites">
                  {team.data.invites.map((i) => (
                    <li
                      key={i.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg px-3 py-2 ring-1 ring-slate-200"
                    >
                      <span>
                        {i.email} · {i.role === "manager" ? "Manager" : "Staff"} ·{" "}
                        {i.expired ? (
                          <span className="font-medium text-red-800">Expired</span>
                        ) : (
                          `expires ${new Date(i.expires_at).toLocaleDateString()}`
                        )}
                      </span>
                      <Button variant="secondary" onClick={() => revoke.mutate(i.id)}>
                        Cancel invite<span className="sr-only"> for {i.email}</span>
                      </Button>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </>
        )}
        {err && (
          <div className="mt-3">
            <Alert>{errorMessage(err)}</Alert>
          </div>
        )}
      </Card>

      {canEdit && (
        <Card>
          <h2 className="mb-1 text-xl font-semibold">Invite someone</h2>
          <p className="mb-4 text-slate-700">
            Staff can view the schedule and check players in. Managers can change everything,
            including pricing, and must use two-step verification.
          </p>
          <form onSubmit={onInvite} className="grid gap-3 sm:grid-cols-3 sm:items-end">
            <TextField
              label="Email"
              type="email"
              required
              autoComplete="off"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
            <SelectField
              label="Role"
              value={role}
              onChange={(e) => setRole(e.target.value as Schemas["FacilityRole"])}
            >
              <option value="staff">Staff</option>
              <option value="manager">Manager</option>
            </SelectField>
            <Button type="submit" loading={invite.isPending} disabled={!email.includes("@")}>
              Send invite
            </Button>
          </form>
          {invite.error && (
            <div className="mt-3">
              <Alert>{errorMessage(invite.error)}</Alert>
            </div>
          )}
          {sent && (
            <div className="mt-3">
              <Alert tone="success">Invite sent to {sent}. It&apos;s valid for 7 days.</Alert>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
