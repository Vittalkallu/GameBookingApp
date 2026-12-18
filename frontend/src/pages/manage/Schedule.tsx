import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, errorMessage, unwrap, type Schemas } from "@/api/client";
import {
  Alert,
  Button,
  Card,
  EmptyState,
  PageLoading,
  SelectField,
  TextField,
} from "@/components/ui";
import { WEEKDAYS } from "@/lib/catalog";
import { formatDate, formatLocalDateTime } from "@/lib/format";

import { useCourts, useFacility, useRefreshFacility } from "./hooks";

type Interval = { open: string; close: string };

export function SchedulePage() {
  return (
    <div className="flex flex-col gap-6">
      <HoursCard />
      <ClosuresCard />
      <BlocksCard />
    </div>
  );
}

// ------------------------------------------------------------------ weekly hours

/** <input type="time"> can't show 24:00, so midnight closing is entered as 00:00. */
const toInput = (t: string) => (t === "24:00" ? "00:00" : t);
const fromInput = (t: string, isClose: boolean) => (isClose && t === "00:00" ? "24:00" : t);
const minutes = (t: string) => {
  const [h = 0, m = 0] = t.split(":").map(Number);
  return h * 60 + m;
};

export function hoursProblem(intervals: Interval[]): string | null {
  const sorted = [...intervals].sort((a, b) => minutes(a.open) - minutes(b.open));
  for (const iv of sorted) {
    if (!iv.open || !iv.close) return "Enter both times.";
    if (minutes(iv.open) % 15 || minutes(iv.close) % 15)
      return "Use quarter hours (:00, :15, :30, :45).";
    if (minutes(iv.open) >= minutes(iv.close)) return "Opening time must be before closing time.";
  }
  for (const [i, iv] of sorted.entries()) {
    const prev = sorted[i - 1];
    if (prev && minutes(iv.open) < minutes(prev.close)) return "Times on the same day overlap.";
  }
  return null;
}

function HoursCard() {
  const { facility, canEdit } = useFacility();
  const refresh = useRefreshFacility(facility.id);
  const path = { params: { path: { facility_id: facility.id } } };
  const hours = useQuery({
    queryKey: ["facility", facility.id, "hours"],
    queryFn: () => unwrap(api.GET("/facilities/{facility_id}/hours", path)),
  });
  const [draft, setDraft] = useState<Interval[][] | null>(null);
  const [saved, setSaved] = useState(false);
  const days = draft ?? hours.data?.days.map((d) => d.intervals ?? []) ?? null;
  const problems = days?.map(hoursProblem) ?? [];

  const save = useMutation({
    mutationFn: (value: Interval[][]) =>
      unwrap(
        api.PUT("/facilities/{facility_id}/hours", {
          ...path,
          body: { days: value.map((intervals, weekday) => ({ weekday, intervals })) },
        }),
      ),
    onSuccess: () => {
      setDraft(null);
      setSaved(true);
      void refresh();
    },
  });

  const update = (day: number, fn: (ivs: Interval[]) => Interval[]) => {
    if (!days) return;
    setSaved(false);
    setDraft(days.map((ivs, i) => (i === day ? fn(ivs) : ivs)));
  };

  return (
    <Card>
      <h2 className="text-xl font-semibold">Weekly opening hours</h2>
      <p className="mt-1 mb-4 text-slate-700">
        In {facility.timezone}. Use 00:00 as a closing time for midnight. Add a second time range
        for a midday break.
      </p>
      {hours.isPending ? (
        <PageLoading />
      ) : hours.isError || !days ? (
        <Alert>{errorMessage(hours.error)}</Alert>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (problems.every((p) => p === null)) save.mutate(days);
          }}
        >
          <fieldset disabled={!canEdit} className="flex flex-col divide-y divide-slate-200">
            <legend className="sr-only">Opening hours by day</legend>
            {days.map((intervals, day) => (
              <div
                key={WEEKDAYS[day]}
                className="flex flex-col gap-2 py-3 sm:flex-row sm:items-start"
              >
                <p className="w-32 pt-2 font-medium">{WEEKDAYS[day]}</p>
                <div className="flex flex-1 flex-col gap-2">
                  {intervals.length === 0 && <p className="pt-2 text-slate-600">Closed</p>}
                  {intervals.map((iv, i) => (
                    <div key={i} className="flex flex-wrap items-end gap-2">
                      <TextField
                        label={`${WEEKDAYS[day]} opens`}
                        type="time"
                        step={900}
                        value={iv.open}
                        onChange={(e) =>
                          update(day, (ivs) =>
                            ivs.map((x, j) => (j === i ? { ...x, open: e.target.value } : x)),
                          )
                        }
                      />
                      <TextField
                        label={`${WEEKDAYS[day]} closes`}
                        type="time"
                        step={900}
                        value={toInput(iv.close)}
                        onChange={(e) =>
                          update(day, (ivs) =>
                            ivs.map((x, j) =>
                              j === i ? { ...x, close: fromInput(e.target.value, true) } : x,
                            ),
                          )
                        }
                      />
                      {canEdit && (
                        <Button
                          variant="secondary"
                          onClick={() => update(day, (ivs) => ivs.filter((_, j) => j !== i))}
                        >
                          Remove
                          <span className="sr-only">
                            {" "}
                            {WEEKDAYS[day]} time range {i + 1}
                          </span>
                        </Button>
                      )}
                    </div>
                  ))}
                  {problems[day] && (
                    <p className="text-sm font-medium text-red-700" role="alert">
                      {WEEKDAYS[day]}: {problems[day]}
                    </p>
                  )}
                  {canEdit && intervals.length < 6 && (
                    <div>
                      <Button
                        variant="link"
                        className="min-h-11"
                        onClick={() =>
                          update(day, (ivs) => [
                            ...ivs,
                            ivs.length
                              ? { open: "18:00", close: "22:00" }
                              : { open: "08:00", close: "22:00" },
                          ])
                        }
                      >
                        Add hours<span className="sr-only"> for {WEEKDAYS[day]}</span>
                      </Button>
                    </div>
                  )}
                </div>
              </div>
            ))}
          </fieldset>
          {save.error && (
            <div className="mt-3">
              <Alert>{errorMessage(save.error)}</Alert>
            </div>
          )}
          {saved && (
            <div className="mt-3">
              <Alert tone="success">Opening hours saved.</Alert>
            </div>
          )}
          {canEdit && (
            <div className="mt-4 flex flex-wrap gap-3">
              <Button
                type="submit"
                loading={save.isPending}
                disabled={!draft || problems.some(Boolean)}
              >
                Save hours
              </Button>
              {draft && (
                <Button
                  variant="secondary"
                  onClick={() => {
                    const monday = days[0] ?? [];
                    setDraft(days.map((ivs, i) => (i < 5 ? monday.map((x) => ({ ...x })) : ivs)));
                  }}
                >
                  Copy Monday to weekdays
                </Button>
              )}
            </div>
          )}
        </form>
      )}
    </Card>
  );
}

// ------------------------------------------------------------------ closures

function ClosuresCard() {
  const { facility, canEdit } = useFacility();
  const qc = useQueryClient();
  const key = ["facility", facility.id, "closures"];
  const path = { params: { path: { facility_id: facility.id } } };
  const closures = useQuery({
    queryKey: key,
    queryFn: () => unwrap(api.GET("/facilities/{facility_id}/closures", path)),
  });
  const [form, setForm] = useState({ start_date: "", end_date: "", reason: "" });
  const add = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/facilities/{facility_id}/closures", {
          ...path,
          body: { ...form, end_date: form.end_date || form.start_date },
        }),
      ),
    onSuccess: () => {
      setForm({ start_date: "", end_date: "", reason: "" });
      void qc.invalidateQueries({ queryKey: key });
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.DELETE("/facilities/{facility_id}/closures/{closure_id}", {
          params: { path: { facility_id: facility.id, closure_id: id } },
        }),
      ),
    onSuccess: () => void qc.invalidateQueries({ queryKey: key }),
  });

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    add.mutate();
  };

  return (
    <Card>
      <h2 className="text-xl font-semibold">Holiday closures</h2>
      <p className="mt-1 mb-4 text-slate-700">The whole facility is closed on these dates.</p>
      {closures.isPending ? (
        <PageLoading />
      ) : closures.isError ? (
        <Alert>{errorMessage(closures.error)}</Alert>
      ) : closures.data.length === 0 ? (
        <EmptyState title="No upcoming closures" />
      ) : (
        <ul className="flex flex-col gap-2" aria-label="Upcoming closures">
          {closures.data.map((c) => (
            <li
              key={c.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg px-3 py-2 ring-1 ring-slate-200"
            >
              <span>
                <span className="font-medium">
                  {formatDate(c.start_date)}
                  {c.end_date !== c.start_date && ` – ${formatDate(c.end_date)}`}
                </span>{" "}
                · {c.reason}
              </span>
              {canEdit && (
                <Button
                  variant="secondary"
                  loading={remove.isPending && remove.variables === c.id}
                  onClick={() => remove.mutate(c.id)}
                >
                  Remove<span className="sr-only"> closure {c.reason}</span>
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {canEdit && (
        <form onSubmit={onSubmit} className="mt-4 grid gap-3 sm:grid-cols-4 sm:items-end">
          <TextField
            label="From"
            type="date"
            required
            value={form.start_date}
            onChange={(e) => setForm({ ...form, start_date: e.target.value })}
          />
          <TextField
            label="To (optional)"
            type="date"
            value={form.end_date}
            min={form.start_date}
            onChange={(e) => setForm({ ...form, end_date: e.target.value })}
          />
          <TextField
            label="Reason"
            required
            maxLength={200}
            value={form.reason}
            onChange={(e) => setForm({ ...form, reason: e.target.value })}
          />
          <Button
            type="submit"
            loading={add.isPending}
            disabled={!form.start_date || form.reason.trim().length < 2}
          >
            Add closure
          </Button>
          {add.error && (
            <div className="sm:col-span-4">
              <Alert>{errorMessage(add.error)}</Alert>
            </div>
          )}
        </form>
      )}
    </Card>
  );
}

// ------------------------------------------------------------------ maintenance blocks

function BlocksCard() {
  const { facility, canEdit } = useFacility();
  const refresh = useRefreshFacility(facility.id);
  const courts = useCourts(facility.id);
  const path = { params: { path: { facility_id: facility.id } } };
  const blocks = useQuery({
    queryKey: ["facility", facility.id, "blocks"],
    queryFn: () => unwrap(api.GET("/facilities/{facility_id}/blocks", path)),
  });
  const [form, setForm] = useState({ court_id: "", starts_local: "", ends_local: "", reason: "" });
  const add = useMutation({
    mutationFn: () => {
      const body: Schemas["BlockIn"] = {
        court_id: form.court_id || null,
        starts_local: form.starts_local,
        ends_local: form.ends_local,
        reason: form.reason,
      };
      return unwrap(api.POST("/facilities/{facility_id}/blocks", { ...path, body }));
    },
    onSuccess: () => {
      setForm({ court_id: "", starts_local: "", ends_local: "", reason: "" });
      void refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.DELETE("/facilities/{facility_id}/blocks/{block_id}", {
          params: { path: { facility_id: facility.id, block_id: id } },
        }),
      ),
    onSuccess: () => void refresh(),
  });
  const courtName = (id: string | null) =>
    id ? (courts.data?.find((c) => c.id === id)?.name ?? "Archived court") : "All courts";

  return (
    <Card>
      <h2 className="text-xl font-semibold">Maintenance blocks</h2>
      <p className="mt-1 mb-4 text-slate-700">
        Take one court, or all of them, out of service for a while.
      </p>
      {blocks.isPending ? (
        <PageLoading />
      ) : blocks.isError ? (
        <Alert>{errorMessage(blocks.error)}</Alert>
      ) : blocks.data.length === 0 ? (
        <EmptyState title="No upcoming maintenance" />
      ) : (
        <ul className="flex flex-col gap-2" aria-label="Upcoming maintenance">
          {blocks.data.map((b) => (
            <li
              key={b.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg px-3 py-2 ring-1 ring-slate-200"
            >
              <span>
                <span className="font-medium">{courtName(b.court_id)}</span> ·{" "}
                {formatLocalDateTime(b.starts_local)} – {formatLocalDateTime(b.ends_local)} ·{" "}
                {b.reason}
              </span>
              {canEdit && (
                <Button
                  variant="secondary"
                  loading={remove.isPending && remove.variables === b.id}
                  onClick={() => remove.mutate(b.id)}
                >
                  Remove<span className="sr-only"> maintenance {b.reason}</span>
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {canEdit && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            add.mutate();
          }}
          className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-5 lg:items-end"
        >
          <SelectField
            label="Court"
            value={form.court_id}
            onChange={(e) => setForm({ ...form, court_id: e.target.value })}
          >
            <option value="">All courts</option>
            {courts.data?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </SelectField>
          <TextField
            label="Starts"
            type="datetime-local"
            step={900}
            required
            value={form.starts_local}
            onChange={(e) => setForm({ ...form, starts_local: e.target.value })}
          />
          <TextField
            label="Ends"
            type="datetime-local"
            step={900}
            required
            value={form.ends_local}
            min={form.starts_local}
            onChange={(e) => setForm({ ...form, ends_local: e.target.value })}
          />
          <TextField
            label="Reason"
            required
            maxLength={200}
            value={form.reason}
            onChange={(e) => setForm({ ...form, reason: e.target.value })}
          />
          <Button
            type="submit"
            loading={add.isPending}
            disabled={!form.starts_local || !form.ends_local || form.reason.trim().length < 2}
          >
            Add block
          </Button>
          {add.error && (
            <div className="sm:col-span-2 lg:col-span-5">
              <Alert>{errorMessage(add.error)}</Alert>
            </div>
          )}
        </form>
      )}
      <p className="mt-3 text-sm text-slate-600">Times are in {facility.timezone}.</p>
    </Card>
  );
}
