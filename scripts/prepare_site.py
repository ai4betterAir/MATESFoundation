"""Stage the website without changing source assets or authored page layouts."""
from pathlib import Path
from urllib.parse import unquote, quote, urlsplit, urljoin
from html.parser import HTMLParser
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "_site"
DOMAIN = "https://mates.foundation/"
OLD = "https://ai4betterair.github.io/MATESFoundation/"
NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
XHTML = "http://www.w3.org/1999/xhtml"

def public_pages(root):
    return sorted([*root.glob("*.html"), *(root / "bn").glob("*.html")])

def stage():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    for p in ROOT.glob("*.html"):
        shutil.copy2(p, OUT / p.name)
    for folder in ("assets", "bn"):
        shutil.copytree(ROOT / folder, OUT / folder)
    for name in (".nojekyll", "CNAME"):
        if (ROOT / name).is_file():
            shutil.copy2(ROOT / name, OUT / name)
    # Preserve originals; add WebP variants only for large raster images.
    variants = {}
    for p in sorted((OUT / "assets").rglob("*")):
        if not p.is_file() or p.suffix.lower() not in (".png", ".jpg", ".jpeg") or p.stat().st_size < 500_000:
            continue
        # Keep the official logo byte-for-byte in rendered pages.
        if p.name == "mates-foundation-logo.png":
            continue
        target = p.with_name(p.name + ".webp")
        with Image.open(p) as raw:
            if getattr(raw, "is_animated", False):
                continue
            im = ImageOps.exif_transpose(raw)
            im.thumbnail((1920, 1920), Image.Resampling.LANCZOS)
            im = im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB")
            im.save(target, "WEBP", quality=88, method=6)
        if target.stat().st_size >= p.stat().st_size:
            target.unlink()
            continue
        rel = p.relative_to(OUT).as_posix()
        variants[rel] = target.relative_to(OUT).as_posix()
        print(f"IMAGE {rel}: {p.stat().st_size:,} -> {target.stat().st_size:,} bytes")
    # Replace only image URL attributes and CSS url() references, not links to originals.
    def image_url(value, source):
        parsed = urlsplit(value)
        if parsed.scheme or parsed.netloc or not parsed.path:
            return value
        resolved = (source.parent / unquote(parsed.path)).resolve()
        try:
            rel = resolved.relative_to(OUT.resolve()).as_posix()
        except ValueError:
            return value
        if rel not in variants:
            return value
        import posixpath
        replacement = posixpath.relpath(variants[rel], source.parent.relative_to(OUT).as_posix())
        return quote(replacement, safe="/") + ("?" + parsed.query if parsed.query else "") + ("#" + parsed.fragment if parsed.fragment else "")
    pages = public_pages(OUT)
    for p in pages:
        s = p.read_text(encoding="utf-8").replace(OLD, DOMAIN)
        s = re.sub(r'(<img\b[^>]*?\bsrc\s*=\s*)(["\'])(.*?)\2', lambda m: m[1]+m[2]+image_url(m[3],p)+m[2], s, flags=re.I|re.S)
        s = re.sub(r'url\(\s*(["\']?)([^)"\']+)\1\s*\)', lambda m: "url("+m[1]+image_url(m[2].strip(),p)+m[1]+")",s)
        # Rebuild canonical and language metadata from the actual staged path.
        rel = p.relative_to(OUT).as_posix()
        en = rel.removeprefix("bn/")
        s = re.sub(r'<link\b[^>]*\brel=["\']canonical["\'][^>]*>', '', s, flags=re.I)
        s = re.sub(r'<link\b(?=[^>]*\brel=["\']alternate["\'])(?=[^>]*\bhreflang=)[^>]*>', '', s, flags=re.I)
        links = f'<link rel="canonical" href="{DOMAIN+rel}">'
        for lang, dest in (("en",en),("bn-BD","bn/"+en),("x-default",en)):
            if (OUT / dest).is_file():
                links += f'<link rel="alternate" hreflang="{lang}" href="{DOMAIN+dest}">'
        s = s.replace("</head>", links+"</head>", 1)
        if p.name == "404.html" and not re.search(r'name=["\']robots["\']',s,re.I):
            s = s.replace("</head>", '<meta name="robots" content="noindex,follow"></head>',1)
        # Keep above-the-fold images eager; decode lazy images asynchronously.
        s = re.sub(r'<img\b[^>]*>', lambda m: m[0][:-1]+' decoding="async">' if re.search(r'\bloading=["\']lazy["\']',m[0],re.I) and not re.search(r'\bdecoding=',m[0],re.I) and not m[0].endswith('/>') else m[0],s,flags=re.I)
        p.write_text(s,encoding="utf-8")
    for p in (OUT / "assets").rglob("*.css"):
        s = p.read_text(encoding="utf-8")
        s = re.sub(r'url\(\s*(["\']?)([^)"\']+)\1\s*\)',lambda m:"url("+m[1]+image_url(m[2].strip(),p)+m[1]+")",s)
        p.write_text(s,encoding="utf-8")
    ET.register_namespace("",NS)
    ET.register_namespace("xhtml",XHTML)
    sitemap = ET.Element(f"{{{NS}}}urlset")
    for p in pages:
        if p.name in ("404.html", "admin.html"):
            continue
        rel = p.relative_to(OUT).as_posix()
        en = rel.removeprefix("bn/")
        node = ET.SubElement(sitemap,f"{{{NS}}}url")
        ET.SubElement(node,f"{{{NS}}}loc").text = DOMAIN+rel
        for lang, dest in (("en",en),("bn-BD","bn/"+en),("x-default",en)):
            if (OUT / dest).is_file():
                ET.SubElement(node,f"{{{XHTML}}}link",rel="alternate",hreflang=lang,href=DOMAIN+dest)
    ET.indent(sitemap)
    ET.ElementTree(sitemap).write(OUT/"sitemap.xml",encoding="utf-8",xml_declaration=True)
    (OUT/"robots.txt").write_text("User-agent: *\nAllow: /\nSitemap: "+DOMAIN+"sitemap.xml\n",encoding="utf-8")
    # Clean administrator entry points; preserve existing authenticated page.
    for folder, destination, label, lang in (
        ("admin", "../admin.html", "Continue to administrator login", "en"),
        ("bn/admin", "../admin.html", "প্রশাসক লগইন পাতায় যান", "bn-BD"),
    ):
        route = OUT / folder
        route.mkdir(parents=True, exist_ok=True)
        (route / "index.html").write_text(
            f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="robots" content="noindex,nofollow">'
            f'<meta http-equiv="refresh" content="0;url={destination}">'
            f'<title>{label} | MATES Foundation</title></head>'
            f'<body><p><a href="{destination}">{label}</a></p></body></html>',
            encoding="utf-8")
    print(f"Staged {len(pages)} HTML pages and {len(variants)} optimized images.")

class Page(HTMLParser):
    def __init__(self, path):
        super().__init__(convert_charrefs=True)
        self.path=path
        self.ids=set()
        self.refs=[]
        self.canonical=[]
        self.alternates={}
        self.feed(path.read_text(encoding="utf-8"))
    def handle_starttag(self, tag, attrs):
        d=dict(attrs)
        if d.get("id"): self.ids.add(d["id"])
        if tag=="a" and d.get("name"): self.ids.add(d["name"])
        for attr in ("href","src","poster"):
            if d.get(attr): self.refs.append(d[attr])
        if tag=="link" and d.get("rel")=="canonical":
            self.canonical.append(d.get("href"))
        if tag=="link" and d.get("rel")=="alternate" and d.get("hreflang"):
            self.alternates[d["hreflang"]]=d.get("href")

def validate():
    pages={p.relative_to(OUT).as_posix():Page(p) for p in public_pages(OUT)}
    errors=[]
    warnings=[]
    checked=0
    def check(source, value):
        nonlocal checked
        if value.startswith(("data:","mailto:","tel:","javascript:")):
            return
        u=urlsplit(urljoin(DOMAIN+source,value))
        if u.scheme not in ("http","https") or u.netloc!="mates.foundation":
            return
        rel=unquote(u.path).lstrip("/")
        if not rel or rel.endswith("/"): rel+="index.html"
        checked+=1
        if not (OUT/rel).is_file():
            errors.append(f"{source}: missing target {value}")
        elif u.fragment and rel in pages and unquote(u.fragment) not in pages[rel].ids:
            warnings.append(f"{source}: missing fragment {value}")
    for rel,page in pages.items():
        en=rel.removeprefix("bn/")
        if en not in pages or "bn/"+en not in pages:
            errors.append(f"{rel}: missing language counterpart")
        if page.canonical != [DOMAIN+rel]:
            warnings.append(f"{rel}: incorrect canonical {page.canonical}")
        for lang,dest in (("en",en),("bn-BD","bn/"+en),("x-default",en)):
            if page.alternates.get(lang)!=DOMAIN+dest:
                warnings.append(f"{rel}: incorrect {lang} alternate")
        for ref in page.refs: check(rel,ref)
        for match in re.finditer(r'url\(\s*(["\']?)([^)"\']+)\1\s*\)',page.path.read_text(encoding="utf-8")):
            check(rel,match[2].strip())
    for p in (OUT/"assets").rglob("*.css"):
        for m in re.finditer(r'url\(\s*(["\']?)([^)"\']+)\1\s*\)',p.read_text(encoding="utf-8")):
            check(p.relative_to(OUT).as_posix(),m[2].strip())
    print(f"Checked {checked} internal references across {len(pages)} pages.")
    for w in sorted(set(warnings)): print("WARNING:",w)
    for e in sorted(set(errors)): print("ERROR:",e)
    if errors: raise SystemExit(1)
    print("Validation passed (missing fragments are reported separately).")

if __name__=="__main__":
    stage()
    validate()
