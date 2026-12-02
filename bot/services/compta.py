"""Onglet 📊 Compta de l'appli Dispatch (dispatch) : la semaine depuis le dernier reset.

- Chiffre d'affaires : courses livrées + ventes saisies (/ventes), espèces / virement, nuit par nuit, et la part de
  chaque livreur, franchisé et produit (camemberts).
- Coût des produits vendus : quantités vendues × prix d'achat unitaire (COMPTA, onglet STOCK, ligne 3 : action
  `compta_prices` du script). Un produit sans prix d'achat n'est pas compté, et il est signalé.
- Dépenses : charges et paye des livreurs, charges du ravitailleur, invest (achats de stock), et ce qu'il t'a remis.
  Lues dans les tableaux quand le script répond (onglets du jour lignes 46 à 57, COMPTA RAVI), lignes tapées à la
  main comprises, comme le tableau Compta ; sinon d'après ce que le bot a noté.
- Bénéfice net = CA − coût des produits vendus − charges et paye des livreurs − charges du ravitailleur (toutes les
  charges ; l'invest n'est pas déduit : c'est du stock, compté par le coût des produits quand ils sont vendus).
  Reste en caisse = CA − charges − paye − invest (l'argent réellement gagné ou dépensé cette semaine).
- Où est l'argent : cash chez les livreurs, chez le ravitailleur, virements reçus, remis au dispatch.

Tout est lu dans la base, sauf les prix d'achat, le cash des livreurs et le compte du ravitailleur (tableaux) :
si un tableau ne répond pas, le reste s'affiche quand même.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime

from bot import config, db
from bot.services import names as prenoms
from bot.timeutil import night_label, night_start_date, now_utc, parse_ts

log = logging.getLogger(__name__)

TOP = 7                    # parts affichées dans un camembert ; le reste va dans « Autres »
SALES_LABEL = "Récaps de ventes"


def _key(name: str | None) -> str:
    return " ".join(str(name or "").lower().split())


def _money(v) -> float:
    return round(float(v or 0), 2)


def shares(values: dict[str, float], top: int = TOP) -> list[dict]:
    """{nom: montant} → [{name, value}] du plus grand au plus petit, au-delà de `top` regroupés dans « Autres »."""
    items = sorted(((k, round(v, 2)) for k, v in values.items() if v > 0), key=lambda x: (-x[1], x[0]))
    out = [{"name": k, "value": v} for k, v in items[:top]]
    rest = round(sum(v for _, v in items[top:]), 2)
    if rest > 0:
        out.append({"name": "Autres", "value": rest})
    return out


PRICES_SECONDS = 600       # prix d'achat gardés 10 min (ils changent rarement ; le tableau est lent)
_prices: tuple[float, dict[str, float]] | None = None


async def prices() -> dict[str, float] | None:
    """Prix d'achat unitaire de chaque produit (tableau Compta, onglet STOCK), ou None si illisible."""
    import time

    from bot.services import sheets

    global _prices
    if not sheets.enabled():
        return None
    if _prices and _prices[0] > time.monotonic():
        return _prices[1]
    data = await sheets.fetch_action("compta_prices")
    if not data or not data.get("ok") or not isinstance(data.get("prices"), dict):
        return None
    _prices = (time.monotonic() + PRICES_SECONDS, {_key(p): float(v) for p, v in data["prices"].items() if v})
    return _prices[1]


async def week(now: datetime | None = None) -> dict:
    from bot.services import cash, ravi, sheets

    now = now or now_utc()
    since = await ravi._week_start(now)
    end_hour = config.get().night_end_hour
    courses = await db.list_delivered_between(since, now)
    sales = await db.list_sales_between(since, now)
    expenses = await db.list_expenses_between(since, now)
    moves = [m for m in await db.list_ravi_moves() if parse_ts(m["created_at"]) >= since]
    users = await db.get_users([c.get("livreur_id") for c in courses] + [c.get("franchise_id") for c in courses])
    catalog = await sheets.load_catalog()

    pay = {"especes": 0.0, "virement": 0.0}
    nights: dict[date, float] = defaultdict(float)
    by_livreur: dict[str, float] = defaultdict(float)
    by_franchise: dict[str, float] = defaultdict(float)
    by_product: dict[str, float] = defaultdict(float)
    qty: dict[str, int] = defaultdict(int)
    for c in courses:
        price = float(c.get("price") or 0)
        if c.get("payment") in pay:
            pay[c["payment"]] += price
        nights[night_start_date(parse_ts(c["delivered_at"]), end_hour)] += price
        by_livreur[prenoms.label((users.get(c.get("livreur_id")) or {}).get("display_name") or "?")] += price
        by_franchise[(users.get(c.get("franchise_id")) or {}).get("display_name") or "?"] += price
        lines = sheets.product_lines(c.get("products") or "", price, catalog)
        for line in lines:
            name = line["produit"] or "?"
            qty[name] += int(line["qte"] or 0)
            by_product[name] += float(line["prix"]) if line["prix"] not in ("", None) else 0.0
    for s in sales:
        price = float(s.get("price") or 0)
        pay[s["payment"]] = pay.get(s["payment"], 0.0) + price
        night = date.fromisoformat(str(s["night"])[:10]) if s.get("night") else night_start_date(parse_ts(s["created_at"]), end_hour)
        nights[night] += price
        by_livreur[prenoms.label(s["livreur_name"])] += price
        by_franchise[SALES_LABEL] += price
        by_product[s["product"]] += price
        qty[s["product"]] += int(s["qty"])
    ca = _money(pay["especes"] + pay["virement"])

    # Coût des produits vendus : quantités × prix d'achat (tableau Compta).
    unit = await prices()
    goods, unpriced = 0.0, []
    if unit is not None:
        for name, q in qty.items():
            p = unit.get(_key(name))
            if p is None:
                if q:
                    unpriced.append(name)
                continue
            goods += p * q

    # Dépenses : lues dans les tableaux quand le script répond (les lignes tapées à la main y sont), sinon le bot.
    spent = {"charges_livreurs": 0.0, "paye": 0.0, "livreurs_tableau": 0.0, "charges_ravi": 0.0, "invest": 0.0,
             "remis": 0.0}
    for e in expenses:
        spent["paye" if e["kind"] == "paye" else "charges_livreurs"] += float(e["amount"])
    money: dict[str, float | None] = {"livreurs": None, "ravitailleur": None, "virements": _money(pay["virement"]),
                                     "remis": 0.0}
    ca_sheet = None
    try:
        data = await cash.livreurs_now()
        if data.get("ok"):
            rows = data["livreurs"].values()
            money["livreurs"] = _money(sum(max(0.0, float(r.get("cash") or 0)) for r in rows))
            # Charges + paye des onglets du jour (lignes 46 à 57) : ce qui manque au bot a été tapé à la main.
            extra = sum(float(r.get("depenses") or 0) for r in rows) - spent["charges_livreurs"] - spent["paye"]
            if extra >= 0.5:
                spent["livreurs_tableau"] = extra
            ca_sheet = sum(float(r.get("especes") or 0) + float(r.get("virement") or 0) for r in rows)
    except Exception:  # noqa: BLE001
        log.exception("Compta : cash des livreurs illisible")
    ravi_source = "bot"
    try:
        acc = await ravi.accounts(now)
        every = acc.get("all") or {}
        ravi_source = acc.get("source", "bot")
        spent["charges_ravi"] = float(every.get("charge") or 0)
        spent["invest"] = float(every.get("invest") or 0)
        spent["remis"] = float(every.get("perso") or 0)
        if acc["ravis"] or any(every.values()):
            money["ravitailleur"] = every.get("balance")
    except Exception:  # noqa: BLE001
        log.exception("Compta : compte du ravitailleur illisible")
        for m in moves:                                   # repli : ce que le bot a noté
            key = {"charge": "charges_ravi", "invest": "invest", "perso": "remis"}.get(m["kind"])
            if key:
                spent[key] += float(m["amount"])
    spent = {k: _money(v) for k, v in spent.items()}
    money["remis"] = spent["remis"]
    livreurs_cost = spent["charges_livreurs"] + spent["paye"] + spent["livreurs_tableau"]
    costs = livreurs_cost + spent["charges_ravi"]
    # Ventes tapées à la main dans le tableau Dispatch (pas dans le bot) : comptées dans le CA, pas dans le détail.
    ca_extra = _money(ca_sheet - ca) if ca_sheet is not None and ca_sheet - ca >= 0.5 else 0.0
    ca_all = _money(ca + ca_extra)

    return {
        "ok": True, "since": ravi.when(since), "sources": {"ravi": ravi_source, "livreurs": ca_sheet is not None},
        "ca": {"total": ca_all, "bot": ca, "tableau": ca_extra,
               "especes": _money(pay["especes"]), "virement": _money(pay["virement"]),
               "courses": len(courses), "sales": len(sales),
               "nights": [{"label": night_label(d), "day": d.isoformat(), "total": _money(v)} for d, v in sorted(nights.items())],
               "by_livreur": shares(by_livreur), "by_franchise": shares(by_franchise), "by_product": shares(by_product)},
        "goods": _money(goods) if unit is not None else None, "unpriced": sorted(unpriced),
        "spent": {**spent, "livreurs": _money(livreurs_cost), "total": _money(costs)},
        "profit": _money(ca_all - goods - costs) if unit is not None else None,
        "cashflow": _money(ca_all - costs - spent["invest"]),
        "money": money,
    }
