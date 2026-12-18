from __future__ import annotations

from html import escape

from bot.services.rich_html_validation import validate_rich_html

CAPABILITY_FEATURES: tuple[dict[str, str], ...] = (
    {
        "fa": "قالب‌بندی متن",
        "en": "Text formatting",
        "detail_fa": "ضخیم، مورب، زیرخط، خط‌خورده، برجسته، زیرنویس، بالانویس و اسپویلر.",
        "detail_en": (
            "Bold, italic, underline, strikethrough, mark, subscript, superscript, and spoiler."
        ),
    },
    {
        "fa": "پیوند و نشانه‌گذاری",
        "en": "Links and anchors",
        "detail_fa": "لینک وب، ایمیل، تلفن، منشن تلگرام، لینک داخلی و Anchor.",
        "detail_en": "Web, email, phone, Telegram mention, in-message links, and named anchors.",
    },
    {
        "fa": "ارجاع درون‌متنی",
        "en": "Inline references",
        "detail_fa": "تعریف متن ارجاعی با tg-reference و پیوند به محل آن.",
        "detail_en": "Define referenced text with tg-reference and link to it.",
    },
    {
        "fa": "ایموجی و زمان",
        "en": "Custom emoji and time",
        "detail_fa": "ایموجی سفارشی تلگرام و زمان پویا با قالب‌بندی مشخص.",
        "detail_en": "Telegram custom emoji and timestamp entities with formatting.",
    },
    {
        "fa": "تیتر و ساختار متن",
        "en": "Headings and text structure",
        "detail_fa": "شش سطح تیتر، پاراگراف، Footer و جداکننده.",
        "detail_en": "Six heading levels, paragraphs, footer, and divider.",
    },
    {
        "fa": "کد و قطعه کد",
        "en": "Code and preformatted blocks",
        "detail_fa": "کد درون‌خطی و بلوک کد با نام زبان برنامه‌نویسی.",
        "detail_en": "Inline code and language-labelled preformatted code blocks.",
    },
    {
        "fa": "فهرست و چک‌لیست",
        "en": "Lists and checklists",
        "detail_fa": "فهرست شماره‌ای، حروفی، رومی، تو‌در‌تو و چک‌باکس.",
        "detail_en": "Ordered, alphabetic, Roman-numbered, nested lists, and checkboxes.",
    },
    {
        "fa": "نقل‌قول",
        "en": "Quotations",
        "detail_fa": "نقل‌قول استاندارد، بازشونده و نقل‌قول برجسته همراه با نام نویسنده.",
        "detail_en": "Block quotations, expandable quotations, and pull quotes with credit.",
    },
    {
        "fa": "بخش بازشونده",
        "en": "Expandable details",
        "detail_fa": "بخش خلاصه/جزئیات با امکان باز بودن اولیه.",
        "detail_en": "Collapsible details/summary blocks, optionally open by default.",
    },
    {
        "fa": "جدول پیشرفته",
        "en": "Advanced tables",
        "detail_fa": "جدول Border، Striped، Compact، عنوان، تراز سلول و ادغام سطر/ستون.",
        "detail_en": "Bordered, striped, compact tables, captions, cell alignment, and spans.",
    },
    {
        "fa": "فرمول ریاضی",
        "en": "Mathematical expressions",
        "detail_fa": "فرمول LaTeX درون‌خطی و بلوکی.",
        "detail_en": "Inline and block LaTeX expressions.",
    },
    {
        "fa": "تصویر و کپشن",
        "en": "Photos and captions",
        "detail_fa": "تصویر، کپشن، اعتبار عکاس و نمایش اسپویلر رسانه.",
        "detail_en": "Photos, captions, photo credits, and spoiler media.",
    },
    {
        "fa": "ویدئو و انیمیشن",
        "en": "Video and animation",
        "detail_fa": "بلوک ویدئو، فایل GIF/انیمیشن و کپشن.",
        "detail_en": "Video and animation media blocks with captions.",
    },
    {
        "fa": "صوت و سند",
        "en": "Audio and documents",
        "detail_fa": "فایل صوتی، پیام صوتی از نوع فایل صوتی و سند با کپشن.",
        "detail_en": "Audio, audio/voice-note media, and document blocks with captions.",
    },
    {
        "fa": "کلاژ رسانه",
        "en": "Media collage",
        "detail_fa": "چیدمان چند عکس/ویدئو در یک بلوک کلاژ.",
        "detail_en": "Multiple photos/videos combined in a collage block.",
    },
    {
        "fa": "اسلایدشو",
        "en": "Slideshow",
        "detail_fa": "نمایش چندرسانه‌ای به شکل اسلایدشو با کپشن.",
        "detail_en": "Multiple media items displayed as a slideshow with caption.",
    },
    {
        "fa": "نقشه",
        "en": "Map",
        "detail_fa": "نمایش موقعیت با مختصات جغرافیایی و سطح بزرگ‌نمایی.",
        "detail_en": "Location block using geographic coordinates and zoom.",
    },
    {
        "fa": "دکمه‌های داخل پیام",
        "en": "Rich message buttons",
        "detail_fa": "URL، Callback، Login، Inline Query، Copy Text و Disabled با چهار استایل.",
        "detail_en": (
            "URL, callback, login, inline-query, copy-text, and disabled buttons with styles."
        ),
    },
)

HTML_TEMPLATES: dict[str, dict[str, str]] = {
    "article": {
        "name_fa": "مقاله و خبر",
        "name_en": "Article / News",
        "description_fa": "تیتر چندسطحی، پاراگراف، جداکننده و Footer.",
        "description_en": "Multi-level headings, paragraphs, divider, and footer.",
        "html": (
            "<h1>عنوان اصلی خبر</h1>\n<p>خلاصه"
            " خبر را در این قسمت بنویسید.</p>"
            "\n<hr/>\n<h2>جزئیات</h2>\n<p>متن کا"
            "مل خبر یا مقاله را اینجا قرار ده"
            "ید.</p>\n<footer>منبع: نام منبع</"
            "footer>"
        ),
    },
    "text-styles": {
        "name_fa": "قالب‌بندی متن",
        "name_en": "Text styles",
        "description_fa": "تمام استایل‌های متنی اصلی و اسپویلر.",
        "description_en": "Core inline text styles and spoiler.",
        "html": (
            "<p><b>متن ضخیم</b> و <i>متن مورب"
            "</i></p>\n<p><u>زیرخط</u>، <s>خط\u200c"
            "خورده</s> و <mark>برجسته</mark><"
            "/p>\n<p>H<sub>2</sub>O و x<sup>2<"
            "/sup></p>\n<p><tg-spoiler>متن مخف"
            "ی</tg-spoiler></p>\n<p><code>inli"
            "ne_code()</code> و <strong>Stron"
            "g</strong> و <em>Emphasis</em></"
            "p>"
        ),
    },
    "links-anchors": {
        "name_fa": "لینک و Anchor",
        "name_en": "Links and anchors",
        "description_fa": "لینک وب، ایمیل، تلفن، منشن و پیوند داخلی.",
        "description_en": "Web, email, phone, mention, and in-message links.",
        "html": (
            '<p><a href="https://t.me/">وب\u200cسا'
            'یت یا کانال</a></p>\n<p><a href="'
            'mailto:hello@example.com">ارسال '
            'ایمیل</a></p>\n<p><a href="tel:+1'
            '23456789">تماس تلفنی</a></p>\n<p>'
            '<a href="tg://user?id=777000">من'
            'شن کاربر</a></p>\n<p><a href="#ch'
            'apter-one">رفتن به بخش اول</a></'
            'p>\n<a name="chapter-one"></a>\n<h'
            "2>بخش اول</h2>"
        ),
    },
    "references": {
        "name_fa": "ارجاع درون‌متنی",
        "name_en": "References",
        "description_fa": "تعریف متن ارجاعی و لینک به محل آن.",
        "description_en": "Define referenced text and link to its reference.",
        "html": (
            '<p>این متن به <a href="#source-n'
            'ote">یادداشت منبع</a> ارجاع می\u200cد'
            'هد.</p>\n<p><tg-reference name="s'
            'ource-note">این متن، یادداشت منب'
            "ع شماست.</tg-reference></p>"
        ),
    },
    "emoji-time": {
        "name_fa": "ایموجی سفارشی و زمان",
        "name_en": "Custom emoji and time",
        "description_fa": "نمایش Custom Emoji و زمان Unix با قالب wDT.",
        "description_en": "Display a Telegram custom emoji and Unix time using wDT format.",
        "html": (
            '<p><tg-emoji emoji-id="536832417'
            '0671202286">👍</tg-emoji> ایموجی '
            "سفارشی</p>\n<p>زمان رویداد: <tg-t"
            'ime unix="1797600000" format="wD'
            'T">نمایش زمان رویداد</tg-time></'
            "p>"
        ),
    },
    "code": {
        "name_fa": "کد و بلوک برنامه‌نویسی",
        "name_en": "Code blocks",
        "description_fa": "Inline Code و بلوک کد با زبان مشخص.",
        "description_en": "Inline code and a language-labelled code block.",
        "html": (
            "<p>اجرای دستور <code>python --ve"
            "rsion</code></p>\n<pre><code clas"
            's="language-python">def hello():'
            '\n    print("Hello, Telegram!")</'
            "code></pre>"
        ),
    },
    "lists-checklist": {
        "name_fa": "فهرست و چک‌لیست",
        "name_en": "Lists and checklist",
        "description_fa": "فهرست نامرتب، شماره‌ای، رومانی و وظیفه‌ها.",
        "description_en": "Bulleted, numbered, Roman, and task lists.",
        "html": (
            '<h2>مراحل اجرا</h2>\n<ol start="1'
            '"><li>مرحله اول</li><li>مرحله دو'
            "م</li></ol>\n<ul><li>مورد اول</li"
            "><li>مورد دوم</li></ul>\n<ol type"
            '="i" start="1"><li>گزینه رومی او'
            "ل</li><li>گزینه رومی دوم</li></o"
            "l>\n<h3>چک\u200cلیست</h3>\n<ul><li><inp"
            'ut type="checkbox" checked/> انج'
            'ام\u200cشده</li><li><input type="chec'
            'kbox"/> در انتظار</li></ul>'
        ),
    },
    "quotes": {
        "name_fa": "نقل‌قول‌ها",
        "name_en": "Quotations",
        "description_fa": "نقل‌قول عادی، بازشونده و Pull Quote با اعتبار نویسنده.",
        "description_en": "Standard, expandable, and pull quotations with attribution.",
        "html": (
            "<blockquote>یک نقل\u200cقول استاندارد"
            " از متن یا نویسنده.<cite>نام نوی"
            "سنده</cite></blockquote>\n<blockq"
            "uote expandable>این بخش به\u200cصورت "
            "بازشونده نمایش داده می\u200cشود و متن"
            " طولانی را جمع می\u200cکند.<cite>منبع"
            " یا نویسنده</cite></blockquote>\n"
            "<aside>یک جمله برجسته برای جلب ت"
            "وجه مخاطب.<cite>اعتبار نقل\u200cقول</"
            "cite></aside>"
        ),
    },
    "details": {
        "name_fa": "بخش بازشونده",
        "name_en": "Expandable details",
        "description_fa": "جزئیات با وضعیت بسته یا باز اولیه.",
        "description_en": "Details section, collapsed or expanded by default.",
        "html": (
            "<details><summary>مشاهده جزئیات<"
            "/summary><p>محتوای تکمیلی این بخ"
            "ش پس از باز کردن نمایش داده می\u200cش"
            "ود.</p><ul><li>نکته اول</li><li>"
            "نکته دوم</li></ul></details>\n<de"
            "tails open><summary>بخش باز در ا"
            "بتدا</summary><p>این قسمت از ابت"
            "دا باز خواهد بود.</p></details>"
        ),
    },
    "table": {
        "name_fa": "جدول پیشرفته",
        "name_en": "Advanced table",
        "description_fa": "جدول Border، Striped، Compact، Caption و ادغام سلول.",
        "description_en": "Bordered, striped, compact, captioned table with merged cells.",
        "html": (
            "<table bordered striped compact>"
            "\n<caption>گزارش عملکرد</caption>"
            '\n<tr><th>شاخص</th><th align="cen'
            'ter">مقدار</th><th align="right"'
            ">وضعیت</th></tr>\n<tr><td>کاربران"
            '</td><td align="center">1200</td'
            '><td align="right">فعال</td></tr'
            '>\n<tr><td colspan="2">جمع کل</td'
            "><td>1200</td></tr>\n</table>"
        ),
    },
    "math": {
        "name_fa": "فرمول ریاضی LaTeX",
        "name_en": "LaTeX math",
        "description_fa": "فرمول درون‌خطی و بلوکی.",
        "description_en": "Inline and block mathematical expressions.",
        "html": (
            "<p>فرمول فیثاغورس: <tg-math>a^2 "
            "+ b^2 = c^2</tg-math></p>\n<tg-ma"
            "th-block>\\int_0^1 x^2 \\, dx = \\f"
            "rac{1}{3}</tg-math-block>"
        ),
    },
    "photo": {
        "name_fa": "تصویر و توضیحات",
        "name_en": "Photo and caption",
        "description_fa": "تصویر، کپشن، اعتبار و حالت Spoiler.",
        "description_en": "Photo with caption, credit, and spoiler mode.",
        "html": (
            '<figure><img src="https://telegr'
            'am.org/example/photo.jpg"/><figc'
            "aption>توضیح تصویر<cite>اعتبار ت"
            "صویر</cite></figcaption></figure"
            '>\n<figure><img src="https://tele'
            'gram.org/example/photo.jpg" tg-s'
            "poiler/><figcaption>تصویر اسپویل"
            "ر</figcaption></figure>"
        ),
    },
    "video": {
        "name_fa": "ویدئو و انیمیشن",
        "name_en": "Video and animation",
        "description_fa": "بلوک ویدئو و GIF همراه با کپشن.",
        "description_en": "Video and GIF/animation media with captions.",
        "html": (
            '<figure><video src="https://tele'
            'gram.org/example/video.mp4"></vi'
            "deo><figcaption>توضیح ویدئو</fig"
            "caption></figure>\n<figure><video"
            ' src="https://telegram.org/examp'
            'le/animation.gif" tg-spoiler></v'
            "ideo><figcaption>انیمیشن با حالت"
            " اسپویلر</figcaption></figure>"
        ),
    },
    "audio-document": {
        "name_fa": "صوت و سند",
        "name_en": "Audio and document",
        "description_fa": "فایل صوتی و سند با کپشن.",
        "description_en": "Audio and document blocks with captions.",
        "html": (
            '<figure><audio src="https://tele'
            'gram.org/example/audio.mp3"></au'
            "dio><figcaption>توضیح فایل صوتی<"
            "/figcaption></figure>\n<figure><t"
            'g-document src="https://telegram'
            '.org/example/document.zip"></tg-'
            "document><figcaption>توضیح فایل "
            "سند</figcaption></figure>"
        ),
    },
    "collage": {
        "name_fa": "کلاژ رسانه",
        "name_en": "Media collage",
        "description_fa": "ترکیب چند تصویر و ویدئو در یک کلاژ.",
        "description_en": "Combine multiple photos and videos in one collage.",
        "html": (
            '<tg-collage><img src="https://te'
            'legram.org/example/photo.jpg"/><'
            'video src="https://telegram.org/'
            'example/video.mp4"></video><figc'
            "aption>عنوان کلاژ<cite>اعتبار رس"
            "انه</cite></figcaption></tg-coll"
            "age>"
        ),
    },
    "slideshow": {
        "name_fa": "اسلایدشو",
        "name_en": "Slideshow",
        "description_fa": "چند رسانه با نمایش اسلایدی.",
        "description_en": "Multiple media items in a slideshow.",
        "html": (
            '<tg-slideshow><img src="https://'
            'telegram.org/example/photo.jpg"/'
            '><video src="https://telegram.or'
            'g/example/video.mp4"></video><fi'
            "gcaption>عنوان اسلایدشو</figcapt"
            "ion></tg-slideshow>"
        ),
    },
    "map": {
        "name_fa": "نقشه و مکان",
        "name_en": "Map and location",
        "description_fa": "نقشه مختصات‌دار با Caption.",
        "description_en": "Map with coordinates and caption.",
        "html": (
            '<figure><tg-map lat="35.6892" lo'
            'ng="51.3890" zoom="14"/><figcapt'
            "ion>موقعیت موردنظر روی نقشه</fig"
            "caption></figure>"
        ),
    },
    "buttons": {
        "name_fa": "دکمه‌های تعاملی",
        "name_en": "Interactive buttons",
        "description_fa": "دکمه URL، Callback، Inline Query، Copy و Disabled.",
        "description_en": "URL, callback, inline query, copy-text, and disabled buttons.",
        "html": (
            '<tg-button-row align="left"><tg-'
            'button type="url" style="success'
            '" url="https://t.me/">باز کردن ل'
            'ینک</tg-button><tg-button type="'
            'copy_text" text="QeYsAr-Dev">کپی'
            " متن</tg-button></tg-button-row>"
            '\n<tg-button-row align="center"><'
            'tg-button type="callback_data" s'
            'tyle="primary" data="project:det'
            'ails">مشاهده جزئیات</tg-button><'
            'tg-button type="disabled">غیرفعا'
            "ل</tg-button></tg-button-row>"
        ),
    },
    "all-in-one": {
        "name_fa": "نمونه کامل ترکیبی",
        "name_en": "Complete rich post",
        "description_fa": "ترکیبی از تیتر، متن، جدول، نقل‌قول، فرمول، رسانه و دکمه.",
        "description_en": (
            "A combined example with headings, text, table, quote, math, media, and buttons."
        ),
        "html": (
            "<h1>عنوان پست حرفه\u200cای</h1>\n<p><b"
            ">خلاصه:</b> متن معرفی با <mark>ن"
            "کته مهم</mark> و <tg-spoiler>بخش"
            " مخفی</tg-spoiler>.</p>\n<hr/>\n<h"
            "2>اطلاعات اصلی</h2>\n<ul><li>ویژگ"
            "ی اول</li><li>ویژگی دوم</li></ul"
            ">\n<blockquote expandable>توضیح ت"
            "کمیلی یا نقل\u200cقول مهم.<cite>تیم م"
            "حتوا</cite></blockquote>\n<table "
            "bordered striped><tr><th>مورد</t"
            "h><th>وضعیت</th></tr><tr><td>انت"
            "شار</td><td>آماده</td></tr></tab"
            "le>\n<p>فرمول نمونه: <tg-math>E ="
            " mc^2</tg-math></p>\n<figure><img"
            ' src="https://telegram.org/examp'
            'le/photo.jpg"/><figcaption>تصویر'
            " نمونه</figcaption></figure>\n<tg"
            '-button-row align="center"><tg-b'
            'utton type="url" style="success"'
            ' url="https://t.me/">مشاهده بیشت'
            "ر</tg-button></tg-button-row>\n<f"
            "ooter>QeYsAr-Dev</footer>"
        ),
    },
}


def get_capability_features(language: str = "fa") -> tuple[dict[str, str], ...]:
    is_fa = language == "fa"
    return tuple(
        {
            "name": item["fa" if is_fa else "en"],
            "detail": item["detail_fa" if is_fa else "detail_en"],
        }
        for item in CAPABILITY_FEATURES
    )


def build_capabilities_html(language: str = "fa") -> str:
    is_fa = language == "fa"
    title = "راهنمای امکانات Rich HTML تلگرام" if is_fa else "Telegram Rich HTML capabilities"
    intro = (
        "این بخش فهرست قالب‌بندی‌های رسمی Rich HTML را برای ساخت پست کانال نشان می‌دهد."
        if is_fa
        else (
            "This guide lists the official Ri"
            "ch HTML formatting features avai"
            "lable for channel posts."
        )
    )
    lines = [f"<h1>{escape(title)}</h1>", f"<p>{escape(intro)}</p>", "<hr/>"]
    for index, item in enumerate(get_capability_features(language), start=1):
        lines.append(f"<h3>{index}. {escape(item['name'])}</h3><p>{escape(item['detail'])}</p>")
    lines.append("<hr/>")
    lines.append(
        (
            "<p><b>نکته:</b> HTML تلگرام، HTM"
            "L مرورگر نیست؛ CSS دلخواه، فونت "
            "دلخواه یا رنگ آزاد متن پشتیبانی "
            "نمی\u200cشود.</p>"
        )
        if is_fa
        else (
            "<p><b>Note:</b> Telegram Rich HT"
            "ML is not browser HTML; arbitrar"
            "y CSS, custom fonts, or free tex"
            "t colors are not supported.</p>"
        )
    )
    lines.append(
        (
            "<p>برای مشاهده نمونه\u200cها، دستور <"
            "code>/htmltemplates</code> را اج"
            "را کن. برای انتشار، از <code>/ri"
            "chpost</code> استفاده کن.</p>"
        )
        if is_fa
        else (
            "<p>Use <code>/htmltemplates</cod"
            "e> to browse examples and <code>"
            "/richpost</code> to publish.</p>"
        )
    )
    return validate_rich_html("\n".join(lines))


def get_html_template(slug: str) -> dict[str, str] | None:
    template = HTML_TEMPLATES.get(slug)
    return dict(template) if template else None


def get_template_slugs() -> tuple[str, ...]:
    return tuple(HTML_TEMPLATES)


def build_template_html(slug: str, language: str = "fa") -> str:
    template = get_html_template(slug)
    if template is None:
        raise KeyError(f"Unknown rich HTML template: {slug}")
    is_fa = language == "fa"
    title = template["name_fa" if is_fa else "name_en"]
    description = template["description_fa" if is_fa else "description_en"]
    source = template["html"]
    label = "کد قالب (قابل کپی و ویرایش):" if is_fa else "Template source (copy and edit):"
    rendered = (
        f"<h2>{escape(title)}</h2><p>{escape(description)}</p><hr/>"
        f"<p><b>{escape(label)}</b></p><pre><code>{escape(source)}</code></pre>"
    )
    return validate_rich_html(rendered)


def build_template_index_html(language: str = "fa") -> str:
    is_fa = language == "fa"
    title = "قالب‌های آماده HTML" if is_fa else "Ready-to-use HTML templates"
    lines = [f"<h1>{title}</h1>"]
    for index, item in enumerate(HTML_TEMPLATES.values(), start=1):
        name = item["name_fa" if is_fa else "name_en"]
        desc = item["description_fa" if is_fa else "description_en"]
        lines.append(f"<p><b>{index}. {escape(name)}</b> — {escape(desc)}</p>")
    lines.append(
        (
            "<p>برای دریافت هر قالب، دکمه مرب"
            "وط به آن را انتخاب کن. سپس کد را"
            " ویرایش و در <code>/richpost</co"
            "de> استفاده کن.</p>"
        )
        if is_fa
        else (
            "<p>Select a template button to g"
            "et its source. Edit it and use i"
            "t in <code>/richpost</code>.</p>"
        )
    )
    return validate_rich_html("\n".join(lines))


__all__ = [
    "CAPABILITY_FEATURES",
    "HTML_TEMPLATES",
    "get_capability_features",
    "build_capabilities_html",
    "get_html_template",
    "get_template_slugs",
    "build_template_html",
    "build_template_index_html",
]
