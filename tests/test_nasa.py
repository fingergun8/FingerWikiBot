"""Synthetic fixtures. No network or real keys."""

from unittest.mock import Mock
import pytest
from fingerwikibot import nasa as m


@pytest.fixture
def example():
    text = "{{ESRS-image|mission=ISS030|roll=E|frame=080942|Description={{en|1=View of Earth taken during ISS Expedition 30.}}|Date=2012-02-05 05:36:36}}{{NASA-image|id=ISS030-E-80942}}{{PD-USGov-NASA}}"
    page = dict(
        title="File:ISS030-E-80942 - View of Earth.jpg",
        revisions=[dict(slots=dict(main=dict(content=text)))],
    )
    ctx = dict(
        categories={r["category"]: "exists" for r in m.RULES["rules"]},
        parents={},
        wd=dict.fromkeys(["P180", "Q2", "Q114612388", "P528"]),
    )
    return [
        80942,
        page,
        dict(statements={}),
        dict(
            mlfeat=[dict(feat="AURORA"), dict(feat="PAN-")],
            nadir=[dict(lat=51.7, lon=-54.3)],
        ),
        [],
        ctx,
    ]


def test_generic(example):
    r = m.classify(*example)
    assert r["ids"] == ["ISS030-E-80942"] and r["add"] == [
        "Category:Aurora viewed from space"
    ]
    assert not r["new"] and "Curvature" not in r["diff"]
    assert "ISS030-E-080942" in r["raw"]


def test_operator(example):
    example[4] = ["earth", "aurora borealis"]
    r = m.classify(*example)
    assert len(r["add"]) == 1 and "borealis" in r["add"][0] and "borealis" in r["new"]
    assert len(r["sdc"]) == 3
    example[2]["statements"]["P180"] = [
        dict(mainsnak=dict(datavalue=dict(value=dict(id="Q2"))))
    ]
    assert len(m.classify(*example)["sdc"]) == 2


@pytest.mark.parametrize("status", ["review", "missing"])
def test_category(example, status):
    c = "Category:Aurora viewed from space"
    example[5]["categories"][c] = status
    assert not m.classify(*example)["add"]
    example[1]["categories"] = [c]
    assert m.classify(*example)["decisions"][0]["status"] == "already_present"


def test_conflict(example):
    example[1]["title"] = "File:ISS030-E-80943.jpg"
    r = m.classify(*example)
    assert r["status"] == "conflict" and not r["sdc"] and not r["add"]


def test_partial():
    assert m.merge("frames", []) == {}
    assert 80942 in m.merge(
        "frames",
        [{"frames.mission": "ISS030", "frames.roll": "E", "frames.frame": "080942"}],
    )


def test_network(tmp_path, monkeypatch, capsys):
    db = m.database(tmp_path)
    api = Mock()
    monkeypatch.setattr(m, "pause", lambda n: None)
    monkeypatch.setenv("NASA_PHOTOS_API_KEY", "fake-test-secret")
    api.session.post.side_effect = RuntimeError("fake-test-secret")
    m.gateway(db, api, 80942, 80942, False)
    assert "fake-test-secret" not in capsys.readouterr().out + str(
        m.get(db, "error:frames")
    )
    api.call.side_effect = [
        {
            "query": {
                "pages": [
                    {
                        "pageid": 1,
                        "title": "File:ISS030-E-80942 - View of Earth.jpg",
                        "categories": [{"title": "Test"}],
                    }
                ]
            },
            "continue": {"clcontinue": "x"},
        },
        {"query": {"pages": []}},
    ]
    monkeypatch.setattr(m, "read", lambda *a, **k: dict(entities={}))
    m.collect(db, api, 80942, 80942)
    m.collect(db, api, 80942, 80942)
    assert api.call.call_count == 2 and all(not c.args for c in api.call.call_args_list)
    api.edit.assert_not_called()
    assert "Test" in db.execute("select p from frames").fetchone()[0]
