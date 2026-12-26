# نقشه راه مهاجرت به نسخه وب مستقل

> این نقشه راه مختص شاخه `feature/independent-web-platform` است. شاخه `main` و نسخه دسکتاپ موجود در این فازها تغییر نمی‌کنند.
> اصل محصول: دو نصب مستقل Windows و Android، هرکدام با Web UI محلی و داده‌های کاملاً جدا.

## تصمیم معماری

- هر Edition روی همان دستگاه اجرا می‌شود؛ رابط از مرورگر همان دستگاه و loopback باز می‌شود.
- Windows و Android هیچ API، دیتابیس، فایل، نشست، حساب یا sync مشترک runtime ندارند.
- فقط کد منبع و قراردادهای domain در مخزن توسعه مشترک‌اند.
- Windows Edition و Android Edition هرکدام process، backend، browser adapter و data root مستقل دارند.
- Cloud backend مشترک و دسترسی یکی از دستگاه‌ها به دیگری در محدوده این پروژه نیست.
- مستند معماری و ممیزی: [WEB_ARCHITECTURE.md](WEB_ARCHITECTURE.md)

## فاز W0 — ممیزی و تثبیت معماری

**وضعیت: DONE — ممیزی مخزن و ثبت تصمیم معماری انجام شد؛ پیاده‌سازی Web آغاز نشده است.**

- [x] ثبت commit پایه شاخه جدید.
- [x] ممیزی وابستگی Tkinter، ApplicationController، TaskManager، BrowserWorker، BrowserManager و ProfileStore.
- [x] شناسایی منطق قابل استفاده مجدد.
- [x] ثبت موانع Web و تفاوت قابلیت‌های Windows/Android.
- [x] تعریف مرز استقلال و معیارهای پذیرش.
- [ ] بازبینی انسانی سند معماری در صورت تغییر خواسته محصول.

## فاز W1 — جداسازی هسته دامنه از رابط و سیستم‌عامل

**وضعیت: پیاده‌سازی انجام شد؛ تأیید نهایی منوط به CI این commit است.**

- [x] تعریف قراردادهای domain و service مستقل از Tkinter.
- [x] تزریق مسیرهای داده، history repository، clock و browser adapter در worker.
- [x] استخراج task orchestration به `ApplicationService`.
- [x] حفظ `ApplicationController` به‌عنوان facade سازگار Tkinter.
- [x] افزودن تست مستقل lifecycle و جداسازی مسیرهای داده.
- [x] اجرای regression suite و بررسی نتیجه CI: GitHub Actions موفق، 139 تست.

جزئیات: [W1_CORE_EXTRACTION.md](W1_CORE_EXTRACTION.md).

## فاز W2 — امکان‌سنجی مستقل Browser Adapter

**وضعیت: پیاده‌سازی و CI موفق؛ فاز هنوز برای تأیید نهایی دستگاه‌ها باز است.**

GitHub Actions run `51917575148`: Success، compileall موفق، 142 تست موفق. smoke test واقعی Windows و اجرای Probe روی Galaxy A54 همچنان باقی است.

### Windows
- [x] جداسازی adapter اختصاصی Playwright با capability report.
- [x] اتصال BrowserWorker پیش‌فرض به Windows adapter با حفظ تزریق factory و BrowserManager قدیمی.
- [x] تست lifecycle و رد اجرای adapter روی سیستم‌عامل غیر Windows.
- [ ] smoke test واقعی Chrome، ورود دستی و حفظ نشست روی Windows هدف.

### Android
- [x] ساخت ابزار read-only تشخیص Python/ABI، باینری مرورگر، ماژول‌ها، CDP loopback و WebView DevTools sockets.
- [ ] بررسی نصب و اجرای Python/Termux و وابستگی‌های مرورگر روی دستگاه هدف.
- [ ] آزمون Playwright و Chromium سازگار با معماری دستگاه.
- [ ] بررسی امکان اتصال امن به مرورگر محلی از طریق CDP، فقط در صورت پشتیبانی واقعی.
- [ ] ثبت محدودیت‌های Android، مصرف RAM، lifecycle و اجرای پس‌زمینه.
- [ ] انتخاب adapter نهایی بر اساس نتیجه تست؛ عدم فرض سازگاری از پیش.

گزارش و دستور اجرای Probe: [W2_BROWSER_FEASIBILITY.md](W2_BROWSER_FEASIBILITY.md).

## فاز W3 — API محلی و مدیریت کارها

- [ ] FastAPI با bind پیش‌فرض فقط روی 127.0.0.1.
- [ ] API وضعیت، شروع، توقف و مشاهده کارها.
- [ ] WebSocket محلی برای رویدادها و پیشرفت کار.
- [ ] ذخیره پایدار job state و recovery پس از restart.
- [ ] کنترل هم‌زمانی و جلوگیری از اجرای تداخل‌آمیز روی یک browser profile.
- [ ] تست API، WebSocket، لغو، خطا و restart.

## فاز W4 — Web UI واکنش‌گرا

- [ ] رابط فارسی RTL برای دسکتاپ و موبایل.
- [ ] داشبورد و وضعیت زنده کارها.
- [ ] جست‌وجوی کلمه کلیدی و فرم فیلتر.
- [ ] مرورگر درخت دسته‌بندی‌ها و جست‌وجوی 236 گره کاتالوگ دزفول.
- [ ] مدیریت پروفایل‌های همان نصب.
- [ ] جدول نتایج، جزئیات آگهی و وضعیت شماره.
- [ ] دریافت فایل Excel و JSONL.
- [ ] تأیید صریح و قابل ممیزی برای عملیات پیام‌رسانی.

## فاز W5 — بسته‌بندی مستقل Windows Edition

- [ ] نصب‌کننده/اسکریپت راه‌اندازی مستقل.
- [ ] مسیر داده اختصاصی خارج از repository.
- [ ] اجرای سرویس محلی و بازکردن مرورگر پیش‌فرض.
- [ ] توقف امن و مدیریت اجرای مجدد.
- [ ] تست عملی روی Windows.

## فاز W6 — بسته‌بندی مستقل Android Edition

- [ ] راه‌اندازی Backend محلی در Termux.
- [ ] بازکردن Web UI در مرورگر Android.
- [ ] storage خصوصی اپلیکیشن/Termux و مدیریت مجوزها.
- [ ] مدیریت lifecycle، توقف سیستم و بازیابی کارها.
- [ ] تست عملی روی دستگاه Android هدف.
- [ ] مستندسازی محدودیت‌های واقعی و قابلیت‌های پشتیبانی‌شده.

## فاز W7 — ممیزی نهایی استقلال و امنیت

- [ ] آزمون عدم دسترسی یک Edition به data root دیگری.
- [ ] آزمون عدم وجود sync، API مرکزی یا وابستگی شبکه‌ای بین دستگاه‌ها.
- [ ] بررسی bind فقط روی loopback و عدم افشای پورت.
- [ ] بررسی حفاظت CSRF، Origin/Host، session و کنترل دسترسی عملیات حساس.
- [ ] بررسی عدم ثبت secret، cookie و session در Git/log.
- [ ] تست‌های regression و platform-specific.
- [ ] مستندسازی و گزارش نهایی.

## قواعد تحویل

- هیچ فازی بدون تست مرتبط و ثبت نتیجه DONE نمی‌شود.
- تست واحد جایگزین تست عملی مرورگر روی هر سیستم‌عامل نیست.
- عدم پشتیبانی یک قابلیت در Android باید صریح گزارش شود؛ موفقیت ساختاری یا mock معادل اجرای واقعی نیست.
- هر commit فقط روی همین شاخه انجام می‌شود؛ merge به main نیازمند مجوز جداگانه است.
