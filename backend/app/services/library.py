"""Competency library: serialization, lifecycle rules, impact analysis and the starter set."""
from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models

LEVELS = ["Basic", "Intermediate", "Advanced", "Expert"]
STATES = ("proposed", "in_review", "active", "retired")


def next_code(db: Session) -> str:
    top = 0
    for (code,) in db.query(models.Competency.code).filter(models.Competency.code.like("C-%")).all():
        tail = code.split("-", 1)[-1]
        if tail.isdigit():
            top = max(top, int(tail))
    return f"C-{top + 1:04d}"


def level_out(l: models.CompetencyLevel) -> dict:
    return {"level": l.level, "rank": l.rank, "definition_fa": l.definition_fa, "definition_en": l.definition_en, "indicators": l.indicators or []}


def competency_out(c: models.Competency, detail: bool = False) -> dict:
    out = {"id": c.id, "code": c.code, "name": c.name, "name_fa": c.name_fa, "name_en": c.name_en, "comp_type": c.comp_type, "category": c.category,
           "status": c.status, "version": c.version, "owner": c.owner, "tags": c.tags or [], "replaced_by_id": c.replaced_by_id, "level_count": len(c.levels)}
    if detail:
        out.update(definition_fa=c.definition_fa, definition_en=c.definition_en, description=c.description, levels=[level_out(l) for l in c.levels])
    return out


def set_levels(db: Session, comp: models.Competency, levels: list[dict]) -> None:
    comp.levels.clear()
    db.flush()
    seen = set()
    for i, l in enumerate(levels):
        name = str(l.get("level", "")).strip()
        if name not in LEVELS or name in seen:
            raise ValueError(f"Level must be one of {', '.join(LEVELS)} (once each)")
        seen.add(name)
        comp.levels.append(models.CompetencyLevel(level=name, rank=LEVELS.index(name) + 1, definition_fa=str(l.get("definition_fa", "")), definition_en=str(l.get("definition_en", "")),
                                                  indicators=[{"fa": str(x.get("fa", "")), "en": str(x.get("en", ""))} if isinstance(x, dict) else {"fa": str(x), "en": ""} for x in (l.get("indicators") or [])]))


def impact(db: Session, competency_id: int) -> dict:
    rows = (db.query(models.JobProfile.id, models.JobProfile.job_title, models.JobProfile.job_code, models.JobProfile.status, models.ProfileCompetency.required_level)
            .join(models.ProfileCompetency, models.ProfileCompetency.profile_id == models.JobProfile.id)
            .filter(models.ProfileCompetency.competency_id == competency_id).order_by(models.JobProfile.job_title).all())
    return {"count": len(rows), "profiles": [{"id": r[0], "job_title": r[1], "job_code": r[2], "status": r[3], "required_level": r[4]} for r in rows],
            "note": "Existing profiles and published versions are not changed by retiring or replacing a competency."}


def usage_counts(db: Session) -> dict[int, int]:
    return dict(db.query(models.ProfileCompetency.competency_id, func.count()).group_by(models.ProfileCompetency.competency_id).all())


# ---------------------------------------------------------------- starter set
STARTER = [
    ("data_analysis", "Technical", "تحلیل داده", "Data analysis", "توانایی گردآوری، پاک‌سازی و تفسیر داده برای تصمیم‌گیری.", "Ability to collect, clean and interpret data to support decisions.", [
        ("اجرای تحلیل طبق الگوی موجود.", "Runs analyses following an existing template."),
        ("انتخاب روش مناسب تحلیل و ارائهٔ نتیجه با نمودار روشن.", "Chooses a suitable method and presents results with clear charts."),
        ("طراحی روش تحلیل و توضیح محدودیت‌های داده برای ذی‌نفعان.", "Designs the analysis method and explains data limitations to stakeholders."),
        ("تعیین استانداردهای تحلیل در سازمان و راهبری تحلیلگران.", "Sets analysis standards for the organisation and guides analysts.")]),
    ("planning", "Technical", "برنامه‌ریزی", "Planning", "تعیین اهداف، زمان‌بندی و منابع برای رسیدن به نتیجه.", "Setting goals, schedules and resources to reach a result.", [
        ("پیگیری برنامهٔ تعیین‌شده و اعلام انحراف.", "Follows a given plan and reports deviations."),
        ("تهیهٔ برنامهٔ کاری واحد با زمان‌بندی و منابع.", "Prepares the unit's work plan with schedule and resources."),
        ("برنامه‌ریزی چندواحدی و مدیریت وابستگی‌ها و ریسک‌ها.", "Plans across units and manages dependencies and risks."),
        ("تدوین برنامهٔ راهبردی و همسوسازی آن با اهداف سازمان.", "Builds the strategic plan and aligns it with company goals.")]),
    ("communication", "Behavioral", "ارتباط مؤثر", "Effective communication", "انتقال روشن پیام و گوش دادن فعال.", "Conveying messages clearly and listening actively.", [
        ("بیان روشن مطلب در گفت‌وگوهای روزمره.", "Expresses points clearly in daily conversations."),
        ("تنظیم پیام برای مخاطب‌های مختلف و نوشتن گزارش خوانا.", "Adapts messages to different audiences and writes readable reports."),
        ("ارائهٔ اثرگذار برای مدیران و مذاکره بر سر اختلاف‌نظرها.", "Presents persuasively to managers and negotiates disagreements."),
        ("شکل‌دادن به گفتمان سازمانی و ارتباط با ذی‌نفعان کلیدی.", "Shapes organisational messaging and engages key stakeholders.")]),
    ("teamwork", "Behavioral", "کار تیمی", "Teamwork", "همکاری با دیگران برای دستیابی به هدف مشترک.", "Working with others towards a shared goal.", [
        ("انجام سهم خود در کار تیم و کمک به همکاران.", "Does their part and helps colleagues."),
        ("هماهنگی با واحدهای دیگر و به‌اشتراک‌گذاری دانش.", "Coordinates with other units and shares knowledge."),
        ("ایجاد همکاری میان تیم‌ها و حل تعارض‌ها.", "Builds cooperation between teams and resolves conflicts."),
        ("ساختن فرهنگ همکاری در سطح سازمان.", "Builds a culture of collaboration across the organisation.")]),
    ("problem_solving", "Behavioral", "حل مسئله", "Problem solving", "شناسایی ریشهٔ مشکل و انتخاب راه‌حل مؤثر.", "Finding the root cause of a problem and choosing an effective solution.", [
        ("گزارش مشکل و اجرای راه‌حل‌های شناخته‌شده.", "Reports problems and applies known solutions."),
        ("تحلیل علت مشکل و پیشنهاد راه‌حل.", "Analyses causes and proposes solutions."),
        ("حل مسائل پیچیده و میان‌واحدی با ارزیابی گزینه‌ها.", "Solves complex cross-unit problems by weighing options."),
        ("حل مسائل راهبردی بدون راه‌حل از پیش مشخص.", "Resolves strategic problems with no predefined answer.")]),
    ("leadership", "Leadership", "رهبری تیم", "Team leadership", "هدایت، توانمندسازی و پاسخ‌گو کردن اعضای تیم.", "Directing, enabling and holding team members accountable.", [
        ("راهنمایی همکار تازه‌وارد در کار روزانه.", "Guides a new colleague in daily work."),
        ("تقسیم کار، بازخورد منظم و پیگیری نتیجه.", "Delegates work, gives regular feedback and follows results."),
        ("توسعهٔ اعضای تیم و مدیریت عملکرد ضعیف.", "Develops team members and manages weak performance."),
        ("پرورش مدیران و ساختن جانشین برای نقش‌های کلیدی.", "Grows managers and builds successors for key roles.")]),
    ("customer_focus", "Behavioral", "مشتری‌مداری", "Customer focus", "شناخت نیاز مشتری داخلی و بیرونی و پاسخ به آن.", "Understanding and meeting internal and external customer needs.", [
        ("پاسخ به درخواست مشتری در زمان تعیین‌شده.", "Answers customer requests on time."),
        ("پیش‌دستی در شناسایی نیاز مشتری و پیگیری تا رضایت.", "Anticipates needs and follows up until satisfied."),
        ("طراحی راه‌حل بر پایهٔ بازخورد مشتری.", "Designs solutions based on customer feedback."),
        ("همسوسازی راهبرد با صدای مشتری.", "Aligns strategy with the voice of the customer.")]),
    ("digital_literacy", "Digital", "سواد دیجیتال", "Digital literacy", "استفاده مؤثر و ایمن از ابزارهای دیجیتال کار.", "Using digital work tools effectively and safely.", [
        ("استفاده از ابزارهای رایج اداری و رعایت اصول امنیت.", "Uses common office tools and follows security basics."),
        ("خودکارسازی کارهای تکراری و کار با سامانه‌های سازمانی.", "Automates repetitive tasks and works with company systems."),
        ("انتخاب و پیاده‌سازی ابزار دیجیتال برای واحد.", "Selects and rolls out digital tools for the unit."),
        ("تعیین جهت دیجیتال سازمان و ارزیابی فناوری‌های نو.", "Sets the digital direction and evaluates new technology.")]),
]


def seed_starter(db: Session, owner: str) -> int:
    created = 0
    for key, ctype, name_fa, name_en, def_fa, def_en, lv in STARTER:
        code = "C-" + key.upper()[:12]
        if db.query(models.Competency).filter_by(code=code).first() or db.query(models.Competency).filter_by(name=name_fa, comp_type=ctype).first():
            continue
        comp = models.Competency(code=code, name=name_fa, name_fa=name_fa, name_en=name_en, comp_type=ctype, definition_fa=def_fa, definition_en=def_en,
                                 status="active", owner=owner, version=1, tags=[ctype.lower()])
        db.add(comp)
        db.flush()
        set_levels(db, comp, [{"level": LEVELS[i], "definition_fa": fa, "definition_en": en, "indicators": [{"fa": fa, "en": en}]} for i, (fa, en) in enumerate(lv)])
        created += 1
    return created
