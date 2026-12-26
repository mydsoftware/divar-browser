# آزمون مستقل Android WebView — فاز W2

## هدف
این APK یک feasibility spike مستقل است و هنوز بخشی از Android Edition یا منطق استخراج Divar نیست. ساخت آن با GitHub Actions انجام می‌شود تا نصب Android SDK و Gradle روی Termux لازم نباشد.

## آزمون‌های APK
- بازکردن یک صفحه HTML محلی با origin آزمایشی ثابت.
- اجرای کلیک DOM از طریق API بومی WebView و تأیید نتیجه JavaScript.
- بررسی Cookie آزمایشی WebView؛ اجرای اول Cookie را ایجاد می‌کند و اجرای بعدی باید آن را از storage قبلی بخواند.
- درخواست GET فقط‌خواندنی به http://127.0.0.1:8765/health برای اثبات دسترسی اپ Android به سرویس loopback متعلق به Termux.
- ذخیره گزارش android-webview-probe.json در حافظه خصوصی اپلیکیشن.

## مرزهای امنیتی
- هیچ addJavascriptInterface تعریف نشده است؛ صفحه JavaScript به APIهای Java دسترسی مستقیم ندارد.
- JavaScript فقط برای صفحه آزمایشی فعال است.
- File access و content access غیرفعال‌اند.
- Mixed content مسدود است.
- ناوبری به host خارجی مسدود است.
- سرور Termux فقط روی 127.0.0.1 bind می‌شود و endpoint فقط GET /health را پاسخ می‌دهد.
- این APK هیچ سایت خارجی، حساب کاربری، Cookie واقعی یا اطلاعات Divar را لمس نمی‌کند.

## ساخت
Workflow: .github/workflows/android-webview-probe.yml
Artifact: myd-android-webview-probe-debug
خروجی APK: app-debug.apk

## اجرای روی Galaxy A54
1. APK را از GitHub Actions > آخرین اجرای Android WebView Probe APK > Artifacts دریافت و نصب کنید.
2. در Termux، در ریشه مخزن اجرا کنید: python tools/android_probe_server.py
3. برنامه MYD WebView Probe را باز کنید؛ انتظار DOM click: PASS و Termux local API: PASS است.
4. برنامه را کاملاً ببندید و دوباره باز کنید. انتظار می‌رود Cookie از اجرای قبلی: PASS نمایش داده شود.
5. گزارش JSON در حافظه خصوصی اپ با نام android-webview-probe.json ذخیره می‌شود؛ UI نیز نتایج اصلی را نمایش می‌دهد.

## معیار پذیرش
- CI: APK با موفقیت build و artifact منتشر شود.
- دستگاه: DOM click و local API هر دو PASS باشند.
- پایداری: پس از force-stop و اجرای مجدد، Cookie آزمایشی قبلی قابل خواندن باشد.
- صرف build موفق یا وجود WebView نصب‌شده، معادل PASS دستگاه نیست.

## محدودیت
این آزمون از WebView اختصاصی اپ استفاده می‌کند و Playwright یا کنترل Chrome نصب‌شده را اثبات نمی‌کند. اتصال به FastAPI واقعی در فاز API محلی انجام می‌شود؛ endpoint فعلی یک HTTP health probe کوچک و فقط‌خواندنی برای جداسازی مسئله loopback است.
