"""Envoi des courses livrées vers Google Sheets (facultatif).

Le bot poste les courses à un petit script Google Apps Script
(integrations/google_sheets/Code.gs), protégé par un secret partagé. Le script
écrit chaque course dans l'onglet du jour de la nuit (Lundi … Dimanche), sur la
première ligne de commande vide, avec le statut « OK ». Il ignore une course déjà
présente : renvoyer une course est sans danger.

Sans GOOGLE_SHEETS_WEBHOOK_URL, rien n'est envoyé. Un échec n'interrompt
jamais le bot : il est journalisé, le dispatch est prévenu, et l'écriture est
réessayée toute seule (retry_failed) ; /synchro permet aussi de renvoyer la nuit.
"""
from __future__ import annotations

import asyncio
import html
import logging
import os
import re
from datetime import date, timedelta

import httpx

from bot import config, db
from bot.timeutil import night_start_date, now_utc, parse_ts, to_paris

log = logging.getLogger(__name__)

TIMEOUT = 20.0
RETRY_DELAY = 2.0
JOURS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
STATUT_LIVRE = "OK"
PAYMENT_SHEET = {"especes": "Espèces", "virement": "Virement"}   # valeurs de la liste « Paiement » de la feuille
_tasks: set[asyncio.Task] = set()

LINE_PRICE_RE = re.compile(r"\s*\((\d+(?:[.,]\d+)?)\s*€\)\s*$")
LEADING_QTY_RE = re.compile(r"^\s*(\d{1,3})\s*[x×*]?\s+(?=\S)", re.I)
TRAILING_QTY_RE = re.compile(r"\s+[x×*]\s*(\d{1,3})\s*$", re.I)
SPLIT_RE = re.compile(r"\s*(?:\+|;|\n|,(?!\d))\s*")  # « 1,5L » reste entier


def webhook() -> tuple[str | None, str | None]:
    return os.environ.get("GOOGLE_SHEETS_WEBHOOK_URL") or None, os.environ.get("GOOGLE_SHEETS_SECRET") or None


def enabled() -> bool:
    url, secret = webhook()
    return bool(url and secret)


def day_tab(delivered_at) -> str:
    """Onglet de la nuit : une course livrée à 2h dans la nuit de lundi à mardi va dans « Lundi »."""
    night = night_start_date(parse_ts(delivered_at), config.get().night_end_hour)
    return JOURS[night.weekday()]


def product_lines(products: str, total: float, catalog=None) -> list[dict]:
    """« 2 DIV (60 €) + 1 KT (5 €) » → [{produit: DIV, qte: 2, prix: 60}, {produit: KT, qte: 1, prix: 5}].

    Sans prix par ligne, le total de la course va sur la première ligne : le total
    de la feuille reste juste. Sans quantité écrite, la quantité est 1."""
    lines = []
    for part in SPLIT_RE.split(products or ""):
        if not part.strip():
            continue
        price = None
        m = LINE_PRICE_RE.search(part)
        if m:
            price = float(m.group(1).replace(",", "."))
            part = part[:m.start()]
        qty = 1
        m = LEADING_QTY_RE.match(part)
        if m:
            qty, part = int(m.group(1)), part[m.end():]
        else:
            m = TRAILING_QTY_RE.search(part)
            if m:
                qty, part = int(m.group(1)), part[:m.start()]
        name = " ".join(part.split())
        if catalog:
            match = catalog.match(name)
            if match.product:
                name = match.product["name"]
        lines.append({"produit": name, "qte": qty, "prix": price})
    if not lines:
        lines = [{"produit": "", "qte": "", "prix": None}]
    prices = [line["prix"] for line in lines]
    if None in prices or round(sum(prices), 2) != round(total, 2):
        for i, line in enumerate(lines):
            line["prix"] = total if i == 0 else ""
    return lines


class UnknownProduct(RuntimeError):
    """Dernier filet : une course dont un produit n'est pas reconnu par le catalogue n'est jamais écrite."""


def row(course: dict, users: dict[str, dict], catalog=None) -> dict:
    if catalog:
        from bot.services import catalog as catalog_mod

        bad = catalog_mod.product_problems(course.get("products") or "", catalog)
        if bad:
            raise UnknownProduct("produit non reconnu : " + " · ".join(bad))
    at = to_paris(parse_ts(course["delivered_at"]))
    franchise = users.get(course["franchise_id"], {})
    livreur = users.get(course.get("livreur_id"), {})
    total = round(float(course["price"]), 2)
    return {
        "numero": course["id"],
        "onglet": day_tab(course["delivered_at"]),
        "date": at.strftime("%Y-%m-%d"),
        "heure": at.strftime("%H:%M"),
        "vendeur": franchise.get("display_name", ""),
        "vendeur_nom": franchise.get("real_name") or "",
        "livreur": livreur.get("display_name", ""),
        "livreur_nom": livreur.get("real_name") or "",
        "statut": STATUT_LIVRE,
        "paiement": PAYMENT_SHEET.get(course.get("payment") or "", ""),
        "adresse": course["address"],
        "lignes": product_lines(course["products"], total, catalog),
        "prix": total,
    }


def restock_row(restock: dict, users: dict[str, dict]) -> dict:
    """Rechargement pour le tableau Rechargement : quantités signées
    (+ chargé au livreur, − repris), cash récupéré, box, ravitailleur (swipe : le livreur qui reçoit)."""
    from bot.services import restock as rs

    at = to_paris(parse_ts(restock["created_at"]))
    livreur = users.get(restock["livreur_id"], {})
    by = users.get(restock["by_user_id"], {})
    if restock["kind"] == "swipe":
        # Une ligne : le livreur de gauche donne, celui de la colonne T (à la place du ravitailleur) reçoit.
        ravi, ravi_nom = restock.get("to_livreur_name") or "", ""
    elif restock.get("ravitailleur_name"):
        ravi, ravi_nom = restock["ravitailleur_name"], ""
    else:
        ravi, ravi_nom = by.get("display_name", ""), by.get("real_name") or ""
    return {
        "type": "recharge",
        "numero": restock["id"],
        "onglet": JOURS[date.fromisoformat(str(restock["night"])[:10]).weekday()] if restock.get("night")
        else day_tab(restock["created_at"]),
        "heure": at.strftime("%H:%M"),
        "livreur": livreur.get("display_name") or restock.get("livreur_name") or "",
        "livreur_nom": livreur.get("real_name") or "",
        "box": restock.get("box") or "",
        "cash": round(float(restock.get("cash") or 0), 2),
        "produits": rs.signed_quantities(restock.get("items") or [], restock["kind"]),
        "ravitailleur": ravi,
        "ravitailleur_nom": ravi_nom,
    }


async def push_restock(restock: dict) -> bool:
    """Ajoute un rechargement au tableau Rechargement. True s'il y est. Ne lève jamais d'exception."""
    if not enabled():
        return False
    try:
        users = await db.get_users([restock["livreur_id"], restock["by_user_id"]])
        await send_rows([restock_row(restock, users)])
        return True
    except Exception as exc:  # noqa: BLE001 — la feuille ne doit jamais bloquer le rechargement
        log.warning("Rechargement R#%s non envoyé à Google Sheets : %s", restock.get("id"), exc)
        try:
            await db.log_event("sheet_error", payload={"restock_id": restock.get("id"), "error": str(exc)[:300]})
        except Exception:  # noqa: BLE001
            pass
        return False


def push_restock_later(restock: dict) -> None:
    if not enabled():
        return
    task = asyncio.get_running_loop().create_task(push_restock(dict(restock)))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def sale_row(sale: dict) -> dict:
    """Vente saisie par /ventes : une ligne OK de la feuille Dispatch (une vente = une ligne)."""
    price = round(float(sale["price"]), 2)
    return {
        "numero": f"V{sale['id']}",
        "onglet": JOURS[date.fromisoformat(str(sale["night"])[:10]).weekday()] if sale.get("night")
                  else day_tab(sale["created_at"]),
        "vendeur": "",
        "livreur": sale["livreur_name"],
        "livreur_nom": "",
        "statut": STATUT_LIVRE,
        "paiement": PAYMENT_SHEET.get(sale["payment"], ""),
        "adresse": sale.get("address") or "Récap ventes",
        "lignes": [{"produit": sale["product"], "qte": int(sale["qty"]), "prix": price}],
        "prix": price,
    }


def expense_row(expense: dict, users: dict[str, dict]) -> dict:
    """Dépense d'un livreur pour la zone DÉPENSES LIVREURS de l'onglet de la nuit (feuille Dispatch)."""
    from bot.services import cash

    livreur = users.get(expense.get("livreur_id"), {})
    return {
        "type": "depense",
        "numero": expense["id"],
        "onglet": JOURS[date.fromisoformat(str(expense["night"])[:10]).weekday()] if expense.get("night")
                  else day_tab(expense["created_at"]),
        "heure": to_paris(parse_ts(expense["created_at"])).strftime("%H:%M"),
        "livreur": livreur.get("display_name") or expense.get("livreur_name") or "",
        "livreur_nom": livreur.get("real_name") or "",
        "depense": cash.KIND_SHEET.get(expense["kind"], ""),
        "montant": round(float(expense["amount"]), 2),
        "motif": expense.get("motif") or "",
    }


async def push_expense(expense: dict) -> bool:
    """Ajoute une dépense à la feuille Dispatch. True si elle y est. Ne lève jamais d'exception."""
    if not enabled():
        return False
    try:
        users = await db.get_users([expense["livreur_id"]])
        await send_rows([expense_row(expense, users)])
        return True
    except Exception as exc:  # noqa: BLE001 — la feuille ne doit jamais bloquer la dépense
        log.warning("Dépense D#%s non envoyée à Google Sheets : %s", expense.get("id"), exc)
        try:
            await db.log_event("sheet_error", payload={"expense_id": expense.get("id"), "error": str(exc)[:300]})
        except Exception:  # noqa: BLE001
            pass
        return False


async def load_catalog():
    """Catalogue des produits, pour écrire le nom exact de la liste de la feuille.
    Sans catalogue (erreur), les produits partent tels qu'écrits."""
    from bot.services import catalog
    try:
        return await catalog.load()
    except Exception as exc:  # noqa: BLE001
        log.warning("Catalogue indisponible pour Google Sheets : %s", exc)
        return None


TITLE_RE = re.compile(r"<title>(.*?)</title>", re.I | re.S)
_HIDDEN_RE = re.compile(r"<(script|style|head)\b.*?</\1>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_AUTH_WORDS = ("authorization is required", "autorisation requise", "autorisatie", "authorisation",
               "berechtigung", "autorización", "you do not have permission", "je hebt geen toestemming",
               "vous n'avez pas l'autorisation")


def page_text(body: str) -> str:
    """Texte visible d'une page HTML, sans balises ni scripts."""
    text = _TAG_RE.sub(" ", _HIDDEN_RE.sub(" ", body or ""))
    return " ".join(html.unescape(text).split())


def explain_non_json(resp: httpx.Response) -> str:
    """Le script a renvoyé une page web au lieu de sa réponse : dire pourquoi, en clair,
    avec le texte de la page (Google répond dans la langue du serveur : « Fout » = erreur)."""
    body = resp.text or ""
    where = str(resp.url)
    text = page_text(body)
    low = (body + " " + text).lower()
    detail = text[:220] or "page vide"
    if "accounts.google.com" in where or "servicelogin" in low:
        return ("le script demande une connexion Google : dans Apps Script, Déployer → Gérer les déploiements "
                "→ ✏️, mets « Qui a accès : Tout le monde »")
    if any(w in low for w in _AUTH_WORDS):
        return ("le script doit être autorisé : dans script.google.com, choisis la fonction doPost, "
                f"▶ Exécuter, accepte l'autorisation, puis redéploie. Page reçue : « {detail} »")
    if resp.status_code == 404 or "script function not found" in low or "scriptfunctie niet gevonden" in low:
        return ("adresse du script introuvable ou déploiement supprimé : vérifie l'adresse /exec "
                f"(Déployer → Gérer les déploiements). Page reçue : « {detail} »")
    return f"réponse inattendue du script (HTTP {resp.status_code}) : « {detail} »"


async def send_rows(rows: list[dict], client: httpx.AsyncClient | None = None) -> int:
    """Envoie des lignes. Renvoie le nombre de lignes ajoutées par le script.
    Lève RuntimeError si l'envoi échoue deux fois."""
    url, secret = webhook()
    if not (url and secret) or not rows:
        return 0
    own = client is None
    client = client or httpx.AsyncClient(follow_redirects=True)
    last: Exception | None = None
    try:
        for attempt in range(2):
            try:
                # Apps Script répond par une redirection vers le résultat : on la suit.
                resp = await client.post(url, json={"secret": secret, "rows": rows}, timeout=TIMEOUT)
                try:
                    data = resp.json()
                except ValueError:
                    raise RuntimeError(explain_non_json(resp)) from None
                if not data.get("ok"):
                    raise RuntimeError(f"réponse du script : {data.get('error')}")
                return int(data.get("added", 0))
            except (httpx.HTTPError, ValueError, RuntimeError) as exc:
                last = exc
                log.warning("Google Sheets tentative %d échouée : %s", attempt + 1, exc)
                if attempt == 0:
                    await asyncio.sleep(RETRY_DELAY)
    finally:
        if own:
            await client.aclose()
    raise RuntimeError(str(last))


STOCK_TIMEOUT = 30.0   # Apps Script peut mettre 15 à 20 s au premier appel d'un nouveau déploiement


def describe_error(exc: Exception, timeout: float) -> str:
    """Message lisible, même pour les erreurs réseau sans texte (délai dépassé…)."""
    if isinstance(exc, httpx.TimeoutException):
        return f"le script Google n'a pas répondu à temps ({int(timeout)} s) — réessaie dans un instant"
    return str(exc) or exc.__class__.__name__


async def fetch_stock(livreur: dict, client: httpx.AsyncClient | None = None) -> tuple[dict | None, str]:
    """Stock actuel du livreur dans le tableau Rechargement (onglet SOLDES), via le script.
    Renvoie ({produit: quantité}, nom du livreur dans la feuille), ou (None, nom) si inconnu."""
    url, secret = webhook()
    name = livreur.get("display_name") or ""
    if not (url and secret):
        return None, name
    own = client is None
    client = client or httpx.AsyncClient(follow_redirects=True)
    try:
        resp = await client.post(url, json={"secret": secret, "action": "stock", "livreur": name,
                                            "livreur_nom": livreur.get("real_name") or ""}, timeout=STOCK_TIMEOUT)
        try:
            data = resp.json()
        except ValueError:
            raise RuntimeError(explain_non_json(resp)) from None
        if not data.get("ok"):
            raise RuntimeError(f"réponse du script : {data.get('error')}")
        stock = data.get("stock")
        return (stock if isinstance(stock, dict) else None), (data.get("livreur") or name)
    except (httpx.HTTPError, RuntimeError) as exc:
        log.warning("Stock de %s illisible : %s", name, describe_error(exc, STOCK_TIMEOUT))
        return None, name
    finally:
        if own:
            await client.aclose()


async def fetch_action(action: str, client: httpx.AsyncClient | None = None, payload: dict | None = None,
                       timeout: float = STOCK_TIMEOUT) -> dict | None:
    """Appelle une action du script (stock_box, stock_livreurs, cash_livreurs, cloture).
    None sans script ; {"ok": False, "error": …} si la réponse est illisible ou refusée."""
    url, secret = webhook()
    if not (url and secret):
        return None
    own = client is None
    client = client or httpx.AsyncClient(follow_redirects=True)
    try:
        resp = await client.post(url, json={**(payload or {}), "secret": secret, "action": action}, timeout=timeout)
        try:
            data = resp.json()
        except ValueError:
            raise RuntimeError(explain_non_json(resp)) from None
        if not data.get("ok"):
            raise RuntimeError(f"réponse du script : {data.get('error')}")
        return data
    except (httpx.HTTPError, RuntimeError) as exc:
        error = describe_error(exc, timeout)
        log.warning("Lecture « %s » impossible : %s", action, error)
        return {"ok": False, "error": error}
    finally:
        if own:
            await client.aclose()


async def push_delivered(course: dict) -> bool:
    """Ajoute une course livrée à la feuille. True si elle y est. Ne lève jamais d'exception."""
    if not enabled():
        return False
    try:
        users = await db.get_users([course["franchise_id"], course.get("livreur_id")])
        await send_rows([row(course, users, await load_catalog())])
        return True
    except Exception as exc:  # noqa: BLE001 — la feuille ne doit jamais bloquer une livraison
        log.warning("Course #%s non envoyée à Google Sheets : %s", course.get("id"), exc)
        try:
            await db.log_event("sheet_error", course.get("id"), payload={"error": str(exc)[:300]})
        except Exception:  # noqa: BLE001
            pass
        return False


def push_delivered_later(course: dict) -> None:
    """Envoi en arrière-plan : le bouton « Livré » répond sans attendre Google."""
    if not enabled():
        return
    task = asyncio.get_running_loop().create_task(push_delivered(dict(course)))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


# ---------------------------------------------------------------- rattrapage automatique

RETRY_HOURS = 36   # au-delà, une erreur oubliée ne ressurgit pas d'un coup dans le tableau : /synchro
RETRY_MAX = 20     # écritures renvoyées par passage


def failed_key(event: dict) -> str | None:
    """Ce qu'un sheet_error n'a pas pu écrire : « c45 » (course), « r32 » (rechargement), « d4 » (dépense)."""
    p = event.get("payload") or {}
    if p.get("restock_id"):
        return f"r{p['restock_id']}"
    if p.get("expense_id"):
        return f"d{p['expense_id']}"
    if event.get("course_id"):
        return f"c{event['course_id']}"
    return None


async def _row_for(key: str, catalog) -> dict | None | bool:
    """Ligne à renvoyer ; None : plus rien à écrire (supprimé, plus livré) ; False : pas encore (modification
    de la course qui attend le franchisé : elle est écrite après sa décision)."""
    kind, ident = key[0], int(key[1:])
    if kind == "c":
        course = await db.get_course(ident)
        if not course or course["status"] != "delivered" or not course.get("delivered_at"):
            return None
        if course.get("pending_edit"):
            return False
        return row(course, await db.get_users([course["franchise_id"], course.get("livreur_id")]), catalog)
    if kind == "r":
        restock = await db.get_restock(ident)
        return restock_row(restock, await db.get_users([restock["livreur_id"], restock["by_user_id"]])) \
            if restock else None
    expense = await db.get_expense(ident)
    return expense_row(expense, await db.get_users([expense["livreur_id"]])) if expense else None


async def retry_failed() -> list[str]:
    """Renvoie une à une les écritures refusées (sheet_error) pas encore rattrapées, et la liste de celles qui
    sont maintenant dans le tableau. Seulement les erreurs des RETRY_HOURS dernières heures, et depuis le dernier
    /reset : une nuit d'avant écraserait l'onglet du même jour de la nouvelle semaine. Sans danger : le script
    ignore une ligne déjà présente (comme pour /synchro)."""
    if not enabled():
        return []
    since = now_utc() - timedelta(hours=RETRY_HOURS)
    reset = await db.last_event("cloture")
    if reset:
        since = max(since, parse_ts(reset["created_at"]))
    done = {k for ev in await db.events_since("sheet_resent", since) for k in (ev.get("payload") or {}).get("keys", [])}
    pending: list[str] = []
    for ev in await db.events_since("sheet_error", since):
        key = failed_key(ev)
        if key and key not in done and key not in pending:
            pending.append(key)
    if not pending:
        return []
    catalog = await load_catalog()
    resent, dropped = [], []
    for key in pending[:RETRY_MAX]:
        try:
            out = await _row_for(key, catalog)
        except UnknownProduct:                   # pas écrite tant que le produit n'est pas reconnu
            continue
        if out is False:
            continue
        if out is None:
            dropped.append(key)
            continue
        try:
            await send_rows([out])
        except Exception as exc:  # noqa: BLE001 — on réessaiera au prochain passage
            log.warning("Rattrapage %s impossible : %s", key, exc)
            continue
        resent.append(key)
    if resent or dropped:
        await db.log_event("sheet_resent", payload={"keys": resent + dropped})
    return resent
