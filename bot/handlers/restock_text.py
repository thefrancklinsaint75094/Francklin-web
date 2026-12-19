"""/ravi (ravitailleurs et admins) : rechargements saisis en texte, au même format que /ventes.

« /ravi 1 » + les blocs dans le même message → aperçu ; « /ravi 1 » seul → exemple, puis le bot attend
le texte (15 min). « /ravi jeudi » (ou « /ravi 1 jeudi », « /ravi hier ») : rechargement saisi en retard, écrit dans
l'onglet de cette nuit-là (comme « /ventes jeudi ») ; la nuit est gardée en base pour /synchro. ✅ : mêmes effets qu'un /recharge par boutons (ligne en base, livreur et dispatch
prévenus, tableau Rechargement rempli, stock et caisse comptés en attendant la feuille)."""
from __future__ import annotations

from datetime import timedelta

from telegram import Update

from bot import config, db, keyboards, messaging, texts
from bot.handlers import common
from bot.handlers.restock import ROLES
from bot.services import restock_text, sheets, stock
from bot.timeutil import now_utc


def _night_and_name(words: list[str], ravitailleurs: list[dict]) -> tuple[str | None, object, str, str]:
    """Arguments de /ravi → (nuit iso ou None, (nom, compte) du ravitailleur ou None, texte non compris, début du
    rechargement écrit sur la ligne de la commande). « 1 », « jeudi », « 1 jeudi », « jeudi 1 », « Ravitailleur 1
    hier », « jeudi Livreur A box 1 12 DIV ». Un nom de ravitailleur qui ressemble à un jour (« Sam ») reste un
    ravitailleur."""
    from bot.handlers.sales import _current_night
    from bot.services.sales import target_night

    known = list(config.get().ravitailleur_names)

    def ravi_of(tokens: list[str]):
        found = restock_text.resolve_ravitailleur(" ".join(tokens), known, ravitailleurs) if tokens else (None, None)
        return found if found[0] else None

    arg = " ".join(words)
    if ravi_of(words):
        return None, ravi_of(words), "", ""
    day = next(((i, n) for i, w in enumerate(words[:3])
                if not ravi_of([w]) and (n := target_night(w, _current_night())) is not None), None)
    if day:
        i, night = day
        before, after = words[:i], words[i + 1:]
        if before:
            who = ravi_of(before)
            return (night.isoformat(), who, "", " ".join(after)) if who else (night.isoformat(), None, " ".join(before), "")
        for k in (2, 1):                                   # « jeudi 1 », « jeudi ravi 1 »
            if len(after) >= k and ravi_of(after[:k]):
                return night.isoformat(), ravi_of(after[:k]), "", " ".join(after[k:])
        return night.isoformat(), None, "", " ".join(after)
    for k in (2, 1):                                       # « 1 Livreur A box 1 12 DIV »
        if len(words) > k and ravi_of(words[:k]):
            return None, ravi_of(words[:k]), "", " ".join(words[k:])
    if len(words) == 1:
        return None, None, arg, ""
    return None, None, "", arg                             # « Livreur A box 1 12 DIV » : le rechargement


def _tab(payload: dict) -> str | None:
    """« Jeudi — nuit du 10 au 11 décembre » pour un rechargement en retard, sinon None (la nuit en cours)."""
    from datetime import date

    from bot.handlers.sales import _current_night, _tab_label

    night = payload.get("night")
    if not night or date.fromisoformat(night) == _current_night():
        return None
    return _tab_label(date.fromisoformat(night))

STATE_INPUT = "ravi_input"
STATE_CONFIRM = "ravi_confirm"
STATE_FIX = "ravi_fix"            # ravitailleur, livreur ou box oublié : demandé par boutons
STATE_MINUTES = 15


def _allowed(user: dict | None) -> bool:
    return bool(user) and user["status"] == "active" and user["role"] in ROLES


async def _save(user: dict, state: str, payload: dict) -> None:
    await db.set_state(user["id"], state, payload, now_utc() + timedelta(minutes=STATE_MINUTES))


async def ravi(update: Update, context) -> None:
    user = await common.actor(update)
    if not await common.require(update, user):
        return
    if not _allowed(user):
        await messaging.reply(update, texts.NOT_FOR_YOU)
        return
    first, _, body = (update.message.text or "").partition("\n")
    words = first.split()[1:]
    ravitailleurs = await db.list_users(role="ravitailleur", status="active")
    night, who, unknown, head = _night_and_name(words, ravitailleurs)
    extra = {"night": night} if night else {}
    if unknown:
        await messaging.reply(update, texts.ravi_unknown(unknown))
        return
    if head:                                           # le rechargement commence sur la ligne de la commande
        body = f"{head}\n{body}"
    if who:
        name, ravi_user = who
    elif user["role"] == "ravitailleur":
        name, ravi_user = user["display_name"], user
    else:
        # Ravitailleur oublié : on le demande (le texte éventuel est gardé).
        choices = await _ravitailleurs(ravitailleurs)
        if not choices:
            await messaging.reply(update, texts.RAVI_WHO)
            return
        sent = await messaging.reply(update, texts.RAVI_ASK_WHO, keyboards.ravi_choices("r", None, choices))
        await _save(user, STATE_FIX, {"ask": "r", "text": body if body.strip() else None,
                                      "msg": sent.message_id if sent else None, **extra})
        return
    payload = {"ravi": name, "ravi_id": ravi_user["id"] if ravi_user else None, **extra}
    if body.strip():
        await _process(update, user, payload, body, skip_first=False)
        return
    await _save(user, STATE_INPUT, payload)
    await messaging.reply(update, texts.ravi_help(name, _tab(payload)))


async def on_message(update: Update, context, user: dict, payload: dict) -> None:
    await _process(update, user, payload, update.message.text or "", skip_first=False)


async def prepare(text: str, skip_first: bool = False) -> tuple[list[str], list[dict], list[str]]:
    """Texte d'un rechargement → (erreurs, blocs, avertissements). Rien n'est enregistré."""
    lines = list(enumerate(text.splitlines(), 1))[1 if skip_first else 0:]
    livreurs = await db.list_users(role="livreur", status="active")
    cfg = config.get()
    parsed = restock_text.parse(lines, await sheets.load_catalog(), list(cfg.livreur_names), livreurs, cfg.boxes)
    blocks = [{"livreur": b.livreur, "user_id": b.user["id"] if b.user else None, "box": b.box,
               "load": b.load, "unload": b.unload, "cash": b.cash} for b in parsed.blocks]
    return parsed.errors, blocks, parsed.warnings


async def _process(update: Update, user: dict, payload: dict, text: str, skip_first: bool) -> None:
    errors, blocks, warnings = await prepare(text, skip_first)
    base = {"ravi": payload.get("ravi"), "ravi_id": payload.get("ravi_id"),
            **({"night": payload["night"]} if payload.get("night") else {})}
    if errors or not blocks:
        await _save(user, STATE_INPUT, base)
        await messaging.reply(update, texts.ravi_errors(errors) if errors else texts.ravi_help(base["ravi"], _tab(base)))
        return
    await _next(update, None, user, {**base, "blocks": blocks, "warnings": warnings})


async def _ravitailleurs(users: list[dict] | None = None) -> list[str]:
    names = list(config.get().ravitailleur_names)
    users = users if users is not None else await db.list_users(role="ravitailleur", status="active")
    return names + [u["display_name"] for u in users if u.get("display_name") and u["display_name"] not in names]


async def _livreur_names() -> list[str]:
    names = list(config.get().livreur_names)
    if names:
        return names
    return sorted(u["display_name"] for u in await db.list_users(role="livreur", status="active")
                  if u.get("display_name"))


async def _next(update: Update, context, user: dict, payload: dict) -> None:
    """Demande ce qui manque (livreur, puis box, bloc par bloc), sinon montre l'aperçu à confirmer.
    Une question en cours est remplacée dans le même message (context donné), sinon envoyée."""
    need = restock_text.missing(payload["blocks"])
    msg_id = payload.get("msg")
    if need is None:
        text, markup, state = (texts.ravi_preview(payload["ravi"], payload["blocks"], payload.get("warnings"),
                                                  _tab(payload)),
                               keyboards.ravi_confirm(), STATE_CONFIRM)
    else:
        kind, i = need
        block = payload["blocks"][i]
        if kind == "livreur":
            text, choices = texts.ravi_ask_livreur(block), await _livreur_names()
        else:
            text, choices = texts.ravi_ask_box(block), list(config.get().boxes)
        markup, state = keyboards.ravi_choices(kind[0], i, choices), STATE_FIX
        payload = {**payload, "ask": kind[0], "block": i}
    if context is not None and msg_id:
        await messaging.edit(context.bot, update.effective_chat.id, msg_id, text, markup)
    else:
        sent = await messaging.reply(update, text, markup)
        msg_id = sent.message_id if sent else None
    await _save(user, state, {**payload, "msg": msg_id})


@common.callback
async def fix(update: Update, context):
    """rvf:r:<n> ravitailleur · rvf:l:<bloc>:<n> livreur · rvf:b:<bloc>:<n> box · rvf:x annuler."""
    user = await common.actor(update)
    if not _allowed(user):
        return None
    chat_id, msg_id = update.effective_chat.id, update.callback_query.message.message_id
    payload = await common.claim_state(user, STATE_FIX, msg_id)
    if payload is None:
        await messaging.edit_markup(context.bot, chat_id, msg_id, None)
        return texts.RAVI_EXPIRED, True
    parts = (update.callback_query.data or "").split(":")
    if parts[1] == "x":
        await messaging.edit(context.bot, chat_id, msg_id, texts.RAVI_CANCELLED)
        return None
    try:
        if parts[1] == "r":
            choice = (await _ravitailleurs())[int(parts[2])]
        else:
            i, n = int(parts[2]), int(parts[3])
            choice = (await _livreur_names() if parts[1] == "l" else list(config.get().boxes))[n]
    except (IndexError, ValueError):
        await _save(user, STATE_FIX, payload)
        return texts.ALREADY_HANDLED, True
    if parts[1] == "r":
        _, ravi_user = restock_text.resolve_ravitailleur(choice, [choice], await db.list_users(
            role="ravitailleur", status="active"))
        base = {"ravi": choice, "ravi_id": ravi_user["id"] if ravi_user else None,
                **({"night": payload["night"]} if payload.get("night") else {})}
        if payload.get("text"):
            await messaging.edit_markup(context.bot, chat_id, msg_id, None)
            await _process(update, user, base, payload["text"], skip_first=False)
        else:
            await messaging.edit(context.bot, chat_id, msg_id, texts.ravi_help(choice, _tab(base)))
            await _save(user, STATE_INPUT, base)
        return choice
    blocks = payload["blocks"]
    if parts[1] == "l":
        from bot.services.sales import resolve_livreur

        name, lv = resolve_livreur(choice, list(config.get().livreur_names),
                                   await db.list_users(role="livreur", status="active"))
        blocks[i]["livreur"], blocks[i]["user_id"] = name or choice, lv["id"] if lv else None
    else:
        # Comme dans le texte : le box vaut aussi pour les livreurs suivants qui n'en ont pas.
        for b in blocks[i:]:
            if not b.get("box") and (b.get("load") or b.get("unload") or b is blocks[i]):
                b["box"] = choice
    await _next(update, context, user, {**payload, "blocks": blocks})
    return choice


def _rows(block: dict, by_id: str, ravi: str, night: str | None = None) -> list[dict]:
    """Un bloc → rechargements : chargement, reprise, ou cash seul (le cash va sur le premier)."""
    common_fields = {"livreur_id": block["user_id"], "livreur_name": block["livreur"], "by_user_id": by_id,
                     "ravitailleur_name": ravi, **({"night": night} if night else {})}
    rows = []
    for kind in ("load", "unload"):
        if block[kind]:
            rows.append({**common_fields, "kind": kind, "box": block["box"], "items": block[kind], "cash": 0})
    if not rows:
        rows.append({**common_fields, "kind": "cash", "box": None, "items": [], "cash": 0})
    rows[0]["cash"] = float(block["cash"] or 0)
    return rows


@common.callback
async def action(update: Update, context):
    """rv_ok : enregistrer · rv_x : annuler."""
    user = await common.actor(update)
    if not _allowed(user):
        return None
    chat_id = update.effective_chat.id
    msg_id = update.callback_query.message.message_id
    payload = await common.claim_state(user, STATE_CONFIRM, msg_id)
    if payload is None:
        await messaging.edit_markup(context.bot, chat_id, msg_id, None)
        return texts.RAVI_EXPIRED, True
    if update.callback_query.data == "rv_x":
        await messaging.edit(context.bot, chat_id, msg_id, texts.RAVI_CANCELLED)
        return None
    await messaging.edit(context.bot, chat_id, msg_id, await commit(context, user, payload))
    return "Enregistré ✅"


async def commit(context, user: dict, payload: dict) -> str:
    """Enregistre les blocs (rechargements en base, livreurs et dispatch prévenus, tableau rempli)."""
    by_id = payload.get("ravi_id") or user["id"]
    by = {"display_name": payload["ravi"]}
    saved = []
    for block in payload["blocks"]:
        livreur = await db.get_user(block["user_id"]) if block["user_id"] else None
        for fields in _rows(block, by_id, payload["ravi"], payload.get("night")):
            row = await db.create_restock(fields)
            saved.append(row)
            await db.log_event("restock", user_id=user["id"],
                               payload={"restock_id": row["id"], "livreur": block["livreur"], "text": True})
            if livreur:
                await messaging.send(context.bot, livreur, texts.restock_for_livreur(row))
            await messaging.notify_dispatch(
                context.bot, dispatch=user["role"] != "dispatch", skip=[user["id"]],
                text=texts.d_restock(row, by, {"display_name": block["livreur"]}))
            stock.push_restock_later(row)
        for item in block["load"]:                 # goûts chargés : cochés chez le livreur
            await db.add_livreur_variants(block["livreur"], item["p"], item.get("v") or [])
    return texts.ravi_done(payload["ravi"], payload["blocks"], len(saved), _tab(payload))
