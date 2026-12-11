## تست واقعی Jev انجام شد — نتیجه: کار می‌کند، ولی جادو نیست

### مدل نصب و اجرا شد (واقعی، روی همین مک M4)
- `chaoliangUNSW/Jev-Style-0.8B-Decision-v3-MLX` با `precision="8bit"` (۰٫۸GB، Apache-2.0) — دانلود+لود اول 138s، لودهای بعدی از cache ‏۱٫۶–۹s، latency حدود ‏۰٫۵s به‌ازای هر توییت.
- sanity کارت مدل: `"I was charged twice…"` → billing ‏**0.891** در برابر technical ‏0.045 ✓

### اسکرول واقعی در توییتر شما (Apple Events JS فعال بود ✓)
تب `x.com/home` در Chrome شما باز شد (باز مانده)، اسکرول کردم و **۱۴ توییت** خواندم. قبل از اینکه مدل را روی توییت‌ها اجرا کنم، ۴ سناریو را از علایقتان تعریف کردم: `ocr.evaluation`، `model.release`، `oss.tool`، `security.alert` (+ `none` برای تبلیغ/شخصی/سرگرمی). بعد دوباره اسکرول کردم: **۲۵ توییت تازه‌ی کاملاً unseen**. لیبل انسانی را خودم قبل از اجرای مدل ثبت کردم.

### نتیجه دو اجرا (۳۹ توییت)

| Batch | Jev ‏8-bit | rules-only |
| --- | --- | --- |
| batch1 ‏(۱۴) | 10/14 = 71% | 13/14 = 93% |
| batch2 ‏(۲۵، unseen) | 16/25 = 64% | 21/25 = 84% |

**ضعف‌های واقعی Jev:** روی فارسی ضعیف‌تر است (۳ خطا)، تبلیغات را `oss.tool` تشخیص می‌دهد (۵ false positive)، و یک لیست دانلود مدل را `none` زد. در عوض روی توییت‌های انگلیسی مدل/امنیتی که keywordهای rules ندارند درست عمل کرد. نکته‌ی معماری مهمی هم پیدا شد: با descriptionهای generic هیچ‌وقت از `none` جلو نمی‌افتد — برای همین فیلد `description` به Playbook اضافه شد و آداپتور از آن استفاده می‌کند (تست RED→GREEN دارد).

### در کد چه ساخته شد
`JevEngine` پشت `DecisionEnginePort` (lazy-load، candidate-only، abstain زیر threshold ‏0.5، خطای تایپ‌شده‌ی per-item، unload)، کانفیگ `decision.engine: jev-mlx` (contracts regen شد)، اکسترا اختیاری `uv sync --extra jev`. گیت‌ها: `check` ✅، fast ‏19 ✅، contract ‏23 ✅، security ‏15 ✅، dom ‏22 ✅، release-gate ✅ — و push شد: `61cffdb` روی https://github.com/abolfazl-moeini/productive-x

گزارش کامل: `docs/JEV_REAL_TEST.md` (داده‌ی توییت‌ها در ریپو کامیت نشده‌اند).

### درباره نصب extension روی Chrome شما
برای تست اسکرول بالا **لازم نبود** (Apple Events کافی بود). ولی اگر می‌خواهید جریان واقعی popup/chip داخل Chrome خودتان کار کند، بله باید نصب کنید — دقیقاً این کارها:
1. `uv run pxx serve` را اجرا کنید (با `decision.engine: jev-mlx` در config اگر می‌خواهید Jev تصمیم بگیرد)
2. در Chrome بروید `chrome://extensions` → Developer mode → **Load unpacked** → پوشه‌ی `apps/extension`
3. `uv run pxx install-host --browser chrome --extension-id <id>` (id را از همان صفحه بردارید)
4. روی popup، Grant برای `x.com` و بعد Capture — چیپ‌ها روی توییت‌ها ظاهر می‌شوند

اگر خواستید، بگویید تا همین جریان extension را هم روی Chrome شما قدم‌به‌قدم تست کنیم (آن‌وقت نصب extension لازم می‌شود).
