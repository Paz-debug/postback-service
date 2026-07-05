import os
import hashlib
import httpx
from datetime import datetime
from fastapi import FastAPI, Request, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, Column, String, Float, DateTime, Boolean, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Session

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./conversions.db")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

TG_TOKEN = os.environ.get("TG_TOKEN", "")
TG_CHAT_ID = os.environ.get("TG_CHAT_ID", "")

SECRETS = {
    "gamehub":      os.environ.get("SECRET_GAMEHUB", "changeme_gamehub"),
    "first_casino": os.environ.get("SECRET_FIRST_CASINO", "changeme_first"),
}

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if "sqlite" in DATABASE_URL else {})

class Base(DeclarativeBase):
    pass

class Conversion(Base):
    __tablename__ = "conversions"
    id          = Column(String, primary_key=True)
    partner     = Column(String, nullable=False)
    click_id    = Column(String)
    event       = Column(String)
    offer_id    = Column(String)
    payout      = Column(Float, default=0.0)
    currency    = Column(String, default="USD")
    status      = Column(String)
    raw_params  = Column(String)
    created_at  = Column(DateTime, default=datetime.utcnow)
    notified    = Column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("partner", "id", name="uq_partner_id"),)

Base.metadata.create_all(engine)
app = FastAPI(title="Postback Service")


def _make_id(partner: str, click_id: str, event: str) -> str:
    return hashlib.sha256(f"{partner}:{click_id}:{event}".encode()).hexdigest()[:32]


async def _notify(partner: str, event: str, click_id: str, payout: float, currency: str):
    if not TG_TOKEN or not TG_CHAT_ID:
        return
    text = (
        f"вњ… РљРѕРЅРІРµСЂСЃС–СЏ!\n"
        f"РџР°СЂС‚РЅРµСЂ: {partner}\n"
        f"РџРѕРґС–СЏ: {event}\n"
        f"click_id: {click_id}\n"
        f"Р’РёРїР»Р°С‚Р°: {payout} {currency}"
    )
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    async with httpx.AsyncClient() as client:
        await client.post(url, json={"chat_id": TG_CHAT_ID, "text": text}, timeout=5)


def _save(partner: str, click_id: str, event: str, offer_id: str,
          payout: float, currency: str, status: str, raw: str) -> dict:
    rec_id = _make_id(partner, click_id, event)
    with Session(engine) as db:
        existing = db.get(Conversion, rec_id)
        if existing:
            return {"ok": True, "duplicate": True, "id": rec_id}
        conv = Conversion(
            id=rec_id, partner=partner, click_id=click_id,
            event=event, offer_id=offer_id, payout=payout,
            currency=currency, status=status, raw_params=raw,
        )
        db.add(conv)
        db.commit()
    return {"ok": True, "duplicate": False, "id": rec_id}


# в”Ђв”Ђв”Ђ GameHub (Affise) вЂ” РѕРґРёРЅ РіР»РѕР±Р°Р»СЊРЅРёР№ РїРѕСЃС‚Р±РµРє РЅР° РІСЃС– РѕС„РµСЂРё в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ
# URL: https://YOUR_DOMAIN/postback/gamehub/SECRET
# РџР°СЂР°РјРµС‚СЂРё Affise: click_id={clickid}, offer_id={offer_id},
#   status={status}, payout={payout}, goal={goal}, sub1={sub1}
@app.get("/postback/gamehub/{secret}")
async def postback_gamehub(
    secret: str,
    click_id: str = Query(default=""),
    offer_id: str = Query(default=""),
    status:   str = Query(default="approved"),
    payout:   float = Query(default=0.0),
    currency: str = Query(default="USD"),
    goal:     str = Query(default=""),
    sub1:     str = Query(default=""),
    request: Request = None,
):
    if secret != SECRETS["gamehub"]:
        raise HTTPException(status_code=403, detail="forbidden")

    raw = str(request.query_params)
    result = _save("gamehub", click_id or sub1, goal or status,
                   offer_id, payout, currency, status, raw)

    if not result["duplicate"]:
        await _notify("GameHub", goal or status, click_id or sub1, payout, currency)

    return JSONResponse(result)


# в”Ђв”Ђв”Ђ First Casino Partners в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ
# URL: https://YOUR_DOMAIN/postback/first_casino/SECRET?event=registration&...
# РњР°РєСЂРѕСЃРё РїР°СЂС‚РЅРµСЂРєРё: {{subid}}, {{subid2}}, {{clickid}}, {{income}}, {{refcode}}
# event = registration | login | deposit | first_deposit | qualification
@app.get("/postback/first_casino/{secret}")
async def postback_first_casino(
    secret: str,
    event:    str = Query(default=""),
    click_id: str = Query(default=""),    # {{subid}} вЂ” С‚РІС–Р№ click_id Р· Р±РѕС‚Р°
    clickid:  str = Query(default=""),    # {{clickid}} вЂ” РїР»Р°С‚С„РѕСЂРјРµРЅРёР№ ID
    income:   float = Query(default=0.0), # {{income}}
    refcode:  str = Query(default=""),    # {{refcode}}
    subid2:   str = Query(default=""),    # {{subid2}}
    request: Request = None,
):
    if secret != SECRETS["first_casino"]:
        raise HTTPException(status_code=403, detail="forbidden")

    cid = click_id or clickid
    raw = str(request.query_params)
    result = _save("first_casino", cid, event, "first_casino",
                   income, "USD", event, raw)

    if not result["duplicate"]:
        await _notify("First Casino", event, cid, income, "USD")

    return JSONResponse(result)


@app.get("/health")
def health():
    return {"status": "ok", "time": datetime.utcnow().isoformat()}


@app.get("/conversions")
def list_conversions(partner: str = Query(default=None), limit: int = Query(default=50)):
    with Session(engine) as db:
        q = db.query(Conversion)
        if partner:
            q = q.filter(Conversion.partner == partner)
        rows = q.order_by(Conversion.created_at.desc()).limit(limit).all()
        return [
            {
                "id": r.id, "partner": r.partner, "click_id": r.click_id,
                "event": r.event, "offer_id": r.offer_id,
                "payout": r.payout, "currency": r.currency,
                "status": r.status, "created_at": str(r.created_at),
            }
            for r in rows
        ]
