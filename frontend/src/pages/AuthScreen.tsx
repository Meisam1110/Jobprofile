import { FormEvent, useCallback, useEffect, useState } from "react";
import { errorMessage, get, post } from "../api";
import { LangSwitch, useI18n } from "../i18n";
import { Session } from "../types";
import { ErrorBox } from "../ui";

/** First-run setup (create the administrator) or sign-in. */
export default function AuthScreen({ initialized, ldap, captcha, orgName, appName, onSession }: { initialized: boolean; ldap?: boolean; captcha?: boolean; orgName: string; appName: string; onSession: (s: Session) => void }) {
  const [username, setUsername] = useState("");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const { t } = useI18n();
  const needCaptcha = initialized && !!captcha;
  const [challenge, setChallenge] = useState<{ id: string; image: string } | null>(null);
  const [captchaAnswer, setCaptchaAnswer] = useState("");
  const newChallenge = useCallback(() => {
    if (!needCaptcha) return;
    setCaptchaAnswer("");
    get<{ id: string; image: string }>("/api/auth/captcha").then(setChallenge).catch(() => setChallenge(null));
  }, [needCaptcha]);
  useEffect(newChallenge, [newChallenge]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    if (!initialized && password !== confirm) return setError("The two passwords do not match.");
    setBusy(true);
    try {
      const session = initialized
        ? await post<Session>("/api/auth/login", { username, password, captcha_id: challenge?.id ?? "", captcha_answer: captchaAnswer })
        : await post<Session>("/api/auth/setup", { username, full_name: fullName, email, password });
      onSession(session);
    } catch (err) {
      setError(errorMessage(err));
      newChallenge(); // every challenge allows a single attempt
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-brand-ink p-6">
      <div className="w-full max-w-3xl overflow-hidden rounded-2xl bg-white shadow-2xl md:grid md:grid-cols-2">
        <div className="bg-brand p-8 text-brand-ink">
          <div className="flex items-start justify-between gap-2"><div className="text-3xl font-black">{t(appName)}</div><LangSwitch className="bg-white/60 text-brand-ink hover:bg-white" /></div>
          {orgName && <div className="mt-1 text-sm font-semibold">{orgName}</div>}
          <p className="mt-6 text-sm leading-relaxed">
            The single source of truth for every job profile: job architecture, competencies, approval workflow, career paths,
            succession, analytics and AI assistance.
          </p>
          <ul className="mt-6 space-y-2 text-sm">
            <li>• Versioned profiles with digital sign-off</li>
            <li>• Import from Excel, CSV, Word and PDF</li>
            <li>• Skill-gap and succession insight</li>
            <li>• Reports, exports and an open API</li>
          </ul>
        </div>
        <form className="p-8" onSubmit={submit}>
          <h1 className="text-lg font-bold">{initialized ? t("Sign in") : "Welcome — set up your system"}</h1>
          <p className="mb-4 text-xs text-ink-muted">
            {initialized ? (ldap ? t("Sign in with your company (Windows / Active Directory) username and password.") : t("Use the account your administrator created for you.")) : "No accounts exist yet. Create the first administrator; you can add everyone else afterwards."}
          </p>
          <label className="label" htmlFor="username">{t("Username")}</label>
          <input id="username" className="input mb-3" autoFocus autoComplete="username" required minLength={initialized ? 1 : 3} value={username} onChange={(e) => setUsername(e.target.value)} />
          {!initialized && (
            <>
              <label className="label" htmlFor="fullname">Full name</label>
              <input id="fullname" className="input mb-3" value={fullName} onChange={(e) => setFullName(e.target.value)} />
              <label className="label" htmlFor="email">Email (optional)</label>
              <input id="email" type="email" className="input mb-3" value={email} onChange={(e) => setEmail(e.target.value)} />
            </>
          )}
          <label className="label" htmlFor="password">{t("Password")}</label>
          <input id="password" type="password" className="input mb-3" autoComplete={initialized ? "current-password" : "new-password"} required minLength={initialized ? 1 : 8} value={password} onChange={(e) => setPassword(e.target.value)} />
          {!initialized && (
            <>
              <label className="label" htmlFor="confirm">Confirm password</label>
              <input id="confirm" type="password" className="input mb-1" autoComplete="new-password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
              <p className="mb-3 text-xs text-ink-muted">At least 8 characters.</p>
            </>
          )}
          {needCaptcha && (
            <div className="mb-3">
              <label className="label" htmlFor="captcha">{t("Security code")}</label>
              <div className="mb-2 flex items-center gap-2">
                {challenge ? <img src={challenge.image} alt={t("Type the characters you see in the picture")} className="h-14 rounded-lg border border-black/10" width={180} height={60} /> : <div className="h-14 w-[180px] rounded-lg bg-plane" />}
                <button type="button" className="btn-ghost px-2" onClick={newChallenge} aria-label={t("New code")} title={t("New code")}>↻</button>
              </div>
              <input id="captcha" className="input" dir="ltr" autoComplete="off" autoCapitalize="characters" required maxLength={8} value={captchaAnswer} onChange={(e) => setCaptchaAnswer(e.target.value)} />
            </div>
          )}
          <div className="mb-3"><ErrorBox message={error} /></div>
          <button className="btn-primary w-full justify-center" type="submit" disabled={busy}>
            {busy ? t("Please wait…") : initialized ? t("Sign in") : "Create administrator"}
          </button>
        </form>
      </div>
    </div>
  );
}
