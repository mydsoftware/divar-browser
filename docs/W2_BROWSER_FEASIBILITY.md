# گزارش فاز W2 — امکان‌سنجی Browser Adapter

## وضعیت فعلی

- Windows: adapter مشخص و مستقل برای Playwright persistent context اضافه شد؛ اجرای واقعی روی Windows هدف هنوز باید با smoke test دستگاه تأیید شود.
- Android/Termux: نتیجه عملی روی Galaxy A54 هنوز در دسترس نیست؛ بنابراین هیچ ادعای سازگاری Playwright یا Chromium ثبت نمی‌شود.
- Android probe فقط اطلاعات runtime و endpointهای loopback را می‌خواند و هیچ package یا مرورگری نصب/اجرا نمی‌کند.

## Windows Adapter

مسیر: `platform_adapters/windows_playwright.py`

- فقط روی Windows اجرا می‌شود و در سیستم‌عامل دیگر با خطای روشن متوقف می‌شود.
- پروفایل persistent متعلق به نصب را به BrowserManager فعلی می‌دهد.
- headless/headful، channel، viewport و آرگومان‌های مرورگر قابل تنظیم‌اند.
- ورود دستی و حفظ نشست در همان user-data-dir امکان‌پذیر است؛ هیچ کوکی یا نشست بین دستگاه‌ها انتقال نمی‌یابد.
- BrowserManager قبلی برای سازگاری نسخه Tkinter حفظ شده است.

### Smoke test پیشنهادی Windows

از ریشه مخزن و در PowerShell اجرا شود:

```powershell
py -3 -m unittest tests.test_browser_manager tests.test_platform_adapters -v
py -3 tools/windows_browser_smoke.py
```

اسکریپت دوم Chrome واقعی را با یک پروفایل موقت باز می‌کند، فقط به `about:blank` می‌رود و ماندگاری یک cookie آزمایشی محلی را پس از بستن و بازکردن مجدد context بررسی می‌کند. پروفایل کاربر دست‌کاری نمی‌شود و هیچ سایت خارجی باز نمی‌شود. نتیجه باید شامل `synthetic_cookie_persisted: true` باشد.

## Android / Termux

### واقعیت فنی

Playwright Python برای کنترل مرورگرهای پشتیبانی‌شده در پلتفرم‌های دسکتاپ/سرور طراحی شده است. وجود wheel یا نصب شدن ماژول در Termux اثبات نمی‌کند که Chromium قابل اجرا یا قابل کنترل روی Android در دسترس است. به‌خصوص مرورگر Chrome نصب‌شده از Play Store، به‌طور پیش‌فرض یک CDP loopback endpoint عمومی برای برنامه Termux ارائه نمی‌کند.

راه‌های بررسی‌شونده:

1. **Chromium بومی در Termux:** فقط اگر binary سازگار با ABI و کتابخانه‌های سیستم واقعاً قابل اجرا باشد؛ سپس باید Playwright بتواند آن را launch کند.
2. **CDP محلی:** فقط اگر یک browser/WebView endpoint واقعی روی loopback یا socket قابل دسترس باشد و اتصال از Termux به آن اثبات شود. فعال بودن remote debugging از طریق ADB روی رایانه دیگر، به‌تنهایی این شرط را برآورده نمی‌کند.
3. **Android WebView wrapper اختصاصی:** گزینه جایگزین در صورت نبود browser قابل launch؛ نیازمند اپ Android کوچک با WebView و پل کنترل محدود و امن است. این مسیر معادل Playwright روی Chrome Android نیست و باید جداگانه طراحی شود.

### اجرای Probe روی Galaxy A54

فایل `tools/android_browser_probe.py` را به گوشی منتقل کنید یا از clone مخزن در Termux اجرا کنید:

```bash
pkg update
pkg install python git
git clone -b feature/independent-web-platform https://github.com/mydsoftware/divar-browser.git
cd divar-browser
python tools/android_browser_probe.py > android-browser-probe.json
```

فایل خروجی فقط شامل اطلاعات عمومی runtime، مسیر باینری‌های مرورگر، وجود ماژول‌ها و پاسخ endpointهای DevTools روی 127.0.0.1 است. آن را بدون تغییر به‌عنوان خروجی W2 ارسال کنید. هیچ cookie، رمز یا محتوای صفحه جمع‌آوری نمی‌شود.

### معیار انتخاب Android Adapter

- **PASS Chromium:** binary روی همان گوشی اجرا شود، Playwright بتواند persistent context بسازد، صفحه آزمایشی را باز کند و DOM را بخواند؛ سپس بسته‌شدن و بازگشایی context، پروفایل را حفظ کند.
- **PASS CDP:** endpoint واقعاً از Termux قابل دسترسی باشد، Playwright با `connect_over_cdp` وصل شود، صفحه را کنترل کند و پس از restart browser وضعیت نشست مورد انتظار حفظ شود.
- **PASS WebView:** wrapper اختصاصی Android با WebView قابل اتکا ساخته و bridge آن با محدودیت origin، دسترسی حداقلی و lifecycle آزمایش شود.
- **FAIL/INCONCLUSIVE:** صرف نصب موفق Python/Playwright، وجود Chrome در گوشی، یا پاسخ‌ندادن پورت‌ها، به معنی سازگاری نیست.

## نتیجه CI

GitHub Actions run `51917575148` با وضعیت Success؛ compileall موفق و 142 تست از 142 تست با نتیجه OK. این CI تست‌های adapter و سازگاری کد را تأیید می‌کند، نه اجرای واقعی Chrome روی Windows یا Android.

## محدودیت اجرای فعلی

این محیط دسترسی اجرایی به Galaxy A54 و Windows desktop کاربر ندارد. بنابراین CI فقط تست‌های واحد adapter و probe را اجرا می‌کند. آزمون نهایی Android و Chrome واقعی Windows باید روی دستگاه‌های هدف انجام شود و نتیجه آن با خروجی ثبت‌شده تأیید شود.
