import { download, get } from "../api";
import { ErrorBox, Loading, useAction, useAsync } from "../ui";

interface ReportItem { key: string; title: string; description: string }

export default function Reports() {
  const catalog = useAsync(() => get<ReportItem[]>("/api/reports"));
  const { busy, run } = useAction();
  if (catalog.loading && !catalog.data) return <Loading />;
  if (catalog.error) return <ErrorBox message={catalog.error} />;
  return (
    <div className="space-y-4">
      <div><h1 className="text-xl font-bold">Reports</h1><p className="text-sm text-ink-muted">Download ready-made Excel reports and an executive PowerPoint summary. Every report reflects the live data.</p></div>
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {catalog.data!.map((r) => (
          <div key={r.key} className="card flex flex-col justify-between p-4">
            <div><div className="font-semibold">{r.title}</div><p className="mt-1 text-sm text-ink-muted">{r.description}</p></div>
            <button className="btn-ghost mt-4 w-fit" disabled={busy} onClick={() => run(() => download(`/api/reports/${r.key}`, undefined, r.key.endsWith(".pptx") ? r.key : `${r.key}.xlsx`))}>⬇ Download {r.key.endsWith(".pptx") ? "PowerPoint" : "Excel"}</button>
          </div>
        ))}
      </div>
    </div>
  );
}
