"""Keyword-based emotion and topic tags for English, Hinglish and a little Hindi."""
import re
from sentiment import normalize

EMOTIONS = {  # order breaks ties
    "Angry": "angry worst hate pathetic fraud scam cheat cheated cheating loot chor ghatiya ghatia bakwas rubbish rude horrible terrible awful dhokha बकवास घटिया 😡 😠 🤬",
    "Frustrated": "frustrating frustrated annoying irritating again problem issue stuck crash crashes slow hang pareshan dikkat useless waste bekar bekaar faltu बेकार",
    "Disappointed": "disappointed disappointing poor bad kharab damaged defective fake nakli broken wrong missing sad unhappy खराब 😞 😢 👎",
    "Worried": "worried unsafe risk privacy hacked stolen lost pending deducted afraid scared",
    "Happy": "happy love loved great amazing awesome excellent good nice best superb wonderful mast badhiya badiya accha acha zabardast अच्छा बढ़िया 😊 😍 🥰 ❤ 👍",
    "Trust": "trust trusted reliable genuine safe secure recommend original satisfied helpful worth bharosa sahi"}
TOPICS = {
    "Delivery": "deliver delivery delivered late delay delayed courier shipping parcel डिलीवरी",
    "Returns & refunds": "return returns refund refunded exchange replacement replace वापस",
    "Product quality": "quality product damaged defective fake original size fabric material",
    "Price & offers": "price prices offer offers discount coupon cheap expensive mehnga charges",
    "App problems": "app crash crashes login otp update slow bug hang loading",
    "Support": "support service customer care helpline response agent",
    "Payments": "payment pay paid upi wallet cod money deducted paisa"}
_E = {k: set(v.split()) for k, v in EMOTIONS.items()}
_T = {k: set(v.split()) for k, v in TOPICS.items()}
_GOOD = {"Happy", "Trust"}

def _words(text):
    return re.findall(r"[a-z']+|[\u0900-\u097f]+|[\U0001F300-\U0001FAFF\u2764]", normalize(text).lower())

def tag(text, label):
    """Return (main emotion, ',topic,topic,')."""
    w = _words(text)
    hits = dict.fromkeys(_E, 0)
    for i, t in enumerate(w):
        negated = any(p in ("not", "no", "never") or p.endswith("n't") for p in w[max(0, i - 2):i])
        for k, words in _E.items():
            if t in words:
                if not negated:
                    hits[k] += 1
                elif k in _GOOD:
                    hits["Disappointed"] += 1
    # an emotion must not contradict the overall sentiment
    if label == "pos":
        hits = {k: v for k, v in hits.items() if k in _GOOD}
    elif label == "neg":
        hits = {k: v for k, v in hits.items() if k not in _GOOD}
    best = max(hits, key=hits.get)
    emotion = best if hits[best] else "Unclear"
    topics = [k for k, words in _T.items() if words.intersection(w)]
    return emotion, "," + ",".join(topics) + ","
