import json
from unittest.mock import Mock
import pytest
from fingerwikibot.tasks import eu
from fingerwikibot.api import API, BOT
from fingerwikibot.state import connect, scan, rows, save
from fingerwikibot.execution import prepare, run
from fingerwikibot.report import report

ROOT, DEC, DIR = eu.ROOTS
TITLE = "File:EUR 1974-728.pdf"


def page(title=TITLE, root=ROOT, extra="", rev=7, user="Someone", text=None):
    if text is None:
        text = (
            extra
            + "\n{{DEFAULTSORT:A}}\n[["
            + root
            + "| A ]]\n[[Category:Images uploaded by Fæ]]"
        )
    return dict(
        title=title,
        ns=6,
        pageid=4,
        categories=[root],
        revisions=[
            dict(
                revid=rev,
                user=user,
                slots={"main": {"contentmodel": "wikitext", "content": text}},
            )
        ],
    )


@pytest.mark.parametrize(
    "name,root,year",
    [
        ("EUR 1974-728", ROOT, 1974),
        ("EUR 1958-1", ROOT, 1958),
        ("EUR 1995-3064", ROOT, 1995),
        ("EUD 1972-173 en", DEC, 1972),
        ("EUDR_1995–16_fr", DIR, 1995),
        ("Regulation No 728-74 of 29 March 1974 (EUR 1974-728)", ROOT, 1974),
    ],
)
def test_titles(name, root, year):
    r = eu.plan(page("File:" + name + ".pdf", root, "{{Book|date=2020}}"), root, set())
    assert r["year"] == str(year)
    assert r["after"] == r["before"].replace(root, r["target"])
    assert not eu.plan(dict(page(), categories=[root, r["target"]]), root, set())[
        "after"
    ]


@pytest.mark.parametrize(
    "prefix,reason",
    [
        ("{{nobots}}", "bot_restriction"),
        ("[[" + ROOT + "]]", "unsafe_wikitext"),
        ("http://www.legislation.gov.uk/id/eur/1974/1", "conflict"),
        ("{{DEFAULTSORT:EUR 1973-728}}", "conflict"),
        ("http://legislation.gov.uk/eudn/1974/728", "conflict"),
    ],
)
def test_conflict(prefix, reason):
    assert eu.plan(page(extra=prefix), ROOT, set())["reason"] == reason


def test_eudn():
    r = eu.plan(
        page(
            "File:EUD 1972-173 en.pdf",
            DEC,
            "https://www.legislation.gov.uk/id/eudn/1972/173",
        ),
        DEC,
        set(),
    )
    assert r["ids"] == r["sources"] == ["EUD 1972-173"]


def test_skip():
    for t in ("1974", "EUD 1974-728", "EUR 1974-728 EUR 1975-1"):
        assert eu.plan(page(t), ROOT, set())["reason"]
    for text in (
        "<!--[[Category:European Union Regulations]]-->",
        "{{a|[[" + ROOT + "]]}}",
        "<nowiki>[[" + ROOT + "]]</nowiki>",
    ):
        assert not eu.plan(page(text=text), ROOT, set())["after"]
    assert (
        eu.plan(dict(page(), categories=[ROOT, "special"]), ROOT, {"special"})["reason"]
        == "specialized"
    )


def test_resume(tmp_path):
    api = Mock(cfg={"batch": 1})
    task = Mock(ROOTS=[ROOT], plan=eu.plan)
    cursor = {"continue": "-||", "cmcontinue": "foo"}
    empty = {"query": {"categorymembers": []}}
    api.members.side_effect = [
        empty,
        dict(components(), **{"continue": cursor}),
        empty,
        components(),
    ]
    api.pages.return_value = {TITLE: page()}
    path = tmp_path / "state"
    for _ in range(3):
        db = connect(path)
        scan(db, api, task, 1)
        assert len(list(rows(db))) == 1
        db.close()
    assert api.members.call_count == 4 and api.members.call_args.args[-1] == cursor


def components():
    return {"query": {"categorymembers": [dict(title=TITLE, pageid=4)]}}


def test_backoff(monkeypatch):
    monkeypatch.setattr("fingerwikibot.api.pause", lambda s: None)
    api = API(dict(request_seconds=1, retries=2, maxlag=5))
    a, b, c = [Mock(status_code=n, headers={}) for n in [429, 200, 200]]
    b.json.return_value = {"error": {"code": "maxlag"}}
    c.json.return_value = {"query": {}}
    api.session.request = Mock(side_effect=[a, b, c])
    assert api.call() == {"query": {}}


def test_reports(tmp_path):
    db = connect(":memory:")
    for title in (TITLE, "File:EUR 1974-728 en.pdf", "File:<script>"):
        save(db, eu.plan(page(title), ROOT, set()))
    api = Mock()
    api.pages.side_effect = lambda names: {n: {"missing": True} for n in names}
    report(db, api, tmp_path)
    assert json.loads((tmp_path / "plan.json").read_text("utf8"))["summary"][
        "possible_duplicates"
    ] == ["EUR 1974-728"]
    html = (tmp_path / "plan.html").read_text("utf8")
    assert html.count("<script>") == 1
    assert "File:&lt;script&gt;" in html
    assert "<script>" not in html.split("</article><script>")[0]
    assert (tmp_path / "plan.csv").stat().st_size


def test_write_and_rollback(monkeypatch):
    db = connect(":memory:")
    save(db, eu.plan(page(), ROOT, set()))
    db.commit()
    r = next(rows(db))
    api = Mock(cfg=dict(edit_seconds=15, error_limit=1))
    api.members.return_value = {"query": {"categorymembers": []}}
    current = {TITLE: page(), r["parent"]: page(), r["target"]: page(root=r["parent"])}
    api.pages.return_value = current
    api.edit.side_effect = [8, 9]
    monkeypatch.setattr(
        "builtins.input", lambda prompt: prompt.split("typing ")[1].split(":")[0]
    )
    monkeypatch.setattr("fingerwikibot.execution.pause", lambda s: None)
    run(db, api, eu, "apply", [1], False)
    api.edit.assert_not_called()
    current[TITLE] = page(rev=10)
    with pytest.raises(ValueError):
        prepare(db, api, eu, r, "apply", {"EUR 1974-728": 1})
    current[TITLE] = page()
    run(db, api, eu, "apply", [1], True)
    assert api.edit.call_args.args[3] == (
        "±[[Category:European Union Regulations]]"
        "→[[Category:European Union Regulations of 1974]]"
    )
    for rev, user in [(8, "Other"), (10, BOT)]:
        current[TITLE] = page(rev=rev, user=user, text=r["after"])
        with pytest.raises(ValueError):
            prepare(db, api, eu, r, "rollback", {})
    current[TITLE] = page(rev=8, user=BOT, text=r["after"])
    run(db, api, eu, "rollback", [1], True)
    assert api.edit.call_args.args[1] == r["before"]
    assert api.edit.call_args.args[3] == "Revert own categorization (revision 8)"
    assert db.execute("SELECT old,new FROM journal").fetchall() == [(7, 8), (8, 9)]


def test_stop(tmp_path, monkeypatch):
    from fingerwikibot.api import check

    monkeypatch.chdir(tmp_path)
    (tmp_path / "STOP").touch()
    with pytest.raises(SystemExit):
        check()


def test_clcontinue():
    api = API({})
    token = {"continue": "||", "clcontinue": "x"}

    def part(cat):
        return {"query": {"pages": [{"title": TITLE, "categories": [{"title": cat}]}]}}

    api.call = Mock(side_effect=[dict(part(ROOT), **{"continue": token}), part("x")])
    assert api.pages([TITLE])[TITLE]["categories"] == [ROOT, "x"]
    assert api.call.call_args.kwargs["clcontinue"] == "x"
    api.call = Mock(return_value={"query": {"pages": []}})
    with pytest.raises(RuntimeError):
        api.pages([TITLE])


def test_partial_url():
    r = eu.plan(
        page(
            extra="https://legislation.gov.uk/id/eur/1974/728 https://legislation.gov.uk/id/eur/broken"
        ),
        ROOT,
        set(),
    )
    assert r["reason"] == "unknown_source"


def test_no_retry_uncertain_write():
    import requests

    api = API(dict(request_seconds=1, retries=3, maxlag=5))
    api.session.request = Mock(side_effect=requests.Timeout)
    with pytest.raises(RuntimeError):
        api.call("edit")
    assert api.session.request.call_count == 1


def test_login_and_edit(monkeypatch):
    api = API(dict(maxlag=5, request_seconds=1))
    monkeypatch.setattr("builtins.input", lambda _: BOT + "@example")
    monkeypatch.setattr("fingerwikibot.api.getpass", lambda: "dummy")
    api.call = Mock(
        side_effect=[
            {"query": {"tokens": {"logintoken": "example"}}},
            {"login": {"result": "Success"}},
            {"query": {"userinfo": {"name": BOT}}},
            {"query": {"tokens": {"csrftoken": "dummy"}}},
            {"edit": {"result": "Success", "oldrevid": 7, "newrevid": 8}},
        ]
    )
    api.login()
    assert api.edit(TITLE, "change", 7, "summary") == 8
    args = api.call.call_args.kwargs
    assert args["baserevid"] == 7 and args["nocreate"] and args["assertuser"] == BOT


def test_inventory_resume_and_duplicate_guard(tmp_path):
    from fingerwikibot.inventory import collect, summarize
    from fingerwikibot.report import overview
    import csv

    cursor = {"continue": "-||", "cmcontinue": "resume"}

    def response(pid, title):
        return {"query": {"categorymembers": [{"pageid": pid, "title": title}]}}

    api = Mock()
    api.members.side_effect = [
        dict(response(4, TITLE), **{"continue": cursor}),
        RuntimeError("interrupted"),
    ]
    path = tmp_path / "inventory.sqlite"
    with pytest.raises(RuntimeError):
        collect(api, eu.ROOTS, path)
    with pytest.raises(RuntimeError):
        summarize(path, tmp_path, eu)
    api.members.side_effect = [
        response(7, "File:EUR 1974-728 en.pdf"),
        response(8, "File:<script>.png"),
        response(9, "File:EUDR 1974-15.pdf"),
    ]
    collect(api, eu.ROOTS, path)
    assert api.members.call_args_list[2].args[-1] == cursor
    collect(api, eu.ROOTS, path)
    assert api.members.call_count == 5
    summary = summarize(path, tmp_path, eu)
    assert summary["unique"] == 4 and summary["years"][ROOT]["1974"] == 2
    assert summary["results"] == {"duplicate_id": 2, "missing_id": 1, "single_id": 1}
    assert "<script>" not in (tmp_path / "inventory.html").read_text("utf8")
    with (tmp_path / "inventory.csv").open(encoding="utf-8-sig") as f:
        assert len(list(csv.DictReader(f))) == 4
    db = connect(tmp_path / "state.sqlite")
    save(db, eu.plan(page(), ROOT, set()))
    assert overview(db)[1]["EUR 1974-728"] == 2
    db.close()


def test_sample_read_only(tmp_path):
    from fingerwikibot.inventory import collect, sample

    api = Mock(cfg={"batch": 20})

    def members(root, kind, limit, cursor):
        rows = []
        if kind == "file" and root == ROOT:
            rows = [dict(pageid=i, title=f"File:EUR 1974-{i}.pdf") for i in (4, 5)]
        return {"query": {"categorymembers": rows}}

    api.members.side_effect = members
    api.pages.side_effect = lambda titles: {
        t: page(t) if t.startswith("File:") else {"missing": True} for t in titles
    }
    collect(api, eu.ROOTS, tmp_path / "inventory.sqlite")
    sample(api, tmp_path, eu)
    result = json.loads((tmp_path / "sample" / "plan.json").read_text("utf8"))
    assert result["summary"]["checked"] == 1
    assert result["files"][0]["title"] == "File:EUR 1974-4.pdf"
    api.edit.assert_not_called()
    assert not (tmp_path / "state.sqlite").exists()
