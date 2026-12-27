"""Link previews (Discord and other chats): a small page with its own name, text and picture for every address people share.

A chat's preview knows nothing of what comes after the # of an address, so each page has a folder of its own:
/fall-2026/, /fall-2026/16/, /player/<id>/, /stats/wr/ … (pageUrl in index.html gives the same addresses). For a person
the small page only leads on to the site, with the same #hash. Run by .github/build-site.sh once _site/ is otherwise ready:
    python3 tools/share_pages.py [_site]
Pictures: a card per campaign and tab, the map's own picture, a card for the first CARDS players and the trophy echelon for the rest."""
import datetime, html, json, math, os, re, sys
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
SITE = Path(sys.argv[1] if len(sys.argv) > 1 else "_site")
# the site's address, from the repo's Pages settings
URL = re.sub(r"^http:", "https:", os.environ.get("SITE_URL") or "https://arttumts.github.io/campaign-leaderboard").rstrip("/") + "/"
NAME = "TMPOINTS"
CARDS = 1000                     # players with a picture of their own (some 35 kB each)
W, H = 1200, 630
MINT, GROUND = (143, 220, 198), (18, 18, 20)
RGB = {"fall": (232, 92, 23), "winter": (78, 128, 206), "spring": (196, 92, 116), "summer": (191, 208, 60), "training": (104, 226, 88),
       "learn": (96, 214, 120), "snow": (232, 78, 88), "rally": (232, 166, 93), "desert": (236, 202, 62)}
ART = {**{s: f"{s}.jpg" for s in ("fall", "winter", "spring", "summer", "training", "learn")}, **{s: f"disc-{s}.jpg" for s in ("snow", "rally", "desert")}}
# the site's tabs: address, title and text
TABS = {"campaigns": ("Campaigns", "Every seasonal campaign's leaderboard"), "maps": ("Maps", "World records, medals and times to beat"),
        "countries": ("Countries", ""), "speedruns": ("Speedruns", "The fastest runs of whole campaigns"),
        "stats": ("Stats", "Most WRs, highest completion, style masters and more"), "timeline": ("Timeline", "Trackmania from 2020 to today"),
        "compare": ("Compare", "Two players side by side"), "calculator": ("Calculator", "What your ranks would give"), "status": ("Status", "When each leaderboard was last updated")}
STATS = {"wr": "Most WRs", "t10": "Most TOP 10 times", "completion": "Highest completion", "consistent": "Most consistent", "single": "Best single campaigns",
         "versatile": "Most versatile", "oldmaps": "Old map masters", "careers": "Unc still got it", "longmaps": "Long map masters"}
RANK, PNAME, CODE, TOTAL, WR, T10, T100, MAPS, BEST, CRANK, ID, ECH = 0, 1, 2, 3, 4, 5, 6, 8, 9, 12, 19, 21      # R in index.html

load = lambda p: json.loads((SITE / "data" / p).read_text(encoding="utf-8"))
esc = lambda s: html.escape(str(s), quote=True)
fmt = lambda n: f"{n:,}"
hexc = lambda c: "#%02x%02x%02x" % tuple(c)
season = lambda name: name.split(" ")[0].lower()
slug = lambda name: re.sub(r"[^a-z0-9]+", "-", re.sub(r" Discovery$", "", name).lower()).strip("-")       # slug in index.html
emoji = lambda code: "".join(chr(0x1F1E6 + ord(c) - 97) for c in code) + " " if re.fullmatch("[a-z]{2}", code or "") else ""


def time_text(ms):
    m, s = divmod(ms, 60000)
    return f"{m}:{s // 1000:02}.{s % 1000:03}" if m else f"{s // 1000}.{s % 1000:03}"


def meta_tags(path, title, text, picture, color=MINT, large=True):
    t = title if title == NAME else f"{title} · {NAME}"
    return (f'<meta property="og:type" content="website"><meta property="og:site_name" content="{NAME}"><meta property="og:url" content="{URL}{path}">'
            f'<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(text)}"><meta property="og:image" content="{URL}{picture}">'
            f'<meta name="twitter:card" content="{"summary_large_image" if large else "summary"}"><meta name="theme-color" content="{hexc(color)}">'), t


def page(path, target, title, text, picture, color=MINT, large=True):
    """A page of its own for `path`, leading to `target` (a set's folder and the #hash)."""
    tags, t = meta_tags(path, title, text, picture, color, large)
    up = "../" * path.strip("/").count("/") + "../"
    base, _, tag = target.partition("#")
    out = SITE / path
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(
        f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{esc(t)}</title><meta name="viewport" content="width=device-width, initial-scale=1">'
        f'{tags}<meta name="description" content="{esc(text)}"><script>location.replace("{up}{base}"+(location.hash||"#{tag}"))</script>'
        f'<style>html{{background:#18181b}}a{{color:#18181b}}</style></head><body><a href="{up}{esc(target)}">{esc(title)}</a></body></html>', encoding="utf-8")


# ---- pictures
RANGES = [("latin", lambda o: o < 0x100 or 0x2000 <= o < 0x2070 or o in (0x131, 0x152, 0x153, 0x20AC, 0x2122)), ("latin-ext", lambda o: 0x100 <= o < 0x300 or 0x1E00 <= o < 0x1EA0),
          ("cyrillic", lambda o: 0x400 <= o < 0x460 or o in (0x490, 0x491)), ("greek", lambda o: 0x370 <= o < 0x400)]


@lru_cache(None)
def font(px, weight, part="latin"):
    f = ImageFont.truetype(str(ROOT / f"img/fonts/inter-{part}.woff2"), px)
    f.set_variation_by_axes([weight])
    return f


def runs(text):
    """The text in pieces by the font file that has its letters, or None when none has."""
    out = []
    for ch in text:
        part = next((p for p, has in RANGES if has(ord(ch))), None)
        if part is None:
            return None
        if out and out[-1][0] == part:
            out[-1][1] += ch
        else:
            out.append([part, ch])
    return out


def width(text, px, weight):
    return sum(font(px, weight, p).getlength(t) for p, t in runs(text))


def write(d, xy, text, px, weight, color, right=False, middle=False):
    x, y = xy
    w = width(text, px, weight)
    x -= w if right else w / 2 if middle else 0
    for part, t in runs(text):
        f = font(px, weight, part)
        d.text((x, y), t, font=f, fill=color, anchor="ls")
        x += f.getlength(t)
    return w


def fit(text, px, weight, room):
    while px > 26 and width(text, px, weight) > room:
        px -= 2
    return px


@lru_cache(None)
def ramp(w, h, stops, down=False):
    """A mask that goes through the stops (place, 0-255) across or down."""
    n, row = h if down else w, []
    for i in range(n):
        p = i / max(1, n - 1)
        for (a, x), (b, y) in zip(stops, stops[1:]):
            if p <= b:
                row.append(round(x + (y - x) * (p - a) / max(1e-9, b - a)) if p >= a else x)
                break
        else:
            row.append(stops[-1][1])
    m = Image.new("L", (1, n) if down else (n, 1))
    m.putdata(row)
    return m.resize((w, h))


@lru_cache(None)
def logo(h):
    im = Image.open(ROOT / "tools/logo.png")        # the top bar's logo (h1 in index.html), 136 px high
    return im.resize((round(im.width * h / im.height), h), Image.LANCZOS)


def sign(im):
    im.paste(logo(34), (56, 579), logo(34))


def art_card(out, art, name, color, sub=""):
    """A picture filling the card, dark towards the name in the bottom left corner."""
    im = Image.open(SITE / "img" / art).convert("RGB")
    if art == "home.webp":
        im = im.crop((300, 178, 1600, 860))         # the nearest cars above the name
    w = min(im.width, round(im.height * W / H))
    h = round(w * H / W)
    x = im.width - w if art not in ("home.webp", "disc-snow.jpg", "disc-rally.jpg", "disc-desert.jpg") else (im.width - w) // 2      # the season pictures have their car on the right
    im = im.crop((x, (im.height - h) // 2, x + w, (im.height - h) // 2 + h)).resize((W, H), Image.LANCZOS)
    im = Image.composite(Image.new("RGB", (W, H), GROUND), im, ImageChops.lighter(ramp(W, H, ((0, 0), (.4, 10), (.78, 205), (1, 245)), True), ramp(W, H, ((0, 130), (.55, 0), (1, 0)))))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, W, 5), fill=color)
    px = fit(name, 104, 750, W - 112)
    write(d, (56, 540 if not sub else 500), name, px, 750, (255, 255, 255))
    if sub:
        write(d, (58, 548), sub, 30, 500, (205, 205, 210))
    sign(im)
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out, quality=84, optimize=True)


@lru_cache(None)
def player_art(key):
    """The ground of a player's card, as in profileCanvas (index.html): the art of their best campaign fading in from the right."""
    bg, art = Image.new("RGB", (W, H), GROUND), Image.open(SITE / "img" / ART[key]).convert("RGB")
    h = 400
    w = round(h * art.width / art.height)
    art = art.resize((w, h), Image.LANCZOS)
    mask = ImageChops.multiply(ramp(w, h, ((0, 0), (.75, 128), (1, 158))), ramp(w, h, ((0, 255), (.3, 255), (1, 0)), True))
    bg.paste(art, (W - w, 0), mask)
    return bg


@lru_cache(None)
def glow():
    y, x = np.ogrid[:H, :W]
    return Image.fromarray((np.clip(1 - np.hypot(x, y) / 620, 0, 1) * 255 * .26).round().astype("uint8"))


@lru_cache(None)
def flag(code):
    codes = sorted(p.stem for p in (SITE / "flags").glob("*.svg"))
    sheet = Image.open(ROOT / "tools/flags.png").convert("RGB")
    k = codes.index(code) if code in codes else -1
    if k < 0 or (k // 16 + 1) * 48 > sheet.height:
        return None
    m = Image.new("L", (256, 192))
    ImageDraw.Draw(m).rounded_rectangle((0, 0, 255, 191), 24, 255)
    return sheet.crop((k % 16 * 64, k // 16 * 48, k % 16 * 64 + 64, k // 16 * 48 + 48)), m.resize((64, 48), Image.LANCZOS)


def flag_colors():
    m = re.search(r"FLAG_RGB = Object\.fromEntries\(`([^`]+)`", (ROOT / "index.html").read_text(encoding="utf-8"))
    return {x[:2]: [tuple(int(x[i + j:i + j + 2], 16) for j in (0, 2, 4)) for i in range(2, len(x), 6)] for x in m[1].split()} if m else {}


def player_card(job):
    out, r, country, cranks, names, n_maps, colors = job
    if runs(r[PNAME]) is None:
        return False
    cols = colors or [(163, 173, 186)]
    im = player_art(season(names[r[BEST][3]]) if 0 <= r[BEST][3] < len(names) else "fall").copy()
    im.paste(cols[0], (0, 0, W, H), glow())
    im.paste(Image.composite(Image.new("RGB", (W, 6), cols[-1]), Image.new("RGB", (W, 6), cols[0]), ramp(W, 6, ((0, 0), (1, 255)))), (0, 0))
    d, x = ImageDraw.Draw(im, "RGBA"), 56
    if r[ECH] is not None and (f := SITE / f"img/echelon/{r[ECH]}.png").exists():
        e = Image.open(f).convert("RGBA").resize((84, 84), Image.LANCZOS)
        im.paste(e, (x - 14, 54), e)
        x += 74
    if r[CODE] and (f := flag(r[CODE])):
        im.paste(f[0], (x, 72), f[1])
        x += 84
    px = fit(r[PNAME], 60, 700, W - 56 - x)
    write(d, (x, 96 + px * .36), r[PNAME], px, 700, (255, 255, 255))
    write(d, (56, 178), f"World #{fmt(r[RANK])}" + (f"  ·  {country} #{fmt(r[CRANK])}" if country and r[CRANK] else ""), 25, 400, (178, 178, 180))
    x = 56
    for v, label, col in ((fmt(r[TOTAL]), "points", MINT), (f"{round(r[MAPS] / n_maps * 100)}%", "completion", (255,) * 3), (fmt(r[WR]), "world record" if r[WR] == 1 else "world records", (255,) * 3),
                          (fmt(r[T10]), "TOP 10 times", (255,) * 3), (fmt(r[T100]), "TOP 100 times", (255,) * 3)):
        x += max(write(d, (x, 268), v, 46, 700, col), write(d, (x, 298), label, 18, 400, (160, 160, 163))) + 46
    # the campaign ranks: a bar each in its season's colour, taller for a better rank
    base, top, step = 552, 346, (W - 112) / len(names)
    worst = max([3] + [c for c in cranks if c]) * 1.35
    for i, name in enumerate(names):
        a, b, c = round(56 + step * i + step * .14), round(56 + step * i + step * .86), cranks[i] if i < len(cranks) else 0
        if not c:
            d.rounded_rectangle((a, base - 4, b, base), 2, (255, 255, 255, 15))
            continue
        h = round(max(8, (1 - math.log10(c) / math.log10(worst)) * (base - top)))
        m = Image.new("L", (b - a, h))
        ImageDraw.Draw(m).rounded_rectangle((0, 0, b - a - 1, h - 1), 4, 255)
        im.paste(RGB.get(season(name), MINT), (a, base - h), ImageChops.multiply(m, ramp(b - a, h, ((0, 242), (1, 77)), True)))
        if c <= 99:
            write(d, ((a + b) / 2, base - h + 17 if h > 24 else base - h - 6), f"#{c}", 12, 700, (0, 0, 0, 184) if h > 24 else (191, 191, 192), middle=True)
    sign(im)
    im.resize((960, 504), Image.LANCZOS).save(out, quality=78, optimize=True)
    return True


# ---- the pages
def main():
    meta, top = load("meta.json"), load("top.json")
    camps, maps = meta["campaigns"], meta["maps"]
    more = load("top-more.json") if meta.get("more") else [[r[10], r[14], r[15]] for r in top]
    countries = {c["code"]: c["name"] for c in meta["countries"]}
    podium = lambda rows: "\n".join(f"{i}. {emoji(c)}{n}  {v}" for i, (c, n, v) in enumerate(rows, 1))
    best = lambda rows, k: podium([(r[CODE], r[PNAME], fmt(r[k])) for r in sorted(rows, key=lambda r: -r[k])[:3]])
    pics = SITE / "img/share"
    pics.mkdir(parents=True, exist_ok=True)
    n = 0

    def map_pages(ms, cs, folder, prefix):
        """A set's maps: <campaign's folder>/<number in the campaign>/ with the map's own picture."""
        seen, count = {}, 0
        for i, m in enumerate(ms):
            c = m["c"]
            seen[c] = seen.get(c, 0) + 1
            pic = f"data/tm/{m['mid']}.jpg" if m.get("mid") and (SITE / f"data/tm/{m['mid']}.jpg").exists() else f"img/share/{slug(cs[c]['name'])}.jpg"
            wr = f"WR {time_text(m['wrTime'])} by {emoji(m.get('wrCode'))}{m.get('wrName') or '?'}\n" if m.get("wrTime") else ""
            text = wr + " · ".join(f"{k} {time_text(v)}" for k, v in (("AT", m.get("at")), ("TOP 100", m.get("t100")), ("TOP 1000", m["cut"] - 1 if m.get("cut") else 0)) if v)
            name = m["name"] if cs[c]["name"].split(" ")[0] in m["name"] or prefix == "" else f"{cs[c]['name']} {m['name']}"
            page(f"{folder(c)}{seen[c]:02}/", f"{prefix}#campaign={c}&map={i}", name, text, pic, RGB.get(season(cs[c]["name"]), MINT))
            count += 1
        return count

    # seasonal campaigns and their maps
    for i, c in enumerate(camps):
        s, col = slug(c["name"]), RGB.get(season(c["name"]), MINT)
        art_card(pics / f"{s}.jpg", ART.get(season(c["name"]), "fall.jpg"), c["name"], col)
        rows = sorted(((x[0][i], r) for r, x in zip(top, more) if x[0][i] > 0), key=lambda t: -t[0])[:3]
        page(f"{s}/", f"#campaign={i}", c["name"], podium([(r[CODE], r[PNAME], fmt(p)) for p, r in rows]), f"img/share/{s}.jpg", col)
        n += 1
    n += map_pages(maps, camps, lambda c: slug(camps[c]["name"]) + "/", "")
    # the next campaign
    end, (s, year) = camps[-1].get("end") or 0, camps[-1]["name"].split(" ")[:2]
    order = ["winter", "spring", "summer", "fall"]
    if end and s.lower() in order:
        k = (order.index(s.lower()) + 1) % 4
        name = f"{order[k].title()} {int(year) + (k == 0)}"
        art_card(pics / "upcoming.jpg", ART[order[k]], name, RGB[order[k]])
        when = datetime.datetime.fromtimestamp(end, datetime.timezone.utc)
        page("upcoming/", "#upcoming", name, f"Starts {when.day} {when:%B %Y}", "img/share/upcoming.jpg", RGB[order[k]])
    # Discovery, Training and Learn: the set's own page is a copy of the whole site, so it only gets the tags
    heads = {}
    for x in ("training", "learn", "discovery"):
        try:
            xm, xt = load(f"x/{x}/meta.json"), load(f"x/{x}/top.json")
        except OSError:
            continue
        for c in xm["campaigns"]:
            art_card(pics / f"{slug(c['name'])}.jpg", ART.get(season(c["name"]), "fall.jpg"), c["name"], RGB.get(season(c["name"]), MINT))
        if x == "discovery":
            art_card(pics / "discovery.jpg", "disc-rally.jpg", "Discovery", RGB["snow"], "Snow, Rally and Desert")
            for i, c in enumerate(xm["campaigns"]):
                rows = sorted((r for r in xt if r[10] and r[10][i] > 0), key=lambda r: -r[10][i])[:3]
                page(f"discovery/{slug(c['name'])}/", f"discovery/#campaign={i}", c["name"], podium([(r[CODE], r[PNAME], fmt(r[10][i])) for r in rows]), f"img/share/{slug(c['name'])}.jpg", RGB.get(season(c["name"]), MINT))
        n += map_pages(xm["maps"], xm["campaigns"], (lambda c: f"discovery/{slug(xm['campaigns'][c]['name'])}/") if x == "discovery" else (lambda c: f"{x}/"), f"{x}/")
        heads[f"{x}/"] = (x.title() if x == "discovery" else xm["campaigns"][0]["name"], best(xt, TOTAL), f"img/share/{x}.jpg", RGB["snow" if x == "discovery" else x])
    # the tabs and the Stats cards' pages
    for k, (title, text) in TABS.items():
        art_card(pics / f"{k}.jpg", "home.webp", title, MINT)
        if k == "countries":
            text = podium([(c["code"], c["name"], fmt(c["points"])) for c in sorted(meta["countries"], key=lambda c: -c["points"])[:3]])
        page(f"{k}/", f"#{k}", title, text, f"img/share/{k}.jpg")
    for k, title in STATS.items():
        art_card(pics / f"stats-{k}.jpg", "home.webp", title, MINT)
        text = best(top, {"wr": WR, "t10": T10}[k]) if k in ("wr", "t10") else podium([(r[CODE], r[PNAME], f"{round(r[MAPS] / len(maps) * 100)} %") for r in sorted(top, key=lambda r: -r[MAPS])[:3]]) if k == "completion" else TABS["stats"][1]
        page(f"stats/{k}/", f"#stat={k}", title, text, f"img/share/stats-{k}.jpg")
    # the players of the world list
    colors, names = flag_colors(), [c["name"] for c in camps]
    (pics / "p").mkdir(exist_ok=True)
    jobs = [(pics / f"p/{r[ID]}.jpg", r, countries.get(r[CODE], ""), more[i][2], names, len(maps), colors.get(r[CODE])) for i, r in enumerate(top[:CARDS])]
    try:
        with ProcessPoolExecutor() as ex:
            made = {j[1][ID] for j, ok in zip(jobs, ex.map(player_card, jobs, chunksize=25)) if ok}
    except Exception as e:                   # without the cards the players still have their trophies
        print(f"::warning::no player cards: {e!r}")
        made = set()
    for r in top:
        where = f"World #{fmt(r[RANK])}" + (f" · {countries[r[CODE]]} #{fmt(r[CRANK])}" if r[CODE] in countries and r[CRANK] else "")
        card, col = r[ID] in made, (colors.get(r[CODE]) or [MINT])[0]
        text = where if card else f"{where}\n{fmt(r[TOTAL])} points · {round(r[MAPS] / len(maps) * 100)} % completion" + (f"\n{fmt(r[WR])} WRs" if r[WR] > 1 else "") + (f" · {fmt(r[T10])} TOP 10{'s' if r[T10] > 1 else ''}" if r[T10] else "")
        page(f"player/{r[ID]}/", f"#player={r[ID]}", r[PNAME], text, f"img/share/p/{r[ID]}.jpg" if card else f"img/echelon/{r[ECH] if r[ECH] is not None else 0}.png", col, card)
    # the front page's and the sets' tags go into the pages themselves. <base>: files are read from the site's root whatever the address shows
    art_card(pics / "home.jpg", "home.webp", "All-time leaderboard", MINT, "Every seasonal campaign")
    heads[""] = (NAME, "All-time points leaderboard of Trackmania's official campaigns\n" + best(top, TOTAL), "img/share/home.jpg", MINT)
    for path, (title, text, pic, col) in heads.items():
        f = SITE / path / "index.html"
        s = f.read_text(encoding="utf-8")
        tags = meta_tags(path, title, text, pic, col)[0]
        assert s.count('<meta name="description"') == 1
        s = s.replace('<meta name="description"', tags + '<meta name="description"', 1)
        if not path:
            assert "<base" not in s[:2000]
            s = s.replace("<head>", '<head><base href="./">', 1)
        f.write_text(s, encoding="utf-8")
    # an address without a page of its own (a player no longer on the list): the site itself, by the #hash or the address
    (SITE / "404.html").write_text(
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>' + NAME + '</title><style>html{background:#18181b}</style><script>'
        f'var r="{urlsplit(URL).path}",p=/^(?:(training|learn|discovery)\\/)?(.*)/.exec(location.pathname.slice(r.length)),m=/^player\\/([0-9a-f]{{10}})/.exec(p[2]);'
        'location.replace(r+(p[1]?p[1]+"/":"")+(location.hash||(m?"#player="+m[1]:"")))</script></head><body></body></html>', encoding="utf-8")
    print(f"Share pages: {n} campaigns and maps, {len(top)} players ({len(made)} cards)")


if __name__ == "__main__":
    main()
