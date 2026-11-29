import json

import run
from adapters import dertour, hydrotour
from common import pack_photos, photo_key, photo_list, resolve_photos, unpack_photos
from config import CONFIG


def offer(**kw):
    o = {"hotel": "H", "country": "Turecko", "country_code": "TR", "board": "All Inclusive", "transport": "flight",
         "departure": "BTS", "date_from": "2027-07-10", "nights": 7, "price_total": 2500,
         "url": "https://example.com/x", "image": None}
    o.update(kw)
    return o


def test_photo_key_matches_the_page():
    # site/app.js photoKey(): lower case, NFKD without U+0300–036F, only [a-z0-9], "|" + country code
    assert photo_key("Hotel Süral Saray", "tr") == "hotelsuralsaray|TR"
    assert photo_key("Kızılağaç Beach & Spa", None) == "kzlagacbeachspa|"
    assert photo_key("İçmeler Resort", "TR") == "icmelerresort|TR"


def test_photo_list_https_only_unique_and_capped():
    urls = ["http://x.sk/a.jpg", "https://img.kartago.sk/h/720/a/0.jpg", "https://img.fischer.sk/h/720/a/0.jpg",
            "javascript:alert(1)", None, "https://x.sk/b c.jpg"] + [f"https://x.sk/{i}.jpg" for i in range(9)]
    out = photo_list(urls)
    assert out[0] == "https://img.kartago.sk/h/720/a/0.jpg"  # same path on the sister brand's host counts once
    assert all(u.startswith("https://") and " " not in u for u in out)
    assert len(out) == 5


def test_pack_photos_one_map_per_hotel_relative_urls_and_round_trip():
    base = "https://img.kartago.sk/hotels/720/turecko/side/hotel-a/"
    a1 = offer(hotel="Hotel A", country_code="TR", image=base + "0.jpg", photos=[base + "0.jpg", base + "1.jpg"])
    a2 = offer(hotel="Hotel A", country_code="TR", image=base + "0.jpg",
               photos=[base + "2.jpg?w=5", "https://img.kartago.sk/other/3.jpg", "https://cdn.x.sk/4.jpg"])
    b = offer(hotel="Hotel B", country_code="GR", image="https://s.content4travel.com/b.jpg")
    c = offer(hotel="No photo", country_code="GR", image=None)
    packed, photos = pack_photos([a1, a2, b, c])
    k = photo_key("Hotel A", "TR")
    assert photos[k] == [base + "0.jpg", "1.jpg", "2.jpg?w=5", "/other/3.jpg", "https://cdn.x.sk/4.jpg"]
    assert photos[photo_key("Hotel B", "GR")] == ["https://s.content4travel.com/b.jpg"]
    assert photo_key("No photo", "GR") not in photos
    assert all("photos" not in o for o in packed)
    assert "image" not in packed[0] and "image" not in packed[2]  # == the hotel's first photo -> only in the map
    assert resolve_photos(photos[k]) == [base + "0.jpg", base + "1.jpg", base + "2.jpg?w=5",
                                         "https://img.kartago.sk/other/3.jpg", "https://cdn.x.sk/4.jpg"]
    back = unpack_photos(packed, photos)
    assert back[0]["image"] == base + "0.jpg" and len(back[0]["photos"]) == 5
    assert "photos" not in back[3]
    assert a1["photos"] == [base + "0.jpg", base + "1.jpg"]  # input untouched


def test_resolve_photos_rejects_non_https():
    assert resolve_photos(["http://x.sk/a.jpg", "b.jpg"]) == []
    assert resolve_photos(["https://x.sk/a/a.jpg", "//evil.example/x.jpg", "b.jpg"]) == [
        "https://x.sk/a/a.jpg", "https://evil.example/x.jpg", "https://x.sk/a/b.jpg"]


def test_normalise_keeps_cover_and_photos():
    raw = dict(offer(), image=None, photos=["https://x.sk/1.jpg", "http://x.sk/2.jpg", "https://x.sk/3.jpg"])
    o = run.normalise(raw, "satur", "Satur", CONFIG)
    assert o["image"] == "https://x.sk/1.jpg" and o["photos"] == ["https://x.sk/1.jpg", "https://x.sk/3.jpg"]
    o = run.normalise(dict(offer(), image=None), "satur", "Satur", CONFIG)
    assert "photos" not in o and o["image"] is None


def test_dertour_hotel_images_become_photos():
    tour = json.load(open(__file__.replace("test_photos.py", "fixtures/fischer_tours_turecko.json")))["tours"][0]
    tour["hotel"]["images"] = tour["hotel"]["images"] * 1 + [
        {"previewImagePath": f"https://img.fischer.sk/hotels/720/x/{i}.jpg"} for i in range(7)]
    o = dertour.to_offer(tour, "https://www.fischer.sk", CONFIG)
    assert o["image"] == o["photos"][0] and len(o["photos"]) == 5


def test_hydrotour_hotel_photos_from_gallery_lists():
    h = {"obrazokUrl": "https://data.hydrotour.sk/t2/Hotel/1/1.jpeg", "stat": {"obrazokUrl": "https://x/stat.jpg"},
         "obrazky": ["https://data.hydrotour.sk/t2/Hotel/1/2.jpeg", {"url": "https://data.hydrotour.sk/t2/Hotel/1/3.jpg"},
                     "http://insecure/4.jpg"]}
    assert hydrotour.hotel_photos(h) == ["https://data.hydrotour.sk/t2/Hotel/1/1.jpeg",
                                         "https://data.hydrotour.sk/t2/Hotel/1/2.jpeg",
                                         "https://data.hydrotour.sk/t2/Hotel/1/3.jpg"]


def test_fit_size_counts_the_photos_map():
    offers = [dict(offer(hotel=f"H{i}"), id=f"satur:{i:012x}", party=CONFIG["party_id"], score=50) for i in range(30)]
    extra = [dict(o, id=o["id"] + "@a2", party="a2", price_total=o["price_total"] + 1) for o in offers] * 1
    extra += [dict(o, id=f"satur:{i + 100:012x}@a2", party="a2") for i, o in enumerate(offers * 4)]
    cfg = dict(CONFIG, parties=CONFIG["parties"])
    allo = offers + extra
    full = run.json_size(run.compact_offers(allo))
    out, cap = run.fit_size(allo, cfg, limit=full + 10)
    assert cap is None
    out, cap = run.fit_size(allo, cfg, limit=full + 10, reserve=full // 2)
    assert cap and len(out) < len(allo)
