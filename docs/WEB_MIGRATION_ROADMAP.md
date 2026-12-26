# نقشه راه مهاجرت به نسخه وب مستقل

> این نقشه راه مختص شاخه feature/independent-web-platform است. شاخه main و نسخه دسکتاپ موجود در این فازها تغییر نمی‌کنند.
> اصل محصول: دو نصب مستقل Windows و Android، هرکدام با Web UI محلی و داده‌های کاملاً جدا.

## تصمیم معماری

- هر Edition روی همان دستگاه اجرا می‌شود؛ رابط از مرورگر همان دستگاه و loopback باز می‌شود.
- Windows و Android هیچ API، دیتابیس، فایل، نشست، حساب یا sync مشترک runtime ندارند.
- فقط کد منبع و قراردادهای domain در مخزن توسعه مشترک‌اند.
- Windows Edition و Android Edition هرکدام process، backend، browser adapter و data root مستقل دارند.
- Cloud backend مشترک و دسترسی یکی از دستگاه‌ها به دیگری در محدوده این پروژه نیست.
- مستند معماری و ممیزی: WEB_ARCHITECTURE.md

## فاز W0 — ممیزی و تثبیت معماری

**وضعیت: DONE — ممیزی مخزن و ثبت تصمیم معماری انجام شد؛ پیاده‌سازی Web آغاز نشده است.**

- [x] ثبت commit پایه شاخه جدید.
- [x] ممیزی وابستگی Tkinter، ApplicationController، TaskManager، BrowserWorker، BrowserManager و ProfileStore.
- [x] شناسایی منطق قابل استفاده مجدد.
- [x] ثبت موانع Web و تفاوت قابلیت‌های Windows/Android.
- [x] تعریف مرز استقلال و معیارهای پذیرش.

## فاز W1 — جداسازی هسته دامنه از رابط و سیستم‌عامل

**وضعیت: DONE — CI موفق، 139 تست.**

- [x] تعریف قراردادهای domain و service مستقل از Tkinter.
- [x] تزریق مسیرهای داده، history repository، clock و browser adapter در worker.
- [x] استخراج task orchestration به ApplicationService.
- [x] حفظ ApplicationController به‌عنوان facade سازگار Tkinter.
- [x] افزودن تست مستقل lifecycle و جداسازی مسیرهای داده.
- [x] اجرای regression suite و بررسی نتیجه CI.

جزئیات: W1_CORE_EXTRACTION.md.

## فاز W2 — امکان‌سنجی مستقل Browser Adapter

**وضعیت: در حال انجام؛ CI کد پایتون موفق است، اما PASS واقعی دستگاه‌ها هنوز تأیید نشده است.**

### Windows
- [x] جداسازی adapter اختصاصی Playwright با capability report.
- [x] اتصال BrowserWorker پیش‌فرض به Windows adapter با حفظ تزریق factory و BrowserManager قدیمی.
- [x] تست lifecycle و رد اجرای adapter روی سیستم‌عامل غیر Windows.
- [x] افزودن smoke test واقعی Chrome با پروفایل موقت و Cookie مصنوعی.
- [x] اجرای smoke test واقعی روی Windows 10 کامپیوتر دوم؛ synthetic_cookie_persisted=true و عدم مراجعه به سایت خارجی تأیید شد.

### Android / Galaxy A54
- [x] ساخت ابزار read-only تشخیص Python/ABI، باینری مرورگر، ماژول‌ها، CDP loopback و WebView DevTools sockets.
- [x] ثبت محدودیت دسترسی Termux به Package Manager و نبود SDK/Gradle کامل در محیط گوشی.
- [x] ایجاد پروژه مستقل Android WebView Probe و workflow ساخت APK در GitHub Actions.
- [x] طراحی آزمون DOM click، Cookie آزمایشی و اتصال loopback به health endpoint محلی Termux.
- [x] ساخت موفق APK در GitHub Actions و دریافت artifact (run 51919313939).
- [ ] نصب و اجرای APK روی Galaxy A54؛ تأیید DOM click.
- [ ] اجرای health server در Termux و تأیید local API.
- [ ] بستن کامل برنامه و اجرای مجدد؛ تأیید Cookie persistence.
- [ ] ثبت گزارش JSON دستگاه و انتخاب Android adapter بر اساس نتایج واقعی.

مستندات: W2_BROWSER_FEASIBILITY.md و W2_ANDROID_WEBVIEW_PROBE.md.

محدودیت مهم: WebView اختصاصی اپ، معادل Playwright روی Chrome Android نیست. موفقیت ساخت APK یا نصب WebView به‌تنهایی معیار PASS دستگاه نیست.

## فاز W3 — API محلی و مدیریت کارها

**وضعیت: پیاده‌سازی اولیه روی شاخه انجام شده؛ تأیید نهایی منوط به CI و تست واقعی Windows است.**

- [x] FastAPI با bind پیش‌فرض فقط روی 127.0.0.1 و middleware بررسی Host/Origin.
- [x] API وضعیت، شروع، توقف و مشاهده کارها با استفاده از ApplicationService و BrowserWorker موجود.
- [x] WebSocket محلی با بازپخش رویدادهای ذخیره‌شده.
- [x] ذخیره پایدار job state در SQLite و تبدیل کارهای فعال به interrupted هنگام restart؛ بدون resume خودکار.
- [x] محدودیت یک Worker فعال در هر نصب و ساخت مسیرها فقط از AppPaths.
- [x] allowlist فرمان‌ها؛ فرمان‌های process، process_one و process_urls از Web API مسدود هستند.
- [x] اجرای موفق CI و regression suite کامل؛ workflow شماره 265 با نتیجه Success.
- [ ] تست عملی API و بازکردن Chrome روی Windows هدف.

جزئیات: W3_LOCAL_API.md. Android در این مرحله متوقف است و Probe آن حذف یا تغییر داده نشده.

## فاز W4 — Web UI واکنش‌گرا

**وضعیت: پیاده‌سازی روی شاخه feature انجام شد؛ تأیید نهایی منوط به CI و تست عملی Windows است.**

- [x] رابط فارسی RTL واکنش‌گرا با HTML/CSS/JavaScript بومی و بدون CDN.
- [x] داشبورد، فهرست کارها، وضعیت زنده و توقف کار.
- [x] فرمان جست‌وجوی کلمه کلیدی و اجرای فیلتر با اعتبارسنجی هسته.
- [x] رجیستری دسته‌بندی‌ها و اعلام شفاف نبود کاتالوگ شهری ۲۳۶ گره در مسیر داده.
- [x] مدیریت پروفایل‌های مستقل نسخه وب با manifest مجزا از نسخه دسکتاپ.
- [x] نمایش نتایج JSONL و دریافت JSONL/Excel در محدوده پروفایل.
- [x] حفظ کنترل Host/Origin و محدودیت loopback.
- [x] اصلاح مسیر جزئیات استخراج‌شده و تزریق نام پروفایل به Worker.
- [x] تست‌های API و static UI به مجموعه آزمون افزوده شد.
- [ ] تأیید عملی بازشدن Chrome و استخراج واقعی در Windows هدف.
- [ ] تأیید تعداد و کیفیت رکوردها و خروجی Excel/JSONL روی داده واقعی.

جزئیات: W4_WEB_UI.md.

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
