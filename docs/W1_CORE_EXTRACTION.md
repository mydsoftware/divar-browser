# گزارش فاز W1 — جداسازی هسته دامنه و سرویس‌ها

## خروجی معماری

- `core/ports.py`: قراردادهای مستقل از پلتفرم برای BrowserAdapter، session، repository، clock و worker.
- `core/paths.py`: مسیرهای قابل تزریق و مجزا برای هر نصب و هر پروفایل؛ هیچ مسیر runtime در این ماژول به مسیر مخزن وابسته نیست.
- `core/services.py`: orchestration مستقل از Tkinter برای start/stop، command/decision و event queue.
- `core/controller.py`: facade سازگار برای رابط Tkinter که سرویس مستقل را مصرف می‌کند.
- `core/tasks.py`: چرخه عمر worker با امکان تزریق thread factory.
- `core/settings.py`: ذخیره اتمیک تنظیمات و حذف runtime keys؛ مسیر پیش‌فرض معتبر و قابل تزریق.

## سازگاری و محدوده

- قرارداد tuple-compatible رویدادها و فرمان‌ها حفظ شده است.
- امضای سازنده پیش‌فرض `ApplicationController(worker_factory=None)` حفظ شده است.
- BrowserWorker همچنان worker فعلی Windows را اجرا می‌کند؛ factoryهای browser و history قابل تزریق‌اند.
- این فاز Playwright/Chromium را برای Android تأیید نمی‌کند. فقط قرارداد adapter تعریف شده است.
- هیچ Web API، UI یا sync بین Editionها در W1 اضافه نشده است.

## مرزهای استقلال داده

هر نصب باید `AppPaths` را با data root مختص همان Edition بسازد. شناسه پروفایل اعتبارسنجی می‌شود و مسیرهای دیتابیس، تنظیمات، نشست مرورگر، خروجی‌ها و فایل‌های consent از یک ریشه واحد مشتق می‌شوند.

## آزمون‌ها

تست‌های جدید سرویس lifecycle، حفظ قرارداد command/decision و جداسازی مسیر پروفایل را پوشش می‌دهند. نتیجه قطعی regression suite در این گزارش پس از اجرای GitHub Actions ثبت می‌شود؛ وجود تست یا commit به‌تنهایی اثبات اجرای موفق نیست.
