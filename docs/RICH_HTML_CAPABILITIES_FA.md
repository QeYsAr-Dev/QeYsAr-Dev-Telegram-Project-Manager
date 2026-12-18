# راهنمای کامل قابلیت‌های Rich HTML تلگرام در QeYsAr Project Manager

## نمای کلی

این ماژول از Rich HTML رسمی Telegram Bot API برای ساخت پیام‌های ساختاریافته استفاده می‌کند. قابلیت‌ها در ۱۸ گروه ارائه شده‌اند و ۱۹ قالب آماده برای شروع وجود دارد.

| گروه | قابلیت‌ها |
|---|---|
| ۱. قالب‌بندی متن | Bold، Italic، Underline، Strikethrough، Mark، Subscript، Superscript و Spoiler |
| ۲. لینک‌ها و Anchor | HTTPS، ایمیل، تلفن، منشن کاربر، لینک داخلی و Anchor نام‌گذاری‌شده |
| ۳. ارجاع‌ها | `tg-reference` و پیوند به محل ارجاع |
| ۴. ایموجی و زمان | Custom Emoji و زمان Unix با قالب |
| ۵. ساختار متن | H1 تا H6، Paragraph، Footer و Divider |
| ۶. کد | Inline Code، Preformatted و تعیین زبان در بلوک کد |
| ۷. فهرست‌ها | Bullet، Ordered، حروفی، رومی، nested list و Checkbox |
| ۸. نقل‌قول‌ها | Blockquote، Expandable Blockquote و Pull Quote با Credit |
| ۹. جزئیات بازشونده | Details/Summary با حالت باز یا بسته اولیه |
| ۱۰. جدول | Bordered، Striped، Compact، Caption، Align، Valign و Row/Column Span |
| ۱۱. فرمول | LaTeX درون‌خطی و بلوکی |
| ۱۲. تصویر | Photo، Caption، Credit و Media Spoiler |
| ۱۳. ویدئو و انیمیشن | Video، GIF/Animation و Caption |
| ۱۴. صوت و سند | Audio، Voice-note-compatible audio media و Document |
| ۱۵. کلاژ | Collage چندرسانه‌ای |
| ۱۶. اسلایدشو | Slideshow چندرسانه‌ای |
| ۱۷. نقشه | مختصات جغرافیایی، Zoom و Caption |
| ۱۸. دکمه | URL، Callback Data، Login URL، Inline Query، Copy Text، Disabled و چهار استایل Primary/Success/Danger/Link |

## نمونه‌های آماده

قالب‌های زیر در `/htmltemplates` قابل انتخاب‌اند:

1. Article / News
2. Text Styles
3. Links and Anchors
4. References
5. Custom Emoji and Time
6. Code Blocks
7. Lists and Checklist
8. Quotations
9. Expandable Details
10. Advanced Table
11. LaTeX Math
12. Photo and Caption
13. Video and Animation
14. Audio and Document
15. Media Collage
16. Slideshow
17. Map and Location
18. Interactive Buttons
19. Complete Rich Post

## محدودیت‌های معتبرسازی

اعتبارسنج، تگ‌های خارج از allowlist، attributeهای ناشناخته، event handlerهای HTML، آدرس‌های `javascript:`، نام‌گذاری entityهای غیرمجاز، ساختار ناسازگار تگ‌ها، دکمه‌های مخصوص چت خصوصی، جدول بیشتر از ۲۰ ستون، بیش از ۵۰۰ بلوک، بیش از ۵۰ بلوک رسانه، تو در تویی بیشتر از ۱۶ سطح و محتوای بیش از ۳۲٬۷۶۸ بایت UTF-8 را رد می‌کند.

اعتبارسنجی سمت برنامه جایگزین اعتبارسنجی خود Telegram Bot API نیست؛ تلگرام در زمان ارسال، نوع فایل، URL رسانه، شناسه ایموجی، دسترسی‌ها و سایر محدودیت‌های اجرایی را نیز بررسی می‌کند.

## نکات مربوط به ظاهر

Rich HTML از قالب‌بندی‌های تعریف‌شده در Telegram پشتیبانی می‌کند، نه استایل‌دهی آزاد وب. این ماژول امکان انتخاب CSS color، font family، gradient، shadow یا pixel layout دلخواه را اضافه نمی‌کند؛ چنین مواردی توسط قالب Rich HTML رسمی پشتیبانی نمی‌شوند.

## نکات دکمه‌ها

- `url` برای لینک عمومی مناسب است.
- `copy_text` متن را در کلیپ‌بورد کاربر کپی می‌کند.
- `callback_data` رویداد را به Bot می‌فرستد؛ برای اجرای یک عمل واقعی، برنامه باید Handler متناظر داشته باشد.
- `switch_inline_query*` به Inline Mode نیاز دارد.
- `login_url` به پیکربندی دامنه در BotFather نیاز دارد.
- `web_app` فقط برای چت خصوصی است و در انتشار کانال رد می‌شود.

## نکات رسانه

URLهای نمونه صرفاً Placeholder هستند. برای انتشار واقعی باید نشانی مستقیم و عمومی فایل را قرار دهید. مسیر HTML این بسته، آپلود فایل از دیسک یا انتخاب `file_id` موجود در Telegram را به‌تنهایی به رابط نویسنده اضافه نمی‌کند. برای ارجاع‌های `tg://photo`, `tg://video`, `tg://audio`, `tg://document` باید آرایه `InputRichMessage.media` نیز توسط مسیر ارسال مقداردهی شود؛ این کار در این نسخه از Composer انجام نشده است.
