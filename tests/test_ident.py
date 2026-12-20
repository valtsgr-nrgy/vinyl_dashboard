import csv
import io
import wave

import numpy as np
from PIL import Image

from vinyl import ident

SAMPLE = {  # trimmed shape of a Shazam match (made-up values)
    "track": {
        "key": "12345",
        "title": "Not Strong Enough",
        "subtitle": "boygenius",
        "images": {"coverart": "https://example.test/img/400x400cc.jpg",
                   "coverarthq": "https://example.test/img/400x400cc.jpg"},
        "sections": [{"type": "SONG", "metadata": [
            {"title": "Album", "text": "the record"},
            {"title": "Released", "text": "2023"}]}],
    }
}


class FakeSource:
    sample_rate = 44100

    def blocks(self, hop):
        t = 0
        while True:
            n = np.arange(t, t + hop)
            t += hop
            yield (0.3 * np.sin(2 * np.pi * 440 * n / self.sample_rate)).astype(np.float32)


class FakeRecogniser:
    def __init__(self, responses):
        self.responses = list(responses)

    def recognise(self, wav_bytes):
        assert wav_bytes[:4] == b"RIFF"
        return self.responses.pop(0)


def test_parse_match():
    a = ident.parse(SAMPLE)
    assert (a.artist, a.track, a.album) == ("boygenius", "Not Strong Enough", "the record")
    assert a.slug == "boygenius-the-record"
    assert a.title_line == "boygenius - the record"


def test_parse_no_match_and_junk():
    assert ident.parse({"matches": []}) is None
    assert ident.parse({}) is None
    assert ident.parse(None) is None
    a = ident.parse({"track": {"title": "T", "subtitle": "A"}})  # missing album/images is fine
    assert a.album == "" and a.cover_url == ""


def test_record_clip_is_10s_mono_wav():
    wav_bytes = ident.record_clip(FakeSource(), seconds=10)
    with wave.open(io.BytesIO(wav_bytes)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 44100)
        assert w.getnframes() == 441000
    assert -14 < ident.clip_level_dbfs(wav_bytes) < -12  # 0.3 amplitude sine ≈ -13.5 dBFS


def test_session_logs_hit_and_miss(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ident, "DATA", tmp_path / "data")
    monkeypatch.setattr(ident, "CLIP_SECONDS", 1)

    def fake_download(url, dest):
        assert "1000x1000" in ident.re.sub(r"/\d{2,4}x\d{2,4}(cc|bb)?\.(jpg|png)$", r"/1000x1000\1.\2", url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (300, 300), (200, 80, 20)).save(dest)
        return dest
    monkeypatch.setattr(ident, "download_cover", fake_download)

    answers = iter(["boygenius", "y", "obscure 7 inch", "q"])
    rec = FakeRecogniser([SAMPLE, {"matches": []}, {"matches": []}])  # 2nd record: miss + retry miss
    ident.session(FakeSource(), recogniser=rec, ask=lambda _: next(answers), open_preview=False)

    rows = list(csv.DictReader(open(tmp_path / "data" / "identify_log.csv")))
    assert [r["result"] for r in rows] == ["hit", "no_match"]
    assert rows[0]["album"] == "the record"
    assert (tmp_path / "data" / "covers" / "boygenius-the-record.jpg").exists()
    assert (tmp_path / "data" / "identify" / "boygenius-the-record.png").exists()
    assert len(list((tmp_path / "data" / "identify_raw").glob("*.json"))) >= 1  # raw kept for debugging


def test_identify_waits_when_over_budget(tmp_path, monkeypatch):
    from vinyl.ratelimit import LookupBudget
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ident, "DATA", tmp_path / "data")
    monkeypatch.setattr(ident, "CLIP_SECONDS", 1)
    monkeypatch.setattr("vinyl.album.resolve", lambda a, **kw: a)
    t = [1_000_000.0]
    budget = LookupBudget(None, max_lookups=1, window_secs=600, clock=lambda: t[0])
    budget.record()                                    # already used up
    slept = []
    def sleep(s):
        slept.append(s); t[0] += s
    answers = iter(["something", "q"])
    ident.session(FakeSource(), recogniser=FakeRecogniser([{}, {}]), ask=lambda _: next(answers),
                  retries=0, open_preview=False, budget=budget, sleep=sleep)
    assert slept and 590 < slept[0] <= 600
