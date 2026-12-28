"""Being found: turns one finished product into a listing each marketplace can rank.

This is YieldFlow's marketing. Shoppers already searching on a marketplace
see a product when its title, description, keywords and category match what
they typed, so those are written for each marketplace here, from facts about
the product (its real lists, task counts and file formats), within that
marketplace's published limits.

Rules it never breaks:

- every phrase must be true of the product. No "free", "bestseller", invented
  reviews, urgency or numbers, and no other brand names (``BANNED_RE`` and
  ``qa.RISKY_CLAIM_RE`` are checked on the finished text);
- no keyword stuffing: a phrase is used once, and the text reads as sentences;
- shopper phrases in ``FAMILIES`` are editorial suggestions. They are not
  evidence that anyone searches for them, and nothing scores a product idea
  with them. Real evidence lives in research/ and in the sales ledger;
- the AI note stays in every description.

Limits come from each marketplace's own help pages (sources in
publishing/capabilities.py).
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass

from ..qa import RISKY_CLAIM_RE

AI_NOTE = "Content drafted with the help of a locally run AI model, then checked and formatted by YieldFlow."

# Never in a listing, whatever the marketplace. KDP refuses most of these
# outright; Gumroad's terms ban fake urgency and invented popularity.
BANNED_RE = re.compile(
    r"(?<![-\w])free\b(?! of\b| from\b| time\b| up\b|-)|\bbest[- ]?sell\w*|\blimited[- ]time\b|\bhurry\b|\bonly today\b|\bact now\b|\bon sale\b|"
    r"\bdiscount\b|\bkindle\b|\bamazon\b|\betsy\b|\bgumroad\b|\bpayhip\b|https?://|www\.|\b\S+@\S+\.\w+",
    re.IGNORECASE)
FORMAT_WORDS = ("checklist", "checklists", "planner", "planners", "worksheet", "template", "tracker", "printable", "sheet", "organizer",
                "organiser", "journal", "log", "workbook", "pdf", "guide", "list")
SMALL = set("a an and or the of for to in on with your my our by from at is are be how what when before after first".split())

LIMITS = {
    # title, tags: how many and how long each may be, description length
    "gumroad": {"title": 255, "tags": 10, "tag_min": 2, "tag_max": 20, "summary": 200, "description": 5000},
    "payhip": {"title": 150, "tags": 10, "tag_min": 2, "tag_max": 30, "description": 5000},
    "store": {"title": 150, "tags": 10, "tag_min": 2, "tag_max": 30, "description": 5000},
    "kofi": {"title": 150, "tags": 10, "tag_min": 2, "tag_max": 30, "summary": 200, "description": 5000},
    "kdp": {"title": 200, "tags": 7, "tag_min": 3, "tag_max": 50, "description": 4000},          # title + subtitle under 200
    "google_books": {"title": 200, "tags": 7, "tag_min": 3, "tag_max": 50, "description": 4000},
}


@dataclass(frozen=True)
class Family:
    """A group of topics that belongs on the same shelf."""
    key: str
    pattern: str                 # matched against the product's topic and title
    gumroad: str                 # Gumroad category path (checked against its list before use)
    shelves: tuple               # book categories to look for; the owner picks the closest one offered
    words: tuple                 # honest ways a shopper might say it (20 characters or fewer fit Gumroad's tags)
    gift: str = ""               # who a paper planner on this topic might be bought for


FAMILIES = [
    Family("wedding", r"\b(wedding|bride|engagement)", "self-improvement/weddings",
           ("Weddings", "Party Planning", "Event Planning"), ("wedding organizer", "engaged couples", "bride to be", "wedding budget", "guest list tracker"), "engagement gift for couples"),
    Family("events", r"\b(event|party|parties|birthday|guest)", "self-improvement",
           ("Party Planning", "Event Planning", "Entertaining"), ("party organizer", "birthday planning", "guest list", "hosting at home", "party budget"), "gift for party hosts"),
    Family("outdoors", r"\b(camp\w*|hik\w*|backpack\w*|tent|trail)", "self-improvement/outdoors",
           ("Camping", "Hiking & Walking", "Outdoor Recreation"), ("tent camping", "campsite setup", "packing list", "family camping", "outdoor trip log"), "gift for campers and hikers"),
    Family("travel", r"\b(road trip|travel\w*|vacation|holiday|packing)", "self-improvement/travel",
           ("Travel Tips", "Family Travel", "Road Travel"), ("travel organizer", "vacation planning", "packing list", "itinerary pages", "travel notebook"), "gift for travelers"),
    Family("moving", r"\b(moving|relocat\w*|new home)", "self-improvement",
           ("Cleaning, Caretaking & Relocating", "Home Improvement & Design", "Personal Organization"),
           ("moving house", "new home", "packing boxes", "relocation notebook", "moving day"), "housewarming gift for movers"),
    Family("homeschool", r"\b(homeschool\w*|classroom|lesson)", "education/classroom",
           ("Homeschooling", "Lesson Planning", "Education"), ("homeschool", "lesson record", "curriculum notes", "family school", "attendance log"), "gift for homeschool parents"),
    Family("property", r"\b(house viewing|home viewing|house hunting|home buy\w*|property|inspection)", "business-and-money/real-estate",
           ("Buying & Selling Homes", "Real Estate", "Home Improvement & Design"),
           ("house hunting", "home buyer", "first home", "property viewing", "real estate notes"), "gift for first home buyers"),
    Family("garden", r"\b(garden\w*|compost\w*|plant\w*|vegetable)", "self-improvement/crafts-and-dyi",
           ("Gardening & Landscape Design", "Vegetables", "Gardening Techniques"),
           ("garden notebook", "beginner gardener", "seasonal garden", "planting record", "backyard projects"), "gift for gardeners"),
    Family("home", r"\b(home|house|household|clean\w*|declutter\w*|housekeeping|tidy|chores?|maintenance)", "self-improvement/crafts-and-dyi",
           ("Cleaning, Caretaking & Relocating", "How-to & Home Improvements", "Home Improvement & Design"),
           ("home organization", "house care", "homeowner", "household chores", "repair history"), "housewarming gift for homeowners"),
    Family("pets", r"\b(pets?|dogs?|puppy|puppies|cats?|kittens?)", "self-improvement",
           ("Pets & Animal Care", "Dogs", "Dog Training"), ("pet care", "puppy care", "pet owner", "vet visit record", "new dog"), "gift for dog and cat owners"),
    Family("food", r"\b(meals?|cook\w*|recipes?|grocer\w*|kitchen)", "self-improvement/cooking",
           ("Meal Planning", "Quick & Easy", "Budget Cooking"), ("meal planning", "grocery list", "weekly menu", "batch cooking", "kitchen notebook"), "gift for home cooks"),
    Family("study", r"\b(stud(?:y|ies|ent|ents)|exams?|revision|homework)", "education/test-prep",
           ("Study Skills", "Studying & Workbooks", "Test Preparation"), ("student notebook", "exam planning", "revision timetable", "college student", "study schedule"), "back to school gift"),
    Family("work", r"\b(interview\w*|job|career|resume|presentation|public speaking|speech)", "business-and-money/networking-careers-and-jobs",
           ("Job Hunting", "Careers", "Business Skills"), ("job search", "career notebook", "interview prep", "graduate job hunt", "speaking notes"), "graduation gift"),
    Family("productivity", r"\b(time management|productiv\w*|goals?|habits?|daily|weekly|focus|to-?do)", "self-improvement/productivity",
           ("Time Management", "Personal Transformation Self-Help", "Self-Management Self-Help"),
           ("daily planner", "weekly planner", "to do list", "time blocking", "habit tracking"), "desk gift for busy people"),
    Family("family", r"\b(baby\w*|child\w*|kids?|parent\w*|famil\w*)", "self-improvement",
           ("Parenting", "Babysitting & Day Care", "Family Activities"), ("family organizer", "babysitter notes", "parents", "caregiver notes", "childcare log"), "gift for new parents"),
]
DEFAULT_FAMILY = Family("general", r"", "self-improvement", ("Self-Help", "Crafts, Hobbies & Home", "Personal Organization"),
                        ("organizer", "undated notebook", "daily routine"), "gift for organized people")


# ----------------------------------------------------------------- wording

def core_topic(topic: str) -> str:
    """"Home maintenance checklist: monthly, seasonal..." -> "home maintenance"."""
    head = re.split(r"[:–—(]", topic, maxsplit=1)[0]
    words = [w for w in re.findall(r"[A-Za-z0-9'&-]+", head)]
    while len(words) > 1 and words[-1].lower() in FORMAT_WORDS + ("and", "&"):
        words.pop()
    return " ".join(words[:6]).lower().strip()


def family_for(product: dict) -> Family:
    for text in (product.get("topic", ""), product.get("title", "")):   # the topic is the better clue
        for f in FAMILIES:
            if re.search(f.pattern, text, re.IGNORECASE):
                return f
    return DEFAULT_FAMILY


def _clean_phrase(p: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9&' -]", " ", str(p).lower()).split()).strip(" -&'")


def _audience(product: dict, limit: int = 70) -> str:
    a = " ".join(str(product.get("audience", "")).split()).rstrip(".")
    if not a or len(a) > limit or re.search(r"REPLACE", a):
        return ""
    return a if a[:2].isupper() else a[0].lower() + a[1:]


def phrases(product: dict) -> list[str]:
    """Search phrases that are true of this product, best first, no repeats."""
    core, fam = core_topic(product.get("topic") or product["title"]), family_for(product)
    out = [core, f"{core} checklist", f"{core} planner", f"printable {core}"]
    out += list(product.get("tags", []))
    out += ["printable checklist", "printable planner"]
    out += list(fam.words)
    out += [s["heading"] for s in product.get("sections", []) if 1 < len(s["heading"].split()) <= 3]
    if product.get("has_bundle"):
        out += ["excel tracker", "editable checklist"]
    seen, res = set(), []
    for p in out:
        p = _clean_phrase(p)
        key = " ".join(sorted(set(p.split())))
        if len(p) < 2 or key in seen or BANNED_RE.search(p) or RISKY_CLAIM_RE.search(p):
            continue
        seen.add(key)
        res.append(p)
    return res


def tags(product: dict, mp: str) -> list[str]:
    lim = LIMITS[mp]
    fits = [p for p in phrases(product) if lim["tag_min"] <= len(p) <= lim["tag_max"]]
    return fits[: lim["tags"]]


def _book_phrases(product: dict, title: str, subtitle: str) -> list[str]:
    """Every honest keyword phrase for the book, best first. KDP advises
    against words that are already in the title, so phrases without any come
    first; phrases that repeat one only fill the boxes that are left."""
    used = {w.rstrip("s") for w in re.findall(r"[a-z]+", f"{title} {subtitle}".lower()) if w not in SMALL}
    fam = family_for(product)
    pool = [fam.gift, *(w for w in fam.words if " " in w), "undated organizer notebook", *product.get("tags", []), "to do list notebook",
            "letter size workbook", "fill in log pages", "tick box task sheets"]
    fresh, repeats, seen = [], [], []
    for p in pool:
        text = _clean_phrase(p)
        content = {w.rstrip("s") for w in text.split() if w not in SMALL}
        if len(content) < 2 or len(text) > LIMITS["kdp"]["tag_max"] or BANNED_RE.search(text) or RISKY_CLAIM_RE.search(text):
            continue
        if re.search(r"\b(book|new)\b", text) or any(content <= s or s <= content for s in seen):   # words KDP asks to leave out
            continue
        seen.append(content)
        (fresh if not content & used else repeats).append(text)
    return fresh + repeats


def book_keywords(product: dict, title: str, subtitle: str) -> list[str]:
    """Up to 7 KDP keyword phrases."""
    return _book_phrases(product, title, subtitle)[: LIMITS["kdp"]["tags"]]


def _formats(product: dict) -> str:
    """What the buyer really gets, from the files that exist."""
    return ("a printable checklist PDF" + (" and a full write-in planner PDF" if product.get("has_planner") else "")
            + ", in US Letter and A4 sizes"
            + (", plus an editable Word document, an Excel progress tracker and a CSV list" if product.get("has_bundle") else ""))


def digital_title(product: dict, mp: str) -> str:
    """The product's own title, with the format added when a shopper couldn't tell."""
    title = product["title"]
    if not re.search(r"printable|pdf|template", title, re.IGNORECASE):
        longer = f"{title} (Printable PDF" + (" + Excel" if product.get("has_bundle") else "") + ")"
        if len(longer) <= min(90, LIMITS[mp]["title"]):
            return longer
    return title


def digital_description(product: dict) -> str:
    """Plain text; publishing code turns it into each site's format."""
    core = core_topic(product.get("topic") or product["title"])
    aud = _audience(product)
    n, k = product["items"], len(product["sections"])
    first = f"A printable {core} checklist" + (f" for {aud}" if aud else "") + f": {n} tasks in {k} lists you can tick off."
    parts = [first, product["description"].strip(), "What's inside:\n" + "\n".join(f"- {b}" for b in product["bullets"]),
             "The lists:\n" + "\n".join(f"- {s['heading']} ({len(s['items'])} tasks)" for s in product["sections"]),
             f"Format: {_formats(product)}. Instant download after purchase; nothing is posted.", AI_NOTE]
    return "\n\n".join(parts)


def summary(product: dict, limit: int = 200) -> str:
    core = core_topic(product.get("topic") or product["title"])
    aud = _audience(product)
    text = f"A printable {product['items']}-task {core} checklist" + (f" for {aud}" if aud else "") + "."
    return text if len(text) <= limit else f"A printable {product['items']}-task {core} checklist."[:limit]


def book_title(product: dict) -> tuple[str, str]:
    """(title, subtitle) for the paperback / PDF planner edition."""
    base = re.sub(r"\s*\((?:printable|pdf)[^)]*\)\s*$", "", product["title"], flags=re.IGNORECASE)
    head, _, tail = base.partition(":")
    head = head.strip()
    if not re.search(r"\b(planner|journal|log ?book|workbook|organi[sz]er)\b", head, re.IGNORECASE):
        head = f"{head} and Planner" if re.search(r"\bchecklists?$", head, re.IGNORECASE) else f"{head} Planner"
    bits = [tail.strip()] if tail.strip() else []
    bits.append(f"{len(product['sections'])} Checklists, Planning Pages and a Record Log")
    aud = _audience(product, 60)
    if aud:
        bits[-1] += " for " + " ".join(w if w.lower() in SMALL else w[0].upper() + w[1:] for w in aud.split())
    sub = ". ".join(bits)
    if len(head) + len(sub) + 2 >= LIMITS["kdp"]["title"]:
        sub = bits[-1]
    return head, sub[: LIMITS["kdp"]["title"] - len(head) - 3].rstrip(" ,.")


def book_description(product: dict, title: str, pages: int, contents: list[str], *, as_html: bool) -> str:
    """Book listing text. HTML uses only tags KDP allows."""
    core = core_topic(product.get("topic") or product["title"])
    aud = _audience(product)
    lead = f"Keep your {core} in one place. This {pages}-page planner turns it into {len(product['sections'])} checklists you can use again and again" + (
        f", written for {aud}." if aud else ".")
    lists = [f"{s['heading']} ({len(s['items'])} tasks)" for s in product["sections"]]
    closing = "Undated, so you can start any day."
    if as_html:
        e = html.escape
        return (f"<p><b>{e(lead)}</b></p><p>{e(product['intro'])}</p><p><b>Inside:</b></p><ul>"
                + "".join(f"<li>{e(x)}</li>" for x in contents) + "</ul><p><b>The checklists:</b></p><ul>"
                + "".join(f"<li>{e(x)}</li>" for x in lists) + f"</ul><p>{e(closing)}</p><p>{e(AI_NOTE)}</p>")
    return "\n\n".join([lead, product["intro"], "Inside:\n" + "\n".join(f"- {x}" for x in contents),
                        "The checklists:\n" + "\n".join(f"- {x}" for x in lists), closing, AI_NOTE])


def build(product: dict, mp: str) -> dict:
    """Everything one digital marketplace is told about this product. Books
    (``kdp``, ``google_books``) are built by publishing/books.py, which also
    knows the page count."""
    fam = family_for(product)
    d = {"title": digital_title(product, mp), "description": digital_description(product), "tags": tags(product, mp),
         "category": fam.gumroad if mp == "gumroad" else fam.shelves[0], "price": round(float(product["price"] or 0), 2),
         "currency": product["currency"]}
    if mp == "store":   # the store's own pages (storefront.py) show the product's own text
        d |= {"title": product["title"], "description": product["description"], "tags": list(product["tags"])}
    if "summary" in LIMITS[mp]:
        d["summary"] = summary(product, LIMITS[mp]["summary"])
    return d


def alternative(product: dict, mp: str, current: dict) -> dict:
    """Different wording for a listing nobody has bought from, just as true as
    the first: the search words lead the title, and keywords that weren't used
    yet come first. Returns only the fields that change. A paperback's title
    can't be changed once Amazon has published it, so books get new keywords."""
    used, lim = set(current.get("tags", [])), LIMITS[mp]
    if mp in ("kdp", "google_books"):
        pool, keep = _book_phrases(product, current["title"], current.get("subtitle", "")), []
    else:
        pool = [p for p in phrases(product) if lim["tag_min"] <= len(p) <= lim["tag_max"]]
        keep = pool[:2]
    fresh = [p for p in pool if p not in used and p not in keep]
    tags_ = (keep + fresh + [p for p in pool if p in used and p not in keep])[: lim["tags"]]
    out = {"tags": tags_} if fresh and set(tags_) != used else {}
    if mp not in ("kdp", "google_books"):
        core = " ".join(w if w in SMALL else w[0].upper() + w[1:] for w in core_topic(product.get("topic") or product["title"]).split())
        form = "Printable PDF" + (" + Excel" if product.get("has_bundle") else "")
        what = "Checklist and Planner" if product.get("has_planner") else "Checklist"
        for title in (f"{core} {what}: {product['items']} Tasks in {len(product['sections'])} Lists ({form})", f"Printable {core} {what} ({form})"):
            title = title[0].upper() + title[1:]
            if title != current["title"] and len(title) <= lim["title"] and not BANNED_RE.search(title):
                out["title"] = title
                break
    return out


# ---------------------------------------------------------- quality of a listing

def problems(details: dict, mp: str) -> list[str]:
    """Reasons this listing must not go out. Empty = fine."""
    lim, out = LIMITS[mp], []
    text = " ".join([details["title"], details.get("subtitle", ""), details["description"], details.get("summary", ""), *details["tags"]])
    if m := BANNED_RE.search(text):
        out.append(f"it says \"{m.group(0).strip()}\", which marketplaces don't allow in a listing")
    if m := RISKY_CLAIM_RE.search(text):
        out.append(f"it makes a claim YieldFlow can't back up (\"{m.group(0).strip()}\")")
    if len(details["title"]) + len(details.get("subtitle", "")) >= lim["title"]:
        out.append(f"the title is too long for this marketplace (limit {lim['title']} characters)")
    if len(details["description"]) > lim["description"]:
        out.append(f"the description is too long (limit {lim['description']} characters)")
    if len(details["tags"]) > lim["tags"]:
        out.append(f"it has more than {lim['tags']} keywords")
    if not details.get("price") or details["price"] <= 0:
        out.append("it has no price")
    return out


def score(details: dict, mp: str, product: dict, has_cover: bool = True) -> dict:
    """How well the listing is set up to be found, 0-100, with the reasons.

    It measures the listing against each marketplace's own advice. It is not a
    prediction of sales."""
    core = core_topic(product.get("topic") or product["title"])
    key_words = [w for w in core.split() if w not in SMALL]
    title, desc = details["title"].lower(), re.sub(r"<[^>]+>", " ", details["description"]).lower()
    hits = sum(w in title for w in key_words)
    lim = LIMITS[mp]
    checks = [
        ("The main search words are in the title", 25, bool(key_words) and hits >= max(1, round(len(key_words) * 0.6)), "add: " + core),
        ("The title is easy to read (20 to 90 characters)", 10, 20 <= len(details["title"]) <= 90, f"{len(details['title'])} characters"),
        ("The first lines say what it is", 15, any(w in desc[:200] for w in key_words), "name the topic in the first sentence"),
        ("It says exactly what's inside", 10, "inside" in desc and bool(re.search(r"\d+ (?:tasks|pages|steps|checklists)", desc)), "list the contents"),
        ("The description is long enough to answer questions", 10, len(desc) >= 400, f"{len(desc)} characters"),
        (f"It uses the keywords allowed ({lim['tags']})", 15, len(details["tags"]) >= min(5, lim["tags"]), f"{len(details['tags'])} used"),
        ("It has a category", 10, bool(details.get("category") or details.get("categories")), "choose a category"),
        ("It has a cover picture", 5, has_cover, "add the cover"),
    ]
    return {"score": sum(w for _, w, ok, _ in checks if ok),
            "checks": [{"name": n, "ok": bool(ok), "points": w, "fix": "" if ok else fix} for n, w, ok, fix in checks]}
