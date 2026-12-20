"""/ventes (admins) : un récap de ventes par livreur, vérifié puis ajouté à la feuille Dispatch.

/ventes (ou /vente) seul → exemple, puis le bot attend le récap (15 min). /ventes suivi du récap dans le
même message → directement l'aperçu. « /ventes lundi » (ou « hier ») : les ventes vont dans l'onglet de
cette nuit-là, pour un récap saisi en retard. « ✅ Ajouter au tableau » : ventes en base (table sales, avec
la nuit choisie), une ligne OK par vente dans l'onglet ; stock et caisse du livreur les comptent comme
des courses. Les lignes « charge = 20 » / « paye = 100 » deviennent des dépenses du livreur (table expenses,
zone DÉPENSES LIVREURS de l'onglet)."""
from __future__ import annotations

import re
from datetime import date, timedelta

from telegram import Update

from bot import config, db, keyboards, messaging, texts
from bot.handlers import common
from bot.services import cash, sales, sheets, stock
from bot.timeutil import night_label, night_start_date, now_utc

STATE_INPUT = "sales_input"
STATE_CONFIRM = "sales_confirm"
STATE_MINUTES = 15


async def _save(user: dict, state: str, payload: dict) -> None:
    await db.set_state(user["id"], state, payload, now_utc() + timedelta(minutes=STATE_MINUTES))


async def ventes(update: Update, context) -> None:
    user = await common.actor(update)
    if not await common.require(update, user):
        return
    if not common.is_admin(user):
        await messaging.reply(update, texts.NOT_FOR_YOU)
        return
    first, _, body = (update.message.text or "").partition("\n")
    words = first.split()[1:]
    arg = " ".join(words)
    night = None
    if arg:
        # « /ventes jeudi », ou « /ventes jeudi Livreur A … » (le récap commence sur la même ligne)
        night = sales.target_night(arg, _current_night())
        if night is None:
            night = sales.target_night(words[0], _current_night())
            rest = " ".join(words[1:] if night else words)
            if night is None and len(words) == 1:
                await messaging.reply(update, texts.sales_bad_day(arg))
                return
            body = f"{rest}\n{body}" if rest else body
    payload = {"night": night.isoformat()} if night else {}
    if body.strip():
        await _process(update, user, body, payload)
        return
    await _save(user, STATE_INPUT, payload)
    await messaging.reply(update, texts.sales_help(_tab_label(night)) if night else texts.SALES_HELP)


def _current_night() -> date:
    return night_start_date(now_utc(), config.get().night_end_hour)


def _tab_label(night: date | None) -> str:
    """« Lundi » (nuit en cours) ou « Lundi — nuit du 5 au 6 octobre » (nuit passée)."""
    night = night or _current_night()
    tab = sheets.JOURS[night.weekday()]
    return tab if night == _current_night() else f"{tab} — nuit du {night_label(night)}"


async def on_message(update: Update, context, user: dict, payload: dict | None = None) -> None:
    """Texte d'un admin qui a lancé /ventes : le récap (ou un récap corrigé), pour la nuit choisie ; pendant qu'un
    récap avec des lignes à corriger attend, les lignes corrigées (ajoutées au récap)."""
    await _process(update, user, update.message.text or "", payload or {}, context)


async def prepare(text: str, night: str | None = None, start: str | None = None) -> tuple[list[str], dict | None]:
    """Récap de ventes → (erreurs, {blocks, tab, night[, errs, todo, start]}) ; rien n'est enregistré.
    Des lignes fausses à côté de bonnes : les bonnes sont prêtes (ready), les fausses dans errs et todo (à
    réécrire, sous le nom de leur livreur) ; start : leur livreur s'il n'y en a qu'un. Erreurs sans récap :
    rien de bon, ou erreur sur tout le récap (trop de lignes) ; ([], None) : texte vide de ventes et de dépenses."""
    livreurs = await db.list_users(role="livreur", status="active")
    parsed = sales.parse(text, await sheets.load_catalog(), list(config.get().livreur_names), livreurs, start)
    if parsed.errors and (parsed.fatal or not (parsed.count or parsed.expense_count)):
        return parsed.errors, None
    if not parsed.count and not parsed.expense_count:
        return [], None
    day = date.fromisoformat(night) if night else _current_night()
    blocks = [{"livreur": b.livreur, "user_id": b.user["id"] if b.user else None, "lines": b.lines,
               "expenses": b.expenses}
              for b in parsed.blocks]
    ready = {"blocks": blocks, "tab": _tab_label(day), "night": day.isoformat()}
    if parsed.errors:
        why: dict[int, list[str]] = {}
        for e in parsed.errors:
            m = re.match(r"^ligne (\d+) : ", e)
            if m:
                why.setdefault(int(m.group(1)), []).append(e)
        ready.update({"errs": parsed.errors, "todo": parsed.todo(), "start": parsed.start(),
                      "fix": [{"n": n, "livreur": livreur, "text": raw, "why": why.get(n, [])}
                              for n, livreur, raw in sorted(parsed.bad)]})
    return [], ready


def night_in_text(text: str) -> str | None:
    """« /ventes samedi » collé en tête du récap (dans l'appli) → la nuit de samedi (iso), sinon None."""
    first = (text or "").strip().split("\n", 1)[0].split()
    if len(first) >= 2 and first[0].lower().startswith("/vente"):
        night = sales.target_night(first[1], _current_night())
        return night.isoformat() if night else None
    return None


def fix_of(error: str) -> dict:
    """Ce que l'appli peut proposer pour réparer une ligne d'un geste (au lieu de la retaper) : choisir le produit,
    le prix, le livreur, ou modifier / supprimer la ligne."""
    for kind, pattern in (("product", r"produit inconnu « (?P<token>.+) »$"),
                          ("price", r"prix (?P<value>[\d.,]+) € — "),
                          ("livreur", r"livreur inconnu « (?P<token>.+) »$"),
                          ("need_livreur", r"écris d'abord le nom du livreur"),
                          ("address", r"adresse « .+ » sans vente")):
        m = re.search(pattern, error)
        if m:
            out = {"kind": kind, **{k: v for k, v in m.groupdict().items() if v is not None}}
            if "value" in out:
                out["value"] = float(out["value"].replace(",", "."))
            return out
    return {"kind": "format"}


async def check(text: str) -> dict:
    """Vérification pendant la frappe (appli) : l'état de chaque ligne — « livreur », « ok », « bad » (avec les
    raisons en clair) ou « blank » — et le total de ce qui est bon. Rien n'est enregistré."""
    livreurs = await db.list_users(role="livreur", status="active")
    parsed = sales.parse(text, await sheets.load_catalog(), list(config.get().livreur_names), livreurs)
    why: dict[int, list[str]] = {}
    fixes: dict[int, list[dict]] = {}
    for e in parsed.errors:
        m = re.match(r"^ligne (\d+) : ", e)
        if m:
            why.setdefault(int(m.group(1)), []).append(texts.sales_reason(e))
            fixes.setdefault(int(m.group(1)), []).append(fix_of(e))
    bad = {n for n, _, _ in parsed.bad}
    heads = {sales._key(b.livreur) for b in parsed.blocks}
    lines = []
    for n, raw in enumerate((text or "").splitlines(), 1):
        t = raw.strip()
        state = ("blank" if not t else "bad" if n in bad else
                 "livreur" if sales._key(t) in heads or sales._key(t.rstrip(":")) in heads else "ok")
        lines.append({"n": n, "text": t, "state": state, "why": why.get(n, []), "fix": fixes.get(n, [])})
    good = [line for b in parsed.blocks for line in b.lines]
    return {"ok": True, "lines": lines, "count": len(good), "total": round(sum(float(x["x"]) for x in good), 2),
            "expenses": sum(len(b.expenses) for b in parsed.blocks), "fatal": parsed.fatal}


def merge(blocks: list[dict], more: list[dict]) -> list[dict]:
    """Lignes corrigées ajoutées au récap qui attend, livreur par livreur."""
    out = [{**b, "lines": list(b["lines"]), "expenses": list(b.get("expenses") or [])} for b in blocks]
    for b in more:
        same = next((x for x in out if x["livreur"] == b["livreur"]), None)
        if same:
            same["lines"] += b["lines"]
            same["expenses"] += b.get("expenses") or []
        else:
            out.append(b)
    return out


def preview(ready: dict) -> str:
    return texts.sales_preview(ready["blocks"], ready["tab"], partial=bool(ready.get("todo")))


async def _process(update: Update, user: dict, text: str, payload: dict, context=None) -> None:
    keep = {"night": payload["night"]} if payload.get("night") else {}
    if (payload.get("todo") or payload.get("add")) and payload.get("blocks"):
        # Un récap attend : ce texte, ce sont les lignes corrigées, ou la charge / paye ajoutée (➕).
        errors, more = await prepare(text, keep.get("night"), payload.get("start"))
        if more is None:
            if payload.get("add") and not payload.get("todo"):   # ➕ : seulement une charge ou une paye attendue
                await messaging.reply(update, texts.SALES_ADD_EMPTY)
            else:
                await messaging.reply(update, texts.sales_fix_errors(errors) if errors else texts.SALES_FIX_EMPTY)
            return
        ready = {**more, "blocks": merge(payload["blocks"], more["blocks"])}
        if payload.get("add") and payload.get("todo") and not more.get("todo"):
            # Charge / paye ajoutée alors que des lignes restaient à corriger : elles restent à corriger.
            ready.update({k: payload[k] for k in ("todo", "fix", "errs") if k in payload})
        if context and payload.get("msg"):
            await messaging.edit_markup(context.bot, update.effective_chat.id, payload["msg"], None)
    else:
        errors, ready = await prepare(text, keep.get("night"), payload.get("start"))
        if errors or ready is None:
            await _save(user, STATE_INPUT, {**keep, **({"start": payload["start"]} if payload.get("start") else {})})
            await messaging.reply(update, texts.sales_errors(errors) if errors else texts.SALES_EMPTY)
            return
    sent = await messaging.reply(update, preview(ready), keyboards.sales_confirm(partial=bool(ready.get("todo"))))
    if ready.get("todo"):                                # 2e message : les lignes à corriger, et le bloc à copier
        await messaging.reply(update, texts.sales_fix(ready["fix"], ready["todo"]))
    await _save(user, STATE_CONFIRM, {**ready, "msg": sent.message_id if sent else None})


@common.callback
async def action(update: Update, context):
    """sl_ok : ajouter au tableau · sl_x : annuler."""
    user = await common.actor(update)
    if not common.is_admin(user):
        return None
    chat_id = update.effective_chat.id
    msg_id = update.callback_query.message.message_id
    payload = await common.claim_state(user, STATE_CONFIRM, msg_id)
    if payload is None:
        await messaging.edit_markup(context.bot, chat_id, msg_id, None)
        return texts.SALES_EXPIRED, True
    if update.callback_query.data == "sl_x":
        await messaging.edit(context.bot, chat_id, msg_id, texts.SALES_CANCELLED)
        return None
    text, ok = await commit(context, user, payload)
    if payload.get("todo"):                              # les lignes fausses : à renvoyer corrigées
        text += texts.SALES_FIX_LEFT
        await _save(user, STATE_INPUT, {**({"night": payload["night"]} if payload.get("night") else {}),
                                        **({"start": payload["start"]} if payload.get("start") else {})})
    await messaging.edit(context.bot, chat_id, msg_id, text)
    return "Ajouté ✅" if ok else None


@common.callback
async def add_expense(update: Update, context):
    """➕ Charge / paye sur un aperçu : le livreur (au choix s'il y en a plusieurs), puis le bot attend le texte
    (« charge 20 essence », « paye 100 »), ajouté au même récap. Le récap reste en attente."""
    user = await common.actor(update)
    if not common.is_admin(user):
        return None
    current, payload = common.active_state(await db.get_user(user["id"]) or user)
    if current != STATE_CONFIRM or not payload.get("blocks"):
        await messaging.edit_markup(context.bot, update.effective_chat.id, update.callback_query.message.message_id, None)
        return texts.SALES_EXPIRED, True
    blocks = payload["blocks"]
    data = update.callback_query.data
    if data == "sl_add" and len(blocks) > 1:
        await messaging.send(context.bot, user, texts.SALES_ADD_WHO,
                             keyboards.sales_add_who([b["livreur"] for b in blocks]))
        return None
    index = int(data.split(":")[1]) if ":" in data else 0
    if index >= len(blocks):
        return texts.SALES_EXPIRED, True
    name = blocks[index]["livreur"]
    await _save(user, STATE_CONFIRM, {**payload, "add": True, "start": name})
    if data != "sl_add":                                 # message du choix du livreur : remplacé par la consigne
        await messaging.edit(context.bot, update.effective_chat.id, update.callback_query.message.message_id,
                             texts.sales_add_prompt(name))
    else:
        await messaging.send(context.bot, user, texts.sales_add_prompt(name))
    return None


async def commit(context, user: dict, payload: dict) -> tuple[str, bool]:
    """Ventes et dépenses enregistrées, envoyées au tableau ; (texte du résultat, tableau bien rempli)."""
    sale_fields = [
        {"livreur_name": b["livreur"], "livreur_id": b["user_id"], "by_user_id": user["id"], "night": payload.get("night"),
         "payment": line["pay"], "product": line["p"], "qty": line["q"], "price": line["x"], "address": line.get("a")}
        for b in payload["blocks"] for line in b["lines"]
    ]
    rows = await db.create_sales(sale_fields) if sale_fields else []
    spent = [await db.create_expense({"livreur_id": b["user_id"], "livreur_name": b["livreur"], "by_user_id": user["id"],
                                      "night": payload.get("night"), "kind": e["k"], "amount": e["x"],
                                      "motif": e.get("m") or None})
             for b in payload["blocks"] for e in b.get("expenses", [])]
    await db.log_event("sales_entered", user_id=user["id"],
                       payload={"sales": [r["id"] for r in rows], "expenses": [e["id"] for e in spent]})
    # Comptées par le bot (stock, espèces) tant que la feuille ne les a pas.
    for r in rows:
        if r.get("livreur_id"):
            token = f"sale:{r['id']}"
            stock.add_inflight(r["livreur_id"], token, {r["product"]: -int(r["qty"])})
            cash.track(r["livreur_id"], token, float(r["price"]) if r["payment"] == "especes" else 0.0)
    for e in spent:
        cash.track(e.get("livreur_id"), f"expense:{e['id']}", -float(e["amount"]))
    added, error = 0, None
    if sheets.enabled():
        try:
            added = await sheets.send_rows([sheets.sale_row(r) for r in rows] + [sheets.expense_row(e, {}) for e in spent])
            for r in rows:
                if r.get("livreur_id"):
                    stock.remove_inflight(r["livreur_id"], f"sale:{r['id']}")
                    cash.done(r["livreur_id"], f"sale:{r['id']}")
            for e in spent:
                cash.done(e.get("livreur_id"), f"expense:{e['id']}")
        except RuntimeError as exc:
            error = str(exc)
    else:
        error = texts.SHEETS_DISABLED
    text = texts.sales_done(len(rows), payload["tab"], added, error, len(spent))
    await messaging.notify_dispatch(
        context.bot, dispatch=user["role"] != "dispatch", skip=[user["id"]],
        text=f"{texts.sales_preview(payload['blocks'], payload['tab'], done=True)}"
             f"\n\n(par {texts.esc(user['display_name'])})")
    return text, not error
