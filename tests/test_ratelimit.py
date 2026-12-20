from vinyl.ratelimit import LookupBudget


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def test_budget_allows_max_then_waits_until_oldest_expires():
    c = Clock()
    b = LookupBudget(None, max_lookups=3, window_secs=600, clock=c)
    for _ in range(3):
        assert b.wait_secs() == 0
        b.record()
        c.t += 10
    assert 560 < b.wait_secs() <= 580          # oldest was 30 s ago -> ~570 s left
    c.t += 571
    assert b.wait_secs() == 0


def test_budget_survives_restart(tmp_path):
    c = Clock()
    p = tmp_path / "shazam_state.json"
    b = LookupBudget(p, max_lookups=2, window_secs=600, clock=c)
    b.record(); b.record()
    again = LookupBudget(p, max_lookups=2, window_secs=600, clock=c)   # `vinyl run` restarted
    assert again.wait_secs() > 0


def test_429_cooldown_survives_restart(tmp_path):
    c = Clock()
    p = tmp_path / "shazam_state.json"
    LookupBudget(p, cooldown_secs=180, clock=c).rate_limited()
    c.t += 60
    again = LookupBudget(p, cooldown_secs=180, clock=c)
    assert 119 <= again.wait_secs() <= 120
    assert "cooldown" in again.describe()
    c.t += 121
    assert again.wait_secs() == 0 and again.describe() == ""


def test_corrupt_state_file_is_ignored(tmp_path):
    p = tmp_path / "shazam_state.json"
    p.write_text("{not json")
    assert LookupBudget(p).wait_secs() == 0
