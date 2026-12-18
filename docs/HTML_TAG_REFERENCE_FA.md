# مرجع تگ‌ها و ویژگی‌های Telegram Rich HTML

این مرجع برای قابلیت انتشار دائمی پیام Rich HTML با `sendRichMessage` است. این زبان HTML مرورگر نیست؛ CSS، `style=`, رنگ آزاد متن، فونت دلخواه، سایه، گرادیان و چیدمان پیکسلی پشتیبانی نمی‌شوند.

## قالب‌بندی درون‌خطی

| تگ | کاربرد | Attribute مجاز |
|---|---|---|
| `<b>`, `<strong>` | ضخیم | ندارد |
| `<i>`, `<em>` | مورب | ندارد |
| `<u>`, `<ins>` | زیرخط | ندارد |
| `<s>`, `<strike>`, `<del>` | خط‌خورده | ندارد |
| `<code>` | کد درون‌خطی | `class` فقط درون `pre` و با مقدار `language-NAME` |
| `<mark>` | برجسته‌سازی | ندارد |
| `<sub>`, `<sup>` | زیرنویس و بالانویس | ندارد |
| `<tg-spoiler>` | متن اسپویلر | ندارد |
| `<a>` | لینک یا Anchor | `href` یا `name` |
| `<tg-reference>` | متن ارجاعی | `name` |
| `<tg-emoji>` | ایموجی سفارشی | `emoji-id` عددی |
| `<tg-time>` | تاریخ/زمان قالب‌بندی‌شده | `unix`, `format` |
| `<tg-math>` | فرمول LaTeX درون‌خطی | ندارد |

## ساختار و بلوک‌ها

| تگ | کاربرد | Attribute مجاز |
|---|---|---|
| `<h1>` تا `<h6>` | شش سطح تیتر | ندارد |
| `<p>` | پاراگراف | ندارد |
| `<pre>` و `<code>` | بلوک کد | `class="language-python"` روی code تو‌در‌تو |
| `<footer>` | پانوشت/اعتبار انتهای پیام | ندارد |
| `<hr/>` | جداکننده | ندارد |
| `<br/>` | رفتن به خط بعد | ندارد |
| `<ul>`, `<ol>`, `<li>` | فهرست ساده و شماره‌ای | `ol`: `start`, `type`, `reversed`; `li`: `value`, `type` |
| `<input type="checkbox">` | چک‌لیست درون `li` | `type`, `checked` |
| `<blockquote>` | نقل‌قول | `expandable` |
| `<aside>` و `<cite>` | نقل‌قول برجسته و اعتبار | ندارد |
| `<details>` و `<summary>` | بخش بازشونده | `details`: `open` |
| `<tg-math-block>` | فرمول LaTeX بلوکی | ندارد |
| `<a name="...">` | Anchor مقصد لینک داخلی | `name` |

## جدول‌ها

`<table>`, `<caption>`, `<tr>`, `<th>`, `<td>` پشتیبانی می‌شوند. ویژگی‌های جدول: `bordered`, `striped`, `compact`. ویژگی‌های سلول: `align="left|center|right"`, `valign="top|middle|bottom"`, `colspan`, `rowspan`. هر جدول حداکثر ۲۰ ستون دارد و سلول‌ها فقط قالب‌بندی درون‌خطی می‌پذیرند.

## رسانه

`<figure>`, `<figcaption>`, `<img>`, `<video>`, `<audio>`, `<tg-document>`, `<tg-map>`, `<tg-collage>` و `<tg-slideshow>` پشتیبانی می‌شوند. ویژگی‌های مهم: `src` برای رسانه، `alt` و `tg-spoiler` برای تصویر، `lat`, `long`, `zoom`, `width`, `height` برای نقشه. آدرس رسانه باید URL مستقیم HTTP یا HTTPS باشد. فایل‌های محلی و شناسه‌های `file_id` در این رابط Composer آپلود نمی‌شوند.

## دکمه‌های داخل پیام

`<tg-button>` و `<tg-button-row>`، با `align="left|center|right"` در ردیف دکمه‌ها. نوع‌ها: `url`, `callback_data`, `login_url`, `switch_inline_query`, `switch_inline_query_current_chat`, `switch_inline_query_chosen_chat`, `copy_text`, `disabled` و `web_app`. استایل‌های رسمی: `primary`, `success`, `danger`, `link`.

ویژگی‌های دکمه: `type`, `style`, `url`, `data`, `query`, `text`, `forward-text`, `request-write-access`, `allow-user-chats`, `allow-bot-chats`, `allow-group-chats`, `allow-channel-chats`. `web_app` فقط برای چت خصوصی است و Validator آن را در انتشار کانال رد می‌کند. `callback_data` نیازمند Handler متناظر در ربات است؛ Inline Query نیازمند فعال بودن Inline Mode؛ `login_url` نیازمند دامنه تنظیم‌شده در BotFather است. هر ردیف حداکثر ۸ دکمه دارد.

## محدودیت‌های اعتبارسنجی

- حداکثر ۳۲٬۷۶۸ بایت UTF-8 برای متن Rich HTML.
- حداکثر ۵۰۰ بلوک/عنصر، ۱۶ سطح تو‌در‌تویی و ۵۰ بلوک رسانه.
- حداکثر ۲۰ ستون در هر سطر جدول و ۸ دکمه در هر ردیف دکمه.
- تگ، Attribute، event handler، URL scheme و named entity خارج از allowlist رد می‌شوند.
- فقط Named Entityهای رسمی تلگرام مجازند: `lt`, `gt`, `amp`, `quot`, `apos`, `nbsp`, `hellip`, `mdash`, `ndash`, `lsquo`, `rsquo`, `ldquo`, `rdquo`. تمام Numeric Entityهای معتبر مجازند.
- `<tg-thinking>` فقط برای `sendRichMessageDraft` است و برای پست دائمی کانال قابل استفاده نیست.

## نکات مهم

- `tg://photo`, `tg://video`, `tg://audio`, `tg://document` در بعضی قالب‌های Rich Message به `InputRichMessage.media` و فایل‌های قبلاً آپلودشده نیاز دارند؛ این قابلیت آپلود/انتخاب فایل از Composer این بسته خارج است.
- URLهای رسانه در نمونه‌ها Placeholder هستند؛ قبل از انتشار باید با URL مستقیم و عمومی فایل جایگزین شوند.
- اعتبارسنجی محلی جایگزین اعتبارسنجی Bot API تلگرام نیست؛ Telegram همچنان URL، نوع فایل، دسترسی و سایر محدودیت‌های سمت سرور را بررسی می‌کند.

## منابع رسمی

- https://core.telegram.org/bots/api#rich-message-formatting-options
- https://core.telegram.org/bots/api#rich-html-style
- https://core.telegram.org/bots/api#inputrichmessage
