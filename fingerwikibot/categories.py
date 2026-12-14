def children(api, root):
    cursor = {}
    result = set()
    while True:
        data = api.members(root, "subcat", 500, cursor)
        result.update(p["title"] for p in data["query"]["categorymembers"])
        if "continue" not in data:
            return result
        cursor = data["continue"]


def status(api, names):
    result = {}
    for i in range(0, len(names), 20):
        for title, p in api.pages(names[i : i + 20]).items():
            text = (
                p.get("revisions", [{}])[0]
                .get("slots", {})
                .get("main", {})
                .get("content", "")
            )
            result[title] = (
                "missing"
                if "missing" in p
                else (
                    "review"
                    if not text
                    or "redirect" in p
                    or "category redirect" in text.lower()
                    else "exists"
                )
            )
    return result
