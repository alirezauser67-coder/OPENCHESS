# OPENCHESS ♞ — سالن شطرنج محلی با AI

> 📖 **English Version:** [READMEEN.md](READMEEN.md) — Full details in English can be found in this file.

**OPENCHESS** یک بازی شطرنج محلی است که در آن برابر یک مدل زبانی محلی (سازگار با API انتهایی OpenAI) بازی میکنید. تمام افکار AI بهصورت زنده (stream) نمایش داده میشود، میتوانید با حریف خود چت کنید، تاریخچه مکالمات را ببینید، و حتی اگر AI اشتباه کرد، از او بخواهید حرکتش را پس بگیرد.

### پیشنیازها
- Python 3.10 یا بالاتر (Windows / macOS / Linux)
- یک سرور محلی سازگار با OpenAI (مانند Ollama، llama.cpp، vLLM یا LM Studio) که مدل متنی یا vision ارائه دهد

### نصب و اجرا

```powershell
git clone https://github.com/alirezauser67-coder/OPENCHESS.git
cd OPENCHESS
python -m venv .venv
.\.venv\Scripts\Activate.ps1      # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy config.example.json config.json
python app.py
```

در ویندوز میتوانید روی **`start.cmd`** هم دوبار کلیک کنید.

پس از اجرا آدرس چاپشده در ترمینال را باز کنید: معمولاً `http://127.0.0.1:8080`. اگر پورت 8080 توسط سرور LLM شما اشغال باشد، برنامه بهصورت خودکار پورت بعدی (8081 و ...) را انتخاب میکند.

> حتماً `ai.base_url` و `ai.model` در `config.json` را مطابق سرور محلی خود تنظیم کنید.

### تنظیمات
- **`config.json`** — تنظیمات سرور، مدل، دو حالت Visionless/Vision، حافظه و رابط کاربری.
- **`config.example.json`** — نمونه کامل تنظیمات؛ آنرا کپی کرده و ویرایش کنید.
- **`prompts.json`** — قالبهای پرامپت قابلویرایش.
- چرخدنده بالای صفحه (**Settings**) بیشتر تنظیمات را بدون ریاستارت تغییر میدهد و در `config.json` ذخیره میکند.

تنظیمات مهم حافظه:

| کلید | پیشفرض | توضیح |
| --- | --- | --- |
| `full_context` | `true` | تمام افکار و چت قبلی بهصورت پیامهای واقعی مکالمه ارسال میشود (خلاصهسازی ندارد). |
| `plan_handoff` | `true` | AI بعد از هر حرکت یک «برنامه» مینویسد و در حرکت بعد آنرا میخواند. |
| `ai_can_ask_undo` | `true` | AI میتواند اعتراف کند اشتباه کرده و اجازه پسگرفتن حرکتش را بخواهد. |
| `force_undo_enabled` | `false` | دکمه قرمز Force undo را نشان میدهد (پسگرفتن بدون پرسیدن AI). |
| `remember_plan`, `memory_turns`, `memory_chars` | `true`, `3`, `1000` | حافظه قدیمی متنی، فقط زمانی که `full_context` خاموش باشد. |

### قابلیت‌ها
- **دو حالت:** Visionless (متن + FEN + حرکتهای مجاز) و Vision (تصویر تخته چاپشده توسط سرور).
- **حافظه کامل مکالمه:** AI همان بازیکن ثابت است، افکار و چت قبلی خود را میبیند و برنامهاش را دنبال میکند.
- **Table Talk:** چت درونبازی با همان AI؛ درخواست پسگرفتن حرکت، تغییر برنامه و پاسخ فارسی (دکمه فارسی).
- **اعتراف به اشتباه:** AI میپرسد «میخواهی حرکتش را پس بگیرم؟» و شما با دکمه YES/NO تصمیم میگیرید.
- **دکمه Undo:** پیامی در چت مینویسد و از AI میخواهد حرکت شما را پس بگیرد؛ AI خودش تصمیم میگیرد (حالت generous/stubborn).
- **دکمه قرمز Force undo (غیرفعال پیشفرض):** زیر تخته؛ حرکت شما را بیصدا و بدون پرسیدن AI پس میگیرد. از Settings → Board & interface فعالش کنید.
- **پیام آخر بازی:** در برنده/بازنده بودن، AI یک جمله طنز و rage-bait مینویسد.
- **پنل Thinking:** نمایش زنده reasoning، تلاشهای مجدد، و ذخیره تاریخچه با کلید `H`.

### کلیدهای میانبر
`N` بازی جدید · `F` چرخش تخته · `U` درخواست پسگرفتن از AI · `H` تاریخچه · `Esc` بستن پنجره

### ساختار پروژه
```text
OPENCHESS/
├─ app.py                      FastAPI، SSE، انتخاب خودکار پورت
├─ config.json / config.example.json
├─ prompts.json                قالبهای پرامپت
├─ start.cmd                   اجرای سریع در ویندوز
├─ chess_ai/                   تنظیمات، پرامپتها، کلاینت LLM، بازی، رندر تخته
├─ static/                     رابط کاربری (HTML/CSS/JS)
└─ tests/                      تستها (بدون نیاز به LLM خارجی)
```

### تستها
```powershell
python -m pytest tests/ -q
```

### عیب‌یابی
- **Local AI offline:** سرور LLM را اجرا یا `ai.base_url` را اصلاح کنید.
- **Vision encoder unavailable:** مدل vision بارگذاری نشده است؛ از Visionless استفاده کنید یا مدل multimodal تنظیم کنید.
- **تغییرات config اعمال نشد:** `python app.py` را ریاستارت کنید (یا از Settings استفاده کنید).

📖 **نسخه انگلیسی این توضیحات در فایل [READMEEN.md](READMEEN.md) قرار دارد.**
