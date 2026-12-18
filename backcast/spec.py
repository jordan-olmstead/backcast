"""The search spec of one question: which URLs can belong to its packet.

  tags  source tags (sources.py) whose sections are listed for the question; 'global' is always added
  k1    entity words, regex: one must be in the URL path (whole token), and in the page text
  k2    topic words, regex: one must be in the URL path, and in the page text
  wiki  Wikipedia titles; the packet takes the last revision of each before the ask
  ap    URL slug prefixes listed on apnews.com/article/ (and dw.com, politico.eu for European tags)
  px    optional extra Wayback prefixes (an official site section), listed for 120 days before the ask
  off   optional regex: URLs that match it are official pages kept with no keyword test
  query a one-line description of the question, kept with the packet

The calling agent should write the spec; it decides recall and precision. draft() makes one from the question text
when the agent did not: proper names become k1, a topic lexicon becomes k2, Wikipedia search gives the titles."""
import re

from . import net

ECON = r"rate|rates|inflation|cpi|prices|central-bank|centralbank|policy|hike|cut|hold|economy|economic|monetary|interest|gdp|growth|unemployment|jobless|jobs|labour|labor|recession|currency|forecast|outlook|bank|tariff|tariffs|trade|deficit|budget"
ELEX = r"election|elections|vote|voters|voting|poll|polls|campaign|candidate|ballot|coalition|government|parliament|party|mayor|referendum|runoff|majority|seats"
WAR = r"strike|strikes|attack|attacks|drone|drones|missile|missiles|war|ceasefire|truce|military|forces|troops|offensive|talks|peace|sanction|sanctions|deal|summit|meeting|meets|visit|visits|agreement"
USPOL = r"trump|white-house|congress|senate|house|republican|republicans|democrat|democrats|gop|administration|bill|vote|court|justice|fbi|doj|speaker|shutdown|election|midterm|midterms|poll|polls"
TECH = r"ai|model|models|openai|anthropic|google|chip|chips|nvidia|launch|release|releases|startup|tech|software"
LEXICONS = [  # (cue in the question, topic regex, tags)
    (r"\b(rate|rates|inflation|cpi|gdp|unemployment|payrolls|jobs report|recession|central bank|fed|federal reserve|ecb|boe|boj|basis points|bps|yield|tariff)\b", ECON, ["econ"]),
    (r"\b(election|elect|vote|poll|parliament|seats|mayor|president|prime minister|referendum|runoff|governor|senate|house|coalition)\b", ELEX, []),
    (r"\b(war|strike|attack|military|troops|ceasefire|missile|drone|invade|invasion|sanction|nato|talks|peace)\b", WAR, []),
    (r"\b(trump|congress|senate|white house|republican|democrat|supreme court|biden|vance|speaker|shutdown)\b", USPOL, ["uspol"]),
    (r"\b(ai|openai|anthropic|gemini|gpt|llm|model|nvidia|chip|semiconductor|spacex|tesla|apple|microsoft)\b", TECH, ["tech"]),
]
REGION_TAGS = {
    "ukraine": r"ukrain|kyiv|zelensky", "russia": r"russia|kremlin|putin|moscow|duma", "mideast": r"israel|gaza|iran|lebanon|syria|saudi|yemen|iraq|hezbollah|hamas|qatar|uae|gulf",
    "germany": r"german|merz|bundestag|afd", "france": r"france|french|macron", "uk": r"\buk\b|britain|british|starmer|england|scotland", "spain": r"spain|spanish|catalan",
    "nordic": r"sweden|swedish|norway|norwegian|denmark|danish|finland|finnish", "baltics": r"latvia|lithuania|estonia|baltic", "cee": r"poland|polish|hungary|hungarian|czech|slovak|orban|tusk",
    "balkans": r"bosnia|serbia|kosovo|croatia|romania|bulgaria|slovenia|montenegro|albania|macedonia", "swiss": r"swiss|switzerland|snb", "greenland": r"greenland|arctic",
    "morocco": r"morocc", "southafrica": r"south africa|ramaphosa|anc\b", "africa": r"ethiopia|nigeria|kenya|africa", "china": r"china|chinese|beijing|xi jinping|taiwan|hong kong",
    "japan": r"japan|japanese|tokyo|boj", "korea": r"korea|seoul|pyongyang", "indonesia": r"indonesia|jakarta", "thailand": r"thai", "philippines": r"philippin|manila|marcos",
    "malaysia": r"malaysia", "india": r"india|modi|rbi\b", "australia": r"australia|rba\b", "nz": r"new zealand|rbnz", "canada": r"canada|canadian|carney|ottawa",
    "latam": r"brazil|argentin|mexic|colombia|chile|peru|venezuela|milei|lula|sheinbaum", "usstate": r"\bgovernor\b|state senate|state house", "health": r"fda|vaccine|pandemic|outbreak|who\b|drug",
}
STOP = set("""will would the a an of in on at by to for from with and or not be is are was were has have had this that which who whom what when where
before after during between than more less least most any each every all no yes its it their there into over under above below about against
january february march april may june july august september october november december jan feb mar apr jun jul aug sep sept oct nov dec
monday tuesday wednesday thursday friday saturday sunday q1 q2 q3 q4 end start next first second third last new other same also only such
year years month months week weeks day days announce announced official officially least percent""".split())
GENERIC = set("united states national state states republic kingdom federal central bank party new north south east west people democratic city".split())


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def entities(text):
    """Runs of capitalized words, without the question's first word and calendar words."""
    out = []
    for m in re.finditer(r"(?:[A-Z][\w'’.-]*[a-z0-9][\w'’-]*|[A-Z]{2,})(?:\s+(?:of|de|the|and|al|bin|van|von|la|le)?\s*(?:[A-Z][\w'’.-]*|[A-Z]{2,}))*", text):
        w = m.group(0).strip()
        words = [x for x in re.split(r"\s+", w) if x.lower() not in STOP]
        if not words:
            continue
        if m.start() == 0 and len(words) == 1:
            continue
        out.append(" ".join(words))
    seen, uniq = set(), []
    for e in out:
        if e.lower() not in seen:
            seen.add(e.lower())
            uniq.append(e)
    return uniq


def wiki_titles(names, n=4):
    titles = []
    for name in names[:6]:
        st, d = net.get_json("https://en.wikipedia.org/w/api.php", params={"action": "opensearch", "search": name, "limit": "1", "namespace": "0", "format": "json"})
        if st == 200 and d and len(d) > 1 and d[1] and d[1][0] not in titles:
            titles.append(d[1][0])
        if len(titles) >= n:
            break
    return titles


def draft(question, rules=None, wiki=True):
    text = question + (" " + rules[:600] if rules else "")
    low = text.lower()
    ents = entities(question) or entities(text)
    k1 = []
    for e in ents:
        s = _slug(e)
        if s and s not in k1 and s not in GENERIC:
            k1.append(s)
        toks = [t for t in s.split("-") if len(t) >= 4 and t not in GENERIC and t not in STOP]
        if len(s.split("-")) > 1 and toks:
            if toks[-1] not in k1:
                k1.append(toks[-1])     # surname, last word of a name
    k2, tags = [], ["global"]
    for cue, lex, tg in LEXICONS:
        if re.search(cue, low):
            k2.append(lex)
            tags += [t for t in tg if t not in tags]
    words = [w for w in re.findall(r"[a-z][a-z-]{4,}", question.lower()) if w not in STOP and w not in GENERIC]
    k2 += sorted(set(words))
    for tag, rx in REGION_TAGS.items():
        if re.search(rx, low) and tag not in tags:
            tags.append(tag)
    if not k1:   # no proper name: the content words carry the question
        k1 = sorted(set(words))[:8]
    return dict(tags=tags, k1="|".join(k1), k2="|".join(k2) or "|".join(k1),
                wiki=wiki_titles(ents) if wiki else [], ap=[x for x in k1 if "-" not in x][:3], query=question[:300], drafted=True)
