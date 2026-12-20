from vinyl.album import big_cover, clean_album, from_hint, looks_off, norm_title, pick, resolve
from vinyl.ident import Album


def song(artist, track, coll, n=12, date="2000-01-01", coll_artist=None, art="https://x.test/a/100x100bb.jpg"):
    r = {"kind": "song", "artistName": artist, "trackName": track, "collectionName": coll,
         "trackCount": n, "releaseDate": date + "T08:00:00Z", "artworkUrl100": art}
    if coll_artist:
        r["collectionArtistName"] = coll_artist
    return r


CRANBERRIES = [   # shaped like real iTunes results for "The Cranberries Dreams"
    song("The Cranberries", "Dreams", "Stars: The Best Of The Cranberries 1992-2002", 20, "2002-09-09"),
    song("The Cranberries", "Dreams (Remastered 2026)", "Everybody Else Is Doing It, So Why Can't We? (Remastered 2026)",
         12, "1993-03-01", art="https://x.test/orig/100x100bb.jpg"),
    song("The Cranberries", "Dreams", "Something Else", 13, "2017-04-28"),        # re-recording: later
    song("The Cranberries", "Dreams", "Dreams - Single", 1, "1992-09-01"),
    song("Various Artists Hits", "Dreams", "90s Anthems", 40, "1990-01-01", coll_artist="Various Artists"),
    song("Fleetwood Mac", "Dreams", "Rumours", 11, "1977-02-04"),                # same title, other artist
]


def test_looks_off():
    a = lambda alb, track="t": Album("A", track, alb, "")
    assert looks_off(a("Stars: The Best Of The Cranberries 1992-2002"))
    assert looks_off(a("Blood In Your Eyes (from GTAVI: The Album) - Single"))
    assert looks_off(a("Seclusion - Single")) and looks_off(a("Something - EP"))
    assert looks_off(a("Greatest Hits")) and looks_off(a("Live at Wembley")) and looks_off(a(""))
    assert not looks_off(a("Madvillainy"))
    assert not looks_off(a("Live Through This"))          # "live" alone is a normal word
    assert not looks_off(a("Hurry Up, We're Dreaming"))


def test_title_helpers():
    assert norm_title("Dreams (Remastered 2026)") == norm_title("Dreams")
    assert norm_title("Song - 2011 Remaster") == norm_title("song")
    assert norm_title("Wait feat. Someone") == norm_title("Wait")
    assert from_hint("Blood In Your Eyes (from GTAVI: The Album)") == "GTAVI: The Album"
    assert clean_album("So (Special Edition)") == "So"
    assert clean_album("(What's the Story) Morning Glory?") == "(What's the Story) Morning Glory?"
    assert big_cover("https://x.test/a/100x100bb.jpg") == "https://x.test/a/1000x1000bb.jpg"


def test_pick_original_album_over_best_of_rerecording_and_single():
    a = Album("The Cranberries", "Dreams", "Stars: The Best Of The Cranberries 1992-2002", "shazam.jpg")
    got = pick(CRANBERRIES, a)
    assert got.album == "Everybody Else Is Doing It, So Why Can't We?"
    assert got.cover_url == "https://x.test/orig/1000x1000bb.jpg"
    assert (got.artist, got.track) == (a.artist, a.track)


def test_pick_rejects_other_artists_and_compilations():
    a = Album("Tove Lo", "Blood In Your Eyes", "Blood In Your Eyes - Single", "")
    results = [song("ROSE LA REINA", "Blood in your eyes", "GTA VI: QUE TIEMBLE VICE CITY", 16),
               song("Tove Lo", "Blood In Your Eyes", "Driving Songs", 30, coll_artist="Various Artists")]
    assert pick(results, a) is None


def test_pick_accepts_the_soundtrack_shazam_hinted_at():
    a = Album("Tove Lo", "Blood In Your Eyes (from GTAVI: The Album)",
              "Blood In Your Eyes (from GTAVI: The Album) - Single", "")
    results = [song("Tove Lo", "Blood In Your Eyes", "Blood In Your Eyes - Single", 1),
               song("Tove Lo", "Blood In Your Eyes", "GTAVI: The Album", 18, coll_artist="Various Artists")]
    assert pick(results, a).album == "GTAVI: The Album"


def test_resolve_only_searches_when_album_looks_off():
    calls = []
    fake = lambda term: calls.append(term) or CRANBERRIES
    ok = Album("Madvillain", "All Caps", "Madvillainy", "c")
    assert resolve(ok, search=fake) is ok and calls == []
    bad = Album("The Cranberries", "Dreams", "Stars: The Best Of The Cranberries 1992-2002", "c")
    assert resolve(bad, search=fake).album.startswith("Everybody Else")
    assert calls == ["The Cranberries Dreams"]


def test_resolve_keeps_shazam_answer_on_errors_or_no_better_match():
    bad = Album("Abbynoise", "Momentum", "Seclusion - Single", "c")
    def offline(term):
        raise OSError("offline")
    assert resolve(bad, search=offline) is bad
    assert resolve(bad, search=lambda t: []) is bad


def test_title_line_drops_edition_tags():
    a = Album("The Cranberries", "Linger", "Everybody Else Is Doing It, So Why Can't We? (Remastered 2026)", "")
    assert a.title_line == "The Cranberries - Everybody Else Is Doing It, So Why Can't We?"
    assert Album("A", "Track", "", "").title_line == "A - Track"
