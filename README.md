# Finder — Final Touch

بحث عربي عن أنسب أداة مفتوحة المصدر: اكتب محتاج تعمله، والموقع يرشّحلك أدوات مجانية مرتّبة من GitHub.

Arabic-first search for free open-source tools. Type what you need, get ranked suggestions.
Live: https://ragab-finaltouch.github.io/finaltouch-finder/

## إزاي بيشتغل
- `fetch.py` — بيجيب أشهر الريبوهات لكل موضوع من GitHub API (رخصة مفتوحة + نجوم + نشاط آخر 18 شهر)، والنتيجة تتخزن في `data/raw.json`.
- `needs.json` — طبقة الاحتياجات: «عايز أعمل إيه» → أدوات محددة. دي اللي بتخلي البحث يفهم «تطبيق ملاحظات» و«بديل فوتوشوب».
- `curated.json` — وصف عربي مكتوب بإيد + كلمات بحث عربية لأهم الأدوات.
- `build.py` — بيولّد موقع ثابت كامل: صفحة لكل أداة، صفحة لكل قسم، صفحة لكل احتياج، بحث في المتصفح، sitemap.
- `stars_history.json` — سجل يومي للنجوم، منه بيتحسب «الأكثر صعودًا».

## التشغيل
```bash
GITHUB_TOKEN=... python3 fetch.py --budget 400   # جلب البيانات (مرحلي)
GITHUB_TOKEN=... python3 build.py --offline      # بناء الموقع في _site/
```

## قواعد الاختيار
رخصة مفتوحة واضحة، نجوم كويسة، ريبو مش متوقف، مش fork ولا قائمة روابط. أدوات اختبار الاختراق متعلّمة بوسم واضح.

## الترخيص
MIT
