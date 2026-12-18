import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";

import { api, errorMessage, unwrap, type Schemas } from "@/api/client";
import { Alert, Button, Card, PageLoading, PageTitle, TextField } from "@/components/ui";

import { AdminNav } from "./Facilities";

type User = Schemas["AdminUserOut"];

export function AdminUsersPage() {
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const users = useQuery({
    queryKey: ["admin-users", search, page],
    queryFn: () =>
      unwrap(
        api.GET("/admin/users", {
          params: { query: { q: search || undefined, page, page_size: 25 } },
        }),
      ),
    placeholderData: keepPreviousData,
  });

  return (
    <div className="flex flex-col gap-6">
      <AdminNav />
      <PageTitle lead="Search accounts and suspend or reactivate them. Every action is audited.">
        Users
      </PageTitle>
      <form
        role="search"
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          setPage(1);
          setSearch(q.trim());
        }}
      >
        <TextField
          label="Search by name or email"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className="min-w-64 flex-1"
        />
        <Button type="submit">Search</Button>
      </form>
      {users.isPending ? (
        <PageLoading />
      ) : users.isError ? (
        <Alert>{errorMessage(users.error)}</Alert>
      ) : users.data.items.length === 0 ? (
        <Card>
          <p className="text-slate-700">No users match “{search}”.</p>
        </Card>
      ) : (
        <>
          <p className="text-slate-700" aria-live="polite">
            {users.data.total} user{users.data.total === 1 ? "" : "s"}
          </p>
          <ul className="flex flex-col gap-3">
            {users.data.items.map((u) => (
              <UserRow key={u.id} user={u} />
            ))}
          </ul>
          <nav aria-label="Pagination" className="flex gap-3">
            <Button variant="secondary" disabled={page === 1} onClick={() => setPage(page - 1)}>
              Previous
            </Button>
            <Button
              variant="secondary"
              disabled={page * users.data.page_size >= users.data.total}
              onClick={() => setPage(page + 1)}
            >
              Next
            </Button>
          </nav>
        </>
      )}
    </div>
  );
}

function UserRow({ user }: { user: User }) {
  const qc = useQueryClient();
  const [reason, setReason] = useState("");
  const [open, setOpen] = useState(false);
  const formId = useId();
  const done = () => {
    setOpen(false);
    setReason("");
    void qc.invalidateQueries({ queryKey: ["admin-users"] });
  };
  const suspend = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/admin/users/{user_id}/suspend", {
          params: { path: { user_id: user.id } },
          body: { reason },
        }),
      ),
    onSuccess: done,
  });
  const reactivate = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/admin/users/{user_id}/reactivate", { params: { path: { user_id: user.id } } }),
      ),
    onSuccess: done,
  });
  const err = suspend.error ?? reactivate.error;

  return (
    <li className="rounded-xl bg-white p-4 ring-1 ring-slate-200">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="font-semibold">
            {user.full_name}
            {user.platform_role === "owner" && (
              <span className="ml-2 rounded bg-green-100 px-2 py-0.5 text-sm text-green-900">
                Owner
              </span>
            )}
          </p>
          <p className="text-slate-700">{user.email}</p>
          <p className="text-sm text-slate-600">
            Status: <span className="font-medium">{user.status}</span> · Joined{" "}
            {new Date(user.created_at).toLocaleDateString()}
            {user.mfa_enabled && " · Two-step on"}
          </p>
        </div>
        {user.status === "suspended" ? (
          <Button
            variant="secondary"
            loading={reactivate.isPending}
            onClick={() => reactivate.mutate()}
          >
            Reactivate
          </Button>
        ) : (
          user.platform_role !== "owner" && (
            <Button
              variant="secondary"
              aria-expanded={open}
              aria-controls={formId}
              onClick={() => setOpen(!open)}
            >
              Suspend…
            </Button>
          )
        )}
      </div>
      {err && (
        <div className="mt-3">
          <Alert>{errorMessage(err)}</Alert>
        </div>
      )}
      {open && (
        <form
          id={formId}
          className="mt-4 flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            suspend.mutate();
          }}
        >
          <TextField
            label="Reason (recorded in the audit log)"
            required
            minLength={3}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            className="min-w-64 flex-1"
          />
          <Button
            type="submit"
            variant="danger"
            loading={suspend.isPending}
            disabled={reason.trim().length < 3}
          >
            Suspend account
          </Button>
        </form>
      )}
    </li>
  );
}
