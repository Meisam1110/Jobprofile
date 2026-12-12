/** "My job profile": the current published profile of the signed-in person's valid assignment(s). */
import { get } from "../api";
import { PublishedProfile, PublishedView } from "../components/profile/PublishedProfile";
import { useI18n } from "../i18n";
import { Empty, ErrorBox, Loading, useAsync } from "../ui";

interface Item { assignment_id: number | null; is_primary: boolean; position: { code: string; title: string }; profile: PublishedView | null; note: string }
interface Mine { linked: boolean; items: Item[] }

export default function MyProfile() {
  const { t } = useI18n();
  const mine = useAsync(() => get<Mine>("/api/me/profile"));
  if (mine.loading) return <Loading />;
  if (mine.error) return <ErrorBox message={mine.error} />;
  const m = mine.data!;
  if (!m.linked) return <div className="mx-auto max-w-xl"><Empty title={t("Your account is not linked to an employee record.")} /></div>;
  if (m.items.length === 0) return <div className="mx-auto max-w-xl"><Empty title={t("You have no valid assignment yet. Please contact HR.")} /></div>;
  return (
    <div className="space-y-8">
      {m.items.map((it, i) => (
        <div key={it.assignment_id ?? `legacy-${i}`}>
          <div className="mx-auto mb-2 flex max-w-4xl items-center gap-2 text-sm text-ink-secondary">
            <span>{t("Position")}: <b>{it.position.title || it.position.code}</b> {it.position.code && <span className="text-ink-muted">({it.position.code})</span>}</span>
            <span className="rounded bg-plane px-2 py-0.5 text-xs">{it.is_primary ? t("Primary assignment") : t("Secondary assignment")}</span>
          </div>
          {it.profile ? <PublishedProfile view={it.profile} /> : <div className="mx-auto max-w-4xl"><Empty title={t("No published job profile is linked to this position yet.")} /></div>}
        </div>
      ))}
    </div>
  );
}
