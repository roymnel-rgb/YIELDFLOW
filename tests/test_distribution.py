"""Marketplace Distribution Engine: one approval, no duplicates, safe retries, speed limits, the emergency stop.

Every marketplace answer here is a TEST FIXTURE (FakeGumroad); nothing reaches a real one.
"""
from __future__ import annotations

import urllib.error
from datetime import datetime, timedelta, timezone

import pytest
from conftest import _ago, finished, on_sale, sold
from test_marketplaces import FakeMarketplace
from test_more_marketplaces import FILES, PNG, FakeGumroad, G

from yieldflow import control, ops
from yieldflow.publishing import catalogue, distribution, gumroad
from yieldflow.publishing import marketplaces as mk

TOKEN = "TEST-TOKEN-0123456789"


class PowerCut(BaseException):
    """The laptop dies at this point."""


@pytest.fixture
def shop(ready):
    """A finished product and a connected (fake) Gumroad."""
    ready.cfg.secrets["gumroad"] = {"access_token": TOKEN}
    mk.ensure_listings(ready.conn, ready.cfg)
    return ready


def row(conn, pid, mp="gumroad"):
    return conn.execute("SELECT * FROM listings WHERE product_id = ? AND marketplace = ?", (pid, mp)).fetchone()


def say(conn, cfg, pid, mp="gumroad"):
    return distribution.status(conn, cfg, row(conn, pid, mp), distribution.situation(conn, cfg))


def due(conn, pid, mp="gumroad"):
    with conn:
        conn.execute("UPDATE listings SET next_attempt_at = NULL WHERE product_id = ? AND marketplace = ?", (pid, mp))


def twin(cfg, conn, pid="second", title="Garden Season Planner"):
    """Another finished product, borrowing the first one's files."""
    import json
    import shutil

    finished(conn, pid, "Garden season planner", title, price=4.0)
    shutil.copytree(cfg.queue_dir / "moving-house", cfg.queue_dir / pid)
    lj = cfg.queue_dir / pid / "listing.json"
    lj.write_text(json.dumps({**json.loads(lj.read_text()), "id": pid, "title": title}))
    mk.ensure_listings(conn, cfg)
    return pid


# ------------------------------------------------------------ one approval

def test_one_approval_covers_exactly_the_ticked_marketplaces(shop):
    cfg, conn, pid = shop
    assert mk.decide(conn, cfg, pid, ["kdp", "gumroad"]) == ["kdp", "gumroad"]
    assert [row(conn, pid, mp)["state"] for mp in ("kdp", "gumroad", "payhip")] == ["approved", "approved", "rejected"]
    assert say(conn, cfg, pid, "payhip")["key"] == "not_selected", "left unticked isn't the same as refused"
    assert distribution.undecided(conn, cfg) == [], "the owner isn't asked again"
    assert mk.approve(conn, cfg, pid, "payhip") == ["payhip"], "and can still add it later"
    with pytest.raises(ValueError, match="Tick at least one"):
        mk.decide(conn, cfg, pid, [])
    with pytest.raises(ValueError, match="unknown marketplace"):
        mk.decide(conn, cfg, pid, ["ebay"])
    with pytest.raises(KeyError):
        mk.approve(conn, cfg, "no-such-product")


def test_a_marketplace_switched_on_later_can_take_everything_already_approved(shop):
    cfg, conn, pid = shop
    other = twin(cfg, conn)
    mk.approve(conn, cfg, pid, "gumroad")
    mk.reject(conn, cfg, other)
    distribution.set_enabled(conn, cfg, "google_books", True)
    mk.ensure_listings(conn, cfg)
    assert mk.approved_elsewhere(conn, "google_books") == [pid], "never one the owner refused"
    assert mk.approve_everywhere_approved(conn, cfg, "google_books") == [pid]
    assert row(conn, pid, "google_books")["state"] == "approved"


# ------------------------------------------------------- never a second copy

def test_a_listing_is_claimed_before_anything_is_sent(shop):
    cfg, conn, pid = shop
    seen = {}

    class Watcher(FakeMarketplace):
        def publish(self, conn, cfg, ids, log=print):
            seen["state"] = row(conn, pid)["state"]
            raise RuntimeError("a bug in this adapter")

    mk.approve(conn, cfg, pid, ["gumroad", "payhip"])
    payhip = FakeMarketplace(name="payhip")
    mk.publish_approved(conn, cfg, {"gumroad": Watcher(name="gumroad"), "payhip": payhip})
    assert seen["state"] == "publishing"
    r = row(conn, pid)
    assert (r["state"], r["attempts"]) == ("approved", 1) and "a bug in this adapter" in r["last_error"], "not stuck half-way"
    assert payhip.calls == [[pid]], "one marketplace's fault doesn't hold up the others"


def test_a_power_cut_half_way_never_makes_a_second_product(shop):
    cfg, conn, pid = shop
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad(fail_on={"set_files": PowerCut()})
    with pytest.raises(PowerCut):
        mk.publish_approved(conn, cfg, G(fake))
    assert row(conn, pid)["state"] == "publishing", "that is where the laptop died"
    fake.product_list[0]["name"] = "Roy renamed it meanwhile"          # found again by its id, not its name
    mk.publish_approved(conn, cfg, G(fake))
    assert fake.kinds().count("create") == 1 and fake.kinds().count("upload") == FILES
    assert row(conn, pid)["state"] == "published"


def test_a_power_cut_right_after_publishing_still_gets_its_pictures(shop):
    cfg, conn, pid = shop
    cfg.pages_project = "roy-printables"
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad()
    publish = fake.enable

    def published_then_cut(gid):
        publish(gid)
        raise PowerCut

    fake.enable = published_then_cut
    with pytest.raises(PowerCut):
        mk.publish_approved(conn, cfg, G(fake, fetch=lambda url: (404, "")))
    mk.publish_approved(conn, cfg, G(fake, fetch=lambda url: (404, "")))
    assert row(conn, pid)["state"] == "published" and fake.kinds().count("enable") == 1, "found on sale, not published twice"
    mk.verify_published(conn, cfg, G(fake, fetch=lambda url: (200, PNG)))
    assert fake.kinds().count("cover") == 3


def test_a_product_missing_from_the_list_is_looked_up_before_making_a_new_one(shop):
    cfg, conn, pid = shop
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad(fail_on={"enable": gumroad.GumroadBusy("Gumroad answered 503 for PUT /products/gid1==/enable")})
    mk.publish_approved(conn, cfg, G(fake))
    listed, fake.products = fake.products, lambda: []                 # Gumroad's list leaves it out this time
    due(conn, pid)
    mk.publish_approved(conn, cfg, G(fake))
    assert fake.kinds().count("create") == 1 and row(conn, pid)["state"] == "published"
    assert len(listed()) == 1


def test_the_same_link_or_marketplace_id_is_never_recorded_twice(shop):
    cfg, conn, pid = shop
    other = twin(cfg, conn)
    mk.record_manual(conn, cfg, pid, "kdp", "https://www.amazon.com/Moving-Planner/dp/B0TESTAAAA/ref=sr_1_1?keywords=moving")
    r = row(conn, pid, "kdp")
    assert (r["url"], r["external_key"], r["state"]) == ("https://www.amazon.com/dp/B0TESTAAAA", "B0TESTAAAA", "published")
    with pytest.raises(ValueError, match="already belongs to 'Moving House Checklist'"):
        mk.record_manual(conn, cfg, other, "kdp", "https://www.amazon.com/dp/B0TESTAAAA")
    # an API marketplace: the same Gumroad product can't stand for two of ours either
    mk.approve(conn, cfg, pid, "gumroad")
    mk.approve(conn, cfg, other, "gumroad")
    fake = FakeGumroad()
    mk.publish_approved(conn, cfg, G(fake), only=("gumroad",))
    assert len({row(conn, p)["external_key"] for p in (pid, other)}) == 2
    with conn:                                                          # as if the second one's id were lost and its title the same
        conn.execute("UPDATE listings SET state = 'approved', steps = NULL, external_key = NULL WHERE product_id = ? AND marketplace = 'gumroad'", (other,))
    for p in fake.product_list:
        p["name"] = catalogue.details(conn, cfg, other, "gumroad")["title"]
    fake.product_list = fake.product_list[:1]
    mk.publish_approved(conn, cfg, G(fake), only=("gumroad",))
    assert row(conn, other)["state"] == "waiting_owner" and "already belongs to" in row(conn, other)["last_error"]


# ------------------------------------------------------------- safe retries

def test_a_busy_marketplace_is_asked_less_and_less_often_then_left_alone(shop):
    cfg, conn, pid = shop
    mk.approve(conn, cfg, pid, "gumroad")
    waits = []
    for n in range(mk.MAX_TEMPORARY - 1):
        before = datetime.now(timezone.utc)
        mk.publish_approved(conn, cfg, G(FakeGumroad(fail_on={"create_draft": gumroad.GumroadBusy("Gumroad answered 503 for POST /products")})))
        r = row(conn, pid)
        assert (r["state"], r["waits"], r["attempts"]) == ("approved", n + 1, 0), "being busy isn't held against the product"
        waits.append(round((datetime.fromisoformat(r["next_attempt_at"]) - before).total_seconds() / 60))
        st, early = say(conn, cfg, pid), FakeGumroad()
        assert st["key"] == "approved" and "busy" in st["text"] and "Next try after" in st["text"]
        assert mk.publish_approved(conn, cfg, G(early)) == {} and early.calls == 0, "not before its time"
        due(conn, pid)
    assert waits[:4] == [30, 60, 120, 240] and max(waits) == 720
    mk.publish_approved(conn, cfg, G(FakeGumroad(fail_on={"create_draft": gumroad.GumroadBusy("Gumroad answered 503 for POST /products")})))
    st = say(conn, cfg, pid)
    assert (st["key"], st["do"]) == ("failed", "retry") and "stopped trying" in st["text"] and "by itself" not in st["text"]
    # "Try again" starts afresh
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad()
    mk.publish_approved(conn, cfg, G(fake))
    assert row(conn, pid)["state"] == "published" and fake.kinds().count("create") == 1


def test_a_refused_listing_fails_after_three_tries(shop):
    cfg, conn, pid = shop
    mk.approve(conn, cfg, pid, "gumroad")
    for n in range(mk.MAX_TRIES):
        assert row(conn, pid)["state"] == "approved"
        mk.publish_approved(conn, cfg, G(FakeGumroad(fail_on={"create_draft": gumroad.GumroadError("Gumroad said: Name is too long")})))
    r = row(conn, pid)
    assert (r["state"], r["attempts"]) == ("failed", mk.MAX_TRIES) and "Name is too long" in r["last_error"]
    fake = FakeGumroad()
    mk.publish_approved(conn, cfg, G(fake))
    assert fake.calls == 0, "failed means it waits for the owner"


def test_missing_files_are_a_failure_not_an_empty_product(shop):
    cfg, conn, pid = shop
    mk.approve(conn, cfg, pid, "gumroad")
    next((cfg.queue_dir / pid / "upload-these-files").glob("*.pdf")).unlink()
    fake = FakeGumroad()
    mk.publish_approved(conn, cfg, G(fake))
    assert "enable" not in fake.kinds() and row(conn, pid)["state"] == "approved" and row(conn, pid)["attempts"] == 1


# ---------------------------------------------------------- emergency stop

def test_stop_pressed_during_an_upload_stops_the_very_next_write(shop):
    cfg, conn, pid = shop
    mk.approve(conn, cfg, pid, "gumroad")

    class Stopping(FakeGumroad):
        def upload_file(self, path):
            url = super().upload_file(path)
            control.stop(conn, "emergency stop")
            return url

    fake = Stopping()
    mk.publish_approved(conn, cfg, G(fake))
    assert fake.kinds() == ["create", "upload"], "one file was on its way; nothing after it"
    r = row(conn, pid)
    assert (r["state"], r["attempts"], r["waits"]) == ("approved", 0, 0)
    assert "stopped" in say(conn, cfg, pid)["text"]
    calm = FakeGumroad(fake.product_list)
    assert mk.publish_approved(conn, cfg, G(calm)) == {} and calm.calls == 0
    control.start(conn)
    mk.publish_approved(conn, cfg, G(calm))
    assert row(conn, pid)["state"] == "published" and calm.kinds().count("upload") == FILES - 1, "carries on where it stopped"


def test_stop_also_holds_changes_to_live_listings(shop):
    cfg, conn, pid = shop
    fake = _live(shop)
    with conn:
        conn.execute("UPDATE products SET price = 5.5")
    control.pause(conn, "test")
    n = len(fake.log)
    assert mk.push_updates(conn, cfg, G(fake)) == {"updated": {}, "problems": {}} and len(fake.log) == n


# ------------------------------------------------------ switches and limits

def test_switched_off_means_left_alone_and_sales_still_count(shop):
    cfg, conn, pid = shop
    fake = _live(shop)
    sold(conn, pid, units=2)
    other = twin(cfg, conn)
    mk.approve(conn, cfg, other, "gumroad")
    msg = distribution.set_enabled(conn, cfg, "gumroad", False)
    assert "stays on sale" in msg and "gumroad" not in distribution.enabled(conn, cfg)
    n = len(fake.log)
    mk.publish_approved(conn, cfg, G(fake))
    mk.push_updates(conn, cfg, G(fake))
    mk.verify_published(conn, cfg, G(fake))
    assert len(fake.log) == n and say(conn, cfg, other)["key"] == "off"
    assert say(conn, cfg, pid)["key"] == "sold" and "2 sold" in say(conn, cfg, pid)["text"]
    distribution.set_enabled(conn, cfg, "gumroad", True)
    mk.publish_approved(conn, cfg, G(fake))
    assert row(conn, other)["state"] == "published"
    with pytest.raises(ValueError):
        distribution.set_enabled(conn, cfg, "etsy", True)


def test_switching_on_a_place_where_tax_may_be_the_owners_own_job_says_so(conn, cfg):
    for mp, tax in (("google_books", True), ("kofi", True), ("kdp", False), ("payhip", False)):
        assert ("accountant" in distribution.set_enabled(conn, cfg, mp, True)) is tax, mp
        assert "accountant" not in distribution.set_enabled(conn, cfg, mp, False)


def test_daily_limit_spreads_new_listings_and_cannot_pass_gumroads_own(shop):
    cfg, conn, pid = shop
    cfg.limits["new_listings_per_day"] = 1
    other = twin(cfg, conn)
    mk.approve(conn, cfg, pid, "gumroad")
    mk.approve(conn, cfg, other, "gumroad")
    fake = FakeGumroad()
    out = mk.publish_approved(conn, cfg, G(fake))
    states = {row(conn, p)["state"] for p in (pid, other)}
    assert states == {"published", "approved"} and fake.kinds().count("create") == 1, out
    late = pid if row(conn, pid)["state"] == "approved" else other
    assert "at most 1 new products a day" in say(conn, cfg, late)["text"]
    assert mk.publish_approved(conn, cfg, G(fake))["gumroad"] == "1 product(s) wait for tomorrow (daily limit)"
    with conn:
        conn.execute("UPDATE listing_log SET at = ?", (_ago(1.1),))
    mk.publish_approved(conn, cfg, G(fake))
    assert row(conn, late)["state"] == "published"
    cfg.limits["new_listings_per_day"] = 500
    assert distribution.limit(cfg, "gumroad", "new_listings_per_day") == 10
    cfg.limits["gumroad"] = {"new_listings_per_day": 2}
    assert distribution.limit(cfg, "gumroad", "new_listings_per_day") == 2
    cfg.limits["gumroad"] = {"new_listings_per_day": "lots"}
    assert distribution.limit(cfg, "gumroad", "new_listings_per_day") == 10, "nonsense is ignored, not obeyed"


def test_requests_to_gumroad_are_spaced_out(cfg):
    import io
    import json as js

    cfg.secrets["gumroad"] = {"access_token": TOKEN}
    cfg.limits["seconds_between_requests"] = 4
    waited = []
    c = gumroad.GumroadClient.from_config(cfg)
    c.opener, c.sleep = (lambda req, timeout: io.BytesIO(js.dumps({"success": True, "user": {}}).encode())), waited.append
    c.user(), c.user()
    assert len(waited) == 1 and 3 < waited[0] <= 4


# ------------------------------------------------- after a product is live

def _live(shop, **kw):
    cfg, conn, pid = shop
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad(**kw)
    mk.publish_approved(conn, cfg, G(fake))
    assert row(conn, pid)["state"] == "published"
    return fake


def test_a_new_price_reaches_gumroad_by_itself_and_is_asked_for_elsewhere(shop):
    cfg, conn, pid = shop
    fake = _live(shop)
    mk.record_manual(conn, cfg, pid, "kofi", "https://ko-fi.com/s/1a2b3c4d5e")
    distribution.set_enabled(conn, cfg, "kofi", True)
    assert mk.push_updates(conn, cfg, G(fake)) == {"updated": {}, "problems": {}}, "nothing changed, nothing sent"
    with conn:
        conn.execute("UPDATE products SET price = 5.5 WHERE id = ?", (pid,))
    assert "next run" in say(conn, cfg, pid)["text"]
    assert mk.push_updates(conn, cfg, G(fake))["updated"] == {f"gumroad:{pid}": ["price"]}
    assert fake.product_list[0]["price"] == 550
    assert mk.push_updates(conn, cfg, G(fake))["updated"] == {}, "once is enough"
    st = say(conn, cfg, pid, "kofi")
    assert (st["key"], st["do"]) == ("action", "changed") and "5.50" in st["text"] and "4.00" in st["text"]
    assert mk.confirm_change(conn, cfg, pid, "kofi") == ["price"]
    assert say(conn, cfg, pid, "kofi")["key"] == "published" and mk.confirm_change(conn, cfg, pid, "kofi") == []


def test_an_update_gumroad_ignores_is_reported_and_tried_later(shop):
    cfg, conn, pid = shop
    fake = _live(shop)
    fake.price_echo = 400                                              # Gumroad says yes but keeps the old price
    with conn:
        conn.execute("UPDATE products SET price = 5.5 WHERE id = ?", (pid,))
    out = mk.push_updates(conn, cfg, G(fake))
    assert "did not take the new price" in out["problems"][f"gumroad:{pid}"]
    r = row(conn, pid)
    assert r["state"] == "published" and r["waits"] == 1 and r["next_attempt_at"], "still on sale, tried again later"
    n = len(fake.log)
    mk.push_updates(conn, cfg, G(fake))
    assert len(fake.log) == n, "not hammered"
    mk.verify_published(conn, cfg, G(fake))
    st = say(conn, cfg, pid)
    assert st["key"] == "published" and "Checked: it's live" in st["text"]
    assert "hasn't gone through yet" in st["text"] and "did not take the new price" in st["text"] and "Next try after" in st["text"]
    fake.price_echo = None
    due(conn, pid)
    assert mk.push_updates(conn, cfg, G(fake))["updated"] and row(conn, pid)["waits"] == 0
    assert "gone through" not in say(conn, cfg, pid)["text"]


def test_changed_files_are_sent_once_and_only_where_yieldflow_put_them(shop):
    cfg, conn, pid = shop
    fake = _live(shop)
    f = next((cfg.queue_dir / pid / "upload-these-files").glob("*-us-letter.pdf"))
    f.write_bytes(f.read_bytes() + b"\n% changed")
    n = fake.kinds().count("upload")
    assert mk.push_updates(conn, cfg, G(fake))["updated"] == {f"gumroad:{pid}": ["files"]}
    assert fake.kinds().count("upload") == n + 1, "only the file that changed"
    # A product the owner put on Gumroad by hand keeps the files it has.
    mine = twin(cfg, conn)
    mk.record_manual(conn, cfg, mine, "gumroad", "https://roy.gumroad.com/l/mine")
    before = len(fake.log)
    mk.push_updates(conn, cfg, G(fake))
    assert len(fake.log) == before


def test_the_category_falls_back_to_one_gumroad_still_has(shop):
    cfg, conn, pid = shop
    catalogue.set_override(conn, cfg, pid, "gumroad", "category", "self-improvement/outdoors/camping")
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad()
    fake.known_categories = {"self-improvement", "education"}
    mk.publish_approved(conn, cfg, G(fake))
    assert fake.product_list[0]["category"] == "self-improvement"


def test_no_category_list_today_means_the_category_is_set_later(shop):
    cfg, conn, pid = shop
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad(fail_on={"categories": gumroad.GumroadBusy("Gumroad answered 500 for GET /categories")})
    fake.known_categories = {catalogue.details(conn, cfg, pid, "gumroad")["category"]}
    first = mk.GumroadMarketplace(client=fake)
    first._category = lambda client, path: None                       # unreadable for the whole run
    mk.publish_approved(conn, cfg, {"gumroad": first})
    assert row(conn, pid)["state"] == "published" and fake.product_list[0]["category"] is None
    fake.fail_on.clear()
    assert mk.push_updates(conn, cfg, G(fake))["updated"] == {f"gumroad:{pid}": ["category"]}
    assert fake.product_list[0]["category"] in fake.known_categories


def test_a_product_taken_down_is_noticed(shop):
    cfg, conn, pid = shop
    fake = _live(shop)
    mk.verify_published(conn, cfg, G(fake))
    assert row(conn, pid)["state"] == "verified" and "Checked: it's live" in say(conn, cfg, pid)["text"]
    fake.product_list[0]["published"] = False
    assert mk.verify_published(conn, cfg, G(fake))["unverified"] == [], "checked today already"
    for _ in range(mk.MAX_VERIFY_ATTEMPTS):
        with conn:
            conn.execute("UPDATE listings SET checked_at = ?", (_ago(1.1),))
        mk.verify_published(conn, cfg, G(fake))
    assert row(conn, pid)["state"] == "failed"
    assert conn.execute("SELECT COUNT(*) FROM listing_log WHERE action = 'taken_down'").fetchone()[0] == 1


def test_an_unreachable_check_proves_nothing(shop):
    cfg, conn, pid = shop
    fake = _live(shop)
    fake.fail = urllib.error.URLError("offline")
    for _ in range(mk.MAX_VERIFY_ATTEMPTS + 2):
        assert mk.verify_published(conn, cfg, G(fake))["unreachable"] == [pid]
    assert row(conn, pid)["state"] == "published" and row(conn, pid)["attempts"] == 0


# ------------------------------------------------- uploads only the owner can do

def test_books_go_from_your_turn_to_checked_to_on_sale(shop):
    cfg, conn, pid = shop
    mk.approve(conn, cfg, pid, "kdp")
    mk.publish_approved(conn, cfg)
    st = say(conn, cfg, pid, "kdp")
    assert (st["key"], st["do"]) == ("action", "upload") and "about 10 minutes" in st["text"]
    assert "Amazon takes 1 more" in mk.mark_submitted(conn, cfg, pid, "kdp")
    assert mk.mark_submitted(conn, cfg, pid, "kdp").startswith("Already noted")
    st = say(conn, cfg, pid, "kdp")
    assert (st["key"], st["do"]) == ("publishing", "link") and "72 hours" in st["text"]
    mk.record_manual(conn, cfg, pid, "kdp", "https://www.amazon.com/dp/B0TESTAAAA")
    assert say(conn, cfg, pid, "kdp")["key"] == "published"
    with pytest.raises(ValueError, match="already on sale"):
        mk.mark_submitted(conn, cfg, pid, "kdp")
    with pytest.raises(ValueError, match="Only Amazon and Google"):
        mk.mark_submitted(conn, cfg, pid, "payhip")
    assert mk.verify_published(conn, cfg, fetch=lambda u: pytest.fail("Amazon's pages are never opened"))["verified"] == []


def test_amazons_weekly_limit_holds_the_third_book_back(shop):
    cfg, conn, pid = shop
    more = [twin(cfg, conn, f"book{n}", f"Garden Season Planner {n}") for n in (2, 3)]
    for p in (pid, *more):
        mk.approve(conn, cfg, p, "kdp")
    mk.publish_approved(conn, cfg)
    mk.mark_submitted(conn, cfg, pid, "kdp")
    assert "weekly limit used up" in mk.mark_submitted(conn, cfg, more[0], "kdp")
    st = say(conn, cfg, more[1], "kdp")
    assert (st["key"], st["do"]) == ("approved", None) and "2 new paperbacks a week" in st["text"]


def test_a_sales_report_proves_a_book_is_live(shop):
    cfg, conn, pid = shop
    mk.approve(conn, cfg, pid, "kdp")
    with conn:
        assert mk.sold_there(conn, "kdp", pid, "B0TESTAAAA") is True
        assert mk.sold_there(conn, "kdp", pid, "B0TESTAAAA") is False
    assert row(conn, pid, "kdp")["url"] == "https://www.amazon.com/dp/B0TESTAAAA"


# --------------------------------------------------- what the owner is told

def test_each_of_the_nine_statuses(shop):
    cfg, conn, pid = shop
    with conn:
        conn.execute("UPDATE products SET store_published_at = NULL")

    def at(state, mp="gumroad", **more):
        with conn:
            conn.execute("DELETE FROM listings WHERE product_id = ? AND marketplace = ?", (pid, mp))
            conn.execute("INSERT INTO listings (product_id, marketplace, state, updated_at, published_at) VALUES (?, ?, ?, ?, ?)",
                         (pid, mp, state, _ago(0), _ago(3) if state in distribution.LIVE else None))
            for k, v in more.items():
                conn.execute(f"UPDATE listings SET {k} = ? WHERE product_id = ? AND marketplace = ?", (v, pid, mp))
        return say(conn, cfg, pid, mp)

    assert at("pending_approval")["label"] == "Waiting for approval"
    assert at("approved")["label"] == "Approved for publication"
    assert at("publishing")["label"] == "Publishing"
    live = at("verified", url="https://roy.gumroad.com/l/x")
    assert live["label"] == "Published successfully"
    assert live["also"]["label"] == "Awaiting marketplace eligibility" and "$100" in live["also"]["text"]
    assert at("failed", last_error="boom")["label"] == "Publication failed"
    assert at("waiting_owner", needs="sign_in", last_error="Gumroad refused the access token.")["label"] == "Awaiting account authentication"
    assert at("waiting_owner", mp="kdp", needs="upload")["label"] == "Action required"
    at("verified", url="https://roy.gumroad.com/l/x")
    sold(conn, pid)
    assert say(conn, cfg, pid)["label"] == "Sales detected"
    cfg.secrets.clear()
    assert at("approved")["label"] in ("Switched off", "Awaiting account authentication")
    for st in (at("failed", last_error="Gumroad: Gumroad answered 503 for POST /products."), at("waiting_owner", needs="decision")):
        assert st["text"].endswith(".") and "HTTP" not in st["text"] and "503" not in st["text"], "plain English, no codes"


def test_nothing_waits_for_a_sale_that_was_refunded(shop):
    cfg, conn, pid = shop
    on_sale(conn, pid)
    sold(conn, pid, status="refunded", refunded=399)
    assert say(conn, cfg, pid)["key"] == "published", "a refunded copy isn't a sale"


def test_the_log_tells_the_whole_story_and_never_the_token(shop):
    cfg, conn, pid = shop
    mk.approve(conn, cfg, pid, "gumroad")
    mk.publish_approved(conn, cfg, G(FakeGumroad(fail_on={"create_draft": gumroad.GumroadBusy("Gumroad answered 503 for POST /products")})))
    due(conn, pid)
    fake = FakeGumroad()
    mk.publish_approved(conn, cfg, G(fake))
    with conn:
        conn.execute("UPDATE products SET price = 5.5")
    mk.push_updates(conn, cfg, G(fake))
    told = [(r["action"], r["actor"]) for r in conn.execute("SELECT * FROM listing_log WHERE marketplace = 'gumroad' ORDER BY id")]
    assert [a for a, _ in told if a in ("approved", "delayed", "draft", "published", "updated")] == ["approved", "delayed", "draft", "published", "updated"]
    assert ("approved", "owner") in told and ("published", "yieldflow") in told
    with pytest.raises(ops.OwnerNeeded):
        with conn:
            conn.execute("UPDATE listings SET state = 'approved', next_attempt_at = NULL WHERE marketplace = 'gumroad'")
        mk.publish_approved(conn, cfg, G(FakeGumroad(fail=gumroad.GumroadNeedsOwner("Gumroad refused the access token", needs="sign_in"))))
    for table in ("listing_log", "events", "listings", "listing_details", "jobs"):
        assert TOKEN not in str([tuple(r) for r in conn.execute(f"SELECT * FROM {table}")])


def test_a_refused_token_waits_for_the_owner_and_is_looked_at_again(shop):
    cfg, conn, pid = shop
    mk.approve(conn, cfg, pid, "gumroad")
    with pytest.raises(ops.OwnerNeeded):
        mk.publish_approved(conn, cfg, G(FakeGumroad(fail=gumroad.GumroadNeedsOwner("Gumroad refused the access token", needs="sign_in"))))
    st = say(conn, cfg, pid)
    assert (st["key"], st["do"]) == ("sign_in", "connect") and "paste it in the Marketplaces tab" in st["text"]
    fake = FakeGumroad()
    assert mk.publish_approved(conn, cfg, G(fake)) == {} and fake.calls == 0
    with conn:
        conn.execute("UPDATE listings SET updated_at = ? WHERE marketplace = 'gumroad'",
                     ((datetime.now(timezone.utc) - timedelta(minutes=11)).isoformat(timespec="seconds"),))
    mk.publish_approved(conn, cfg, G(fake))
    assert row(conn, pid)["state"] == "published"
