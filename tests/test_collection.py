from vinyl import collection
from vinyl.ident import artist_key


def test_load_my_records(tmp_path):
    p = tmp_path / "my-records.txt"
    p.write_text("# my shelf\n\nboygenius - the record\nThe Cranberries - Everybody Else Is Doing It\n"
                 "Madvillain\nM83 - Hurry Up, We're Dreaming\n")
    owned = collection.load(p)
    assert owned[artist_key("Cranberries")] == ["Everybody Else Is Doing It"]
    assert owned[artist_key("Madvillain")] == []
    assert owned[artist_key("M83")] == ["Hurry Up, We're Dreaming"]   # " - " splits once only
    assert len(owned) == 4


def test_missing_file_is_empty(tmp_path):
    assert collection.load(tmp_path / "nope.txt") == {}
