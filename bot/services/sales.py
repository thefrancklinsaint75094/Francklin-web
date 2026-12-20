"""/ventes : récapitulatif de ventes envoyé par un admin, écrit dans la feuille Dispatch.

Format (un bloc par livreur, autant de blocs que voulu) :

    Livreur A
    2 US 60
    CB 1 DIV 30
    12 rue de la Paix Paris : 1 US 50

Chaque ligne : quantité, produit (nom du catalogue ou alias), prix total de la ligne (de 10 en 10 €, ou 0 € pour un
produit offert : il sort du stock du livreur sans rien rapporter). Plusieurs produits sur une ligne : « 2 US 60 + 1 DIV
40 » (un prix chacun) ou « 2 US + 1 DIV 100 » / « 2 US 1 DIV 100 » (un prix pour tout : il va sur le premier produit,
les suivants sont « compris », comme pour les courses). Parenthèses acceptées : « 1 US (60€) », « 27 rue X (1 US 60) ». L'adresse, facultative, se met devant, suivie de
« : », ou juste devant sans « : » (« 12 rue de la Paix 75002 2 US 60 »), ou seule sur la ligne au-dessus de la vente
(reconnue à son code postal ou à « rue », « avenue »…) ; elle va dans la colonne Adresse de la feuille (sinon
« Récap ventes »). Le prénom du client peut la précéder : « Karim : 27 rue X 94360 1 US 60 » (gardé entre
parenthèses à la fin de l'adresse).
Dépenses du livreur dans le même bloc : « charge = 20 essence » ou « paye = 100 » (seules sur leur ligne, ou au
bout d'une ligne de vente avec « = ») → zone DÉPENSES LIVREURS de l'onglet (Charges / Paye, montant, motif).
Écritures pardonnées (l'exploitant ne veut plus rien retoucher) : « 1 US à 50€ », « a 50 », « pour 50 », « : 50 »,
« 50 balles », « 1US50€ », « un US 50 », « US 50 » (quantité 1), la vente puis l'adresse sur la même ligne, le livreur
en tête de ligne (« Livreur A 27 rue X 1 US 50 »), plusieurs ventes collées (coupées après chaque « € »), un
complément d'adresse sur sa ligne (« Bât B code 1234 », « 3e étage »). L'adresse est remise au propre pour le
tableau (espaces, virgules, ville avec majuscule). Une variante n'est retenue que si le produit est au catalogue.
Espèces par défaut ; sinon « CB » ou « virement » n'importe où avant le prix (CB compte comme virement :
la feuille ne connaît que Espèces et Virement). Fonctions pures ici ; l'enregistrement est dans
handlers/sales.py.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta

from bot.services.order_edit import valid_price

PAY_WORDS = {
    "especes": ("espece", "especes", "espèce", "espèces", "esp", "cash", "liquide"),
    "virement": ("virement", "virements", "vir", "vrt", "cb", "carte"),
}
DEFAULT_PAY = "especes"
LINE_RE = re.compile(r"^(?P<qty>\d{1,3})\s*[x×]?\s+(?P<product>.+?)\s+(?P<price>\d{1,5}(?:[.,]\d{1,2})?)\s*(?:€|e|eur|euros?)?$",
                     re.I)
MAX_LINES = 60
MAX_ADDRESS = 150
_AMOUNT = r"(?P<amount>\d{1,5}(?:[.,]\d{1,2})?)\s*(?:€|eur|euros?|e(?=\s|$))?"
_KIND = r"(?P<kind>charges?|pay[eé]s?|paies?)"
EXPENSE_RE = re.compile(rf"^{_KIND}\s*[=:]?\s*{_AMOUNT}\s*[-:,]?\s*(?P<motif>.*)$", re.I)
EXPENSE_TAIL_RE = re.compile(rf"\s{_KIND}\s*=\s*{_AMOUNT}\s*[-:,]?\s*(?P<motif>.*)$", re.I)   # « … 2 US 60 charge = 20 »


DAYS = {"lundi": 0, "mardi": 1, "mercredi": 2, "jeudi": 3, "vendredi": 4, "samedi": 5, "dimanche": 6}


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", (text or "").lower().strip())
    return "".join(c for c in text if not unicodedata.combining(c))


def target_night(word: str, current: date) -> date | None:
    """« lundi » (ou « lun ») → la dernière nuit de lundi, celle en cours comprise ; « hier » → la nuit
    d'avant ; « aujourd'hui » → celle en cours. None si le mot n'est pas un jour."""
    w = _plain(word).replace("’", "'")
    if w in ("hier", "veille"):
        return current - timedelta(days=1)
    if w in ("aujourd'hui", "aujourdhui", "auj", "ce soir", "cette nuit"):
        return current
    day = DAYS.get(w)
    if day is None and len(w) >= 3:
        day = next((d for name, d in DAYS.items() if name.startswith(w)), None)
    if day is None:
        return None
    return current - timedelta(days=(current.weekday() - day) % 7)


def payment_of(word: str) -> str | None:
    w = word.lower().strip(" :-")
    return next((mode for mode, words in PAY_WORDS.items() if w in words), None)


def split_payment(line: str) -> tuple[str | None, str]:
    """Retire le mot de paiement où qu'il soit (« CB 2 US 60 », « 2 CB US 60 », « 2 US CB 60 »)."""
    pay, rest = None, []
    for token in line.split():
        mode = payment_of(token) if pay is None else None
        if mode:
            pay = mode
        else:
            rest.append(token)
    return pay, " ".join(rest)


@dataclass
class Block:
    livreur: str                          # nom tel qu'écrit, puis nom de la feuille une fois reconnu
    user: dict | None = None
    lines: list[dict] = field(default_factory=list)   # {"pay": "especes", "q": 2, "p": "US", "x": 60.0[, "a": adresse]}
    expenses: list[dict] = field(default_factory=list)   # {"k": "charges" | "paye", "x": 20.0, "m": "essence"}


@dataclass
class Parsed:
    blocks: list[Block] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    bad: list[tuple[int, str | None, str]] = field(default_factory=list)   # (ligne, livreur, texte) à réécrire
    fatal: bool = False                                                    # erreur sans ligne : rien n'est gardé

    def todo(self) -> str:
        """Les lignes à réécrire, chacune sous le nom de son livreur, prêtes à corriger et renvoyer."""
        out, last = [], object()
        for _, livreur, raw in sorted(self.bad):
            if livreur != last:
                out += ([""] if out else []) + ([livreur] if livreur is not None else [])
            last = livreur
            out.append(raw)
        return "\n".join(out)

    def start(self) -> str | None:
        """Le livreur des lignes à réécrire, s'il n'y en a qu'un (elles peuvent revenir sans son nom)."""
        names = {livreur for _, livreur, _ in self.bad}
        return names.pop() if len(names) == 1 else None

    @property
    def count(self) -> int:
        return sum(len(b.lines) for b in self.blocks)

    @property
    def expense_count(self) -> int:
        return sum(len(b.expenses) for b in self.blocks)


def split_expense(line: str) -> tuple[dict | None, str]:
    """« charge = 20 essence » → ({k, x, m}, « ») ; « 12 rue X : 2 US 60 paye = 50 » → ({…}, « 12 rue X : 2 US
    60 ») ; sinon (None, ligne). Montant 0 ou illisible : {"bad": texte}."""
    m = EXPENSE_RE.match(line)
    rest = ""
    if not m:
        m = EXPENSE_TAIL_RE.search(line)
        if not m:
            return None, line
        rest = line[:m.start()].strip()
    amount = float(m["amount"].replace(",", "."))
    if amount <= 0:
        return {"bad": m.group(0).strip()}, rest
    kind = "charges" if m["kind"].lower().startswith("charge") else "paye"
    return {"k": kind, "x": amount, "m": " ".join(m["motif"].split())[:80]}, rest


def _key(text: str) -> str:
    return " ".join((text or "").lower().split())


def resolve_livreur(text: str, names: list[str], users: list[dict]) -> tuple[str | None, dict | None]:
    """« Livreur A », « livreur a », « A », « Livreur A (Ketur) » ou le prénom « Ketur » → nom de la
    feuille (+ compte du bot s'il existe)."""
    from bot.services import names as prenoms

    wanted = _key(prenoms.strip_prenom(text))
    by_prenom = prenoms.by_prenom(wanted)
    if by_prenom and not any(_key(n) == wanted for n in names):
        wanted = _key(by_prenom)
    by_name = {_key(u.get("display_name") or ""): u for u in users if u.get("display_name")}
    for name in list(names) + [u["display_name"] for u in users if u.get("display_name")]:
        k = _key(name)
        if wanted == k or (len(wanted) <= 2 and k.endswith(" " + wanted)):
            return name, by_name.get(k)
    return None, None


def split_address(line: str) -> tuple[str | None, str]:
    """« 12 rue de la Paix : 2 US 60 » → (« 12 rue de la Paix », « 2 US 60 ») ; sans « : », pas d'adresse.
    « Livreur A : » → (« Livreur A », « ») : un nom de livreur suivi de deux-points."""
    address, sep, rest = line.rpartition(":")
    if not sep:
        return None, line
    return " ".join(address.split()) or None, rest.strip()


_POSTCODE_RE = re.compile(r"(?<!\d)\d{5}(?!\d)")
_STREET_WORDS = {"rue", "avenue", "av", "bd", "boulevard", "blvd", "allee", "impasse", "imp", "place", "pl", "chemin",
                 "villa", "quai", "route", "rte", "cours", "square", "sq", "passage", "residence", "cite",
                 "lotissement", "sentier", "voie", "ruelle", "hameau", "parvis", "esplanade", "promenade",
                 "faubourg", "fg", "rond-point", "mail", "clos", "domaine"}


def looks_like_address(line: str) -> bool:
    """« 27 rue Marchand Orly 94360 », « Orly 94360 », « 8 av. Foch » : un code postal ou un mot de voie."""
    if _POSTCODE_RE.search(line):
        return True
    return any(w in _STREET_WORDS for w in re.split(r"[\s,.;/]+", _plain(line)))


def _sale_shaped(line: str, catalog) -> bool:
    """« 1 US 60 » : quantité, produit, prix, jamais prise pour une adresse (un produit inconnu reste bloqué).
    Seule exception : un « prix » de 5 chiffres qui est un code postal (« 27 rue X 94360 »), si le produit
    n'est pas au catalogue."""
    m = LINE_RE.match(split_payment(line)[1])
    if not m:
        return False
    if not _POSTCODE_RE.fullmatch(m["price"]):
        return True
    match = catalog.match(m["product"]) if catalog else None
    return bool(match and match.product)


_PAREN_PRICE_RE = re.compile(r"\(\s*(\d{1,5}(?:[.,]\d{1,2})?)\s*(?:€|e|eur|euros?)?\s*\)", re.I)
ITEM_RE = re.compile(r"^(?P<qty>\d{1,3})\s*[x×]?\s+(?P<product>.+?)$", re.I)
TOTAL_RE = re.compile(r"^(?P<body>.+?)\s+(?P<price>\d{1,5}(?:[.,]\d{1,2})?)\s*(?:€|e|eur|euros?)?$", re.I)


def unwrap(line: str) -> str:
    """Parenthèses enlevées : « 1 US (60€) » → « 1 US 60€ », « 27 rue X (2 US + 1 DIV 100€) » → « 27 rue X 2 US +
    1 DIV 100€ »."""
    line = _PAREN_PRICE_RE.sub(lambda m: f" {m.group(1)}€ ", line)
    return " ".join(line.replace("(", " ").replace(")", " ").split())


def _price(text: str) -> float:
    return float(text.replace(",", "."))


def _with_total(items: list[dict]) -> list[dict] | None:
    """Un prix par produit, ou un seul prix à la fin pour tout : comme pour les courses, le total va sur le
    premier produit et les suivants sont « compris » (0 €), le total reste juste."""
    prices = [i["x"] for i in items]
    if None not in prices:
        return items
    if prices[-1] is None or any(x is not None for x in prices[:-1]):
        return None
    total = prices[-1]
    return [{**i, "x": total if k == 0 else 0.0, **({"inc": True} if k else {})} for k, i in enumerate(items)]


_NUMBERS = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8,
            "neuf": 9, "dix": 10}
_PRICE_END = r"\d{1,5}(?:[.,]\d{1,2})?\s*(?:€|e|eur|euros?)?"
# « 1 US à 50€ », « 1 US a 50 », « 1 US pour 50 », « 1 US : 50 », « 1 US = 50 » : le petit mot avant le prix.
_CONNECTOR_RE = re.compile(rf"\s+(?:à|a|pour|au prix de|prix|=|:|-|–)\s*(?={_PRICE_END}\s*(?:\+|$))", re.I)
_QTY_AFTER_RE = re.compile(rf"^(?P<product>[^\d+].*?)\s+[x×]\s?(?P<qty>\d{{1,3}})\s+(?P<price>{_PRICE_END})$", re.I)
_NO_QTY_RE = re.compile(rf"^(?P<product>[^\d+].*?)\s+(?P<price>{_PRICE_END})$", re.I)
_GLUE_RE = re.compile(r"(?<=\d)(?=[^\W\d_])|(?<=[^\W\d_])(?=\d)")


_BULLET_RE = re.compile(r"^\s*(?:[•·*▪►➤→✔✓☑✅❌-]+|\d{1,2}[).])\s+(?=\S)")


def strip_marks(line: str) -> str:
    """Émojis, coches et puces enlevés (« … 60€✅ », « • 2 US 60 », « ➡️ Livreur A ») : ils ne changent rien à la
    vente. Le symbole € et les lettres accentuées restent."""
    line = "".join(" " if unicodedata.category(c) in ("So", "Sk", "Cs", "Co") or c in "\u200d\ufe0f\ufe0e"
                   else c for c in line)
    line = _BULLET_RE.sub("", line)
    return " ".join(line.split())


def tidy(line: str) -> str:
    """Les façons d'écrire une vente ramenées à une seule : « 50 balles » → « 50€ », « 1 US,50€ » → « 1 US 50€ »,
    « 1 US à 50€ » / « 1 US : 50€ » → « 1 US 50€ » (le petit mot juste avant le prix de fin de ligne ou d'un
    produit suivi de « + »)."""
    line = re.sub(r"(?<=\d)\s*balles?\b", "€", line, flags=re.I)
    line = re.sub(r"(?<=[^\W\d_]),\s*(?=\d)", " ", line)
    parts = [_CONNECTOR_RE.sub(" ", p.strip()) for p in line.split("+")]
    return " + ".join(p for p in parts if p) if "+" in line else parts[0]


def _variants(text: str) -> list[str]:
    """Autres lectures possibles d'une vente mal tapée, essayées seulement si la lecture normale échoue :
    « un US 50 » (quantité en lettres), « x1 US 50 », « US x1 50 », « US 50 » (sans quantité : 1),
    « 1US 50 » / « 1 US50 » (espace oublié)."""
    out = []
    words = text.split()
    if words and _plain(words[0]) in _NUMBERS:
        out.append(" ".join([str(_NUMBERS[_plain(words[0])])] + words[1:]))
    if words and re.fullmatch(r"[x×]\d{1,3}|\d{1,3}[x×]", words[0], re.I):
        out.append(" ".join([words[0].strip("xX×")] + words[1:]))
    m = _QTY_AFTER_RE.match(text)
    if m:
        out.append(f"{m['qty']} {m['product']} {m['price']}")
    spaced = " ".join(_GLUE_RE.sub(" ", text).split()).replace(" €", "€")
    if spaced != text:
        out.append(spaced)
    m = _NO_QTY_RE.match(text)
    if m:
        out.append(f"1 {m['product']} {m['price']}")
    return out


def read_sale(text: str, catalog) -> list[dict] | None:
    """La vente d'une ligne (sans adresse ni mot de paiement) → [{q, name, x[, inc]}], ou None si ce n'est pas
    une vente. « 2 US 60 » ; « 2 US 60 + 1 DIV 40 » (un prix par produit) ; « 2 US + 1 DIV 100 » ou
    « 2 US 1 DIV 100 » (un prix pour tout). Les noms ne sont pas encore vérifiés (sauf pour couper sans « + »).
    Mal tapée (« un US 50 », « US 50 », « 1US50€ »…) : lue quand même si chaque produit est au catalogue."""
    text = " ".join(tidy(text or "").split())
    items = _read_sale(text, catalog)
    if catalog and not (items and all(_known(i["name"], catalog) for i in items)):
        for alt in _variants(text):
            other = _read_sale(alt, catalog)
            if other and all(_whole_name(i["name"], catalog) for i in other):
                return other
    return items


def _read_sale(text: str, catalog) -> list[dict] | None:
    if "+" in text:
        items = []
        for part in (p.strip() for p in text.split("+")):
            m = LINE_RE.match(part)
            if m:
                items.append({"q": int(m["qty"]), "name": m["product"], "x": _price(m["price"])})
                continue
            m = ITEM_RE.match(part)
            if not m:
                return None
            items.append({"q": int(m["qty"]), "name": m["product"], "x": None})
        return _with_total(items)
    m = LINE_RE.match(text)
    single = [{"q": int(m["qty"]), "name": m["product"], "x": _price(m["price"])}] if m else None
    if single and (not catalog or _whole_name(m["product"], catalog)):
        return single
    t = TOTAL_RE.match(text)
    if t and catalog:                                  # « 2 US 1 DIV 100 » : coupé à chaque quantité
        items, tokens = [], t["body"].split()
        for tok in tokens:
            if tok.isdigit() and len(tok) <= 3 and (not items or items[-1]["name"]):
                items.append({"q": int(tok), "name": "", "x": None})
            elif items:
                items[-1]["name"] = f"{items[-1]['name']} {tok}".strip()
            else:
                items = []
                break
        if len(items) >= 2 and all(i["name"] and _whole_name(i["name"], catalog) for i in items):
            items[-1]["x"] = _price(t["price"])
            return _with_total(items)
    return single


def _known(product: str, catalog) -> bool:
    match = catalog.match(product) if catalog else None
    return bool(match and match.product)


def _whole_name(product: str, catalog) -> bool:
    """Le texte EST un produit (nom, surnom ou faute de frappe proche), pas une phrase qui en contient un
    (« rue Marchand Orly 94360 1 US » contient « US » : c'est une adresse suivie d'une vente)."""
    from bot.services.catalog import normalize

    if not catalog:
        return False
    match = catalog.match(product)
    return bool(match.product) and (normalize(product) in catalog.index or match.fuzzy)


_STREET_GLUE_RE = re.compile(r"\b(\d{1,4}(?:bis|ter)?)(?=(?:rue|av|avenue|bd|boulevard|all[ée]e|impasse|place|chemin|quai|"
                             r"route|cours|square|passage|villa|cit[ée]|r[ée]sidence)\b)", re.I)
_SMALL_WORDS = {"sur", "sous", "de", "du", "des", "la", "le", "les", "en", "et", "aux", "au", "d", "l", "lès", "les"}


def clean_address(address: str) -> str:
    """L'adresse telle qu'elle ira dans le tableau : espaces remis (« 27rue », « république75016 »,
    « 75016paris »), virgules et espaces en trop enlevés, ville avec une majuscule (« 75016 Paris »)."""
    a = _STREET_GLUE_RE.sub(r"\1 ", address or "")
    a = re.sub(r"(?<=[^\W\d_])(?=\d{5}(?!\d))", " ", a)
    a = re.sub(r"(?<!\d)(\d{5})(?=[^\W\d_])", r"\1 ", a)
    a = re.sub(r"\s*,\s*(?:,\s*)*", ", ", a)
    a = " ".join(a.split()).strip(" ,;:-")

    def city(m: re.Match) -> str:
        words = m.group(2).split(" ")
        return m.group(1) + " ".join(w if (k and _plain(w) in _SMALL_WORDS) else w[:1].upper() + w[1:]
                                     for k, w in enumerate(words))

    return re.sub(r"(\b\d{5} )([^\W\d_][^,()]*)", city, a)


_COMPLEMENT_WORDS = {"bat", "batiment", "bât", "bâtiment", "etage", "étage", "code", "digicode", "porte", "apt", "appt",
                     "appart", "appartement", "esc", "escalier", "interphone", "entree", "entrée", "residence",
                     "résidence", "chez", "sonner", "sonnette", "portail", "cour", "rdc", "gauche", "droite", "fond"}


def looks_like_complement(line: str) -> bool:
    """« Bât B code 1234 », « 3e étage porte gauche », « chez Dupont » : la suite d'une adresse."""
    words = set(re.split(r"[\s,.;:/]+", line.lower()))
    return bool(words & _COMPLEMENT_WORDS) or bool(re.search(r"\b\d{1,2}\s?(?:e|er|ème|eme)\b", line, re.I))


def split_trailing_address(line: str, catalog) -> tuple[str, str] | None:
    """« 1 US 50€ 27 rue X 75016 Paris » (la vente puis l'adresse) → (« 27 rue X 75016 Paris », « 1 US 50€ »)."""
    pay, rest = split_payment(line)
    tokens = rest.split()
    for i in range(2, len(tokens)):
        if not re.fullmatch(_PRICE_END, tokens[i - 1], re.I) and tokens[i - 1].lower() not in ("€", "e", "eur", "euro", "euros"):
            continue
        head, tail = " ".join(tokens[:i]), " ".join(tokens[i:])
        items = read_sale(head, catalog)
        if (items and all(_whole_name(it["name"], catalog) for it in items) and looks_like_address(tail)
                and not read_sale(tail, catalog)):
            return tail, ("virement " if pay == "virement" else "") + head
    return None


def split_sales(line: str) -> list[str]:
    """« 27 rue X 1 US 50€ 12 rue Y 2 DIV 60€ » (plusieurs ventes collées sur une ligne) → une par vente : coupé
    après chaque « € » suivi d'une autre vente (qui finit elle aussi par un prix)."""
    parts = re.split(r"(?<=€)\s+(?=\S)", line)
    if len(parts) < 2:
        return [line]
    out = [parts[0]]
    for part in parts[1:]:
        if (re.search(rf"{_PRICE_END}$", part, re.I) and re.search(r"[^\W\d_]", part)
                and not part.startswith("+") and not out[-1].endswith("+")):
            out.append(part)
        else:
            out[-1] = f"{out[-1]} {part}"
    return out


def split_inline_address(line: str, catalog, names: list[str], users: list[dict]) -> tuple[str, str] | None:
    """« 27 rue Marchand Orly 94360 1 US 60€ » (adresse puis vente, sans « : ») → (« 27 rue Marchand Orly 94360 »,
    « 1 US 60€ »). La vente est cherchée au premier nombre (1 à 3 chiffres) après lequel le reste se lit
    « quantité produit prix » avec un produit du catalogue ; sinon, si le début ressemble à une adresse, au premier
    découpage possible (le produit inconnu est alors signalé seul et bloque). None : pas d'adresse devant."""
    pay, rest = split_payment(line)

    def all_(items, test) -> bool:
        return bool(items) and all(test(i["name"], catalog) for i in items)

    whole = read_sale(rest, catalog)
    if all_(whole, _whole_name):
        return None                                      # « 2 US 60 » : déjà une vente
    tokens = rest.split()
    splits = []                                          # (début, vente, produits) possibles, de gauche à droite
    for i in range(1, len(tokens) - 2):
        if not (tokens[i].isdigit() and len(tokens[i]) <= 3):
            continue
        head, tail = " ".join(tokens[:i]), " ".join(tokens[i:])
        items = read_sale(tail, catalog)
        if (items and re.search(r"[^\W\d_]", head) and not resolve_livreur(head, names, users)[0]
                and "+" not in head and not all_(read_sale(head, catalog), _whole_name)):   # début déjà une vente
            splits.append((head, ("virement " if pay == "virement" else "") + tail, items))
    # Le produit exact d'abord (« Bât 2 rue X 1 DIV 30 » : la vente est « 1 DIV 30 », pas « 2 rue X 1 DIV 30 »).
    for test in (_whole_name, _known):
        for head, sale, items in splits:
            if all_(items, test):
                return head, sale
    if all_(whole, _known):
        return None                                      # produit contenu dans la ligne, sans adresse devant
    return next(((head, sale) for head, sale, _ in splits if looks_like_address(head)), None)


def parse(text: str, catalog, names: list[str], users: list[dict], start: str | None = None) -> Parsed:
    """start : livreur déjà connu (lignes corrigées renvoyées seules, sans son nom au-dessus)."""
    out = Parsed()
    current: Block | None = None
    if start:
        name, user = resolve_livreur(start, names, users)
        if name:
            current = Block(name, user)
            out.blocks.append(current)
    pending: tuple[int, str, int] | None = None   # adresse seule (1re ligne, texte, dernière ligne), pour la vente suivante
    raws = (text or "").splitlines()
    held_by: str | None = None              # livreur du bloc de l'adresse en attente
    unused_count = [0]                       # erreurs « adresse sans vente » (lignes déjà notées à réécrire)

    def bad(first: int, last: int, livreur: str | None) -> None:
        """Lignes à réécrire (de first à last) : renvoyées seules, avec le nom du livreur au-dessus."""
        for k in range(first, last + 1):
            if raws[k - 1].strip() and all(b[0] != k for b in out.bad):
                out.bad.append((k, livreur, raws[k - 1].strip()))

    def unused() -> None:
        nonlocal pending
        if pending:
            out.errors.append(f"ligne {pending[0]} : adresse « {pending[1]} » sans vente en dessous "
                              "(ex. 12 rue de la Paix 75002, puis 2 US 60)")
            bad(pending[0], pending[2], held_by)
            unused_count[0] += 1
        pending = None

    def livreur_prefix(line: str) -> tuple[str, dict | None, str] | None:
        """« Livreur A 27 rue X 1 US 50 » : le nom exact d'un livreur en tête de ligne, puis le reste."""
        tokens = line.split()
        exact = {_key(x): x for x in list(names) + [u.get("display_name") or "" for u in users] if x}
        for k in range(min(4, len(tokens) - 1), 0, -1):
            head = " ".join(tokens[:k]).rstrip(":")
            if _key(head) in exact:
                name, user = resolve_livreur(head, names, users)
                if name:
                    return name, user, " ".join(tokens[k:]).lstrip(": ")
        return None

    def step(n: int, raw: str) -> None:
        nonlocal current, pending, held_by
        line = strip_marks(raw)
        if not line or line.lower().startswith("/vente"):
            return
        found = livreur_prefix(line) if not resolve_livreur(line, names, users)[0] else None
        if found and found[2]:                           # « Livreur A 27 rue X 75016 1 US 50 »
            unused()
            name, user, line = found
            current = next((b for b in out.blocks if b.livreur == name), None) or Block(name, user)
            if current not in out.blocks:
                out.blocks.append(current)
        segments = split_sales(unwrap(line))
        if len(segments) > 1:                            # plusieurs ventes collées sur une ligne
            for seg in segments:
                step(n, seg)
            return
        expense, line = split_expense(segments[0])
        line = tidy(line)                                # « 1 US à 50€ » → « 1 US 50€ » (pas « charge = 20 »)
        if expense is not None:
            if "bad" in expense:
                out.errors.append(f"ligne {n} : « {expense['bad']} » — montant à 0")
            elif current is None:
                out.errors.append(f"ligne {n} : écris d'abord le nom du livreur (ex. « Livreur A »)")
            else:
                current.expenses.append(expense)
            if not line:
                return
        address, sale = split_address(line)
        if address and ":" in address:                   # « Karim : 27 rue X : 1 US 60 » (client : adresse : vente)
            client, _, rest_address = address.partition(":")
            if (rest_address.strip() and len(client.split()) <= 3 and not re.search(r"\d", client)
                    and not resolve_livreur(client, names, users)[0]):
                address = f"{' '.join(rest_address.split())} ({' '.join(client.split())})"
        if address and not sale:                         # « Livreur A : »
            line = sale = address
            address = None
        elif address and resolve_livreur(address, names, users)[0]:   # « Livreur A : 2 US 60 »
            unused()
            name, user = resolve_livreur(address, names, users)
            current = next((b for b in out.blocks if b.livreur == name), None) or Block(name, user)
            if current not in out.blocks:
                out.blocks.append(current)
            address = None
        elif address and current is not None:
            # « Karim : 27 rue X 94360 1 US 60 » ou « Karim : 27 rue X 94360 » : le prénom du client devant
            # l'adresse ; il est gardé entre parenthèses à la fin de l'adresse.
            client = address
            inline = split_inline_address(sale, catalog, names, users)
            if inline:
                address, sale = f"{inline[0]} ({client})", inline[1]
            elif looks_like_address(sale) and not _sale_shaped(sale, catalog):
                unused()
                pending, held_by = (n, f"{' '.join(sale.split())} ({client})", n), current.livreur
                return
        if address is None and current is not None:
            inline = (split_inline_address(sale, catalog, names, users)   # « 12 rue X 75011 2 US 60 »
                      or split_trailing_address(sale, catalog))           # « 2 US 60 12 rue X 75011 »
            if inline:
                address, sale = inline
        if (address is None and current is not None and looks_like_address(sale)
                and not _sale_shaped(sale, catalog)):   # adresse seule : elle va à la vente d'en dessous
            joined = f"{pending[1]}, {' '.join(sale.split())}" if pending else " ".join(sale.split())
            pending, held_by = (pending[0] if pending else n, joined, n), current.livreur
            return
        if address is None and pending and read_sale(split_payment(sale)[1], catalog):
            address = pending[1]
            pending = None
        if (address is None and pending and current is not None and looks_like_complement(sale)
                and not read_sale(split_payment(sale)[1], catalog) and not resolve_livreur(sale, names, users)[0]):
            pending = (pending[0], f"{pending[1]}, {' '.join(sale.split())}", n)   # « Bât B code 1234 »
            return
        pay, rest = split_payment(sale)
        items = read_sale(rest, catalog)
        if items:
            if current is None:
                out.errors.append(f"ligne {n} : écris d'abord le nom du livreur (ex. « Livreur A »)")
                return
            ready, before = [], len(out.errors)
            for item in items:
                match = catalog.match(item["name"]) if catalog else None
                product = match.product["name"] if match and match.product else None
                if product is None:
                    out.errors.append(f"ligne {n} : produit inconnu « {item['name']} »")
                elif not item.get("inc") and item["x"] != 0 and not valid_price(item["x"]):   # 0 € : offert
                    out.errors.append(f"ligne {n} : prix {item['x']:g} € — les prix vont de 10 en 10 €")
                elif item["q"] <= 0:
                    out.errors.append(f"ligne {n} : quantité à 0")
                else:
                    ready.append({"pay": pay or DEFAULT_PAY, "q": item["q"], "p": product, "x": item["x"],
                                  **({"a": clean_address(address)[:MAX_ADDRESS]} if address else {}),
                                  **({"inc": True} if item.get("inc") else {})})
            if len(out.errors) == before:
                current.lines.extend(ready)
            return
        if address:
            out.errors.append(f"ligne {n} : « {line} » — attendu : adresse : quantité, produit, prix "
                              "(ex. 12 rue de la Paix : 2 US 60)")
            return
        if pay is not None or rest[:1].isdigit():
            out.errors.append(f"ligne {n} : « {line} » — attendu : quantité, produit, prix "
                              "(ex. 2 US 60, ou CB 2 US 60)")
            return
        unused()
        name, user = resolve_livreur(line, names, users)
        if name is None:
            out.errors.append(f"ligne {n} : livreur inconnu « {line} »")
            current = None
            return
        current = next((b for b in out.blocks if b.livreur == name), None) or Block(name, user)
        if current not in out.blocks:
            out.blocks.append(current)

    lost = False                                         # sous un livreur inconnu : ses lignes suivent sa correction
    for n, raw in enumerate(raws, 1):
        before, dropped, held = len(out.errors), unused_count[0], pending
        step(n, raw)
        livreur = current.livreur if current else None      # « livreur inconnu » : aucun
        new = out.errors[before:]
        if lost and current is None and new == [f"ligne {n} : écris d'abord le nom du livreur (ex. « Livreur A »)"]:
            out.errors.pop()                                 # pas une erreur de plus : elle part avec son livreur
            bad(n, n, None)
            continue
        lost = current is None and any(e.startswith(f"ligne {n} : livreur inconnu") for e in new) or (
            lost and current is None)
        if len(out.errors) - before - (unused_count[0] - dropped) > 0:   # erreur sur cette ligne
            if held and pending is None and unused_count[0] == dropped:   # son adresse (ligne au-dessus) aussi
                bad(held[0], held[2], livreur)
            bad(n, n, livreur)
    unused()
    out.blocks = [b for b in out.blocks if b.lines or b.expenses]
    if out.count + out.expense_count > MAX_LINES:
        out.errors.append(f"trop de lignes ({out.count + out.expense_count}) : envoie-les en plusieurs fois (au plus {MAX_LINES})")
        out.fatal = True
    return out
