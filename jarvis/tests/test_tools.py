from docx import Document

from jarvis.tools.apps import open_app, open_website
from jarvis.tools.essays import save_essay


def test_known_app_uses_its_uri():
    launched = []
    msg = open_app("Spotify", launcher=launched.append, start_menu=[])
    assert launched == ["spotify:"]
    assert "Spotify" in msg


def test_unknown_app_launches_nothing():
    launched = []
    msg = open_app("Zorblax", launcher=launched.append, start_menu=[])
    assert launched == []
    assert "couldn't find" in msg


def test_start_menu_shortcut_fuzzy_match(tmp_path):
    lnk = tmp_path / "Minecraft Launcher.lnk"
    lnk.touch()
    launched = []
    open_app("minecraft", launcher=launched.append, start_menu=[lnk])
    assert launched == [str(lnk)]


def test_launch_failure_is_reported():
    def boom(_):
        raise OSError("nope")
    msg = open_app("spotify", launcher=boom, start_menu=[])
    assert "couldn't open" in msg


def test_domain_opens_directly():
    opened = []
    open_website("bbc.co.uk", opener=opened.append)
    assert opened == ["https://bbc.co.uk"]


def test_plain_query_searches_google():
    opened = []
    open_website("photosynthesis diagram", opener=opened.append)
    assert opened == ["https://www.google.com/search?q=photosynthesis+diagram"]


def test_youtube_query_searches_youtube():
    opened = []
    open_website("youtube lofi music", opener=opened.append)
    assert opened == ["https://www.youtube.com/results?search_query=lofi+music"]


def test_essay_saved_as_docx(tmp_path):
    p = save_essay("Causes of WW1", "Intro para.\n\n## Alliances\nText.", tmp_path)
    doc = Document(p)
    texts = [para.text for para in doc.paragraphs]
    assert texts[0] == "Causes of WW1"
    assert "Alliances" in texts and "Intro para." in texts
    assert p.suffix == ".docx"


def test_essay_title_sanitised(tmp_path):
    p = save_essay('a/b:c?"', "x", tmp_path)
    assert p.exists() and p.parent == tmp_path
