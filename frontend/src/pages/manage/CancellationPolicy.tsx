import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, errorMessage, unwrap } from "@/api/client";
import { Alert, Button, Card, PageLoading, TextField } from "@/components/ui";
import { policyLines, type PolicyTier } from "@/lib/booking";

import { useFacility } from "./hooks";

interface TierDraft {
  hours: string;
  percent: string;
}

/** Validate and convert the editor rows. Returns an error message or the tiers. */
export function tiersFrom(rows: TierDraft[]): PolicyTier[] | string {
  const tiers: PolicyTier[] = [];
  for (const r of rows) {
    const hours = Number(r.hours);
    const percent = Number(r.percent);
    if (!/^\d+$/.test(r.hours.trim()) || hours > 720) return "Notice must be 0 to 720 hours.";
    if (!/^\d+$/.test(r.percent.trim()) || percent > 100) return "Refunds must be 0 to 100%.";
    tiers.push({ min_hours_before: hours, refund_percent: percent });
  }
  tiers.sort((a, b) => b.min_hours_before - a.min_hours_before);
  for (const [i, t] of tiers.entries()) {
    const prev = tiers[i - 1];
    if (prev && prev.min_hours_before === t.min_hours_before)
      return "Each tier needs a different notice period.";
    if (prev && t.refund_percent > prev.refund_percent)
      return "Cancelling later can't earn a bigger refund than cancelling earlier.";
  }
  return tiers;
}

export function CancellationPolicyCard() {
  const { facility, canEdit } = useFacility();
  const qc = useQueryClient();
  const key = ["facility", facility.id, "cancellation-policy"];
  const path = { params: { path: { facility_id: facility.id } } };
  const policy = useQuery({
    queryKey: key,
    queryFn: () => unwrap(api.GET("/facilities/{facility_id}/cancellation-policy", path)),
  });
  const [rows, setRows] = useState<TierDraft[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const save = useMutation({
    mutationFn: (tiers: PolicyTier[]) =>
      unwrap(
        api.PUT("/facilities/{facility_id}/cancellation-policy", { ...path, body: { tiers } }),
      ),
    onSuccess: (data) => {
      qc.setQueryData(key, data);
      setRows(null);
      setSaved(true);
    },
  });

  if (policy.isPending) return <PageLoading />;
  if (policy.isError) return <Alert>{errorMessage(policy.error)}</Alert>;
  const current = policy.data.tiers;
  const draft =
    rows ??
    current.map((t) => ({ hours: String(t.min_hours_before), percent: String(t.refund_percent) }));
  const preview = tiersFrom(draft);

  const edit = (fn: (r: TierDraft[]) => TierDraft[]) => {
    setSaved(false);
    setProblem(null);
    setRows(fn(draft));
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (typeof preview === "string") return setProblem(preview);
    save.mutate(preview);
  };

  return (
    <Card>
      <h2 className="text-xl font-semibold">Cancellations and refunds</h2>
      <p className="mt-1 text-slate-700">
        What players get back when they cancel. Players see this before they book; each booking
        keeps the policy it was made under. If you cancel a booking, the player always gets a full
        refund.
      </p>
      <form onSubmit={submit} className="mt-4 flex flex-col gap-3">
        <fieldset disabled={!canEdit} className="flex flex-col gap-3">
          <legend className="sr-only">Refund tiers</legend>
          {draft.length === 0 && <p className="text-slate-700">No refunds for cancellations.</p>}
          {draft.map((row, i) => (
            <div key={i} className="flex flex-wrap items-end gap-2">
              <TextField
                label={`Tier ${i + 1}: at least (hours before)`}
                inputMode="numeric"
                value={row.hours}
                onChange={(e) =>
                  edit((r) => r.map((x, j) => (j === i ? { ...x, hours: e.target.value } : x)))
                }
              />
              <TextField
                label={`Tier ${i + 1}: refund (%)`}
                inputMode="numeric"
                value={row.percent}
                onChange={(e) =>
                  edit((r) => r.map((x, j) => (j === i ? { ...x, percent: e.target.value } : x)))
                }
              />
              {canEdit && (
                <Button
                  variant="secondary"
                  onClick={() => edit((r) => r.filter((_, j) => j !== i))}
                >
                  Remove<span className="sr-only"> tier {i + 1}</span>
                </Button>
              )}
            </div>
          ))}
        </fieldset>
        {typeof preview !== "string" && (
          <div className="rounded-xl bg-slate-50 p-4">
            <p className="font-medium">Players will see:</p>
            <ul className="mt-1 list-disc pl-5">
              {policyLines(preview).map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </div>
        )}
        {problem && <Alert>{problem}</Alert>}
        {save.isError && <Alert>{errorMessage(save.error)}</Alert>}
        {saved && <Alert tone="success">Cancellation policy saved.</Alert>}
        {canEdit && (
          <div className="flex flex-wrap gap-2">
            {draft.length < 5 && (
              <Button
                variant="secondary"
                onClick={() => edit((r) => [...r, { hours: "0", percent: "0" }])}
              >
                Add tier
              </Button>
            )}
            <Button type="submit" loading={save.isPending} disabled={rows === null}>
              Save policy
            </Button>
          </div>
        )}
      </form>
    </Card>
  );
}
