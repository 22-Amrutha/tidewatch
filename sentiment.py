"""Sentiment in [-1, 1] for English + Hinglish (romanised Hindi, e.g. "bahut bekar, paisa waste").
Uses VADER if installed (with our extra words added), else a small built-in lexicon. Same words are mirrored in frontend/index.html."""
import re

POS = dict(love=3, great=3, amazing=3.4, awesome=3, excellent=3.2, perfect=3.2, good=2, nice=1.8, best=3, happy=2.7, fast=1.8,
           helpful=2.3, reliable=2.2, recommend=2.2, worth=1.8, comfortable=2.2, quick=1.6, smooth=1.8, fresh=2, friendly=2.2)
NEG = dict(hate=-3, terrible=-3.2, awful=-3.2, worst=-3.4, bad=-2.2, broken=-2.6, useless=-2.8, disappointed=-2.6, slow=-1.8,
           rude=-2.8, dirty=-2.6, overpriced=-2.4, late=-1.8, lost=-2.5, damaged=-2.6, scam=-3.5, waste=-2.5, fake=-3, poor=-2.2,
           refund=-1, defective=-3, delayed=-2, horrible=-3.4, unsafe=-3.2, fraud=-3.2, cheated=-3.0, stale=-2.2, cold=-1.2,
           ignored=-2.4, unresponsive=-2.4, nightmare=-3.2, crash=-2.2, crashes=-2.2, buggy=-2, glitchy=-2, spoiled=-2.6)
HINGLISH = dict(  # positive
    badhiya=2.4, badiya=2.4, mast=2.2, zabardast=3, shandar=2.8, shaandaar=2.8, acha=1.8, accha=1.8, achha=1.8, achchha=1.8,
    sahi=1.6, kamaal=2.8, lajawab=3, jhakaas=2.6, pasand=1.6, mazedaar=2.2, behtareen=3, umda=2.4, tez=1.5, paisavasool=2.8,
    # negative
    bekar=-2.8, bekaar=-2.8, bakwas=-3, ghatiya=-3.2, ghatia=-3.2, faltu=-2.4, kharab=-2.6, dhokha=-3.2, dhoka=-3.2, nakli=-3,
    ganda=-2.4, gandi=-2.4, wahiyat=-3, pareshan=-2, pareshaan=-2, dikkat=-1.6, barbad=-2.8, barbaad=-2.8, paisawaste=-3,
    loot=-2.4, thagi=-3, chor=-2.4, toota=-2.2, tuta=-2.2, kabaad=-3, mehnga=-1.4, mehenga=-1.4, jhootha=-3)
LEX = {**POS, **NEG, **HINGLISH}
NEGATE = {"not", "no", "never", "hardly", "without"}

# Hindi puts the negator AFTER the word ("accha nahi" = "not good"). We rewrite it into English order, but only next to a
# word we know the sentiment of: otherwise "reply nahi diya" would wrongly flip a sentiment word several words later.
_PH_POS = re.compile(r"\bpais[ae]y?\s+vasool\b", re.I)
_PH_NEG = re.compile(r"\bpais[ae]y?\s+(?:waste|barba+d)\b", re.I)
_NO = r"(?:nahi|nahin|nhi|nahee)"
_AFTER = re.compile(r"\b(\w+)\s+" + _NO + r"\b", re.I)
_BEFORE = re.compile(r"\b" + _NO + r"\s+(\w+)", re.I)
_ALONE = re.compile(r"\b" + _NO + r"\b", re.I)
def normalize(text: str) -> str:
    known = lambda w: w.lower() in LEX
    t = _PH_POS.sub("paisavasool", text); t = _PH_NEG.sub("paisawaste", t)
    t = _AFTER.sub(lambda m: ("not " if known(m.group(1)) else "") + m.group(1), t)
    t = _BEFORE.sub(lambda m: ("not " if known(m.group(1)) else "") + m.group(1), t)
    return _ALONE.sub("", t)

try:
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
    _v = SentimentIntensityAnalyzer(); _v.lexicon.update({**HINGLISH, **{k: v for k, v in NEG.items() if k not in _v.lexicon}})
    def score(text: str) -> float: return _v.polarity_scores(normalize(text))["compound"]
except ImportError:
    def score(text: str) -> float:
        toks = re.findall(r"[a-z']+", normalize(text).lower()); s = 0.0
        for i, t in enumerate(toks):
            if t in LEX:
                v = LEX[t]
                if any(p in NEGATE or p.endswith("n't") for p in toks[max(0, i - 3):i]): v *= -0.74
                s += v
        return s / (s * s + 15) ** 0.5

def label(c: float) -> str:
    return "pos" if c >= 0.15 else "neg" if c <= -0.15 else "neu"

def neg_words(text: str):
    """Strongly negative words in a text (used for 'angriest keywords')."""
    return [t for t in re.findall(r"[a-z']+", normalize(text).lower()) if LEX.get(t, 0) <= -1.5]

def is_hinglish(text: str) -> bool:
    return any(t in HINGLISH for t in re.findall(r"[a-z']+", normalize(text).lower()))
