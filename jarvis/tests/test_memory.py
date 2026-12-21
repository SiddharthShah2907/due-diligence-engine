from jarvis.memory import Memory


def test_recent_returns_last_30_in_order(tmp_path):
    m = Memory(tmp_path / "m.db")
    for i in range(40):
        m.add_message("user", f"msg {i}")
    recent = m.recent()
    assert len(recent) == 30
    assert recent[0] == ("user", "msg 10")
    assert recent[-1] == ("user", "msg 39")


def test_facts_add_and_forget(tmp_path):
    m = Memory(tmp_path / "m.db")
    m.add_fact("Plays football on Saturdays")
    m.add_fact("Studies A-level physics")
    assert m.forget("FOOTBALL") == 1
    assert m.facts() == ["Studies A-level physics"]


def test_persists_across_instances(tmp_path):
    Memory(tmp_path / "m.db").add_fact("Name is Sid")
    m2 = Memory(tmp_path / "m.db")
    m2.add_message("assistant", "Hello")
    assert m2.facts() == ["Name is Sid"]
    assert m2.recent() == [("assistant", "Hello")]


def test_clear_conversation_keeps_facts(tmp_path):
    m = Memory(tmp_path / "m.db")
    m.add_fact("x")
    m.add_message("user", "hi")
    m.clear_conversation()
    assert m.recent() == [] and m.facts() == ["x"]
