# W3 — API محلی و مدیریت کارها (Windows)

## دامنه
این فاز یک API محلی روی \`127.0.0.1:8765\` می‌سازد و از \`ApplicationService\` و \`BrowserWorker\` موجود استفاده می‌کند. هیچ موتور مرورگر دومی ایجاد نمی‌شود. رابط Tkinter حفظ می‌شود. اجرای Android در این فاز متوقف و فایل‌های Probe آن دست‌نخورده باقی می‌مانند.

## اجرا

\`\`\`powershell
.\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt
.\\.venv\\Scripts\\python.exe -m webapp.run
\`\`\`

نشانی health: \`http://127.0.0.1:8765/api/health\`

ریشه داده پیش‌فرض: \`%LOCALAPPDATA%\\MYD\\DivarBrowser\\Windows\`

## API

- \`GET /api/health\`
- \`GET /api/jobs\`
- \`POST /api/jobs\` — شروع Worker با \`group_url\`، \`profile_id\` اختیاری، \`max_ads_per_run\` و \`headless\`
- \`GET /api/jobs/{job_id}\`
- \`POST /api/jobs/{job_id}/commands\` — فقط \`diagnose\`، \`collect\`، \`extract_details\`، \`run_filter\` و \`keyword_search\`
- \`POST /api/jobs/{job_id}/stop\`
- \`WS /api/events?after=<event_id>&job_id=<optional>\` — بازپخش رویدادهای ذخیره‌شده در SQLite

فرمان‌های پردازش/ارسال پیام (\`process\`، \`process_one\` و \`process_urls\`) از API قابل فراخوانی نیستند. ارسال پیام در W3 غیرفعال است.

## امنیت و بازیابی

- Uvicorn فقط روی loopback bind می‌شود.
- Host فقط \`127.0.0.1\` یا \`localhost\` است؛ Origin در صورت وجود باید HTTP و دقیقاً هم‌مبدأ با Host باشد.
- CORS عمومی تعریف نشده است.
- URL شروع باید HTTPS و متعلق به \`divar.ir\` یا زیردامنه آن باشد.
- شناسه پروفایل از طریق \`AppPaths.profile()\` اعتبارسنجی می‌شود؛ مسیر دلخواه از API دریافت نمی‌شود.
- SQLite با اتصال مستقل در هر عملیات، WAL و event journal استفاده می‌کند.
- کارهای فعال در شروع مجدد \`interrupted\` می‌شوند و خودکار Resume نمی‌شوند.
- فقط یک Worker در هر نصب مجاز است.
- متن پیام، مسیرهای runtime و اطلاعات session در رکورد تنظیمات Job ذخیره نمی‌شوند.

## تست

\`\`\`powershell
.\\.venv\\Scripts\\python.exe -m unittest tests.test_webapp -v
.\\.venv\\Scripts\\python.exe -m unittest discover -s tests -v
\`\`\`
