#!/usr/bin/env python3
"""Build phone mockup PNGs for the investor deck from real product data."""
import json, subprocess, pathlib

OUT = pathlib.Path("/tmp/deck")
GREEN = "#0B6E4F"
DARK = "#0A3B2C"
BG = "#F7F9F8"
GOLD = "#C9A227"

def price(v):
    return f"{v:,.2f}".rstrip("0").rstrip(".")

def chrome(title, body, active=0, fab=False):
    """Shared phone frame: status bar, RTL header, body, bottom nav."""
    navs = [("الرئيسية", "M3 11l9-8 9 8v9a1 1 0 01-1 1h-5v-6H9v6H4a1 1 0 01-1-1z"),
            ("السوق", "M4 7h16l-1.5 12H5.5z"),
            ("الطلبات", "M6 3h12v18H6z"),
            ("المحفظة", "M3 7h18v12H3z"),
            ("حسابي", "M12 12a4 4 0 100-8 4 4 0 000 8zM4 21c0-4 4-6 8-6s8 2 8 6")]
    nav = ""
    for i, (label, d) in enumerate(navs):
        c = GREEN if i == active else "#9AA8A3"
        nav += f"""<div class="navi"><svg viewBox="0 0 24 24" width="21" height="21"><path d="{d}"
        fill="none" stroke="{c}" stroke-width="1.7" stroke-linejoin="round"/></svg>
        <span style="color:{c}">{label}</span></div>"""
    fab_html = (f'<div class="fab" style="background:{GREEN}">'
                '<svg viewBox="0 0 24 24" width="24" height="24"><path d="M12 5v14M5 12h14" '
                'stroke="#fff" stroke-width="2.2" stroke-linecap="round"/></svg></div>') if fab else ""
    return f"""<!doctype html><html dir="rtl" lang="ar"><head><meta charset="utf-8">
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{width:390px;height:844px;font-family:'Noto Naskh Arabic',sans-serif;
 background:{BG};overflow:hidden}}
.status{{height:34px;display:flex;align-items:center;justify-content:space-between;
 padding:0 22px;font-size:12.5px;color:{DARK};font-weight:600}}
.head{{padding:6px 18px 12px;display:flex;align-items:center;gap:10px}}
.head h1{{font-size:20px;color:{DARK};font-weight:700}}
.head p{{font-size:12px;color:#6B7C76;margin-top:2px}}
.search{{margin:0 18px 14px;background:#fff;border-radius:14px;padding:12px 14px;
 display:flex;align-items:center;gap:9px;color:#8A9995;font-size:13.5px;
 box-shadow:0 1px 4px rgba(11,110,79,.07)}}
.body{{padding:0 18px}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:11px}}
.card{{background:#fff;border-radius:16px;overflow:hidden;box-shadow:0 2px 8px rgba(11,110,79,.08)}}
.card .ph{{height:104px;background:#EEF3F1;display:flex;align-items:center;justify-content:center;
 font-size:26px;color:#B6C4BF}}
.card .ph img{{width:100%;height:100%;object-fit:cover}}
.card .info{{padding:9px 10px 11px}}
.card .nm{{font-size:11.5px;color:{DARK};line-height:1.45;height:33px;overflow:hidden}}
.card .pr{{font-size:14px;color:{GREEN};font-weight:700;margin-top:5px}}
.card .pr small{{font-size:9.5px;font-weight:400;color:#8A9995}}
.nav{{position:absolute;bottom:0;width:390px;height:64px;background:#fff;display:flex;
 border-top:1px solid #E8EFEC;padding-bottom:6px}}
.navi{{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;
 gap:2px;font-size:9.5px}}
.fab{{position:absolute;bottom:74px;left:18px;width:50px;height:50px;border-radius:50%;
 display:flex;align-items:center;justify-content:center;box-shadow:0 4px 12px rgba(11,110,79,.32)}}
</style></head><body>
<div class="status"><span>٩:٤١</span><span>◗◗◗ ⌁ ▮</span></div>
{title}
{body}
<div class="nav">{nav}</div>
{fab_html}
</body></html>"""

def head(title, sub):
    return f"""<div class="head"><div><h1>{title}</h1><p>{sub}</p></div></div>
<div class="search"><svg viewBox="0 0 24 24" width="16" height="16"><circle cx="11" cy="11" r="7"
fill="none" stroke="#8A9995" stroke-width="2"/><path d="M16 16l4 4" stroke="#8A9995" stroke-width="2"/></svg>
ابحث عن منتج، متجر، أو خدمة…</div>"""

def shop(products):
    cards = ""
    for p in products:
        cards += f"""<div class="card"><div class="ph"><img src="{p['img']}" alt=""></div>
<div class="info"><div class="nm">{p['n']}</div>
<div class="pr">{price(p['p'])} <small>ر.س</small></div></div></div>"""
    return chrome(head("السوق", "٣٨٩٢ منتجاً · ١٥ تصنيفاً"),
                  f'<div class="body"><div class="grid">{cards}</div></div>', active=1, fab=True)

def wallet():
    rows = [("إيداع رصيد", "＋", "+250.00", GREEN), ("تحويل إلى تاجر", "↗", "−120.00", "#B4453A"),
            ("استلام حوالة", "↙", "+75.00", GREEN), ("سحب إلى محفظة", "↘", "−300.00", "#B4453A")]
    tr = ""
    for name, ic, amt, col in rows:
        tr += f"""<div style="display:flex;align-items:center;gap:11px;background:#fff;
    border-radius:13px;padding:12px 13px;margin-bottom:9px">
    <div style="width:34px;height:34px;border-radius:10px;background:#EEF3F1;display:flex;
    align-items:center;justify-content:center;color:{GREEN};font-size:15px">{ic}</div>
    <div style="flex:1;font-size:13px;color:{DARK}">{name}</div>
    <div style="font-size:13.5px;font-weight:700;color:{col}">{amt}</div></div>"""
    return chrome("", f"""<div style="padding:8px 18px 0">
  <h1 style="font-size:20px;color:{DARK}">المحفظة</h1>
  <div style="margin-top:14px;border-radius:20px;padding:22px 20px;color:#fff;
   background:linear-gradient(135deg,{DARK},{GREEN})">
    <div style="font-size:12px;opacity:.82">الرصيد المتاح</div>
    <div style="font-size:31px;font-weight:700;margin-top:5px">١٢٬٤٥٠٫٧٥ <span
     style="font-size:14px;font-weight:400">ر.س</span></div>
    <div style="display:flex;gap:9px;margin-top:16px">
      <div style="flex:1;background:rgba(255,255,255,.18);border-radius:11px;padding:9px;
       text-align:center;font-size:12px">إيداع</div>
      <div style="flex:1;background:rgba(255,255,255,.18);border-radius:11px;padding:9px;
       text-align:center;font-size:12px">تحويل</div>
      <div style="flex:1;background:rgba(255,255,255,.18);border-radius:11px;padding:9px;
       text-align:center;font-size:12px">سحب</div>
    </div>
  </div>
  <div style="font-size:13px;color:{DARK};font-weight:600;margin:18px 0 10px">آخر العمليات</div>
  {tr}
</div>""", active=3)

def services():
    items = [("متجر إلكتروني", "تسوّق من آلاف المنتجات", "#0B6E4F"),
             ("محفظة رقمية", "إيداع، تحويل، وسحب فوري", "#1B5E8C"),
             ("توصيل ذكي", "تتبّع مباشر على الخريطة", "#B4601F"),
             ("حوالات مالية", "أرسل واستلم في ثوانٍ", "#7B3F9E"),
             ("مساعد ذكي", "استشارات فورية بالعربية", "#0E7C6B"),
             ("إعلانات ومتاجر", "منصة للتجار وأصحاب الأعمال", "#A33B54")]
    cards = ""
    for name, sub, col in items:
        cards += f"""<div class="card" style="padding:15px 13px">
    <div style="width:38px;height:38px;border-radius:11px;background:{col}1A;
     display:flex;align-items:center;justify-content:center;margin-bottom:9px">
     <div style="width:15px;height:15px;border-radius:4px;background:{col}"></div></div>
    <div style="font-size:12.5px;font-weight:600;color:{DARK}">{name}</div>
    <div style="font-size:10px;color:#7A8B86;margin-top:3px;line-height:1.5">{sub}</div></div>"""
    return chrome(head("الخدمات", "كل ما تحتاجه في منصة واحدة"),
                  f'<div class="body"><div class="grid">{cards}</div></div>', active=0)

def shot(name, html):
    d = OUT / f"{name}.html"
    d.write_text(html, encoding="utf-8")
    subprocess.run(["chromium", "--headless", "--no-sandbox", "--disable-gpu",
                    "--hide-scrollbars", "--force-device-scale-factor=3",
                    "--window-size=390,844", "--virtual-time-budget=12000",
                    f"--screenshot={OUT/name}.png", str(d)],
                   capture_output=True)
    return OUT / f"{name}.png"

if __name__ == "__main__":
    picks = json.load(open("/tmp/deck/picks.json"))
    for nm, html in [("screen_shop", shop(picks)), ("screen_wallet", wallet()),
                     ("screen_services", services())]:
        p = shot(nm, html)
        print(nm, p.exists(), p.stat().st_size if p.exists() else 0)
