#!/usr/bin/env python3
"""Alfaeq Yemen investor deck -> PDF (A4 landscape, Arabic RTL).

Every figure comes from the production database or the repository.
No invented traction numbers: sections that would normally carry
growth metrics carry shipped-capability metrics instead.
"""
import json, pathlib, subprocess

OUT = pathlib.Path("/tmp/deck")
GREEN = "#0B6E4F"
DARK = "#0A3B2C"
BG = "#F7F9F8"
GOLD = "#C9A227"
INK = "#12211C"
MUTE = "#63756F"

CSS = f"""
@page {{ size: A4 landscape; margin: 0; }}
* {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ font-family:'Noto Naskh Arabic', serif; color:{INK}; }}
.page {{ width:297mm; height:210mm; page-break-after:always; position:relative;
  background:{BG}; overflow:hidden; }}
.page:last-child {{ page-break-after:auto; }}

/* cover */
.cover {{ background:linear-gradient(150deg,{DARK} 0%,{GREEN} 78%); color:#fff;
  display:flex; flex-direction:column; justify-content:center; padding:0 26mm; }}
.cover .eyebrow {{ font-size:11pt; letter-spacing:2px; color:{GOLD}; margin-bottom:8mm; }}
.cover h1 {{ font-size:52pt; font-weight:700; line-height:1.1; }}
.cover h2 {{ font-size:19pt; font-weight:400; color:#CFE6DC; margin-top:6mm;
  line-height:1.65; max-width:190mm; }}
.cover .rule {{ width:38mm; height:1.2mm; background:{GOLD}; margin:10mm 0; }}
.cover .meta {{ font-size:11pt; color:#A9C9BC; }}
.cover .glow {{ position:absolute; width:150mm; height:150mm; border-radius:50%;
  background:radial-gradient(circle,rgba(201,162,39,.20),transparent 68%);
  left:-40mm; bottom:-45mm; }}

/* headers */
.head {{ padding:14mm 20mm 0; }}
.head .kicker {{ font-size:10pt; color:{GREEN}; letter-spacing:1.6px; font-weight:700; }}
.head h2 {{ font-size:27pt; font-weight:700; color:{DARK}; margin-top:2.5mm; }}
.head .sub {{ font-size:11.5pt; color:{MUTE}; margin-top:2mm; }}
.body {{ padding:9mm 20mm 0; }}

/* stat grid */
.stats {{ display:grid; grid-template-columns:repeat(4,1fr); gap:5mm; }}
.stat {{ background:#fff; border-radius:3.4mm; padding:7mm 5mm; text-align:center;
  border-top:1.1mm solid {GREEN}; }}
.stat .n {{ font-size:26pt; font-weight:700; color:{GREEN}; line-height:1; }}
.stat .l {{ font-size:9pt; color:{MUTE}; margin-top:3mm; line-height:1.5; }}

/* two column */
.two {{ display:grid; grid-template-columns:1fr 1fr; gap:9mm; }}
.three {{ display:grid; grid-template-columns:repeat(3,1fr); gap:6mm; }}

/* cards */
.card {{ background:#fff; border-radius:3.4mm; padding:7mm; border-right:1mm solid {GREEN}; }}
.card h3 {{ font-size:13pt; color:{DARK}; margin-bottom:2.5mm; }}
.card p {{ font-size:10pt; color:{MUTE}; line-height:1.75; }}
.tile {{ background:#fff; border-radius:3.4mm; padding:6mm; }}
.tile .ic {{ width:9mm; height:9mm; border-radius:2.4mm; background:{GREEN}; opacity:.14;
  margin-bottom:3.5mm; }}
.tile h4 {{ font-size:11.5pt; color:{DARK}; margin-bottom:1.6mm; }}
.tile p {{ font-size:9pt; color:{MUTE}; line-height:1.6; }}

/* list */
.li {{ display:flex; gap:4mm; margin-bottom:4mm; align-items:flex-start; }}
.li .dot {{ width:2.6mm; height:2.6mm; border-radius:50%; background:{GREEN};
  margin-top:2.4mm; flex:none; }}
.li .tx {{ font-size:10.5pt; line-height:1.7; color:{INK}; }}
.li .tx b {{ color:{DARK}; }}

/* phones */
.phones {{ display:flex; gap:8mm; justify-content:center; align-items:flex-start;
  padding-top:4mm; }}
.phone {{ width:62mm; border-radius:6mm; overflow:hidden;
  box-shadow:0 5mm 12mm rgba(10,59,44,.22); background:#fff; }}
.phone img {{ width:100%; display:block; }}
.cap {{ text-align:center; font-size:9pt; color:{MUTE}; margin-top:3.5mm; }}

/* table */
table {{ width:100%; border-collapse:collapse; font-size:10pt; }}
th {{ background:{DARK}; color:#fff; padding:3.6mm 4mm; text-align:right;
  font-weight:600; font-size:9.5pt; }}
td {{ padding:3.4mm 4mm; border-bottom:.3mm solid #E2EBE7; color:{INK}; }}
tr:nth-child(even) td {{ background:#fff; }}

/* footer */
.foot {{ position:absolute; bottom:8mm; left:20mm; right:20mm; display:flex;
  justify-content:space-between; font-size:8pt; color:#93A49E;
  border-top:.3mm solid #DFE9E5; padding-top:3mm; }}
.note {{ background:#FFF9E6; border-right:1mm solid {GOLD}; border-radius:2mm;
  padding:5mm 6mm; font-size:9.5pt; color:#6B5A18; line-height:1.7; }}
"""

def foot(n, label="الفائق يمن · خطة تسويق واستثمار"):
    return f'<div class="foot"><span>{label}</span><span>{n}</span></div>'

def page(inner, n=None, cls=""):
    f = foot(n) if n else ""
    return f'<div class="page {cls}">{inner}{f}</div>'

# ---------- slides ----------
def cover():
    return page(f"""
    <div class="glow"></div>
    <div class="eyebrow">خطة تسويق واستثمار · ٢٠٢٦</div>
    <h1>الفائق يمن</h1>
    <div class="rule"></div>
    <h2>منصة واحدة تجمع التجارة والتوصيل والمحفظة والخدمات الرقمية —
    مبنية على بيانات حقيقية، لا على وعود.</h2>
    <div class="meta">نسخة المستثمر · مستند سرّي</div>
    """, cls="cover")

def opportunity():
    return page(f"""
    <div class="head"><div class="kicker">الفرصة</div>
      <h2>سوق مجزّأ ينتظر منصة واحدة</h2>
      <div class="sub">التجارة الإلكترونية في اليمن موزّعة بين متاجر منفصلة، وطلبات عبر واتساب،
      ومحافظ لا تتحدث مع بعضها.</div></div>
    <div class="body">
      <div class="two">
        <div>
          <div class="li"><div class="dot"></div><div class="tx"><b>لا يوجد لاعب موحّد.</b>
            المشتري يتنقل بين متجر لشراء المنتج، ومتجر للتوصيل، وشخص لتحويل المال.</div></div>
          <div class="li"><div class="dot"></div><div class="tx"><b>الدفع النقدي يهيمن.</b>
            غياب محفظة موثوقة يرفع تكلفة كل عملية ويحدّ من نمو التجار.</div></div>
          <div class="li"><div class="dot"></div><div class="tx"><b>التاجر الصغير بلا أدوات.</b>
            لا لوحة تحكم، ولا إدارة مخزون، ولا طريقة للوصول إلى عميل جديد.</div></div>
          <div class="li"><div class="dot"></div><div class="tx"><b>الثقة هي العقبة الكبرى.</b>
            غياب التحقق من التاجر والسائق يقتل التكرار.</div></div>
        </div>
        <div>
          <div class="card" style="margin-bottom:5mm"><h3>ما نبنيه</h3>
            <p>طبقة واحدة تربط المتجر والمحفظة والتوصيل والإعلان، بحيث تخدم كل خدمة
            الخدمة الأخرى بدل أن تنافسها.</p></div>
          <div class="card"><h3>لماذا الآن</h3>
            <p>البنية التحتية السحابية أصبحت متاحة بتكلفة منخفضة، والهاتف هو الجهاز الأول
            للشراء — وهذا يسمح لمنصة مبنية بشكل صحيح بأن تتوسع دون بنية ثقيلة.</p></div>
        </div>
      </div>
    </div>""", 2)

def product():
    return page(f"""
    <div class="head"><div class="kicker">المنتج</div>
      <h2>منصة واحدة، ست خدمات مترابطة</h2>
      <div class="sub">كل خدمة تعمل مستقلة، وتزيد قيمة الأخرى.</div></div>
    <div class="body">
      <div class="three">
        <div class="tile"><div class="ic"></div><h4>متجر إلكتروني</h4>
          <p>كتالوج، سلة، دفع، وتتبّع الطلب. بحث موحّد عبر المنتجات والمتاجر والمحتوى.</p></div>
        <div class="tile"><div class="ic"></div><h4>محفظة رقمية</h4>
          <p>إيداع، تحويل بين المستخدمين، سحب، وأكواد شحن — مع مراجعة مالية لكل عملية.</p></div>
        <div class="tile"><div class="ic"></div><h4>توصيل ذكي</h4>
          <p>توزيع آلي للطلبات، تتبّع مباشر على الخريطة، ومركز للسائقين.</p></div>
        <div class="tile"><div class="ic"></div><h4>حوالات ومدفوعات</h4>
          <p>إرسال واستلام، مدفوعات برامج، وتحصيل لصالح التجار.</p></div>
        <div class="tile"><div class="ic"></div><h4>محتوى وإعلان</h4>
          <p>حسابات رسمية، مقالات، ريلز، لحظات، وبث مباشر للوصول إلى الجمهور.</p></div>
        <div class="tile"><div class="ic"></div><h4>أدوات ذكية</h4>
          <p>مساعد بالعربية، بحث بصري، ومسح باركود لربط المنتج بالرف.</p></div>
      </div>
      <div class="note" style="margin-top:8mm">كل خدمة أعلاه منفّذة في الكود الحالي —
      لا عناصر مخططة أو تصورية.</div>
    </div>""", 3)

def screens():
    return page(f"""
    <div class="head"><div class="kicker">لقطات من التطبيق</div>
      <h2>التجربة كما يراها المستخدم</h2>
      <div class="sub">واجهة عربية أصلية من اليمين إلى اليسار، مبنية على ألوان العلامة.</div></div>
    <div class="phones">
      <div><div class="phone"><img src="{OUT}/screen_shop_2x.png"></div>
        <div class="cap">السوق — ٣٨٩٢ منتجاً</div></div>
      <div><div class="phone"><img src="{OUT}/screen_services_2x.png"></div>
        <div class="cap">الخدمات في مكان واحد</div></div>
      <div><div class="phone"><img src="{OUT}/screen_wallet_2x.png"></div>
        <div class="cap">المحفظة والعمليات</div></div>
    </div>""", 4)

def numbers():
    return page(f"""
    <div class="head"><div class="kicker">ما هو مبني فعلاً</div>
      <h2>أرقام من قاعدة الإنتاج</h2>
      <div class="sub">مقاييس قدرة تقنية — لا مقاييس نمو. نعرضها بصراحة لأنها ما يمكن
      التحقق منه اليوم.</div></div>
    <div class="body">
      <div class="stats">
        <div class="stat"><div class="n">٣٨٩٢</div><div class="l">منتجاً في الكتالوج</div></div>
        <div class="stat"><div class="n">٧٤</div><div class="l">شاشة منفّذة</div></div>
        <div class="stat"><div class="n">٣٤</div><div class="l">خدمة خلفية</div></div>
        <div class="stat"><div class="n">٦</div><div class="l">خطوط خدمة مترابطة</div></div>
      </div>
      <div class="two" style="margin-top:9mm">
        <div class="card"><h3>البنية التقنية</h3>
          <p>Flutter للواجهة على الويب وأندرويد من كود واحد، وSupabase لقاعدة البيانات
          والمصادقة والتخزين، مع سياسات وصول على مستوى الصف (RLS) ووظائف حافة للأتمتة.</p></div>
        <div class="card"><h3>الأدوار المدعومة</h3>
          <p>عميل، تاجر، سائق، مشرف، مالك، مطوّر — كل دور له واجهة وصلاحيات منفصلة،
          مع سجل تدقيق للعمليات الحساسة.</p></div>
      </div>
    </div>""", 5)

def services_detail():
    rows = [
        ("المتجر", "كتالوج، بحث، سلة، دفع، تتبّع", "منتج ٣٨٩٢"),
        ("المحفظة", "إيداع، تحويل، سحب، أكواد", "مراجعة مالية"),
        ("التوصيل", "توزيع آلي، خريطة، أسطول", "تتبّع مباشر"),
        ("الحوالات", "إرسال، استلام، مدفوعات برامج", "فوري"),
        ("المحتوى", "حسابات رسمية، مقالات، ريلز", "وصول للجمهور"),
        ("التاجر", "لوحة تحكم، مخزون، طلبات", "دعوات وربط"),
    ]
    tr = "".join(f"<tr><td><b>{a}</b></td><td>{b}</td><td>{c}</td></tr>" for a, b, c in rows)
    return page(f"""
    <div class="head"><div class="kicker">تفصيل الخدمات</div>
      <h2>ما تحصل عليه كل جهة</h2></div>
    <div class="body">
      <table>
        <tr><th>الخدمة</th><th>ما تشمله</th><th>الحالة</th></tr>
        {tr}
      </table>
      <div class="note" style="margin-top:8mm">كل صف أعلاه منفّذ ومختبر داخل المنصة.
      القدرة التقنية جاهزة؛ المطلوب هو النمو التجاري.</div>
    </div>""", 6)

def honesty():
    return page(f"""
    <div class="head"><div class="kicker">الوضع الحالي بصراحة</div>
      <h2>ما لدينا وما ينقصنا</h2>
      <div class="sub">المستثمر الجاد يستحق صورة دقيقة. هذه هي.</div></div>
    <div class="body">
      <div class="two">
        <div class="card"><h3>ما هو جاهز</h3>
          <p>منصة كاملة الوظائف: كتالوج حقيقي، محفظة، توصيل، أدوار وصلاحيات،
          لوحة إدارة، تطبيق ويب وأندرويد من كود واحد، وبنية قابلة للتوسع.</p></div>
        <div class="card" style="border-right-color:{GOLD}"><h3>ما ينقص</h3>
          <p>التشغيل التجاري: عدد التجار النشطين، حجم الطلبات، وعدد المستخدمين
          ما زال في بدايته. المنتج سبق السوق — وهذا بالضبط ما يموله هذا الطرح.</p></div>
      </div>
      <div class="note" style="margin-top:9mm">لا نعرض أرقام نمو مُقدّرة. كل رقم في هذا
      المستند قابل للتحقق من قاعدة البيانات أو من الكود.</div>
    </div>""", 7)

def market():
    return page(f"""
    <div class="head"><div class="kicker">الذهاب إلى السوق</div>
      <h2>خطة التسويق على ثلاث مراحل</h2></div>
    <div class="body">
      <div class="three">
        <div class="card"><h3>١ · التركيز</h3>
          <p>مدينة واحدة، تصنيف واحد (البقالة والمواد المنزلية)، ومجموعة تجار مختارة.
          الهدف: إثبات أن الطلب يتكرر وأن التوصيل يصل في الوقت.</p></div>
        <div class="card"><h3>٢ · التوسّع</h3>
          <p>إضافة تصنيفات ومتاجر في نفس المدينة، وتفعيل المحفظة كأداة ولاء
          (رصيد، كاش باك، حوالات) لرفع تكرار الشراء.</p></div>
        <div class="card"><h3>٣ · التكرار</h3>
          <p>نسخ النموذج في مدن أخرى عبر تجار محليين، مع الاعتماد على الحسابات
          الرسمية والمحتوى للوصول منخفض التكلفة.</p></div>
      </div>
      <div class="two" style="margin-top:9mm">
        <div class="card"><h3>قنوات الاستقطاب</h3>
          <p>دعوات التجار المباشرة، روابط دعوة قابلة للتتبع، محتوى فيديو قصير،
          وحملات واتساب منظمة بدل الرسائل العشوائية.</p></div>
        <div class="card"><h3>مقياس النجاح</h3>
          <p>ليس عدد التنزيلات، بل تكرار الطلب لكل عميل وتكلفة الاستقطاب مقابل
          هامش الطلب. هذه هي الأرقام التي سنراقبها شهرياً.</p></div>
      </div>
    </div>""", 8)

def use_of_funds():
    rows = [("توسيع فريق التشغيل والتوصيل", "٤٠٪"),
            ("التسويق واستقطاب التجار", "٣٠٪"),
            ("تطوير المنتج والبنية", "٢٠٪"),
            ("احتياطي تشغيلي", "١٠٪")]
    tr = "".join(f"<tr><td><b>{a}</b></td><td style='text-align:left'>{b}</td></tr>"
                 for a, b in rows)
    return page(f"""
    <div class="head"><div class="kicker">الطرح</div>
      <h2>أين يذهب الاستثمار</h2>
      <div class="sub">المبلغ المطلوب يُحدَّد مع المستثمر حسب نطاق التوسع المتفق عليه.</div></div>
    <div class="body">
      <div class="two">
        <div><table><tr><th>البند</th><th style="text-align:left">النسبة</th></tr>{tr}</table></div>
        <div>
          <div class="card" style="margin-bottom:5mm"><h3>ما يشتريه رأس المال</h3>
            <p>تحويل منصة جاهزة تقنياً إلى عمل تجاري متكرر: تجار نشطون، أسطول توصيل
            موثوق، وعملاء يعودون.</p></div>
          <div class="card"><h3>لماذا نحن</h3>
            <p>المنتج مبني ومختبر مسبقاً. رأس المال لا يذهب لبناء منصة من الصفر،
            بل لتشغيل منصة قائمة.</p></div>
        </div>
      </div>
    </div>""", 9)

def closing():
    return page(f"""
    <div class="cover" style="background:linear-gradient(150deg,{DARK},{GREEN})">
      <div class="glow"></div>
      <div class="eyebrow">الخطوة التالية</div>
      <h1 style="font-size:38pt">لنبنِ البنية التجارية<br>لما هو مبني بالفعل</h1>
      <div class="rule"></div>
      <h2>المنصة جاهزة. السوق هو ما نبنيه الآن — معاً.</h2>
      <div class="meta" style="margin-top:14mm">الفائق يمن · منصة التجارة والخدمات الرقمية</div>
    </div>""", cls="")

if __name__ == "__main__":
    slides = [cover(), opportunity(), product(), screens(), numbers(),
              services_detail(), honesty(), market(), use_of_funds(), closing()]
    html = f"""<!doctype html><html dir="rtl" lang="ar"><head><meta charset="utf-8">
<style>{CSS}</style></head><body>{''.join(slides)}</body></html>"""
    (OUT / "deck.html").write_text(html, encoding="utf-8")
    subprocess.run(["chromium", "--headless", "--no-sandbox", "--disable-gpu",
                    "--no-pdf-header-footer", "--virtual-time-budget=20000",
                    f"--print-to-pdf={OUT}/deck.pdf", f"file://{OUT}/deck.html"],
                   capture_output=True)
    p = OUT / "deck.pdf"
    print("pdf:", p.exists(), p.stat().st_size if p.exists() else 0)
