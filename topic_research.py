import os, re, requests, feedparser, random
from database import get_recent_topics, get_recent_sources
# Influnexus niche — broad AI/tech that's changing the world fast. No fixed company list.
NICHE=[k.strip() for k in os.getenv("NICHE","AI,artificial intelligence,GPT,LLM,Claude,Gemini,OpenAI,Anthropic,DeepMind,agent,agents,generative,diffusion,model,prompt,neural,transformer,training,benchmark,open source,robot,robotics,humanoid,autonomous,self-driving,quantum,chip,GPU,silicon,compute,startup,launch,release,breakthrough,research,paper,tech,technology,frontier,innovation,product,software,hardware,science").split(",")]

# AI + frontier-tech feeds (AI labs, space, EV/robotics, hardware)
TECH=[
    ("https://hnrss.org/frontpage","hackernews"),
    ("https://venturebeat.com/category/ai/feed/","vb-ai"),
    ("https://techcrunch.com/category/artificial-intelligence/feed/","tc-ai"),
    ("https://www.theverge.com/ai-artificial-intelligence/rss/index.xml","verge-ai"),
    ("https://www.marktechpost.com/feed/","marktechpost"),
    ("https://syncedreview.com/feed/","synced"),
    ("https://huggingface.co/blog/feed.xml","huggingface"),
    ("https://openai.com/blog/rss.xml","openai"),
    ("https://www.anthropic.com/news/rss.xml","anthropic"),
    ("https://deepmind.google/blog/rss.xml","deepmind"),
    # Space + frontier tech
    ("https://www.nasa.gov/news-release/feed/","nasa"),
    ("https://www.space.com/feeds/all","space"),
    ("https://spacenews.com/feed/","spacenews"),
    ("https://arstechnica.com/science/space/feed/","ars-space"),
    # EV / robotics / Tesla / autonomy
    ("https://electrek.co/feed/","electrek"),
    ("https://www.notateslaapp.com/rss","tesla-app"),
    ("https://spectrum.ieee.org/feeds/topic/robotics.rss","ieee-robotics"),
    ("https://www.therobotreport.com/feed/","robotreport"),
    # Broad tech
    ("https://www.theverge.com/rss/index.xml","verge"),
    ("https://www.wired.com/feed/rss","wired"),
    ("https://arstechnica.com/feed/","ars"),
]
# Marketing, advertising, brand & production feeds (Influnexus core territory)
MKT=[
    ("https://www.aitidbits.ai/feed","aitidbits"),
    ("https://www.therundown.ai/feed","rundown"),
    ("https://www.bensbites.co/rss","bensbites"),
    ("https://adage.com/rss.xml","adage"),
    ("https://www.adweek.com/feed/","adweek"),
    ("https://www.campaignlive.com/rss/news","campaign"),
    ("https://www.thedrum.com/rss.xml","thedrum"),
    ("https://www.marketingdive.com/feeds/news/","marketingdive"),
    ("https://www.shotsmag.com/rss.xml","shots"),
]
# AI design + creative tools (Midjourney, Runway, Sora, Krea, etc.)
DESIGN=[
    ("https://www.creativebloq.com/feeds/all","creativebloq"),
    ("https://www.fastcompany.com/co-design/rss","fastcodesign"),
    ("https://runwayml.com/blog/rss.xml","runway"),
    ("https://stability.ai/news?format=rss","stability"),
]
# Science, space & frontier
SCIENCE=[
    ("https://www.nasa.gov/news-release/feed/","nasa"),
    ("https://www.space.com/feeds/all","space"),
    ("https://spacenews.com/feed/","spacenews"),
    ("https://www.nature.com/nature.rss","nature"),
    ("https://www.sciencedaily.com/rss/all.xml","sciencedaily"),
    ("https://www.newscientist.com/section/news/feed/","newscientist"),
    ("https://phys.org/rss-feed/","phys"),
]
# Business, startups, innovation
BUSINESS=[
    ("https://www.fastcompany.com/latest/rss","fastcompany"),
    ("https://www.inc.com/rss","inc"),
    ("https://www.entrepreneur.com/latest.rss","entrepreneur"),
    ("https://fortune.com/feed/","fortune"),
]
# Real estate + proptech
REALESTATE=[
    ("https://www.inman.com/feed/","inman"),
    ("https://therealdeal.com/feed/","realdeal"),
]

def _s(t,sc,src): return {"title":t.strip(),"score":sc,"source":src}

def fetch_hn():
    try:
        ids=requests.get("https://hacker-news.firebaseio.com/v0/topstories.json",timeout=10).json()[:30]
        out=[]
        for i in ids:
            try:
                it=requests.get(f"https://hacker-news.firebaseio.com/v0/item/{i}.json",timeout=5).json()
                if it and it.get("score",0)>50: out.append(_s(it["title"],100,"hackernews"))
            except: pass
        print(f"[HN] {len(out)} topics"); return out
    except Exception as e: print(f"[HN] {e}"); return []

def fetch_reddit():
    subs=["artificial","singularity","LocalLLaMA","ChatGPT","OpenAI","StableDiffusion","midjourney","aivideo","MachineLearning","ArtificialInteligence"]
    out=[]; heads={"User-Agent":"autopilot/2.0"}
    for sub in subs:
        try:
            r=requests.get(f"https://www.reddit.com/r/{sub}/hot.json?limit=10",headers=heads,timeout=8)
            if r.status_code==200:
                for p in r.json().get("data",{}).get("children",[]):
                    d=p.get("data",{})
                    if not d.get("stickied") and d.get("score",0)>200:
                        out.append(_s(d["title"],100,f"reddit/{sub}"))
        except: pass
    print(f"[Reddit] {len(out)} topics"); return out

def fetch_rss(feeds, _timeout=8):
    import socket
    out=[]
    prev=socket.getdefaulttimeout()
    socket.setdefaulttimeout(_timeout)  # prevent feedparser hanging on slow/stuck feeds
    try:
        for url,src in feeds:
            try:
                for e in feedparser.parse(url).entries[:6]:
                    t=getattr(e,"title","").strip()
                    if t and len(t)>15: out.append(_s(t,100,src))
            except: pass
    finally:
        socket.setdefaulttimeout(prev)
    return out

def fetch_ph():
    try:
        out=[]
        for e in feedparser.parse("https://www.producthunt.com/feed").entries[:8]:
            t=getattr(e,"title","").strip()
            if t: out.append(_s(t,150,"producthunt"))
        print(f"[PH] {len(out)} topics"); return out
    except Exception as e: print(f"[PH] {e}"); return []

SCIENCE_KW=["nasa","space","mars","moon","asteroid","satellite","orbit","rover","rocket","spacex","starship","artemis","quantum","physics","biology","genome","crispr","climate","fusion","telescope","hubble","webb"]
BUSINESS_KW=["startup","funding","ipo","venture","valuation","founder","unicorn","series a","series b","acquisition","merger","fintech","proptech","real estate","housing","mortgage","commercial property"]
ROBOTICS_KW=["robot","robotics","humanoid","autonomous","self-driving","tesla bot","optimus","drone","automation","manufacturing"]

# BLOCKLIST — reject topics containing these substrings. Keeps LinkedIn posts brand-safe.
# Matched case-insensitive against topic title.
BLOCKLIST=[
    # war / geopolitics
    "gaza","israel","palestine","ukraine","russia","putin","zelensky","hamas","hezbollah","iran","syria","taiwan","china war",
    "war","genocide","ethnic","invasion","military","nuclear","bomb","airstrike","missile","terror","terrorist","refugee","sanction",
    # politics / elections
    "trump","biden","harris","obama","clinton","desantis","maga","gop","democrat","republican","election","vote","voter","congress","senate","parliament","modi","bjp","congress party","rahul gandhi","kejriwal","aap",
    "president","prime minister","government","minister ","politic","policy","supreme court","lawsuit","indictment",
    # controversial figures
    "peter thiel","palantir","elon musk","kanye","andrew tate","rfk","roe v wade","abortion",
    # violence / crime / tragedy
    "killed","murder","shooting","stabbing","assault","rape","abuse","suicide","died","death","dead","fatal","crash","disaster","earthquake","hurricane","wildfire","tsunami","accident",
    "drug","cocaine","heroin","overdose","cartel","mafia","gang",
    # NSFW / profanity
    "porn","onlyfans","nude","sex","sexual","nsfw","fart","shit","fuck","bitch","cunt","n-word","slur","racist","racism","homophob","transphob","incel",
    # body-shaming / self-harm
    "self-harm","cutting","eating disorder","anorexia","bulimia",
    # religion controversy
    "islam","muslim","christian","hindu ","jewish","religion","god","prophet","pope","vatican","church","temple","mosque",
    # celebrity gossip / drama
    "divorce","affair","cheating","scandal","lawsuit","arrest","leaked",
]

def _is_blocked(title: str) -> bool:
    t = title.lower()
    return any(bad in t for bad in BLOCKLIST)

def _norm_title(t):
    return re.sub(r'[^a-z0-9 ]+',' ',t.lower()).strip()

def _title_key(t):
    # First 6 significant words — catches near-duplicate titles across sources
    words=[w for w in _norm_title(t).split() if len(w)>2]
    return " ".join(words[:6])

def get_best_topic():
    recent=set(_norm_title(r) for r in get_recent_topics(hours=336))  # 14-day blacklist
    recent_sources=get_recent_sources(limit=3)
    # Fetch from ALL sources
    design=[{**t,"score":t["score"]+200} for t in fetch_rss(DESIGN)]
    science=fetch_rss(SCIENCE)
    business=fetch_rss(BUSINESS)
    realestate=fetch_rss(REALESTATE)
    print(f"[Sources] Design:{len(design)} Science:{len(science)} Business:{len(business)} RealEstate:{len(realestate)}")
    all_t=design+fetch_hn()+fetch_reddit()+fetch_rss(TECH)+fetch_rss(MKT)+fetch_ph()+science+business+realestate
    print(f"[Topics] Total: {len(all_t)}")
    # Drop blocklisted
    before_block=len(all_t)
    all_t=[t for t in all_t if not _is_blocked(t["title"])]
    print(f"[Topics] After blocklist: {len(all_t)} (removed {before_block-len(all_t)})")
    # Dedupe near-identical titles (across sources) — keep highest scored
    seen={}
    for t in all_t:
        k=_title_key(t["title"])
        if not k: continue
        if k not in seen or t["score"]>seen[k]["score"]:
            seen[k]=t
    all_t=list(seen.values())
    print(f"[Topics] After dedupe: {len(all_t)}")
    # Drop recently-used topics (72h window)
    fresh=[t for t in all_t if _norm_title(t["title"]) not in recent
           and not any(r in _norm_title(t["title"]) or _norm_title(t["title"]) in r for r in recent)]
    if not fresh: fresh=all_t

    # ANALYTICS BOOST — topics whose keywords matched high-engagement past posts
    # get a +400 bonus. This closes the feedback loop: what worked → more of that.
    try:
        from database import get_top_performing_topics
        top_topics = get_top_performing_topics(limit=10)
        # Extract keywords from top-performing topic titles
        top_keywords = set()
        for tp in top_topics:
            if tp["engagement"] > 0:
                words = [w for w in _norm_title(tp["topic"]).split() if len(w) > 4]
                top_keywords.update(words[:4])
    except Exception:
        top_keywords = set()

    # SOFT SCORING
    for t in fresh:
        title_lower=t["title"].lower()
        for kw in NICHE:
            if kw.lower() in title_lower:
                t["score"]+=500
                break
        for kw in SCIENCE_KW:
            if kw in title_lower:
                t["score"]+=300
                break
        for kw in ROBOTICS_KW:
            if kw in title_lower:
                t["score"]+=300
                break
        for kw in BUSINESS_KW:
            if kw in title_lower:
                t["score"]+=200
                break
        # Analytics feedback — boost topics matching keywords from high-engagement posts
        if top_keywords:
            title_words = set(_norm_title(t["title"]).split())
            if title_words & top_keywords:
                t["score"] += 400
        # Source diversity penalty — last 3 sources get big hit
        if t["source"] in recent_sources:
            t["score"]-=400
        # Tiny jitter — break ties, inject variety across identical-score items
        t["score"]+=random.randint(0,30)
    fresh.sort(key=lambda x:x["score"],reverse=True)
    print(f"[Topics] Scored: {len(fresh)} topics. Recent sources penalized: {recent_sources}")
    if not fresh: return None
    # Weighted random pick from top-5 — prevents always-winner domination, still favors best
    top=fresh[:5]
    for i,t in enumerate(top):
        print(f"[Topics] #{i+1} {t['title'][:70]} ({t['source']}, {t['score']})")
    weights=[5,3,2,1,1][:len(top)]
    pick=random.choices(top,weights=weights,k=1)[0]
    print(f"[Topics] Picked: {pick['title']} ({pick['source']}, {pick['score']})")
    return pick

# ── Content series tracker ────────────────────────────────────────────────────
import json as _json
_SERIES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".content_series.json")

def is_niche_relevant(title: str) -> bool:
    """Niche drift detector — returns False if title has <2 niche keyword hits.
    Prevents AI/tech bot from drifting into off-brand territory."""
    tl = title.lower()
    hits = sum(1 for kw in NICHE if kw.lower() in tl)
    return hits >= 1  # at least 1 niche keyword


def fetch_trending_headline() -> str:
    """Return single top trending AI/tech headline for hook injection.
    Used by content_generator to ground posts in what's happening today."""
    try:
        items = fetch_rss([
            ("https://hnrss.org/frontpage", "hn"),
            ("https://venturebeat.com/category/ai/feed/", "vb"),
        ], _timeout=6)
        ai_items = [t for t in items if not _is_blocked(t["title"]) and is_niche_relevant(t["title"])]
        if ai_items:
            return ai_items[0]["title"]
    except Exception:
        pass
    return ""


def get_active_series() -> dict | None:
    """Return active series state if one is running, else None."""
    try:
        if os.path.exists(_SERIES_FILE):
            s = _json.loads(open(_SERIES_FILE).read())
            if s.get("part", 0) < s.get("total", 5):
                return s
    except Exception:
        pass
    return None


def start_series(theme: str, total: int = 5) -> dict:
    """Start a new 5-part content series on a theme. Overwrites any active series."""
    s = {"theme": theme, "total": total, "part": 0, "started_at": __import__("datetime").datetime.utcnow().isoformat()}
    open(_SERIES_FILE, "w").write(_json.dumps(s))
    return s


def advance_series() -> dict | None:
    """Increment part counter. Returns None when series is complete."""
    s = get_active_series()
    if not s:
        return None
    s["part"] += 1
    if s["part"] >= s["total"]:
        try:
            os.remove(_SERIES_FILE)
        except Exception:
            pass
        return None
    open(_SERIES_FILE, "w").write(_json.dumps(s))
    return s


def get_series_topic_hint() -> str:
    """If a series is active, return a prompt hint to continue it. Else empty string."""
    s = get_active_series()
    if not s:
        return ""
    part = s["part"] + 1
    total = s["total"]
    theme = s["theme"]
    return f"[SERIES Part {part}/{total}] Topic must continue the series theme: '{theme}'. Build on prior posts, go deeper on one specific angle."
