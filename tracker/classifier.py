"""Category classifier & crisp 5-keyword generator tailored for iShowSpeed content."""

from __future__ import annotations

import re

CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    (
        "Football / Sports",
        (
            "ronaldo", "cr7", "messi", "suii", "siu", "football", "soccer", "goal",
            "world cup", "uefa", "fifa", "premier league", "barcelona", "madrid",
            "man united", "neymar", "mbappe", "yamal", "zlatan", "pogba", "race",
            "sprint", "olympic", "boxing", "ufc", "wwe", "basketball", "nba", "nfl",
            "cricket", "kohli", "tennis", "match", "penalty", "stadium", "trophy",
            "ballon", "dunk", "ko", "knockout", "fight",
        ),
    ),
    (
        "Travel & World Tour",
        (
            "tour", "irl", "india", "china", "japan", "korea", "brazil", "indonesia",
            "thailand", "philippines", "vietnam", "africa", "nigeria", "ghana", "kenya",
            "egypt", "dubai", "london", "paris", "madrid", "lisbon", "berlin", "italy",
            "germany", "france", "spain", "mexico", "argentina", "chile", "peru",
            "australia", "norway", "sweden", "poland", "turkey", "greece", "portugal",
            "airport", "flight", "country", "city", "street", "hotel", "day ",
        ),
    ),
    (
        "Music & Hype",
        (
            "music", "song", "official video", "rap", "freestyle", "concert",
            "mv", "audio", "track", "album", "shake", "bark", "hooligan", "beat",
            "sing", "singing", "live performance", "anthem", "sound", "studio",
        ),
    ),
    (
        "Collab / Celebrity",
        (
            "mrbeast", "kai cenat", "kai", "ksi", "logan paul", "jake paul",
            "adin", "neon", "ray", "duke", "drake", "travis", "carti", "kanye",
            "central cee", "speed x", "ft.", "feat", "meets", "meeting", "met ",
            "with ", "surprises", "calls", "interview", "collab",
        ),
    ),
    (
        "Stunt & Challenge",
        (
            "backflip", "flip", "jump", "jumping", "challenge", "24 hours",
            "24h", "vs", "race", "ran", "run", "running", "climb", "swim", "dive",
            "car", "lamborghini", "bugatti", "ferrari", "tesla", "crash", "roller coaster",
            "skydive", "bungee", "prank", "extreme", "try", "tried", "impossible",
        ),
    ),
    (
        "Gaming",
        (
            "fortnite", "fifa", "ea fc", "minecraft", "gta", "roblox", "fnaf",
            "talking ben", "ben", "horror", "game", "gaming", "stream", "ps5",
            "pc", "controller", "rage", "win", "lost", "tournament", "valorant",
            "cod", "warzone", "nba 2k", "madden", "rocket league",
        ),
    ),
    (
        "Reaction & Comedy",
        (
            "react", "reacts", "reacting", "funny", "laugh", "crying", "scream",
            "rage", "caught", "awkward", "humbled", "roast", "meme", "memes",
            "crazy", "insane", "wild", "wtf", "bro", "moment", "moments",
        ),
    ),
    (
        "Animals & Pets",
        (
            "dog", "puppy", "cat", "lion", "tiger", "monkey", "horse", "snake",
            "bear", "panda", "elephant", "bark", "barking", "zoo", "pet", "animal",
        ),
    ),
]

KEYWORD_BANK: list[tuple[tuple[str, ...], list[str]]] = [
    (("ronaldo", "cr7"), ["ronaldo", "siuuu", "cr7 reaction", "speed ronaldo", "football hype"]),
    (("messi",), ["messi", "goat debate", "speed messi", "football reaction", "soccer clip"]),
    (("backflip", "flip"), ["backflip", "stunt clip", "crowd hype", "insane flip", "irl moment"]),
    (("bark", "dog"), ["speed bark", "barking", "funny reaction", "unhinged clip", "viral hype"]),
    (("talking ben", "ben"), ["talking ben", "rage quit", "gaming scream", "ben calls", "classic speed"]),
    (("hooligan", "music", "song", "official video", "freestyle"), ["new music", "music video", "speed song", "hype drop", "beat drop"]),
    (("mrbeast",), ["mrbeast collab", "creator meetup", "challenge clip", "big reaction", "viral duo"]),
    (("kai",), ["kai cenat", "speed x kai", "duo chaos", "stream moment", "funny banter"]),
    (("fortnite",), ["fortnite", "gaming rage", "clutch moment", "controller break", "victory clip"]),
    (("gta",), ["gta rp", "gta clip", "gaming chaos", "funny npc", "stream fail"]),
    (("irl", "tour", "stream"), ["irl stream", "crowd chase", "street chaos", "live highlight", "fan meetup"]),
    (("race", "sprint", "fast"), ["foot race", "sprint challenge", "speed run", "who won", "close finish"]),
    (("car", "lamborghini", "bugatti", "ferrari"), ["supercar", "car reveal", "driving clip", "luxury car", "engine rev"]),
    (("prank",), ["prank gone wrong", "instant karma", "caught off guard", "funny prank", "shock reaction"]),
    (("fight", "box", "ko", "wwe", "ufc"), ["knockout", "ring moment", "fight reaction", "heavy hit", "arena hype"]),
]

STOPWORDS = {
    "the", "a", "an", "and", "or", "for", "with", "from", "this", "that",
    "your", "you", "his", "her", "its", "our", "are", "was", "were", "have",
    "has", "had", "not", "but", "all", "out", "now", "new", "live", "part",
    "video", "official", "full", "stream", "shorts", "short", "ishowspeed",
    "speed", "speedy", "boykins", "episode", "watch", "gets", "got", "when",
}

CATEGORY_FALLBACKS: dict[str, list[str]] = {
    "Football / Sports": ["football clip", "goal reaction", "crowd hype", "athletic moment", "sports edit"],
    "Travel & World Tour": ["irl tour", "fan crowd", "street moment", "world travel", "live chaos"],
    "Music & Hype": ["hype song", "beat drop", "music clip", "concert energy", "viral sound"],
    "Collab / Celebrity": ["celeb meetup", "iconic collab", "stream duo", "shock moment", "viral banter"],
    "Stunt & Challenge": ["wild stunt", "challenge fail", "hype moment", "crazy attempt", "payoff clip"],
    "Gaming": ["gaming rage", "loud reaction", "clutch play", "stream fail", "epic win"],
    "Reaction & Comedy": ["funny scream", "bro humbled", "awkward pause", "wild reaction", "meme edit"],
    "Animals & Pets": ["animal encounter", "funny scared", "barking battle", "wild reaction", "pet chaos"],
    "Clips & Moments": ["viral highlight", "loud reaction", "climax payoff", "stream clip", "hype edit"],
}


def _clean_text(text: str) -> str:
    no_hash = re.sub(r"#\S+", " ", text or "")
    no_brackets = re.sub(r"[\[(][^\])]*[\])]", " ", no_hash)
    ascii_only = re.sub(r"[^a-zA-Z0-9\s'-]", " ", no_brackets)
    return re.sub(r"\s+", " ", ascii_only).strip().lower()


def classify_category(title: str, content_type: str = "video") -> str:
    low = (title or "").lower()
    if content_type == "stream" and any(w in low for w in ("irl", "tour", "day ", "exploring", "live in")):
        return "Travel & World Tour"
    for cat, triggers in CATEGORY_RULES:
        for trig in triggers:
            if " " in trig:
                if trig in low:
                    return cat
            elif re.search(rf"\b{re.escape(trig)}\b", low):
                return cat
    if content_type == "stream":
        return "IRL Stream"
    return "Clips & Moments"


def generate_keywords(title: str, category: str | None = None) -> str:
    """Return 5 short hook/clip keywords for editing & trend matching."""
    cat = category or classify_category(title)
    cleaned = _clean_text(title)
    picked: list[str] = []
    seen: set[str] = set()

    def add(kw: str) -> None:
        k = re.sub(r"\s+", " ", kw.strip().lower())
        if not k or k in seen:
            return
        seen.add(k)
        picked.append(k)

    for triggers, kws in KEYWORD_BANK:
        if any(
            (re.search(rf"\b{re.escape(t)}\b", cleaned) if " " not in t else t in cleaned)
            for t in triggers
        ):
            for kw in kws:
                add(kw)
                if len(picked) >= 5:
                    return ", ".join(picked[:5])

    words = [w for w in cleaned.split() if len(w) >= 3 and w not in STOPWORDS]
    if len(words) >= 2:
        add(f"{words[0]} {words[1]}")
    if words:
        add(f"{words[0]} reaction")

    for fb in CATEGORY_FALLBACKS.get(cat, CATEGORY_FALLBACKS["Clips & Moments"]):
        add(fb)
        if len(picked) >= 5:
            break

    for fb in CATEGORY_FALLBACKS["Clips & Moments"]:
        if len(picked) >= 5:
            break
        add(fb)

    return ", ".join(picked[:5])
