"""Topic rules for discovery and headline terms for historical document retrieval."""
import re
import unicodedata

from . import spec


def _pattern(terms):
    return re.compile(r"\b(?:" + terms + r")\b", re.I)


# More specific events take precedence over broad venue labels, e.g. a drug
# approval in a business series or a trade agreement in a politics series.
TOPICS = {
    "culture": _pattern(r"oscars?|academy awards?|best picture|grammys?|emmys?|golden globes?|"
                        r"nobel (?:peace|prize in literature)|booker prize|papal conclave|next pope|person of the year"),
    "climate_disaster": _pattern(r"earthquakes?|hurricanes?|typhoons?|cyclones?|landfall|tsunami|wildfires?|"
                                 r"climate change|global warming|global temperature|carbon emissions|natural disaster"),
    "science_health": _pattern(r"fda|clinical trials?|phase (?:iii|3) trials?|drug approval|vaccines?|pandemic|"
                               r"outbreak|epidemic|bird flu|measles|ebola|pathogen|spaceflight|spacecraft|starship|"
                               r"nasa|lunar landing|rocket launch|nobel prize|millennium prize|plane crash|aviation accident"),
    "elections": _pattern(r"elections?|re-election|reelected|referendums?|runoff|primary|primaries|ballot|"
                          r"vote share|presidential nominee|win .{0,32}(?:seats?|majority)|run for (?:.{0,25} )?(?:governor|senate|president)"),
    "geopolitics": _pattern(r"cease-?fire|peace (?:deal|agreement|talks)|sanctions?|wars?|military|invasion|invade|"
                            r"airstrikes?|air strikes?|missiles?|nuclear|diplomatic|hostages?|armed forces|troops|"
                            r"trade (?:deal|agreement)|summit|security council|nato|g7|g20|travel advisory|"
                            r"ground forces|kinetic strike|envoy|security agreement|tariff agreement|"
                            r"export restrictions|(?:meet|speak) .{0,30}president|strike .{0,24}vessel"),
    "law_policy": _pattern(r"supreme court|scotus|court rulings?|lawsuits?|antitrust|indictments?|charged with|"
                           r"veto|legislat(?:ion|ive)|amendment|executive order|bill|enact|become law|regulations?|"
                           r"ban on|federal (?:ban|tax)|tax (?:cut|bill)|ndaa|liability|pass the (?:senate|house)|"
                           r"(?:pass|enact) a law|law that|sue|arrest(?:ed)?|decree"),
    "economy": _pattern(r"central bank|bank of [a-z]+ decision|federal reserve|fed|fomc|ecb|boe|boj|basis points|bps|"
                        r"(?:key|cash|reference|policy|repo|interest|interbank|bank|overnight) rates?|"
                        r"monetary policy|rate (?:cuts?|hikes?|decision|unchanged)|inflation|cpi|gdp|pce|ppi|unemployment|"
                        r"nonfarm|payrolls?|jobs report|jobless claims|recession|consumer (?:confidence|sentiment)|"
                        r"tariffs?|government spending|budget deficit|trade deficit|retail sales|exports|sovereign credit"),
    "business": _pattern(r"earnings|revenue|profits?|quarterly results|mergers?|acqui(?:re[sd]?|sitions?)|"
                         r"takeover|ipo|go public|bankrupt(?:cy)?|ceo|layoffs?|aircraft order|shares be listed"),
    "tech": _pattern(r"ai|artificial intelligence|llms?|openai|anthropic|deepseek|gpt|gemini|claude|"
                     r"semiconductors?|quantum comput(?:er|ing)|cyber-?attacks?|ransomware|data breach|"
                     r"(?:model|product|chip) (?:release|launch)"),
    "politics": _pattern(r"congress|president|prime minister|cabinet|chancellor|pardon|senate|governor|"
                         r"impeach(?:ed|ment)?|government shutdown|no confidence|resign(?:s|ation)?|"
                         r"parliament|coalition|secretary of|fbi director|administration|speaker of|state of siege"),
}

_SKIP_TAGS = {"sports", "esports", "crypto", "crypto prices", "equities", "stocks", "hit price",
              "commodities", "daily temperature", "mentions", "tweets markets", "reality tv", "celebrity"}
_SKIP = _pattern(r"bitcoin|btc|ethereum|eth|crypto|solana|crude oil|brent crude|wti|gas prices?|"
                 r"(?:share|stock|commodity|oil|gasoline|gold|silver|wheat|sale) prices?|"
                 r"(?:close[sd]?|finish|trade[sd]?|end) (?:the )?(?:week )?(?:above|below|at)|"
                 r"(?:above|below|hit|reach|cross) \$[0-9,]+|dollar index|s&p 500|nasdaq|treasury yields?|"
                 r"(?:highest|lowest|high|low) temperature|rain(?:fall)? in|snow in|first snow|"
                 r"mention(?:s|ed)?|say|said|tweets?|social posts|approval rating|odds|spotify|"
                 r"reality (?:tv|show)|box office|free app|app store ranking|love island|game score|"
                 r"nfl|nba|mlb|nhl|super bowl|world cup|touchdowns?|dow jones|crude|etf|"
                 r"temperature in|(?:rain|snow) (?:tomorrow|today)|yield on|stock market|"
                 r"passenger (?:count|load)|top .{0,20}fundraiser|how many (?:days|times|posts|views|tweets)|"
                 r"earthquakes|earthquake count|hug(?:s|ged)?|handshake|shake hands|wear|outfit|"
                 r"county|mayor(?:al)?|city council|school board|district attorney|sheriff")
_TAG_DOMAINS = {"elections": "elections", "geopolitics": "geopolitics", "macro indicators": "economy",
                "central banks": "economy", "health": "science_health", "cybersecurity": "tech"}


def classify(title, tags):
    """Return one topic for a headline event, or None if it fails the filter."""
    labels = {tag.lower().replace("-", " ").strip() for tag in tags if tag}
    if labels & _SKIP_TAGS or _SKIP.search(title):
        return None
    for topic, pattern in TOPICS.items():
        if pattern.search(title):
            return topic
    return next((topic for tag, topic in _TAG_DOMAINS.items() if tag in labels), None)


# News headlines use different names from venue contracts.
_ALIASES = (
    "fed|fomc|federal-reserve", "ecb|european-central-bank|eurozone",
    "boe|bank-of-england|uk", "boj|bank-of-japan|japan", "cpi|inflation|consumer-prices",
    "gdp|economic-growth", "jobs|payrolls|unemployment", "us-senate|senate",
    "scotus|supreme-court", "iran|iranian|tehran", "russia|russian|moscow|kremlin",
    "ukraine|ukrainian|kyiv", "china|chinese|beijing", "israel|israeli",
    "ai|artificial-intelligence", "openai|chatgpt|gpt", "anthropic|claude",
)
_HEADLINES = {
    "politics": spec.USPOL, "elections": spec.ELEX, "geopolitics": spec.WAR,
    "economy": spec.ECON, "tech": spec.TECH,
    "business": "company|deal|merger|takeover|earnings|profit|shares|sales|revenue|ceo|ipo",
    "law_policy": "vote|ruling|court|law|bill|ban|policy|legal|regulation|justice|judge|congress",
    "science_health": "research|study|trial|vaccine|drug|approval|health|launch|space|science",
    "culture": "award|prize|nominee|nomination|winner|film|movie",
    "climate_disaster": "disaster|climate|weather|landfall|storm|warning|damage",
}
_GENERIC = spec.GENERIC | spec.STOP | {"minister", "secretary", "general", "president", "decision", "assembly", "governor", "reserve",
                                      "committee", "council", "house", "result", "winner", "election", "us",
                                      "yea", "nay", "bill", "member", "rate", "rates", "raise", "increase", "decrease", "meeting",
                                      "inc", "corp", "co", "ltd", "plc", "company", "limited"}


def search_spec(question, domain, *, wiki=True):
    """Draft retrieval terms from the question alone. Keep leading proper names."""
    clean = re.sub(r"['’]s\b", "", question)
    clean = re.sub(r"\bU\.S\.", "US", clean)
    # A lowercase prefix prevents spec.entities from ignoring the first name.
    draft = spec.draft("q: " + clean, wiki=False)
    draft["query"] = question[:300]
    slug = re.sub("[^a-z0-9]+", "-", unicodedata.normalize("NFKD", clean).encode("ascii", "ignore").decode().lower())
    keys = [k for k in draft["k1"].split("|") if k and k not in _GENERIC and not k.isdigit()]
    # Use the company name by itself when the venue includes a legal suffix.
    keys += [k.rsplit("-", 1)[0] for k in keys if k.endswith(("-corp", "-inc", "-ltd", "-plc"))]
    for names in _ALIASES:
        if re.search(r"(?:^|-)(?:" + names + r")(?:-|$)", slug):
            keys.extend(names.split("|"))
    # A chamber alone finds unrelated legislative votes. Use the subject of a named bill.
    if "un-secretary-general" in slug or "united-nations-secretary-general" in slug:
        keys = ["un", "united-nations", "security-council", "guterres"]
    elif "farm-bill" in slug:
        keys = ["farm-bill", "farm", "agriculture", "snap", "food-stamps"]
    elif "ndaa" in slug:
        keys = ["ndaa", "defense-bill", "defense-spending", "defense-authorization"]
    keys = list(dict.fromkeys(keys))
    if keys:
        draft["k1"] = "|".join(keys)
        draft["ap"] = [k for k in keys if "-" not in k and len(k) >= 3][:3]
    words = (draft["k2"] + "|" + _HEADLINES[domain]).strip("|").split("|")
    if "un-secretary-general" in slug or "united-nations-secretary-general" in slug:
        words = ["secretary-general", "chief", "successor", "replacement", "vote", "nominee", "guterres"]
    elif domain == "economy" and "tariff" in slug:
        words = ["trade", "tariff", "tariffs", "duties", "levies", "imports"]
    # A single entity appearing in both lists would pass the two keyword checks by itself.
    draft["k2"] = "|".join(k for k in dict.fromkeys(words) if k not in keys) or _HEADLINES[domain]
    tag = {"economy": "econ", "business": "econ", "tech": "tech", "science_health": "health"}.get(domain)
    if tag and tag not in draft["tags"]:
        draft["tags"].append(tag)
    if wiki:
        names = [n for n in spec.entities("q: " + clean) if n.lower() not in _GENERIC]
        draft["wiki"] = spec.wiki_titles(names)
    return draft
