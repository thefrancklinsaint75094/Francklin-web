"""/ravi : rechargements saisis en texte, au même format que /ventes.

    /ravi 1              ← le ravitailleur (Ravitailleur 1) ; sans numéro : celui qui écrit
    Livreur A            ← le livreur qui reçoit
    Box 1                ← le box d'où sortent les produits (gardé pour les livreurs suivants)
    12 DIV               ← chargé au livreur
    12 MSX banane fraise ← avec les goûts (ou « 12 MSX (5 banane, 7 fraise) ») : cochés chez le livreur
    -2 MSX               ← repris au livreur (retourne dans le box)
    cash 300             ← cash récupéré auprès du livreur

Plusieurs livreurs : un bloc après l'autre. Fonctions pures ici ; l'enregistrement est dans
handlers/restock_text.py.

Écritures pardonnées, comme pour /ventes (l'exploitant ne veut rien retoucher) : tout sur une ligne
(« Livreur A box 1 12 DIV 5 MSX cash 300 »), plusieurs produits par ligne (« 12 DIV + 5 MSX », « 12 DIV, 5 MSX »,
« 12 DIV 5 MSX »), espaces oubliés (« 12DIV », « box1 », « cash300 »), quantité après le produit (« DIV 12 »,
« DIV x12 »), « reprise / repris / retour 2 MSX » (= -2 MSX), « 300€ cash », « récup 300 », « 300 balles ». Une
lecture de secours n'est retenue que si le produit est reconnu par le catalogue tel qu'il est.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from bot.services import variants as variants_svc
from bot.services.sales import resolve_livreur

ITEM_RE = re.compile(r"^(?P<sign>[-−+]?)\s*(?P<qty>\d{1,3})\s*[x×]?\s+(?P<product>.+?)$", re.I)
_CASH_WORD = r"(?:cash|esp[eè]ces?|r[eé]cup(?:[eé]r[eé])?|argent|thune)"
_MONEY = r"(?P<amount>\d{1,6}(?:[.,]\d{1,2})?)\s*(?:€|e|eur|euros?|balles?)?"
CASH_RE = re.compile(rf"^{_CASH_WORD}\s*[:=]?\s*{_MONEY}$", re.I)
CASH_AFTER_RE = re.compile(rf"^{_MONEY}\s*(?:de\s+)?{_CASH_WORD}$", re.I)        # « 300€ cash »
CASH_IN_RE = re.compile(rf"(?:^|\s){_CASH_WORD}\s*[:=]?\s*\d{{1,6}}(?:[.,]\d{{1,2}})?\s*(?:€|eur|euros?|balles?|e(?=\s|$))?(?=\s|$)"
                        rf"|(?:^|\s)\d{{1,6}}(?:[.,]\d{{1,2}})?\s*(?:€|eur|euros?|balles?)?\s*(?:de\s+)?{_CASH_WORD}(?=\s|$)", re.I)
BOX_RE = re.compile(r"^box\s*(?P<num>\S+)$", re.I)
BOX_IN_RE = re.compile(r"(?:^|\s)box\s*\d{1,2}(?=\s|$|[,;])", re.I)
UNLOAD_RE = re.compile(r"^(?:reprise|repris|reprend|retour|rendu|rend|moins)\s*:?\s*(?=\d)", re.I)
_QTY_AFTER_RE = re.compile(r"^(?P<product>[^\d\s+−-].*?)\s*[x×]?\s*(?P<qty>\d{1,3})$", re.I)
_GLUE_RE = re.compile(r"^(?P<sign>[-−+]?)(?P<qty>\d{1,3})(?=[^\W\d_])")


@dataclass
class Block:
    livreur: str | None                                  # None : produits écrits avant tout livreur (à demander)
    user: dict | None = None
    box: str | None = None
    load: list[dict] = field(default_factory=list)      # [{"p": "DIV", "q": 12}]
    unload: list[dict] = field(default_factory=list)
    cash: float = 0.0

    def empty(self) -> bool:
        return not self.load and not self.unload and self.cash <= 0


@dataclass
class Parsed:
    blocks: list[Block] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)   # goût inconnu : la ligne passe, le goût est ignoré


def _key(text: str) -> str:
    return " ".join((text or "").lower().split())


def resolve_ravitailleur(arg: str, names: list[str], users: list[dict]) -> tuple[str | None, dict | None]:
    """« 1 », « ravi 1 », « Ravitailleur 1 » → (nom de la feuille, compte du bot s'il existe)."""
    wanted = _key(re.sub(r"^ravi(tailleur)?\s*", "", _key(arg)))
    by_name = {_key(u.get("display_name") or ""): u for u in users if u.get("display_name")}
    for name in list(names) + [u["display_name"] for u in users if u.get("display_name")]:
        k = _key(name)
        if wanted and (wanted == k or k.endswith(" " + wanted)):
            return name, by_name.get(k)
    return None, None


def resolve_box(num: str, boxes: tuple[str, ...]) -> str | None:
    wanted = _key(num)
    return next((b for b in boxes if _key(b) in (wanted, f"box {wanted}") or _key(b).endswith(" " + wanted)), None)


def _add(items: list[dict], name: str, qty: int, variants: list[str] | None = None) -> None:
    for item in items:
        if item["p"] == name:
            item["q"] += qty
            if variants:
                item["v"] = list(dict.fromkeys([*item.get("v", []), *variants]))
            return
    items.append({"p": name, "q": qty, **({"v": list(variants)} if variants else {})})


def _known(product: str, catalog) -> bool:
    match = catalog.match(product) if catalog else None
    return bool(match and match.product)


def _whole(product: str, catalog) -> bool:
    from bot.services.sales import _whole_name

    return _whole_name(product, catalog)


def _item(text: str, catalog) -> str | None:
    """Un produit mal tapé ramené à « 12 DIV » / « -2 MSX » : « 12DIV », « DIV 12 », « DIV x12 », « x12 DIV »,
    « reprise 2 MSX ». None si rien de sûr (le produit doit être au catalogue)."""
    t = " ".join(text.split())
    t = UNLOAD_RE.sub("-", t)
    t = re.sub(r"^[x×](\d{1,3})\s", r"\1 ", t)
    m = ITEM_RE.match(t)
    if m and _known(m["product"], catalog):
        return t
    g = _GLUE_RE.match(t)
    if g:
        alt = f"{g['sign']}{g['qty']} {t[g.end():]}"
        m = ITEM_RE.match(alt)
        if m and _known(m["product"], catalog):
            return alt
    m = _QTY_AFTER_RE.match(t)
    if m and _whole(m["product"], catalog):
        return f"{m['qty']} {m['product']}"
    return t if ITEM_RE.match(t) else None


def _split_items(text: str, catalog) -> list[str]:
    """« 12 DIV + 5 MSX », « 12 DIV, 5 MSX », « 12 DIV 5 MSX » → un produit par morceau. Rien n'est coupé dans
    des parenthèses (« 12 MSX (5 banane, 7 fraise) ») ; sans séparateur, la ligne n'est coupée à une quantité que
    si chaque morceau est un produit du catalogue (« 12 MSX banane 5 fraise » reste un seul produit)."""
    depth, parts, cur = 0, [], ""
    for ch in text:
        depth += ch == "("
        depth -= ch == ")" and depth > 0
        if depth == 0 and ch in "+,;":
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    parts = [" ".join(p.split()) for p in parts if p.strip()]
    if len(parts) > 1 and all(_item(p, catalog) for p in parts):
        return parts
    whole = " ".join(text.split())
    if "(" in whole:
        return [whole]
    tokens = whole.split()
    cuts = [i for i in range(1, len(tokens)) if re.fullmatch(r"[-−]?\d{1,3}", tokens[i])
            and not re.fullmatch(r"[-−]?\d{1,3}", tokens[i - 1])]
    if cuts:
        bounds = [0, *cuts, len(tokens)]
        pieces = [" ".join(tokens[a:b]) for a, b in zip(bounds, bounds[1:])]
        fixed = [_item(p, catalog) for p in pieces]
        if all(fixed) and all(_whole(ITEM_RE.match(f)["product"], catalog) for f in fixed):
            return pieces
    return [whole]


def atoms(line: str, catalog, livreur_names: list[str], livreurs: list[dict]) -> list[str]:
    """Une ligne écrite n'importe comment → les lignes du format : livreur, « box N », produits, « cash N »."""
    line = re.sub(r"(?<=\d)\s*balles?\b", "€", " ".join(line.split()), flags=re.I)
    line = re.sub(r"\b(box|cash)(?=\d)", r"\1 ", line, flags=re.I)
    out: list[str] = []
    # Le livreur en tête (« Livreur A box 1 12 DIV », « Livreur A : 12 DIV »)
    if not resolve_livreur(line.rstrip(" :"), livreur_names, livreurs)[0]:
        tokens = line.split()
        exact = {_key(x) for x in list(livreur_names) + [u.get("display_name") or "" for u in livreurs] if x}
        for k in range(min(4, len(tokens) - 1), 0, -1):
            head = " ".join(tokens[:k]).rstrip(":").strip()
            if _key(head) in exact:
                out.append(head)
                line = " ".join(tokens[k:]).lstrip(": ")
                break
    else:
        return [line.rstrip(" :")]
    cash = []
    for m in list(CASH_IN_RE.finditer(line)):
        cash.append(m.group(0).strip())
    rest = CASH_IN_RE.sub(" ", line) if cash else line
    boxes = [m.group(0).strip(" ,;") for m in BOX_IN_RE.finditer(rest)]
    rest = " ".join(BOX_IN_RE.sub(" ", rest).split()).strip(" ,;:")
    out += boxes
    if rest:
        out += [_item(p, catalog) or p for p in _split_items(rest, catalog)] if rest[:1].isdigit() or rest[:1] in "-−+xX×" \
            or UNLOAD_RE.match(rest) or _item(rest, catalog) else [rest]
    for c in cash:
        m = CASH_RE.match(c) or CASH_AFTER_RE.match(c)
        out.append(f"cash {m['amount']}" if m else c)
    return out or [line]


def parse(lines: list[str], catalog, livreur_names: list[str], livreurs: list[dict],
          boxes: tuple[str, ...]) -> Parsed:
    out = Parsed()
    current: Block | None = None
    box: str | None = None
    from bot.services.sales import strip_marks

    expanded = [(n, a) for n, raw in lines if strip_marks(raw) for a in atoms(strip_marks(raw), catalog, livreur_names,
                                                                             livreurs)]
    for n, raw in expanded:
        line = raw.strip()
        if not line:
            continue
        m = BOX_RE.match(line)
        if m:
            box = resolve_box(m["num"], boxes)
            if box is None:
                out.errors.append(f"ligne {n} : box inconnu « {line} » (box : {', '.join(boxes)})")
            elif current is not None:
                current.box = box
            continue
        m = CASH_RE.match(line)
        if m:
            if current is None:
                current = _unnamed(out, box)
            current.cash += float(m["amount"].replace(",", "."))
            continue
        m = ITEM_RE.match(line)
        if m:
            if current is None:
                current = _unnamed(out, box)
            match = catalog.match(m["product"]) if catalog else None
            product = match.product["name"] if match and match.product else None
            qty = int(m["qty"])
            if product is None:
                out.errors.append(f"ligne {n} : produit inconnu « {m['product']} »")
            elif qty <= 0:
                out.errors.append(f"ligne {n} : quantité à 0")
            else:
                known = list(match.product.get("variants") or [])
                found = variants_svc.found_in(m["product"], known) if known else []
                odd = variants_svc.leftovers(m["product"], match.product, found) if known else []
                if odd:
                    out.warnings.append(f"ligne {n} : goût « {' '.join(odd)} » inconnu pour {product} "
                                        f"(goûts : {', '.join(known)}) — ignoré")
                _add(current.unload if m["sign"] in ("-", "−") else current.load, product, qty, found)
            continue
        if line[:1].isdigit() or line[:1] in "-−+":
            out.errors.append(f"ligne {n} : « {line} » — attendu : quantité puis produit (ex. 12 DIV, ou -2 MSX)")
            continue
        name, user = resolve_livreur(line, livreur_names, livreurs)
        if name is None:
            out.errors.append(f"ligne {n} : livreur inconnu « {line} »")
            current = None
            continue
        current = Block(name, user, box)
        out.blocks.append(current)
    # Livreur oublié (produits avant tout nom) ou box oublié : pas une erreur, le bot le demande par boutons.
    out.blocks = [b for b in out.blocks if not b.empty()]
    return out


def _unnamed(out: Parsed, box: str | None) -> Block:
    block = Block(None, None, box)
    out.blocks.append(block)
    return block


def missing(blocks: list[dict]) -> tuple[str, int] | None:
    """Première chose à demander : (« livreur » | « box », n° du bloc), ou None si tout est là."""
    for i, b in enumerate(blocks):
        if not b.get("livreur"):
            return "livreur", i
        if (b.get("load") or b.get("unload")) and not b.get("box"):
            return "box", i
    return None
