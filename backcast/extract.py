"""Main-text extraction from archived HTML (bs4 + lxml), dates found in a text, forecast-site pattern, Wikipedia wikitext to text."""
import re, json, datetime as dt
from urllib.parse import urlparse
from bs4 import BeautifulSoup, Comment

MAXC = 6000
BAD_CLASS = re.compile(r"(^|[-_ ])(nav|navbar|menu|footer|header|aside|sidebar|related|recommend|recirc|latest|trending|most-?read|most-?popular|popular|newsletter|subscribe|subscription|comment|comments|share|social|promo|advert|ad-|ads|sponsor|outbrain|taboola|more-stories|read-more|readmore|also-read|you-may|ticker|breaking|cookie|consent|paywall|signup|sign-up|login|breadcrumb|tags|tag-list|author-bio|byline-block|caption-credit|skip|toolbar|widget|carousel|playlist|video-list|top-stories|must-read|editors-picks|live-blog-list|teaser|card-list|listing|liveblog-nav)($|[-_ ])", re.I)
MON = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
ISO = re.compile(r"\b(20\d\d)-(\d{2})-(\d{2})\b")
MDY = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? (\d{1,2})(?:st|nd|rd|th)?,? (20\d\d)\b")
DMY = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)? (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?,? (20\d\d)\b")
# dates without a year (read as the year of the ask): "Sept. 21", "21 September", "October 3"
MD = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? (\d{1,2})(?:st|nd|rd|th)?\b(?!,? ?20\d\d)(?! ?(?:percent|per cent|%|years?|months?|days?|hours?|million|billion|bps|basis))")
DM = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)? (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\b(?!\.? ?20\d\d)")
FORECAST = re.compile(r"polymarket|kalshi|prediction market|metaculus|manifold|registered probability|% forecast|implied (odds|probability)|betting odds|bookmaker|\bodds\b", re.I)
MARKET_HOSTS = re.compile(r"polymarket|kalshi|metaculus|manifold\.markets|predictit|gjopen|goodjudgment|smarkets|betfair|oddschecker|electionbettingodds|predictpedia|predictiongenius|predictionticker|predictmarketcap|predictdesks|pollytic|oddsshopper|lines\.com|davemanuel|tradingeconomics|forecast\.|insightprediction|futuur|myriad|augur|betonline|bovada|sportsbook|covers\.com|actionnetwork", re.I)
FUTURE_CUE = re.compile(r"\b(will|would|scheduled|schedule|due|set to|set for|expected|expects|expect|ahead of|upcoming|next|planned|plans|plan to|slated|deadline|until|through|by|before|on or before|to be held|takes place|take place|to take place|is to|are to|to meet|meets on|will meet|runoff|second round|election day|vote on|goes to the polls|go to the polls|to be released|to be published|release|due out|forecast|projected|target|starting|starts|begins|begin|from|effective|expires|expire|end of|later this|coming|following|approach|approaches|approaching|looms|looming|run-up|ahead|weeks before|days before|days to go|slated|awaits|await)\b", re.I)


def _d(y, m, d):
    try:
        return dt.date(int(y), int(m), int(d))
    except ValueError:
        return None


def dates_in(text, year, with_yearless=True):
    """[(date, start, end)] for explicit dates; year-less dates are read as `year`."""
    out = []
    for m in ISO.finditer(text):
        x = _d(m.group(1), m.group(2), m.group(3))
        if x:
            out.append((x, m.start(), m.end()))
    for m in MDY.finditer(text):
        x = _d(m.group(3), MON[m.group(1)[:3].lower()], m.group(2))
        if x:
            out.append((x, m.start(), m.end()))
    for m in DMY.finditer(text):
        x = _d(m.group(3), MON[m.group(2)[:3].lower()], m.group(1))
        if x:
            out.append((x, m.start(), m.end()))
    if with_yearless:
        def other_year(m):
            # a year other than the ask year in the same sentence: the year-less date belongs to that year
            a = max(text.rfind(".", 0, m.start()), text.rfind("\n", 0, m.start())) + 1
            b = min([i for i in (text.find(".", m.end()), text.find("\n", m.end())) if i != -1] or [len(text)])
            ys = set(re.findall(r"\b(19\d\d|20\d\d)\b", text[a:b]))
            return bool(ys) and str(year) not in ys
        for m in MD.finditer(text):
            x = _d(year, MON[m.group(1)[:3].lower()], m.group(2))
            if x and not other_year(m):
                out.append((x, m.start(), m.end()))
        for m in DM.finditer(text):
            x = _d(year, MON[m.group(2)[:3].lower()], m.group(1))
            if x and not other_year(m):
                out.append((x, m.start(), m.end()))
    return out


def late_dates(text, as_of_date):
    """Dates after as_of_date with the sentence around them and a guess of why (scheduled / unclear)."""
    res = []
    seen = set()
    for x, s, e in dates_in(text, as_of_date.year):
        if x <= as_of_date:
            continue
        a = max(text.rfind(".", 0, s), text.rfind("\n", 0, s)) + 1
        b = min([i for i in (text.find(".", e + 1), text.find("\n", e)) if i != -1] or [len(text)])
        sent = re.sub(r"\s+", " ", text[a:b + 1]).strip()[:300]
        key = (x, sent[:60])
        if key in seen:
            continue
        seen.add(key)
        res.append({"date": x.isoformat(), "sentence": sent, "kind": "scheduled" if FUTURE_CUE.search(sent) else "unclear"})
    return res


def has_forecast_text(text):
    t = re.sub(r"\bat odds\b|\bagainst (all|the) odds\b|\bdefied the odds\b|\bodds and ends\b", " ", text, flags=re.I)
    m = FORECAST.search(t)
    return m.group(0) if m else None


def _meta(soup, *names):
    for n in names:
        for attr in ("property", "name", "itemprop"):
            t = soup.find("meta", attrs={attr: n})
            if t and t.get("content"):
                return t["content"].strip()
    return None


def _jsonld(soup):
    body = None
    pub = None
    head = None
    for s in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.I)}):
        try:
            d = json.loads(s.string or s.get_text() or "")
        except Exception:
            continue
        stack = [d]
        while stack:
            o = stack.pop()
            if isinstance(o, list):
                stack.extend(o)
            elif isinstance(o, dict):
                if isinstance(o.get("articleBody"), str) and len(o["articleBody"]) > len(body or ""):
                    body = o["articleBody"]
                if isinstance(o.get("datePublished"), str) and not pub:
                    pub = o["datePublished"]
                if isinstance(o.get("headline"), str) and not head:
                    head = o["headline"]
                for v in o.values():
                    if isinstance(v, (dict, list)):
                        stack.append(v)
    return body, pub, head


def _clean(s):
    s = s.replace("\xa0", " ")
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def _bad(el):
    for a in ("class", "id", "role", "aria-label", "data-testid", "data-component"):
        v = el.get(a)
        if not v:
            continue
        v = " ".join(v) if isinstance(v, list) else str(v)
        if BAD_CLASS.search(v):
            return True
    return False


def extract_html(raw, url=None):
    """Returns dict(title, published, text, method) or None."""
    if isinstance(raw, bytes):
        # archived bodies can keep the original content encoding (zstd, gzip, brotli is not handled)
        if raw[:4] == b"\x28\xb5\x2f\xfd":
            try:
                import zstandard
                raw = zstandard.ZstdDecompressor().decompressobj().decompress(raw)
            except Exception:
                return None
        elif raw[:2] == b"\x1f\x8b":
            try:
                import gzip as _gz
                raw = _gz.decompress(raw)
            except Exception:
                return None
        head = raw[:3000].decode("latin-1", "ignore")
        m = re.search(r"charset=[\"']?([A-Za-z0-9_\-]+)", head)
        enc = (m.group(1) if m else "utf-8").lower()
        try:
            html = raw.decode(enc, "replace")
        except LookupError:
            html = raw.decode("utf-8", "replace")
    else:
        html = raw
    if len(html) < 500:
        return None
    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:
        return None
    ld_body, ld_pub, ld_head = _jsonld(soup)
    title = _meta(soup, "og:title", "twitter:title") or ld_head or (soup.title.get_text(" ", strip=True) if soup.title else None)
    pub = _meta(soup, "article:published_time", "og:article:published_time", "datePublished", "date", "pubdate", "publish-date", "parsely-pub-date",
                "sailthru.date", "dc.date", "DC.date.issued", "cXenseParse:recs:publishtime", "article.published", "last-modified") or ld_pub
    if not pub:
        t = soup.find("time", attrs={"datetime": True})
        if t:
            pub = t["datetime"]
    for t in soup(["script", "style", "noscript", "template", "svg", "form", "iframe", "button", "figure", "figcaption", "select", "input", "label"]):
        t.decompose()
    total0 = sum(len(p.get_text(" ", strip=True)) for p in soup.find_all("p")) or 1
    for t in soup(["nav", "footer", "aside", "header"]):
        if t.decomposed:
            continue
        # some sites wrap the whole page in <nav> or <header>: keep a block that holds most of the paragraphs
        if sum(len(p.get_text(" ", strip=True)) for p in t.find_all("p")) > 0.3 * total0:
            continue
        t.decompose()
    for c in soup.find_all(string=lambda x: isinstance(x, Comment)):
        c.extract()
    total = sum(len(p.get_text(" ", strip=True)) for p in soup.find_all("p")) or 1
    for el in list(soup.find_all(True)):
        if el.attrs is None or el.decomposed:
            continue
        if el.name in ("html", "body", "main", "article"):
            continue
        if _bad(el):
            # a layout wrapper that holds most of the paragraphs is not boilerplate (e.g. class "with-sidebar")
            inside = sum(len(p.get_text(" ", strip=True)) for p in el.find_all("p"))
            if inside > 0.3 * total:
                continue
            el.decompose()
    method = None
    text = None

    def paras(root):
        out = []
        for el in root.find_all(["p", "h1", "h2", "h3", "h4", "li", "blockquote", "td", "th"]):
            if el.name in ("li", "td", "th") and el.find(["p", "li", "td", "th"]):
                continue
            if el.name == "p" and el.find_parent(["li", "blockquote", "td"]) is not None and False:
                continue
            t = el.get_text(" ", strip=True)
            if not t:
                continue
            if el.name in ("li", "td", "th") and len(t) < 40:
                continue
            if el.name == "p" and len(t) < 30 and not re.search(r"[.?!:]$", t):
                continue
            if el.name.startswith("h"):
                t = "## " + t if el.name != "h1" else "# " + t
            out.append(t)
        # drop consecutive duplicates (blockquote + p)
        ded = []
        for t in out:
            if ded and (t == ded[-1] or t in ded[-1]):
                continue
            ded.append(t)
        return ded

    cands = []
    for sel in [soup.find(attrs={"itemprop": "articleBody"}), soup.find("article"), soup.find(attrs={"class": re.compile(r"article[-_ ]?(body|content|text)|story[-_ ]?(body|content|text)|post[-_ ]?(body|content)|entry[-_ ]?content|rich-?text|body-?copy|content__body|article__content|wysiwyg", re.I)}),
                soup.find("main"), soup.find(attrs={"role": "main"}), soup.body]:
        if sel is None:
            continue
        ps = paras(sel)
        tx = "\n\n".join(ps)
        cands.append((len(tx), tx))
        if len(tx) >= 1200:
            break
    if cands:
        text = max(cands)[1]
        method = "dom"
    if ld_body and len(ld_body) > max(600, 0.6 * len(text or "")):
        text = ld_body
        method = "jsonld"
    if not text:
        return None
    text = _clean(text)
    if title:
        title = _clean(title)[:300]
    return {"title": title, "published": pub, "text": text[:MAXC], "full_len": len(text), "method": method}


# ---------------------------------------------------------------- Wikipedia wikitext
def _strip_templates(s):
    # keep the visible part of a few inline templates, drop the others (innermost first)
    def keep(m):
        inner = m.group(1)
        parts = [p.strip() for p in inner.split("|")]
        name = parts[0].lower().strip()
        if name in ("opdrts",):
            xs = [p for p in parts[1:] if p and "=" not in p and p.lower() != "year"]
            if len(xs) >= 4:
                return f"{xs[0]}–{xs[1]} {xs[2]} {xs[3]}"
            if len(xs) == 3:
                return f"{xs[0]} {xs[1]} {xs[2]}"
            return " ".join(xs)
        if name in ("dts", "start date", "end date", "start date and age", "date"):
            return " ".join(p for p in parts[1:] if p and "=" not in p)
        if name in ("nowrap", "small", "abbr", "lang", "nobr", "nobreak", "nowr", "smaller", "large", "center", "sup", "sub", "nw", "plainlist", "ubl", "unbulleted list", "flatlist", "hlist", "color"):
            xs = [p for p in parts[1:] if "=" not in p]
            if name in ("lang", "color") and len(xs) >= 2:
                xs = xs[1:]
            if name == "abbr" and xs:
                xs = xs[:1]
            return " ".join(xs)
        if name in ("convert", "cvt") and len(parts) >= 3:
            return f"{parts[1]} {parts[2]}"
        if name in ("circa", "c."):
            return "c. " + " ".join(parts[1:2])
        if name in ("percentage", "pct") and len(parts) >= 3:
            try:
                return f"{100 * float(parts[1]) / float(parts[2]):.1f}%"
            except Exception:
                return ""
        if name in ("increase", "decrease", "steady", "gain", "loss", "profit"):
            return {"increase": "+", "gain": "+", "profit": "+", "decrease": "-", "loss": "-", "steady": "="}[name] + " ".join(parts[1:2])
        return ""
    prev = None
    n = 0
    while prev != s and n < 40:
        prev = s
        s = re.sub(r"\{\{([^{}]*)\}\}", keep, s)
        n += 1
    return s


def wikitext_to_text(wt):
    s = wt
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"<ref[^>/]*/>", "", s)
    s = re.sub(r"<ref[^>]*>.*?</ref>", "", s, flags=re.S)
    s = re.sub(r"<(gallery|timeline|imagemap|math|score|syntaxhighlight|graph)[^>]*>.*?</\1>", "", s, flags=re.S | re.I)
    s = _strip_templates(s)
    s = re.sub(r"\[\[(?:File|Image|Category|Media):[^\[\]]*(?:\[\[[^\[\]]*\]\][^\[\]]*)*\]\]", "", s, flags=re.I)
    s = re.sub(r"\[\[[^\[\]|]*\|([^\[\]]*)\]\]", r"\1", s)
    s = re.sub(r"\[\[([^\[\]]*)\]\]", r"\1", s)
    s = re.sub(r"\[https?://[^\s\]]+ ([^\]]*)\]", r"\1", s)
    s = re.sub(r"\[https?://[^\s\]]+\]", "", s)
    s = re.sub(r"'{2,}", "", s)
    s = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
    s = re.sub(r"</?[a-zA-Z][^>]*>", "", s)
    s = s.replace("&nbsp;", " ").replace("&ndash;", "–").replace("&mdash;", "—").replace("&amp;", "&")
    out = []
    in_table = False
    row = []
    for line in s.split("\n"):
        l = line.strip()
        if l.startswith("{|"):
            in_table = True
            row = []
            continue
        if in_table:
            if l.startswith("|}"):
                if row:
                    out.append(" | ".join(row))
                in_table = False
                row = []
                continue
            if l.startswith("|-"):
                if row:
                    out.append(" | ".join(row))
                row = []
                continue
            if l.startswith("|+"):
                out.append(l[2:].strip())
                continue
            if l.startswith("!") or l.startswith("|"):
                cells = re.split(r"\|\||!!", l[1:])
                for c in cells:
                    if "|" in c and re.match(r"^[^|\[\]]*(style|class|rowspan|colspan|align|scope|width|bgcolor|data-sort-value|valign|title)\s*=", c.strip(), re.I):
                        c = c.split("|", 1)[1]
                    elif re.match(r"^\s*(style|class|rowspan|colspan|align|scope|width|bgcolor|data-sort-value|valign)\s*=[^|]*$", c.strip(), re.I):
                        c = ""
                    c = c.strip()
                    if c:
                        row.append(c)
                continue
            if l:
                row.append(l)
            continue
        m = re.match(r"^(=+)\s*(.*?)\s*=+$", l)
        if m:
            out.append("\n" + "#" * min(len(m.group(1)), 4) + " " + m.group(2))
            continue
        l = re.sub(r"^[*#:;]+\s*", "- " if l[:1] in "*#" else "", l)
        if l:
            out.append(l)
    t = "\n".join(out)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


SEC_PRI = re.compile(r"poll|candidat|campaign|background|parties|contest|electoral system|decision|timeline|events|negotiat|talks|summit|visit|history|20[0-9][0-9]|recent|monetary|policy|rate|inflation|econom|outlook|forecast|aftermath|reactions|result", re.I)
SEC_DROP = re.compile(r"^(references|external links|see also|notes|further reading|bibliography|sources|citations|footnotes)$", re.I)


def wiki_select(text, maxc=MAXC):
    """Lead (up to 2,600 chars) + the sections whose heading looks relevant, in page order, up to maxc."""
    parts = re.split(r"\n(?=#{2,4} )", text)
    lead = parts[0].strip()
    secs = []
    for p in parts[1:]:
        head = p.split("\n", 1)[0].lstrip("# ").strip()
        if SEC_DROP.match(head):
            continue
        secs.append((head, p.strip()))
    out = lead[:2600]
    pri = [s for s in secs if SEC_PRI.search(s[0])]
    rest = [s for s in secs if not SEC_PRI.search(s[0])]
    for head, body in pri + rest:
        room = maxc - len(out) - 2
        if room < 200:
            break
        out += "\n\n" + body[:room]
    return out[:maxc]
