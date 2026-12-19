"""/close : débrief de la journée (admins) — « la journée est finie ».

Ne change rien : courses livrées (espèces / virement), annulations, courses encore ouvertes,
chiffres par livreur et par franchisé, dépenses et rechargements de la nuit ; si Google Sheets
est relié, cash à récupérer et produits sous le seuil. Le dispatch est prévenu quand un
franchisé clôt la journée.

Quelle journée : la nuit en cours ; en journée (entre la fin et le début de nuit), la nuit qui
vient de finir, sauf si des courses ont déjà été livrées depuis la fin de nuit."""
from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import date, timedelta

from telegram import Update

from bot import config, db, keyboards, messaging, texts
from bot.handlers import common
from bot.services import cash, sheets, stock
from bot.timeutil import hhmm, night_bounds, night_label, night_start_date, now_utc, parse_ts, to_paris


async def closing_night() -> date:
    cfg = config.get()
    now = now_utc()
    night = night_start_date(now, cfg.night_end_hour)
    if cfg.night_end_hour <= to_paris(now).hour < cfg.night_start_hour:
        start, end = night_bounds(night, cfg.night_end_hour)
        if not await db.list_delivered_between(start, end):
            night -= timedelta(days=1)
    return night


async def _sheet_extras() -> tuple[list[dict] | None, list[dict] | None]:
    """(cash à récupérer par livreur, produits sous le seuil) ; None si illisible ou non relié."""
    if not sheets.enabled():
        return None, None
    cash_data, boxes = await asyncio.gather(cash.livreurs_now(), stock.boxes_now())
    rows = [r for r in cash_data["livreurs"].values() if abs(r["cash"]) >= 0.01] if cash_data["ok"] else None
    alerts = None
    if boxes["ok"]:
        alerts = [t for t in boxes["totals"] if str(t.get("statut") or "").upper() in ("ALERTE", "RUPTURE")
                  and str(t.get("produit") or "").strip()]
    return rows, alerts


async def build_debrief(night: date) -> str:
    cfg = config.get()
    start, end = night_bounds(night, cfg.night_end_hour)
    delivered = await db.list_delivered_between(start, end)
    cancelled = await db.list_closed_between("cancelled", start, end)
    on_site = await db.list_closed_between("cancelled_on_site", start, end)
    expenses = await db.list_expenses_between(start, end)
    restocks = await db.list_restocks_for_night(night, start, end)
    swipes = [r for r in restocks if r["kind"] == "swipe"]
    restocks = [r for r in restocks if r["kind"] != "swipe"]
    still_open = len(await db.list_courses_by_status("pending")) + len(await db.list_courses_by_status("assigned"))
    users = await db.get_users([c["livreur_id"] for c in delivered] + [c["franchise_id"] for c in delivered]
                               + [e["livreur_id"] for e in expenses])

    def name(uid: str | None) -> str:
        return users.get(uid, {}).get("display_name") or "?"

    per_livreur: dict[str, dict] = defaultdict(lambda: {"n": 0, "total": 0.0, "especes": 0.0, "virement": 0.0,
                                                        "depenses": 0.0, "mode": None})
    per_franchise: dict[str, dict] = defaultdict(lambda: {"n": 0, "total": 0.0})
    pay = {"especes": 0.0, "virement": 0.0, "": 0.0}
    for c in delivered:
        price = float(c["price"])
        mode = c.get("payment") or ""
        pay[mode] = pay.get(mode, 0.0) + price
        lv = per_livreur[name(c.get("livreur_id"))]
        lv["mode"] = users.get(c.get("livreur_id"), {}).get("transport_mode")
        lv["n"] += 1
        lv["total"] += price
        if mode in ("especes", "virement"):
            lv[mode] += price
        fr = per_franchise[name(c["franchise_id"])]
        fr["n"] += 1
        fr["total"] += price
    for e in expenses:
        per_livreur[users.get(e.get("livreur_id"), {}).get("display_name") or e.get("livreur_name") or "?"][
            "depenses"] += float(e["amount"])

    # Déplacements détectés pendant les courses, avec le mode déclaré par le livreur.
    moves = [(c["id"], name(c.get("livreur_id")), c["detected_mode"],
              users.get(c.get("livreur_id"), {}).get("transport_mode"))
             for c in sorted(delivered, key=lambda c: c["id"]) if c.get("detected_mode")]
    cash_rows, alerts = await _sheet_extras()
    return texts.day_debrief(
        night_label(night),
        delivered=len(delivered), total=sum(float(c["price"]) for c in delivered), pay=pay,
        cancelled=len(cancelled), on_site=len(on_site), still_open=still_open,
        livreurs=sorted(per_livreur.items(), key=lambda kv: (-kv[1]["total"], kv[0])),
        franchises=sorted(per_franchise.items(), key=lambda kv: (-kv[1]["total"], kv[0])),
        charges=sum(float(e["amount"]) for e in expenses if e["kind"] == "charges"),
        payes=sum(float(e["amount"]) for e in expenses if e["kind"] == "paye"),
        restocks=len(restocks), recovered=sum(float(r.get("cash") or 0) for r in restocks),
        cash_rows=cash_rows, alerts=alerts, sheets_on=sheets.enabled(), moves=moves, swipes=len(swipes),
    )


async def close(update: Update, context) -> None:
    """/close : débrief de la journée (admins). /close Livreur A (ou son prénom) : fin de service de ce
    livreur. Un livreur qui écrit /close termine son propre service."""
    user = await common.actor(update)
    if not await common.require(update, user):
        return
    arg = " ".join((update.message.text or "").split()[1:])
    if user["role"] == "livreur" and user["status"] == "active":
        await close_livreur(update, context, user, user["display_name"], user)
        return
    if not common.is_admin(user):
        await messaging.reply(update, texts.NOT_FOR_YOU)
        return
    if arg:
        from bot.services.sales import resolve_livreur

        livreurs = await db.list_users(role="livreur", status="active")
        name, account = resolve_livreur(arg, list(config.get().livreur_names), livreurs)
        if name is None:
            await messaging.reply(update, texts.close_livreur_unknown(arg))
            return
        await close_livreur(update, context, user, name, account)
        return
    night = await closing_night()
    text = await build_debrief(night)
    await messaging.reply(update, text)
    await db.log_event("day_closed", user_id=user["id"], payload={"night": night.isoformat()})
    await messaging.notify_dispatch(
        context.bot, dispatch=user["role"] != "dispatch", skip=[user["id"]],
        text=f"{text}\n\n(par {texts.esc(user['display_name'])})")


async def close_livreur(update: Update, context, actor: dict, name: str, livreur: dict | None) -> None:
    """Fin de service d'un livreur : il passe hors service, et chacun reçoit le récap de sa nuit —
    courses livrées, course encore en cours, dépenses, stock encore sur lui, cash à récupérer."""
    night = await closing_night()
    start, end = night_bounds(night, config.get().night_end_hour)
    uid = livreur["id"] if livreur else None
    delivered = sorted((c for c in await db.list_delivered_between(start, end) if uid and c.get("livreur_id") == uid),
                       key=lambda c: c.get("delivered_at") or "")
    still = [c for c in await db.list_assigned_for_livreur(uid)] if uid else []
    expenses = [e for e in await db.list_expenses_between(start, end)
                if (uid and e.get("livreur_id") == uid)
                or (not e.get("livreur_id") and stock._key(e.get("livreur_name") or "") == stock._key(name))]
    franchises = await db.get_users(c["franchise_id"] for c in delivered)
    rows = [(hhmm(parse_ts(c["delivered_at"])), c, franchises.get(c["franchise_id"], {}).get("display_name") or "?")
            for c in delivered]
    stock_left = cash_row = None
    if sheets.enabled():
        stocks, money = await asyncio.gather(stock.livreurs_now(), cash.livreurs_now())
        key = stock._key(name)
        if stocks["ok"]:
            stock_left = next((v for k, v in stocks["livreurs"].items() if stock._key(k) == key), {})
        if money["ok"]:
            cash_row = next((r for r in money["livreurs"].values() if stock._key(r["nom"]) == key), None)
    text = texts.livreur_close(name, night_label(night), rows, still,
                               sum(float(e["amount"]) for e in expenses), stock_left, cash_row, sheets.enabled())
    if livreur:
        await db.update_user(livreur["id"], {"on_duty": False, "soon_free": False, "duty_forced": False})
        await db.log_event("livreur_closed", user_id=livreur["id"],
                           payload={"by": actor["id"], "night": night.isoformat(), "delivered": len(delivered)})
    await messaging.reply(update, text, keyboards.livreur_menu() if actor["role"] == "livreur" else None)
    if livreur and livreur["id"] != actor["id"]:
        await messaging.send(context.bot, livreur, text + "\n\n" + texts.CLOSE_FOR_LIVREUR, keyboards.livreur_menu())
    await messaging.notify_dispatch(
        context.bot, dispatch=actor["role"] != "dispatch", skip=[actor["id"]],
        text=f"{text}\n\n(par {texts.esc(actor['display_name'])})")
    if livreur:
        from bot.handlers import declare

        await declare.ask(context.bot, livreur, "end", night)   # ce qu'il lui reste, à confirmer

