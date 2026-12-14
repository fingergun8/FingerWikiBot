import re
from datetime import date
from urllib.parse import unquote
from ..wiki import visible, replace, revision

ROOTS = {
    "Category:European Union " + kind: key
    for kind, key in zip(
        ("Regulations", "Decisions", "Directives"), ("EUR", "EUD", "EUDR")
    )
}
ID = re.compile(
    r"(?<![a-z0-9])(EUDR|EUR|EUD)[\s_]+(\d{4})\s*[-–‑]\s*(\d+)(?![a-z0-9])", re.I
)
SOURCE = re.compile(
    r"(?<![\w.-])(?:www\.)?legislation\.gov\.uk/(?:id/)?(eudr|eur|eudn|eud)/(\d{4})/(\d+)(?!\w)",
    re.I,
)
SAFE = {
    "Category:" + x
    for x in (
        "Images uploaded by Fæ",
        "Books without Wikidata item",
        "Files with no machine-readable author",
        "OGL v3.0",
    )
}


def ids(rx, s):
    return sorted(
        {
            f"{prefix.upper().replace('EUDN','EUD')} {year}-{int(n)}"
            for prefix, year, n in rx.findall(s)
        }
    )


def classify(root, names):
    if len(names) != 1:
        return "", "ambiguous_id" if names else "missing_id"
    key, number = names[0].split()
    year, n = map(int, number.split("-"))
    if key != ROOTS[root] or year < 1952 or year > date.today().year or not n:
        return "", "invalid_id"
    return str(year), ""


def plan(p, root, subcats):
    rev, text, _ = revision(p)
    title = p["title"]
    cats = sorted(set(p.get("categories", [])))
    raw = visible(text)
    names = ids(ID, title)
    decoded = unquote(raw)
    sources = ids(SOURCE, decoded)
    metadata = ids(ID, raw)
    row = dict(
        title=title,
        root=root,
        rev=rev,
        categories=cats,
        ids=names,
        sources=sources,
        metadata=metadata,
        year="",
        target="",
        parent="",
        reason="",
        before="",
        after="",
    )

    def skip(reason):
        row["reason"] = reason
        return row

    if not text or not rev or p.get("ns") != 6 or "redirect" in p:
        return skip("unavailable")
    year, reason = classify(root, names)
    if reason:
        return skip(reason)
    if set(sources + metadata) - set(names):
        return skip("conflict")
    if len(
        re.findall(r"legislation\.gov\.uk/(?:id/)?(?:eur|eud[rn]?)/", decoded, re.I)
    ) != len(SOURCE.findall(decoded)):
        return skip("unknown_source")
    target = f"{root} of {year}"
    row.update(year=str(year), target=target, parent=root + " by year")
    if re.search(r"{{\s*(?:template\s*:\s*)?(?:nobots|bots)\b", raw, re.I):
        return skip("bot_restriction")
    if target in cats:
        return skip("already_present")
    if root not in cats:
        return skip("removed")
    if set(cats) & subcats:
        return skip("specialized")
    if set(cats) - SAFE - {root}:
        return skip("other_categories")
    after = replace(text, root, target)
    if not after or after == text:
        return skip("unsafe_wikitext")
    row.update(before=text, after=after)
    return row
