// The same decisions as classify.py. The word lists come from rules.json, made by rules.py.
export function make(R) {
  const re = Object.fromEntries(Object.entries(R.re).map(([k, v]) => [k, new RegExp(v, "u")]));
  const NAME = new Map(Object.entries(R.names));
  const tidy = (t) =>
    t.normalize("NFKC").toLowerCase().replaceAll("’", "'").replace(/@[\p{L}\p{N}_.]+/gu, " ")
      .replaceAll("#", " ").replaceAll("_", " ").replace(/([a-z])\1{2,}/g, "$1").split(/\s+/u).filter(Boolean).join(" ");
  const words = (t) => t.match(/[a-z0-9\u0900-\u0dff]+/g) || [];

  function greeting(w) {
    const s = " " + w.join(" ") + " ";
    for (const [p, k] of R.joined) if (s.includes(" " + p)) return k;
    return w.map((x) => NAME.get(x)).find(Boolean) || null;
  }

  function classify(raw) {
    const t = tidy(raw), w = words(t);
    if (re.SPAM.test(t)) return ["skip", "spam"];
    if (re.SAD.test(t) || re.CARE.test(t)) return ["owner", "needs a personal reply"];
    if (re.COMPLAINT.test(t)) return ["owner", "complaint or worry"];
    if (!w.length) return re.GOOD.test(t) ? ["greet", "any"] : ["skip", "no words"];
    if (w.length > 25) return ["owner", "long message"];
    if (re.TIME.test(t) && !R.timesKnown) return ["owner", "timings"];
    if ((re.ADDRESS.test(t) || re.TIME.test(t)) && !re.ASK.test(t.replaceAll("?", "")) && w.length <= 12) return ["info", "address"];
    if (re.ASK.test(t)) return ["owner", "question"];
    const k = greeting(w);
    if (k) return ["greet", k];
    if (re.PRAISE.test(t) || re.GOOD.test(t)) return ["greet", "any"];
    return ["owner", "not sure"];
  }
  return { classify };
}
