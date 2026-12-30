"""Reputation score (higher is better), risk score (higher is worse) and alerts per brand."""
import time

DAY = 86400
WINDOW = 7       # days in each risk window
MIN_N = 50       # fewest reviews in a week before we judge it
MIN_DAY = 30     # same, for the last 24 hours
RISE = 5         # risk points gained week on week that raises an alert
# A share at or above these values counts as the worst case for that signal
CAP_NEG, CAP_LOW, CAP_SEVERE = .40, .50, .20

def level(risk):
    return "High" if risk >= 60 else "Medium" if risk >= 30 else "Low"

def stats(c, brand, sources, start, end):
    r = c.execute("SELECT COUNT(*), AVG(label='neg'), AVG(label='pos'), AVG(rating<=2), "
                  "AVG(emotion IN ('Angry','Worried')), AVG(rating) FROM r "
                  f"WHERE brand=? AND ts>=? AND ts<? AND source IN ({','.join('?' * len(sources))})",
                  (brand, start, end, *sources)).fetchone()
    return dict(zip(("n", "neg", "pos", "low", "severe", "stars"), [r[0]] + [x or 0 for x in r[1:]]))

def risk_of(s):
    return round(100 * (.4 * min(s["neg"] / CAP_NEG, 1) + .4 * min(s["low"] / CAP_LOW, 1)
                        + .2 * min(s["severe"] / CAP_SEVERE, 1)))

def reputation_of(s):
    """Half average stars, half balance of positive against negative wording."""
    return round(50 * (s["stars"] - 1) / 4 + 50 * (s["pos"] - s["neg"] + 1) / 2)

def rising_topic(c, brand, sources, topics, start, mid, end):
    """Complaint topic whose share of all reviews grew most."""
    def shares(a, b):
        cols = ",".join(f"AVG(label='neg' AND topics LIKE '%,{t},%')" for t in topics)  # fixed names
        r = c.execute(f"SELECT {cols} FROM r WHERE brand=? AND ts>=? AND ts<? "
                      f"AND source IN ({','.join('?' * len(sources))})", (brand, a, b, *sources)).fetchone()
        return [x or 0 for x in r]
    grown = [(now - old, t) for t, now, old in zip(topics, shares(mid, end), shares(start, mid))]
    change, topic = max(grown)
    return (topic, round(100 * change, 1)) if change >= .005 else None

def assess(c, brand, sources, topics, now=None):
    now = now or time.time()
    mid, start = now - WINDOW * DAY, now - 2 * WINDOW * DAY
    # Compare only stores whose saved history reaches back to the start of the earlier week,
    # so a half-finished download is not mistaken for a change in opinion.
    full = [s for s in sources if c.execute("SELECT 1 FROM r WHERE brand=? AND source=? AND ts<? LIMIT 1",
                                            (brand, s, start + DAY)).fetchone()]
    month = stats(c, brand, sources, now - 30 * DAY, now)
    week = stats(c, brand, full or sources, mid, now)
    out = {"brand": brand, "reputation": reputation_of(month) if month["n"] >= MIN_N else None,
           "risk": None, "level": None, "previous": None, "change": None, "n": week["n"], "alerts": []}
    if week["n"] < MIN_N:
        return out
    out.update(risk=risk_of(week), level=level(risk_of(week)))
    if not full:
        return out
    before = stats(c, brand, full, start, mid)
    if before["n"] >= MIN_N:
        old = risk_of(before)
        out.update(previous=old, change=out["risk"] - old)
        moved_up = out["level"] != level(old) and out["risk"] > old and out["risk"] - old >= 2
        if out["change"] >= RISE or moved_up:
            msg = (f"{brand}: reputation risk rose from {old} ({level(old)}) to {out['risk']} ({out['level']}) "
                   f"in the last {WINDOW} days. Negative reviews {before['neg']:.0%} → {week['neg']:.0%}, "
                   f"1–2★ ratings {before['low']:.0%} → {week['low']:.0%}.")
            top = rising_topic(c, brand, full, topics, start, mid, now)
            if top:
                msg += f" Fastest-growing complaint: {top[0].lower()}."
            out["alerts"].append(msg)
    # Sudden spike: last 24 hours against the six days before them
    day = stats(c, brand, full, now - DAY, now)
    usual = stats(c, brand, full, mid, now - DAY)
    if day["n"] >= MIN_DAY and usual["n"] >= MIN_N and day["neg"] - usual["neg"] >= .05 and day["neg"] >= 1.3 * usual["neg"]:
        out["alerts"].append(f"{brand}: sudden spike. {day['neg']:.0%} of reviews in the last 24 hours are negative, "
                             f"against {usual['neg']:.0%} over the six days before.")
    return out
