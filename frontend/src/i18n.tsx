/** Persian (RTL, the reference language) / English (LTR) for the interface. Keys are the English source strings. */
import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";

export type Lang = "fa" | "en";

const FA: Record<string, string> = {
  "Job Profile Management": "سامانه مدیریت شرح شغل",
  "Job Profile Management System": "سامانه مدیریت شرح شغل",
  "Management System": "مدیریت شرح شغل",
  // navigation
  Dashboard: "نمای کلی", "Job Profiles": "شرح شغل‌ها", "My job profile": "شرح شغل من", Approvals: "صندوق تأییدها", Compare: "مقایسه",
  Organization: "ساختار سازمانی", Reports: "گزارش‌ها", "My Career": "مسیر شغلی من", "AI Assistant": "دستیار هوشمند", "Import / Export": "ورود / خروج اطلاعات",
  Administration: "مدیریت سامانه", "Key indicators": "شاخص‌های کلیدی", "Competency library": "کتابخانهٔ شایستگی", "Periodic reviews": "بازبینی دوره‌ای", "Bulk import": "ورود انبوه",
  "Draft translation": "پیش‌نویس ترجمه", Password: "رمز عبور", "Sign out": "خروج", Language: "زبان",
  // roles
  Employee: "کارمند", Manager: "مدیر", "HR business partner": "شریک منابع انسانی (HRBP)", HR: "منابع انسانی", "OA specialist": "کارشناس ساختار سازمانی", Administrator: "مدیر سامانه",
  // sign-in
  "Sign in": "ورود به سامانه", Username: "نام کاربری", "Security code": "کد امنیتی", "New code": "کد جدید", "Please wait…": "لطفاً صبر کنید…",
  "Sign in with your company (Windows / Active Directory) username and password.": "با نام کاربری و رمز عبور سازمانی (Active Directory) وارد شوید.",
  "Use the account your administrator created for you.": "با حسابی که مدیر سامانه برای شما ساخته است وارد شوید.",
  "Type the characters you see in the picture": "کاراکترهای داخل تصویر را وارد کنید",
  // my profile
  "Current published version": "نسخهٔ منتشرشدهٔ جاری", Version: "نسخه", "Effective from": "تاریخ اثر", Position: "پست سازمانی", "Primary assignment": "انتصاب اصلی", "Secondary assignment": "انتصاب فرعی",
  "Mission / purpose": "هدف شغل", Context: "زمینه و جایگاه شغل", Responsibilities: "وظایف و مسئولیت‌ها", "Key performance indicators": "شاخص‌های عملکرد", Competencies: "شایستگی‌ها",
  "Required level": "سطح مورد انتظار", Skills: "مهارت‌ها", Qualifications: "شرایط احراز", "Working conditions": "شرایط کار", Education: "تحصیلات", Experience: "تجربه", Authorities: "اختیارات",
  Collaboration: "تعاملات", Grade: "رده", Division: "بخش", Department: "واحد", "Reports to": "گزارش‌دهی به", "Job code": "کد شغل",
  "You have no valid assignment yet. Please contact HR.": "برای شما انتصاب معتبری ثبت نشده است. با منابع انسانی تماس بگیرید.",
  "Your account is not linked to an employee record.": "حساب شما به رکورد کارمندی متصل نشده است. با منابع انسانی یا مدیر سامانه تماس بگیرید.",
  "No published job profile is linked to this position yet.": "برای این پست هنوز شرح شغل منتشرشده‌ای ثبت نشده است.",
  "A newer version takes effect on": "نسخهٔ جدیدتر اجرا می‌شود از",
  "This is the approved version. Drafts and proposals are not shown.": "این نسخهٔ تأییدشده است. پیش‌نویس‌ها و پیشنهادهای در حال بررسی نمایش داده نمی‌شوند.",
  Loading: "در حال بارگذاری",
  "The single source of truth for every job profile: job architecture, competencies, approval workflow, career paths, succession, analytics and AI assistance.":
    "مرجع یکپارچهٔ شرح شغل‌ها: ساختار مشاغل، شایستگی‌ها، گردش تأیید، مسیر شغلی، جانشین‌پروری، تحلیل و دستیار هوشمند.",
  "Versioned profiles with digital sign-off": "نسخه‌بندی شرح شغل‌ها با امضای دیجیتال", "Import from Excel, CSV, Word and PDF": "ورود اطلاعات از Excel، CSV، Word و PDF",
  "Skill-gap and succession insight": "تحلیل شکاف مهارت و جانشین‌پروری", "Reports, exports and an open API": "گزارش، خروجی و API مستند",
};

interface Ctx { lang: Lang; dir: "rtl" | "ltr"; setLang: (l: Lang) => void; t: (s: string) => string; num: (n: number | string) => string }
const I18nContext = createContext<Ctx>({ lang: "en", dir: "ltr", setLang: () => undefined, t: (s) => s, num: (n) => String(n) });

const KEY = "jp_lang";
function initial(): Lang {
  try {
    const saved = localStorage.getItem(KEY);
    if (saved === "fa" || saved === "en") return saved;
  } catch { /* storage unavailable */ }
  return "en";
}

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(initial);
  const dir = lang === "fa" ? "rtl" : "ltr";
  useEffect(() => {
    document.documentElement.lang = lang;
    document.documentElement.dir = dir;
  }, [lang, dir]);
  const setLang = useCallback((l: Lang) => { setLangState(l); try { localStorage.setItem(KEY, l); } catch { /* ignore */ } }, []);
  const value = useMemo<Ctx>(() => ({
    lang, dir, setLang,
    t: (s) => (lang === "fa" ? FA[s] ?? s : s),
    num: (n) => (lang === "fa" ? String(n).replace(/\d/g, (d) => "۰۱۲۳۴۵۶۷۸۹"[Number(d)]) : String(n)),
  }), [lang, dir, setLang]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export const useI18n = () => useContext(I18nContext);

export function LangSwitch({ className = "" }: { className?: string }) {
  const { lang, setLang, t } = useI18n();
  return (
    <button type="button" className={`rounded-md px-2 py-1 text-xs font-medium ${className}`} aria-label={t("Language")} onClick={() => setLang(lang === "fa" ? "en" : "fa")}>
      {lang === "fa" ? "English" : "فارسی"}
    </button>
  );
}
