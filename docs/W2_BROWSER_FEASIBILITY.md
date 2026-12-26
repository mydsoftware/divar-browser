# گزارش فاز W2 — امکان‌سنجی Browser Adapter

## وضعیت فعلی

- Windows: adapter مشخص و مستقل برای Playwright persistent context اضافه شد؛ اجرای واقعی روی Windows هدف هنوز باید با smoke test دستگاه تأیید شود.
- Android/Termux: روی Galaxy A54، Python 3.14.11 و Java 21 موجود است؛ Android SDK کامل و Gradle در Termux موجود نیستند. فراخوانی‌های dumpsys و pm نیز با محدودیت مجوز/Failed transaction روبه‌رو شده‌اند. این خروجی‌ها نبودن WebView یا Chrome را اثبات نمی‌کنند.
- وجود Chrome و WebView در package list قبلی مشاهده شده است، اما قابلیت کنترل آن‌ها از Termux اثبات نشده است.
- مسیر منتخب feasibility: APK مستقل Android WebView Probe که با GitHub Actions ساخته می‌شود.

## Windows Adapter

مسیر: platform_adapters/windows_playwright.py

- فقط روی Windows اجرا می‌شود و در سیستم‌عامل دیگر با خطای روشن متوقف می‌شود.
- پروفایل persistent متعلق به نصب را به BrowserManager فعلی می‌دهد.
- headless/headful، channel، viewport و آرگومان‌های مرورگر قابل تنظیم‌اند.
- ورود دستی و حفظ نشست در همان user-data-dir امکان‌پذیر است؛ هیچ کوکی یا نشست بین دستگاه‌ها انتقال نمی‌یابد.
- BrowserManager قبلی برای سازگاری نسخه Tkinter حفظ شده است.

### Smoke test پیشنهادی Windows

از ریشه مخزن و در PowerShell اجرا شود:

    py -3 -m unittest tests.test_browser_manager tests.test_platform_adapters -v
    py -3 tools/windows_browser_smoke.py

اسکریپت دوم Chrome واقعی را با یک پروفایل موقت باز می‌کند، فقط به about:blank می‌رود و ماندگاری یک cookie آزمایشی محلی را پس از بستن و بازکردن مجدد context بررسی می‌کند. پروفایل کاربر دست‌کاری نمی‌شود و هیچ سایت خارجی باز نمی‌شود. نتیجه باید شامل synthetic_cookie_persisted: true باشد.

## Android WebView Probe

مستند کامل: W2_ANDROID_WEBVIEW_PROBE.md

پروژه مستقل در android-webview-probe قرار دارد و به منطق استخراج Divar متصل نیست. Workflow مربوطه:

    .github/workflows/android-webview-probe.yml

Artifact مورد انتظار: myd-android-webview-probe-debug

آزمون‌ها:
1. بازشدن صفحه HTML آزمایشی در WebView.
2. اجرای کلیک DOM از طریق evaluateJavascript و ثبت نتیجه.
3. ایجاد Cookie مصنوعی در اجرای اول و بررسی آن پس از اجرای مجدد برنامه.
4. درخواست native HTTP GET به 127.0.0.1:8765/health که توسط اسکریپت Termux پاسخ داده می‌شود.
5. ذخیره گزارش JSON در حافظه خصوصی اپ.

هیچ addJavascriptInterface تعریف نشده است. File access و content access غیرفعال‌اند، mixed content مسدود است و ناوبری به host خارجی رد می‌شود. health server فقط روی loopback bind می‌شود و endpoint فقط‌خواندنی دارد.

### اجرای سرور آزمایشی در Termux

از ریشه مخزن:

    python tools/android_probe_server.py

سرویس فقط روی 127.0.0.1:8765 گوش می‌دهد. سپس APK را اجرا کنید.

### معیار پذیرش Android

- CI: build موفق و artifact قابل دریافت.
- دستگاه: DOM click برابر PASS.
- دستگاه: Termux local API برابر PASS.
- اجرای مجدد کامل برنامه: Cookie از اجرای قبلی برابر PASS.

این WebView Probe، کنترل Chrome نصب‌شده یا سازگاری Playwright را اثبات نمی‌کند. اگر آزمون موفق باشد، فقط feasibility استفاده از WebView اختصاصی اپ تأیید می‌شود.

## نتیجه CI پایتون

GitHub Actions run 51917689706 با وضعیت Success؛ این CI مربوط به تست‌های پایتون است، نه build APK یا اجرای واقعی روی دستگاه.

## محدودیت اجرای فعلی

محیط اجرا به Galaxy A54 و Windows desktop کاربر دسترسی مستقیم ندارد. تست واقعی نصب، DOM، loopback و Cookie باید روی گوشی/رایانه هدف انجام شود.


## نتیجه APK آزمایشی Android

GitHub Actions run 51919313939 با وضعیت Success؛ هر دو مرحله Build debug APK و Upload APK موفق شدند. Artifact با نام myd-android-webview-probe-debug در دسترس است و تا 2027-01-09 اعتبار دارد. این نتیجه فقط ساخت APK را تأیید می‌کند؛ DOM، اتصال Termux loopback و Cookie persistence هنوز باید روی Galaxy A54 اجرا و تأیید شوند.

Regression CI برای commit 296cba954b4bc13bd4558e921184d03c9f90e019 نیز موفق بود: 144 تست از 144 تست.
