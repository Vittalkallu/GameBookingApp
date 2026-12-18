import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router";

import { api, unwrap, type Schemas } from "@/api/client";
import { Markdown } from "@/components/Markdown";
import { Alert, Card, PageLoading, PageTitle } from "@/components/ui";

const KINDS = ["terms", "privacy", "waiver"] as const;

export function LegalPage() {
  const { kind } = useParams();
  const valid = KINDS.includes(kind as (typeof KINDS)[number]);
  const doc = useQuery({
    queryKey: ["legal", kind],
    enabled: valid,
    queryFn: () =>
      unwrap(
        api.GET("/legal/{kind}", { params: { path: { kind: kind as Schemas["LegalKind"] } } }),
      ),
  });
  if (!valid) return <Alert title="Page not found" />;
  if (doc.isPending) return <PageLoading />;
  if (doc.isError) return <Alert title="We couldn't load this document.">Please refresh.</Alert>;
  return (
    <article className="mx-auto max-w-2xl">
      <PageTitle lead={`Version ${doc.data.version}`}>{doc.data.title}</PageTitle>
      <Card>
        <Markdown source={doc.data.body_md} />
      </Card>
    </article>
  );
}
