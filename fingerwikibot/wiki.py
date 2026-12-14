import os
import mwparserfromhell

os.environ.setdefault("PYWIKIBOT_NO_USER_CONFIG", "2")
from pywikibot import textlib


def visible(text):
    return textlib.removeDisabledParts(
        text, tags=["comment", "nowiki", "pre", "source", "syntaxhighlight", "math"]
    )


def normalize(title):
    title = " ".join(title.replace("_", " ").split())
    ns, sep, name = title.partition(":")
    if sep and ns.strip().lower() == "category":
        name = name.strip()
        return "Category:" + name[:1].upper() + name[1:]
    return title


def replace(text, root, target):
    code = mwparserfromhell.parse(text)
    links = [
        link
        for link in code.filter_wikilinks(recursive=False)
        if normalize(str(link.title)) == root
    ]
    if len(links) != 1:
        return ""
    link = links[0]
    if str(link) not in visible(text):
        return ""
    old = str(link.title)
    link.title = old[: len(old) - len(old.lstrip())] + target + old[len(old.rstrip()) :]
    return str(code)


def revision(p):
    r = p.get("revisions", [{}])[0]
    slot = r.get("slots", {}).get("main", {})
    return (
        r.get("revid", 0),
        slot.get("content", "") if slot.get("contentmodel") == "wikitext" else "",
        r.get("user", ""),
    )
