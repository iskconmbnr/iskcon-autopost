"""Decides what a comment is: ("greet", key) / ("info", "address") / ("owner", why) / ("skip", why)."""
import json, re, unicodedata
from pathlib import Path

HERE = Path(__file__).parent
CFG = json.loads((HERE / "config.json").read_text("utf-8"))
REPLIES = json.loads((HERE / "replies.json").read_text("utf-8"))
REPLIES["any"] = [r for v in REPLIES.values() for r in v]
INFO = [f"Hare Krishna 🙏 ISKCON Mahabubnagar (IBVC): {CFG['address']}. Phone: {CFG['phone']}."
        + (f" Timings: {CFG['timings']}." if CFG["timings"] else "")]
TIMES_KNOWN = bool(CFG["timings"])

SPAM = re.compile(r"https?://|www\.|\bcheck (?:your |ur |my |the |out )*(?:dm|inbox)\b|\bdm (?:us|me|for|to)\b|\bpromot|\bcollab|"
                  r"\bfollow (?:me|back|us)\b|\bfollowers\b|\bfollow for follow\b|vashikaran|\bloan\b|\bcrypto\b|\bastrolog")
CARE = re.compile(r"\b(?:died|die|death|dead|passed away|no more|expired|demise|condolence\w*|funeral|hospital|cancer|surgery|operation|accident|suicide|"
                  r"depress\w*|kill|rip|icu|sick|ill|illness|pain|suffer\w*|crying|sad|lost my|save my|save me|problem\w*|trouble|bimar|beemar|madad|"
                  r"help|om shanti|pray for|prayers? for|chanipo\w*|chala base|nidhan)\b|"
                  r"बीमार|अस्पताल|मदद|मृत्यु|निधन|चल बसे|शांति|మరణ|చనిపో|ఆసుపత్రి|సహాయ|బాధ|ఆత్మకు")
COMPLAINT = re.compile(r"\b(?:scam\w*|fraud|cheat\w*|refund|worst|bad|wrong|mistake|fake|disrespect\w*|insult\w*|shame\w*|stop|ai|a\.i|chatgpt|"
                       r"copyright|stolen|report|hate|nonsense|not|never|don'?t|cult|money)\b|धोखा|नकली|गलत|తప్పు|మోసం")
ASK = re.compile(r"\b(?:donat\w*|price|cost|buy|order|book|books|join|register|registration|volunteer|seva)\b|\?")
TIME = re.compile(r"\b(?:timings?|what time|open|opening|closing|when|kab|eppudu|samayam|samay)\b|समय|कितने बजे|कब|సమయ|ఎప్పుడు")
ADDRESS = re.compile(r"\b(?:address|location|where|contact|phone|(?:mobile|phone|contact) (?:no|number)|kahan?|kaha|ekkada)\b|पता|कहाँ|कहां|చిరునామా|అడ్రస్|ఎక్కడ")
PRAISE = re.compile(r"\b(?:nice|beautiful|amazing|great|lovely|wow|love|loved|awesome|superb?|good|wonderful|divine|blessed|blessings?|thank\w*|"
                    r"pranam\w*|dandavat\w*|namaste|namaskar\w*|jai ho|jaya?|jay|bolo)\b|जय|प्रणाम|नमस्ते|सुंदर|జై|నమస్కార|ప్రణామ")
SAD = re.compile("[😢😭💔😡🤬👎😠😞😔🥺😪😿🖕]")
GOOD = re.compile("[🙏❤♥💖💕💗💓💛🧡💙💜💚🤍📿🪷🌸🌺🌷🌹💐🌼🔔✨🙌👏😍🥰😊🕉🚩🦚🛕👌🔥🪔🐄👍😇]")

JOINED = [["hare rama", "harerama"], ["hare ram", "harerama"], ["harerama", "harerama"], ["హరే రామ", "harerama"], ["हरे राम", "harerama"],
          ["hare krishna", "harekrishna"], ["hare krsna", "harekrishna"], ["harekrishna", "harekrishna"], ["हरे कृष्ण", "harekrishna"], ["హరే కృష్ణ", "harekrishna"],
          ["radha krishna", "radhakrishna"], ["radhe krishna", "radhakrishna"], ["radhakrishna", "radhakrishna"], ["राधा कृष्ण", "radhakrishna"], ["రాధా కృష్ణ", "radhakrishna"], ["రాధాకృష్ణ", "radhakrishna"],
          ["hari bol", "haribol"], ["haribol", "haribol"], ["हरि बोल", "haribol"], ["హరి బోల్", "haribol"], ["హరిబోల్", "haribol"]]
NAMES = {k: n for n, ks in {
    "jagannath": "jagannath jagannatha jaganath jagannadh जगन्नाथ జగన్నాథ జగన్నాధ",
    "radhe": "radhe radha radheradhe radharani राधे राधा రాధే రాధా రాధ",
    "krishna": "krishna krsna krishn krishnaya कृष्ण कृष्णा కృష్ణ కృష్ణా",
    "gauranga": "gauranga gaura gauranitai nitai chaitanya mahaprabhu गौरांग निताई చైతన్య గౌరాంగ నితాయ్",
    "prabhupada": "prabhupada prabhupad प्रभुपाद ప్రభుపాద",
    "gopal": "gopal gopala गोपाल గోపాల గోపాలా",
}.items() for k in ks.split()}


def tidy(t):
    t = unicodedata.normalize("NFKC", t).lower().replace("’", "'")
    t = re.sub(r"@[\w.]+", " ", t).replace("#", " ").replace("_", " ")
    t = re.sub(r"([a-z])\1{2,}", r"\1", t)
    return " ".join(t.split())


def words(t):
    return re.findall(r"[a-z0-9\u0900-\u0dff]+", t)


def greeting(w):
    s = " " + " ".join(w) + " "
    for p, k in JOINED:
        if " " + p in s:
            return k
    return next((NAMES[x] for x in w if x in NAMES), None)


def classify(raw):
    t = tidy(raw)
    w = words(t)
    if SPAM.search(t):
        return "skip", "spam"
    if SAD.search(t) or CARE.search(t):
        return "owner", "needs a personal reply"
    if COMPLAINT.search(t):
        return "owner", "complaint or worry"
    if not w:
        return ("greet", "any") if GOOD.search(t) else ("skip", "no words")
    if len(w) > 25:
        return "owner", "long message"
    if TIME.search(t) and not TIMES_KNOWN:
        return "owner", "timings"
    if (ADDRESS.search(t) or TIME.search(t)) and not ASK.search(t.replace("?", "")) and len(w) <= 12:
        return "info", "address"
    if ASK.search(t):
        return "owner", "question"
    k = greeting(w)
    if k:
        return "greet", k
    if PRAISE.search(t) or GOOD.search(t):
        return "greet", "any"
    return "owner", "not sure"
