"""Facility onboarding, review lifecycle, photos and tenant isolation."""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.email import MemorySender
from app.adapters.geocoding import FixedGeocoder, GeoPoint
from app.adapters.storage import MemoryStorage
from app.modules.audit.models import AuditLog
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.courts.models import Court
from app.modules.facilities.models import FacilityRole, FacilityStatus, GeocodeCache
from app.modules.pricing.models import PriceRule, PriceRuleKind
from tests.conftest import API, ManagedFacility, Outbox, login

ADDRESS = {
    "address_line1": "100 Main St",
    "city": "Austin",
    "state": "tx",
    "postal_code": "78701",
}


def png(size: tuple[int, int] = (32, 32)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(out, "PNG")
    return out.getvalue()


async def actions(db: AsyncSession, facility_id: uuid.UUID) -> list[str]:
    rows = await db.scalars(
        select(AuditLog.action)
        .where(AuditLog.facility_id == facility_id)
        .order_by(AuditLog.created_at)
    )
    return list(rows.all())


# ------------------------------------------------------------------ create / update


async def test_register_facility_requires_mfa(client: AsyncClient, make_user) -> None:
    await login(client, await make_user())
    r = await client.post(
        f"{API}/facilities", json={"name": "Ace Courts", "timezone": "America/Chicago"}
    )
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "mfa_enrollment_required"


async def test_register_and_edit_facility(client: AsyncClient, make_user, db: AsyncSession) -> None:
    mgr = await make_user(mfa=True)
    await login(client, mgr)
    r = await client.post(
        f"{API}/facilities", json={"name": "Ace Courts!", "timezone": "America/Chicago"}
    )
    assert r.status_code == 201, r.text
    body = r.json()
    f_id = body["id"]
    assert body["status"] == "draft"
    assert body["slug"] == "ace-courts"
    assert body["my_role"] == "manager"
    assert {i["code"] for i in body["readiness"]} == {
        "address", "contact", "description", "courts", "hours", "pricing",
    }  # fmt: skip

    me = (await client.get(f"{API}/me")).json()
    assert me["facility_roles"] == [
        {"facility_id": f_id, "facility_name": "Ace Courts!", "role": "manager"}
    ]
    mine = (await client.get(f"{API}/facilities/mine")).json()
    assert [(m["id"], m["role"], m["court_count"]) for m in mine] == [(f_id, "manager", 0)]

    r = await client.patch(
        f"{API}/facilities/{f_id}",
        json={
            **ADDRESS,
            "description": "Six indoor pickleball courts downtown.",
            "phone": "+1 512 555 0100",
            "website": "https://ace.example.com",
            "amenities": ["parking", "lights"],
            "default_hourly_rate_minor": 2500,
            "default_slot_minutes": 90,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "TX"
    assert body["amenities"] == ["lights", "parking"]
    assert body["default_slot_minutes"] == 90
    assert {i["code"] for i in body["readiness"]} == {"courts", "hours"}

    # Pricing change is audited with values; profile changes only by field name.
    assert "pricing.default_rate_changed" in await actions(db, uuid.UUID(f_id))
    entry = await db.scalar(
        select(AuditLog).where(AuditLog.action == "pricing.default_rate_changed")
    )
    assert entry is not None and entry.after == {"default_hourly_rate_minor": 2500}
    upd = await db.scalar(select(AuditLog).where(AuditLog.action == "facility.updated"))
    assert upd is not None and "+1 512" not in str(upd.after)


@pytest.mark.parametrize(
    "patch",
    [
        {"state": "ZZ"},
        {"postal_code": "1234"},
        {"website": "javascript:alert(1)"},
        {"timezone": "Mars/Olympus"},
        {"latitude": 30.2},
        {"amenities": ["helipad"]},
        {"default_slot_minutes": 45},
        {"default_hourly_rate_minor": -1},
        {"name": None},
        {"unknown": 1},
    ],
)
async def test_facility_validation(managed_facility, patch: dict[str, object]) -> None:
    mf: ManagedFacility = await managed_facility()
    r = await mf.client.patch(mf.url(), json=patch)
    assert r.status_code == 422, (patch, r.text)


async def test_address_change_geocodes_with_cache(managed_facility, app, db: AsyncSession) -> None:
    geocoder = FixedGeocoder(GeoPoint(30.2672, -97.7431))
    app.state.geocoder = geocoder
    mf: ManagedFacility = await managed_facility()
    r = await mf.client.patch(mf.url(), json=ADDRESS)
    assert (r.json()["latitude"], r.json()["longitude"]) == (30.2672, -97.7431)
    assert geocoder.calls == 1
    # The cache stores a hash, never the address text.
    cached = (await db.scalars(select(GeocodeCache))).all()
    assert len(cached) == 1 and "main" not in cached[0].query_hash

    # Manual coordinates win; same address again hits the cache.
    r = await mf.client.patch(mf.url(), json={"latitude": 30.0, "longitude": -97.0})
    assert r.json()["latitude"] == 30.0
    r = await mf.client.patch(mf.url(), json={"city": "Round Rock"})
    r = await mf.client.patch(mf.url(), json={"city": "Austin"})
    assert r.json()["latitude"] == 30.2672
    assert geocoder.calls == 2  # Round Rock was new; Austin came from the cache


async def test_without_geocoder_address_change_clears_stale_coordinates(managed_facility) -> None:
    mf: ManagedFacility = await managed_facility()
    await mf.client.patch(mf.url(), json={**ADDRESS, "latitude": 30.1, "longitude": -97.1})
    r = await mf.client.patch(mf.url(), json={"address_line1": "200 Oak Ave"})
    assert r.json()["latitude"] is None


# ------------------------------------------------------------------ lifecycle


async def test_submit_requires_readiness(managed_facility) -> None:
    mf: ManagedFacility = await managed_facility()
    r = await mf.client.post(mf.url("/submit"))
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "facility_not_ready"
    assert {d["code"] for d in err["details"]} >= {"address", "courts"}


async def test_full_review_cycle(
    managed_facility,
    new_client,
    make_user,
    outbox: Outbox,
    mailbox: MemorySender,
    db: AsyncSession,
) -> None:
    owner = await make_user(owner=True, mfa=True)
    owner_email = owner.email
    mf: ManagedFacility = await managed_facility(ready=True)
    mgr_email = mf.manager.email
    owner_client = await new_client()
    await login(owner_client, owner)

    # Owners can't approve a draft.
    r = await owner_client.post(f"{API}/admin/facilities/{mf.id}/approve")
    assert r.status_code == 409

    r = await mf.client.post(mf.url("/submit"))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pending_review"
    await outbox.deliver()
    assert any(m.to == owner_email and "awaiting review" in m.subject for m in mailbox.sent)

    # Withdraw and resubmit.
    assert (await mf.client.post(mf.url("/withdraw"))).json()["status"] == "draft"
    assert (await mf.client.post(mf.url("/submit"))).status_code == 200

    # The owner sees it first in the queue.
    page = (await owner_client.get(f"{API}/admin/facilities")).json()
    assert page["items"][0]["id"] == str(mf.id)
    assert page["items"][0]["status"] == "pending_review"
    detail = (await owner_client.get(f"{API}/admin/facilities/{mf.id}")).json()
    assert [m["email"] for m in detail["managers"]] == [mgr_email]
    assert len((await owner_client.get(f"{API}/admin/facilities/{mf.id}/courts")).json()) == 1
    hours = (await owner_client.get(f"{API}/admin/facilities/{mf.id}/hours")).json()
    assert hours["days"][0]["intervals"] == [{"open": "06:00", "close": "22:00"}]

    # Reject with a reason → manager is emailed → fix → resubmit → approve.
    r = await owner_client.post(f"{API}/admin/facilities/{mf.id}/reject", json={"reason": "x"})
    assert r.status_code == 422
    r = await owner_client.post(
        f"{API}/admin/facilities/{mf.id}/reject",
        json={"reason": "Please add photos of the courts."},
    )
    assert r.json()["status"] == "rejected"
    assert r.json()["status_reason"] == "Please add photos of the courts."
    await outbox.deliver()
    rejected = next(m for m in mailbox.sent if m.to == mgr_email and "needs changes" in m.subject)
    assert "Please add photos" in rejected.text

    assert (await mf.client.post(mf.url("/submit"))).status_code == 200
    r = await owner_client.post(f"{API}/admin/facilities/{mf.id}/approve")
    assert r.json()["status"] == "approved" and r.json()["status_reason"] is None
    await outbox.deliver()
    assert any(m.to == mgr_email and "is approved" in m.subject for m in mailbox.sent)

    # Suspension freezes changes; reinstating unfreezes.
    r = await owner_client.post(
        f"{API}/admin/facilities/{mf.id}/suspend", json={"reason": "Repeated complaints."}
    )
    assert r.json()["status"] == "suspended"
    r = await mf.client.patch(mf.url(), json={"description": "Trying to edit while suspended."})
    assert r.status_code == 409 and r.json()["error"]["code"] == "facility_suspended"
    assert (await mf.client.get(mf.url())).status_code == 200  # still readable
    r = await owner_client.post(f"{API}/admin/facilities/{mf.id}/reinstate")
    assert r.json()["status"] == "approved"
    assert (await mf.client.patch(mf.url(), json={"phone": "+1 512 555 0199"})).status_code == 200

    assert await actions(db, mf.id) == [
        "facility.submitted", "facility.withdrawn", "facility.submitted", "facility.rejected",
        "facility.submitted", "facility.approved", "facility.suspended", "facility.reinstated",
        "facility.updated",
    ]  # fmt: skip


async def test_admin_facility_routes_are_owner_only(managed_facility) -> None:
    mf: ManagedFacility = await managed_facility(ready=True)
    assert (await mf.client.get(f"{API}/admin/facilities")).status_code == 403
    r = await mf.client.post(f"{API}/admin/facilities/{mf.id}/approve")
    assert r.status_code == 403


async def test_admin_filters_and_search(client: AsyncClient, make_user, make_facility) -> None:
    await make_facility("Zeta Club", status=FacilityStatus.APPROVED)
    await make_facility("Omega Club")
    await login(client, await make_user(owner=True, mfa=True))
    page = (await client.get(f"{API}/admin/facilities", params={"status": "approved"})).json()
    assert {i["name"] for i in page["items"]} >= {"Zeta Club"}
    assert all(i["status"] == "approved" for i in page["items"])
    page = (await client.get(f"{API}/admin/facilities", params={"q": "omega"})).json()
    assert [i["name"] for i in page["items"]] == ["Omega Club"]


# ------------------------------------------------------------------ photos


async def test_photo_upload_cover_delete(managed_facility, storage: MemoryStorage) -> None:
    mf: ManagedFacility = await managed_facility()
    r = await mf.client.post(
        mf.url("/photos"),
        files={"file": ("court.png", png(), "image/png")},
        data={"caption": "Center court"},
    )
    assert r.status_code == 201, r.text
    first = r.json()
    assert first["caption"] == "Center court"
    assert first["url"].startswith(f"{API}/media/facilities/")
    second = (
        await mf.client.post(mf.url("/photos"), files={"file": ("b.png", png(), "image/png")})
    ).json()

    # Served as WebP with safe headers, from storage.
    media = await mf.client.get(first["url"])
    assert media.status_code == 200
    assert media.headers["content-type"] == "image/webp"
    assert "sandbox" in media.headers["content-security-policy"]
    assert len(storage.files) == 2

    photos = (await mf.client.post(mf.url(f"/photos/{second['id']}/cover"))).json()
    assert [p["id"] for p in photos] == [second["id"], first["id"]]
    r = await mf.client.patch(mf.url(f"/photos/{second['id']}"), json={"caption": "Lobby"})
    assert r.json()["caption"] == "Lobby"

    assert (await mf.client.delete(mf.url(f"/photos/{first['id']}"))).status_code == 204
    assert len(storage.files) == 1
    assert (await mf.client.get(first["url"])).status_code == 404
    assert [p["id"] for p in (await mf.client.get(mf.url())).json()["photos"]] == [second["id"]]


async def test_photo_rejections(managed_facility, app) -> None:
    mf: ManagedFacility = await managed_facility()
    r = await mf.client.post(
        mf.url("/photos"), files={"file": ("x.svg", b"<svg onload=alert(1)>", "image/svg+xml")}
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_image"
    app.state.settings.max_upload_bytes = 100
    try:
        r = await mf.client.post(
            mf.url("/photos"), files={"file": ("a.png", png((300, 300)), "image/png")}
        )
        assert r.status_code == 413
    finally:
        app.state.settings.max_upload_bytes = 5 * 1024 * 1024


async def test_photo_limit(managed_facility, app) -> None:
    mf: ManagedFacility = await managed_facility()
    settings = app.state.settings
    original = settings.max_photos_per_facility
    settings.max_photos_per_facility = 1
    try:
        files = {"file": ("a.png", png(), "image/png")}
        assert (await mf.client.post(mf.url("/photos"), files=files)).status_code == 201
        r = await mf.client.post(mf.url("/photos"), files=files)
        assert r.status_code == 409 and r.json()["error"]["code"] == "photo_limit"
    finally:
        settings.max_photos_per_facility = original


async def test_media_rejects_bad_keys(client: AsyncClient) -> None:
    for key in ("../../etc/passwd", "facilities/x/..%2F..%2Fsecret.webp", "nope.svg"):
        assert (await client.get(f"{API}/media/{key}")).status_code == 404


# ------------------------------------------------------------------ roles and tenancy


async def test_staff_can_read_but_not_change(
    client: AsyncClient, make_user, make_facility, add_member
) -> None:
    f = await make_facility(ready=True)
    f_id = f.id
    staff = await make_user()
    await add_member(f, staff.user, FacilityRole.STAFF)
    await login(client, staff)
    base = f"{API}/facilities/{f_id}"
    assert (await client.get(base)).json()["my_role"] == "staff"
    assert (await client.get(f"{base}/courts")).status_code == 200
    assert (await client.get(f"{base}/hours")).status_code == 200
    assert (await client.get(f"{base}/closures")).status_code == 200
    assert (await client.get(f"{base}/blocks")).status_code == 200
    for method, path, body in [
        ("PATCH", "", {"description": "x" * 30}),
        ("POST", "/submit", None),
        ("POST", "/courts", {"name": "C9", "sport": "tennis"}),
        ("PUT", "/hours", {"days": []}),
        ("GET", "/price-rules", None),
        ("GET", "/team", None),
        ("POST", "/invites", {"email": "a@example.com", "role": "staff"}),
    ]:
        r = await client.request(method, f"{base}{path}", json=body)
        assert r.status_code == 403, (method, path, r.text)


async def test_cross_tenant_access_is_404(
    client: AsyncClient, make_user, make_facility, db: AsyncSession, storage: MemoryStorage
) -> None:
    """A manager of facility A can't see or touch anything of facility B, by any route."""
    mgr_a = await make_user(mfa=True)
    a = await make_facility("Alpha", manager=mgr_a.user, ready=True)
    b = await make_facility("Bravo", manager=(await make_user(mfa=True)).user, ready=True)
    a_id, b_id = a.id, b.id
    b_court = await db.scalar(select(Court.id).where(Court.facility_id == b_id))
    rule = PriceRule(
        facility_id=b_id,
        kind=PriceRuleKind.DAY_TYPE,
        label="Weekend",
        rate_minor=1,
        day_type="weekend",
    )
    db.add(rule)
    b_player = await make_user()
    booking = Booking(
        reference="CB-XTENANT1", facility_id=b_id, court_id=b_court, user_id=b_player.id,
        status=BookingStatus.CONFIRMED, starts_at=datetime(2099, 1, 1, 14, tzinfo=UTC),
        ends_at=datetime(2099, 1, 1, 15, tzinfo=UTC), slot_minutes=60, slot_count=1,
        price_minor=2000, currency="USD", price_lines=[], cancellation_policy=[],
    )  # fmt: skip
    db.add(booking)
    await db.commit()
    b_rule, b_booking = rule.id, booking.id
    await login(client, mgr_a)

    zero = uuid.uuid4()
    b_routes = [
        ("GET", ""), ("PATCH", ""), ("POST", "/submit"), ("POST", "/withdraw"),
        ("POST", "/photos"), ("PATCH", f"/photos/{zero}"), ("DELETE", f"/photos/{zero}"),
        ("POST", f"/photos/{zero}/cover"), ("GET", "/team"), ("POST", "/invites"),
        ("DELETE", f"/invites/{zero}"), ("DELETE", f"/members/{zero}"),
        ("GET", "/courts"), ("POST", "/courts"), ("PATCH", f"/courts/{b_court}"),
        ("DELETE", f"/courts/{b_court}"), ("GET", "/hours"), ("PUT", "/hours"),
        ("GET", "/closures"), ("POST", "/closures"), ("DELETE", f"/closures/{zero}"),
        ("GET", "/blocks"), ("POST", "/blocks"), ("DELETE", f"/blocks/{zero}"),
        ("GET", "/price-rules"), ("POST", "/price-rules"), ("PUT", f"/price-rules/{b_rule}"),
        ("DELETE", f"/price-rules/{b_rule}"), ("GET", f"/price-calendar?court_id={b_court}"),
        ("GET", "/bookings"), ("POST", f"/bookings/{b_booking}/cancel"),
        ("GET", "/cancellation-policy"), ("PUT", "/cancellation-policy"),
    ]  # fmt: skip
    for method, path in b_routes:
        r = await client.request(method, f"{API}/facilities/{b_id}{path}")
        assert r.status_code == 404, (method, path, r.status_code)

    # B's children through A's URL are also invisible.
    a_base = f"{API}/facilities/{a_id}"
    for method, path, body in [
        ("PATCH", f"/courts/{b_court}", {"name": "Mine now"}),
        ("DELETE", f"/courts/{b_court}", None),
        ("PUT", f"/price-rules/{b_rule}", {"kind": "day_type", "label": "x", "rate_minor": 1,
                                           "day_type": "weekday"}),
        ("DELETE", f"/price-rules/{b_rule}", None),
        ("GET", f"/price-calendar?court_id={b_court}", None),
        ("POST", "/blocks", {"court_id": str(b_court), "starts_local": "2099-01-01T08:00",
                             "ends_local": "2099-01-01T09:00", "reason": "Theirs"}),
        ("POST", "/price-rules", {"court_id": str(b_court), "kind": "day_type", "label": "x",
                                  "rate_minor": 1, "day_type": "weekday"}),
        ("POST", f"/bookings/{b_booking}/cancel", {"reason": "Not yours"}),
    ]:  # fmt: skip
        r = await client.request(method, f"{a_base}{path}", json=body)
        assert r.status_code == 404, (method, path, r.text)

    assert await db.scalar(select(func.count()).where(Court.facility_id == a_id)) == 1
    assert await db.scalar(select(Booking.status).where(Booking.id == b_booking)) == "confirmed"
