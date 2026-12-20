"""Lecture du récap de ventes (/ventes)."""
from bot.services import sales
from bot.services.catalog import Catalog

CAT = Catalog([{"id": 1, "name": "US", "aliases": []}, {"id": 2, "name": "DIV", "aliases": ["divin"]},
               {"id": 3, "name": "MSX", "aliases": []}])
USERS = [{"id": "u-a", "display_name": "Livreur A"}]
NAMES = ["Livreur A", "Livreur B"]


def test_parse_cash_by_default_and_cb_or_virement_anywhere():
    text = ("/ventes\nLivreur A\n2 US 60\nCB 1 divin 30€\n\n"
            "b\n3 x MSX 90\n1 virement US 30 euros\n2 US CB 60\nEspèces 1 US 30")
    out = sales.parse(text, CAT, NAMES, USERS)
    assert out.errors == []
    assert [(b.livreur, b.user["id"] if b.user else None) for b in out.blocks] == [("Livreur A", "u-a"), ("Livreur B", None)]
    assert out.blocks[0].lines == [{"pay": "especes", "q": 2, "p": "US", "x": 60.0},
                                   {"pay": "virement", "q": 1, "p": "DIV", "x": 30.0}]
    assert out.blocks[1].lines == [{"pay": "especes", "q": 3, "p": "MSX", "x": 90.0},
                                   {"pay": "virement", "q": 1, "p": "US", "x": 30.0},
                                   {"pay": "virement", "q": 2, "p": "US", "x": 60.0},
                                   {"pay": "especes", "q": 1, "p": "US", "x": 30.0}]
    assert out.count == 6


def test_parse_reports_every_problem():
    text = "2 US 60\nLivreur Z\nLivreur A\n2 KT 60\nCB 1 US 35\nCB deux US\n2 US\n"
    out = sales.parse(text, CAT, NAMES, USERS)
    assert out.errors == [
        "ligne 1 : écris d'abord le nom du livreur (ex. « Livreur A »)",
        "ligne 2 : livreur inconnu « Livreur Z »",
        "ligne 4 : produit inconnu « KT »",
        "ligne 5 : prix 35 € — les prix vont de 10 en 10 €",
        "ligne 6 : « CB deux US » — attendu : quantité, produit, prix (ex. 2 US 60, ou CB 2 US 60)",
        "ligne 7 : « 2 US » — attendu : quantité, produit, prix (ex. 2 US 60, ou CB 2 US 60)",
    ]


def test_parse_accepts_free_products():
    out = sales.parse("Livreur A\n1 US 0\n2 DIV 0€\nCB 1 MSX 0", CAT, NAMES, USERS)
    assert out.errors == []
    assert [(line["p"], line["x"], line["pay"]) for line in out.blocks[0].lines] == [
        ("US", 0.0, "especes"), ("DIV", 0.0, "especes"), ("MSX", 0.0, "virement")]


def test_target_night_for_a_late_recap():
    from datetime import date

    wed = date(2026, 10, 7)                                   # nuit du mercredi 7 au jeudi 8
    assert sales.target_night("lundi", wed) == date(2026, 10, 5)
    assert sales.target_night("Mardi", wed) == date(2026, 10, 6)
    assert sales.target_night("mercredi", wed) == wed         # le jour même : la nuit en cours
    assert sales.target_night("jeudi", wed) == date(2026, 10, 1)   # le jeudi d'avant
    assert sales.target_night("dim", wed) == date(2026, 10, 4)
    assert sales.target_night("hier", wed) == date(2026, 10, 6)
    assert sales.target_night("aujourd’hui", wed) == wed
    assert sales.target_night("demain", wed) is None and sales.target_night("lu", wed) is None


def test_preview_total_hides_zero_parts():
    from bot import texts

    only_cash = [{"livreur": "Livreur A", "lines": [{"pay": "especes", "q": 2, "p": "US", "x": 60.0}]}]
    text = texts.sales_preview(only_cash, "Lundi").replace("\xa0", " ")
    assert "Total : 💵 espèces 60 € — 1 ligne" in text and "virement" not in text
    gift = [{"livreur": "Livreur A", "lines": [{"pay": "especes", "q": 1, "p": "US", "x": 0.0}]}]
    assert "Total : 🎁 tout offert — 1 ligne" in texts.sales_preview(gift, "Lundi")


def test_parse_address_before_colon():
    text = ("Livreur A :\n12 rue de la Paix 75002 Paris :2  US  100\n8 av. Foch Créteil : CB 1 divin 50€\n"
            ": 1 MSX 50\nb : 1 US 50\nLivreur A: 1 MSX 40")
    out = sales.parse(text, CAT, NAMES, USERS)
    assert out.errors == []
    assert [b.livreur for b in out.blocks] == ["Livreur A", "Livreur B"]
    assert out.blocks[0].lines == [
        {"pay": "especes", "q": 2, "p": "US", "x": 100.0, "a": "12 rue de la Paix 75002 Paris"},
        {"pay": "virement", "q": 1, "p": "DIV", "x": 50.0, "a": "8 av. Foch Créteil"},
        {"pay": "especes", "q": 1, "p": "MSX", "x": 50.0},
        {"pay": "especes", "q": 1, "p": "MSX", "x": 40.0}]
    assert out.blocks[1].lines == [{"pay": "especes", "q": 1, "p": "US", "x": 50.0}]


def test_parse_address_line_errors():
    out = sales.parse("Livreur A\n12 rue X : deux US\n5 rue Y : 1 KT 50", CAT, NAMES, USERS)
    assert out.errors == [
        "ligne 2 : « 12 rue X : deux US » — attendu : adresse : quantité, produit, prix (ex. 12 rue de la Paix : 2 US 60)",
        "ligne 3 : produit inconnu « KT »"]


def test_parse_address_alone_on_the_line_above():
    text = ("Livreur A\n27 rue Marchand Orly 94360\n1 US 60€\n8 av. Foch\nCréteil 94000\nCB 2 MSX 100\n"
            "1 US 30\nb\n75011\n1 divin 50")
    out = sales.parse(text, CAT, NAMES, USERS)
    assert out.errors == []
    assert out.blocks[0].lines == [{"pay": "especes", "q": 1, "p": "US", "x": 60.0, "a": "27 rue Marchand Orly 94360"},
                                   {"pay": "virement", "q": 2, "p": "MSX", "x": 100.0, "a": "8 av. Foch, Créteil 94000"},
                                   {"pay": "especes", "q": 1, "p": "US", "x": 30.0}]
    assert out.blocks[1].lines == [{"pay": "especes", "q": 1, "p": "DIV", "x": 50.0, "a": "75011"}]


def test_parse_address_alone_never_hides_an_unknown_product():
    out = sales.parse("Livreur A\n1 villa 60\n2 US 60\n12 rue X 75011\nLivreur B\n2 US 60\n5 rue Y", CAT, NAMES, USERS)
    assert out.errors == ["ligne 2 : produit inconnu « villa »",
                          "ligne 4 : adresse « 12 rue X 75011 » sans vente en dessous (ex. 12 rue de la Paix 75002, puis 2 US 60)",
                          "ligne 7 : adresse « 5 rue Y » sans vente en dessous (ex. 12 rue de la Paix 75002, puis 2 US 60)"]
    assert out.blocks[0].lines == [{"pay": "especes", "q": 2, "p": "US", "x": 60.0}]


def test_parse_address_and_sale_on_one_line_without_colon():
    text = ("Livreur A\n27 rue Marchand Orly 94360 1 US 60€\nCB 8 av. Foch Créteil 2 MSX 100\n"
            "Bât 2 rue X 1 divin 30\nNanterre 1 US 50\n2 US 60\nb\n12 rue Y 75011 1 KT 50")
    out = sales.parse(text, CAT, NAMES, USERS)
    assert out.errors == ["ligne 8 : produit inconnu « KT »"]
    assert out.blocks[0].lines == [{"pay": "especes", "q": 1, "p": "US", "x": 60.0, "a": "27 rue Marchand Orly 94360"},
                                   {"pay": "virement", "q": 2, "p": "MSX", "x": 100.0, "a": "8 av. Foch Créteil"},
                                   {"pay": "especes", "q": 1, "p": "DIV", "x": 30.0, "a": "Bât 2 rue X"},
                                   {"pay": "especes", "q": 1, "p": "US", "x": 50.0, "a": "Nanterre"},
                                   {"pay": "especes", "q": 2, "p": "US", "x": 60.0}]
    # « Livreur B 2 US 60 » sans « : » : le nom du livreur n'est jamais pris pour une adresse ; c'est sa vente.
    out = sales.parse("Livreur A\nLivreur B 2 US 60", CAT, NAMES, USERS)
    assert out.errors == [] and [(b.livreur, b.lines) for b in out.blocks] == [
        ("Livreur B", [{"pay": "especes", "q": 2, "p": "US", "x": 60.0}])]


def test_parse_client_name_before_the_address():
    text = ("Livreur A\nKarim : 27 rue Marchand Orly 94360 1 US 60€\nSarah: 8 av. Foch Créteil 94000\nCB 2 MSX 100\n"
            "Leila : 12 rue de la Paix : 1 divin 30\nYanis : 5 rue Y 1 KT 50\nMo : 3 rue Z")
    out = sales.parse(text, CAT, NAMES, USERS)
    assert out.errors == ["ligne 6 : produit inconnu « KT »",
                          "ligne 7 : adresse « 3 rue Z (Mo) » sans vente en dessous (ex. 12 rue de la Paix 75002, puis 2 US 60)"]
    assert out.blocks[0].lines == [
        {"pay": "especes", "q": 1, "p": "US", "x": 60.0, "a": "27 rue Marchand Orly 94360 (Karim)"},
        {"pay": "virement", "q": 2, "p": "MSX", "x": 100.0, "a": "8 av. Foch Créteil 94000 (Sarah)"},
        {"pay": "especes", "q": 1, "p": "DIV", "x": 30.0, "a": "12 rue de la Paix (Leila)"}]


def test_parse_several_products_and_parentheses():
    text = ("Livreur A\n"
            "Karim : 27 rue Marchand Orly 94360 2 US + 1 DIV 100€\n"        # plusieurs produits, un prix
            "Sarah : 8 av. Foch Créteil 94000 2 US 1 MSX (90€)\n"           # sans « + », prix entre parenthèses
            "Leila : 12 rue de la Paix (1 divin 30€)\n"                    # vente entre parenthèses
            "Yanis : 5 rue Y 94000 2 US 60 + 1 DIV (40)\n"                 # un prix par produit
            "1 US (50)\n"
            "CB 3 MSX + 1 US 120")
    out = sales.parse(text, CAT, NAMES, USERS)
    assert out.errors == []
    assert out.blocks[0].lines == [
        {"pay": "especes", "q": 2, "p": "US", "x": 100.0, "a": "27 rue Marchand Orly 94360 (Karim)"},
        {"pay": "especes", "q": 1, "p": "DIV", "x": 0.0, "a": "27 rue Marchand Orly 94360 (Karim)", "inc": True},
        {"pay": "especes", "q": 2, "p": "US", "x": 90.0, "a": "8 av. Foch Créteil 94000 (Sarah)"},
        {"pay": "especes", "q": 1, "p": "MSX", "x": 0.0, "a": "8 av. Foch Créteil 94000 (Sarah)", "inc": True},
        {"pay": "especes", "q": 1, "p": "DIV", "x": 30.0, "a": "12 rue de la Paix (Leila)"},
        {"pay": "especes", "q": 2, "p": "US", "x": 60.0, "a": "5 rue Y 94000 (Yanis)"},
        {"pay": "especes", "q": 1, "p": "DIV", "x": 40.0, "a": "5 rue Y 94000 (Yanis)"},
        {"pay": "especes", "q": 1, "p": "US", "x": 50.0},
        {"pay": "virement", "q": 3, "p": "MSX", "x": 120.0},
        {"pay": "virement", "q": 1, "p": "US", "x": 0.0, "inc": True}]


def test_parse_several_products_still_blocks_unknown_or_bad_prices():
    out = sales.parse("Livreur A\n2 US + 1 KT 100\n2 US 65 + 1 DIV 40\n2 US 60 + 1 DIV + 1 MSX 40\n1 US 60 + 1 DIV 40",
                      CAT, NAMES, USERS)
    assert out.errors == ["ligne 2 : produit inconnu « KT »", "ligne 3 : prix 65 € — les prix vont de 10 en 10 €",
                          "ligne 4 : « 2 US 60 + 1 DIV + 1 MSX 40 » — attendu : quantité, produit, prix (ex. 2 US 60, ou CB 2 US 60)"]
    assert out.blocks[0].lines == [{"pay": "especes", "q": 1, "p": "US", "x": 60.0},
                                   {"pay": "especes", "q": 1, "p": "DIV", "x": 40.0}]


def test_preview_shows_included_products():
    from bot import texts

    blocks = [{"livreur": "Livreur A", "lines": [{"pay": "especes", "q": 2, "p": "US", "x": 100.0},
                                                 {"pay": "especes", "q": 1, "p": "DIV", "x": 0.0, "inc": True}]}]
    text = texts.sales_preview(blocks, "Lundi").replace("\xa0", " ")
    assert "💵 2 US — 100 €\n💵 1 DIV — compris ci-dessus" in text and "offert" not in text


def test_parse_keeps_good_lines_and_lists_the_bad_ones():
    text = ("Livreur A\n2 US 60\nKarim : 27 rue X 94360 1 KT 50\n8 av. Foch 94000\n1 KT 30\n1 DIV 40\n\n"
            "Livreur Z\n1 US 30\n\nb\n1 MSX 65\n5 rue Y\n1 US 50")
    out = sales.parse(text, CAT, NAMES, USERS)
    assert out.errors == ["ligne 3 : produit inconnu « KT »", "ligne 5 : produit inconnu « KT »",
                          "ligne 8 : livreur inconnu « Livreur Z »",                 # ses lignes partent avec lui
                          "ligne 12 : prix 65 € — les prix vont de 10 en 10 €"]
    assert not out.fatal
    assert [(b.livreur, [line["p"] for line in b.lines]) for b in out.blocks] == [
        ("Livreur A", ["US", "DIV"]), ("Livreur B", ["US"])]
    # Les lignes à réécrire, sous le nom de leur livreur (l'adresse au-dessus d'une vente fausse comprise).
    assert out.todo() == ("Livreur A\nKarim : 27 rue X 94360 1 KT 50\n8 av. Foch 94000\n1 KT 30\n\n"
                          "Livreur Z\n1 US 30\n\nLivreur B\n1 MSX 65")
    assert out.start() is None


def test_parse_corrected_lines_without_the_livreur_name():
    out = sales.parse("Karim : 27 rue X 94360 1 US 50\n1 DIV 30", CAT, NAMES, USERS, start="Livreur A")
    assert out.errors == [] and out.blocks[0].livreur == "Livreur A"
    assert [line["p"] for line in out.blocks[0].lines] == ["US", "DIV"]
    one = sales.parse("Livreur A\n2 US 60\n1 KT 30\n1 KT 40", CAT, NAMES, USERS)
    assert one.start() == "Livreur A" and one.todo() == "Livreur A\n1 KT 30\n1 KT 40"


def test_fix_message_groups_lines_with_their_reason():
    from bot import texts

    out = sales.parse("Livreur A\n2 US 60\nSarah : 8 av. Foch 94000\n1 KT 30\n1 US 65\nLivreur Z\n1 US 30",
                      CAT, NAMES, USERS)
    import re
    why = {}
    for e in out.errors:
        why.setdefault(int(re.match(r"^ligne (\d+) : ", e).group(1)), []).append(e)
    fix = [{"n": n, "livreur": lv, "text": raw, "why": why.get(n, [])} for n, lv, raw in sorted(out.bad)]
    text = texts.sales_fix(fix, out.todo())
    assert "3 erreurs à corriger" in text
    assert ("• Sarah : 8 av. Foch 94000\n   1 KT 30\n   ↳ ❌ « KT » n'est pas dans le catalogue des produits\n\n"
            "• 1 US 65\n   ↳ ❌ prix 65 € : le prix doit être rond (10, 20, 30…)\n\n"
            "• Livreur Z\n   1 US 30\n   ↳ ❌ « Livreur Z » : livreur inconnu, vérifie son nom") in text
    assert "<pre>Livreur A\nSarah : 8 av. Foch 94000\n1 KT 30\n1 US 65\n\nLivreur Z\n1 US 30</pre>" in text


def test_parse_charges_and_paye():
    text = ("Livreur A\n12 rue X : 2 US 100\ncharge = 20 essence\nPaye 100\nCharges: 15,5 € - parking\n"
            "5 rue Y : 1 MSX 50 paye = 30\nb\npayé=40")
    out = sales.parse(text, CAT, NAMES, USERS)
    assert out.errors == []
    assert out.blocks[0].lines == [{"pay": "especes", "q": 2, "p": "US", "x": 100.0, "a": "12 rue X"},
                                   {"pay": "especes", "q": 1, "p": "MSX", "x": 50.0, "a": "5 rue Y"}]
    assert out.blocks[0].expenses == [{"k": "charges", "x": 20.0, "m": "essence"}, {"k": "paye", "x": 100.0, "m": ""},
                                      {"k": "charges", "x": 15.5, "m": "parking"}, {"k": "paye", "x": 30.0, "m": ""}]
    assert out.blocks[1].livreur == "Livreur B" and out.blocks[1].lines == []
    assert out.blocks[1].expenses == [{"k": "paye", "x": 40.0, "m": ""}]
    assert (out.count, out.expense_count) == (2, 5)


def test_parse_expense_errors_and_street_names():
    out = sales.parse("charge = 20\nLivreur A\npaye = 0\n3 rue de la Charge : 1 US 50", CAT, NAMES, USERS)
    assert out.errors == ["ligne 1 : écris d'abord le nom du livreur (ex. « Livreur A »)", "ligne 3 : « paye = 0 » — montant à 0"]
    assert out.blocks[0].lines == [{"pay": "especes", "q": 1, "p": "US", "x": 50.0, "a": "3 rue de la Charge"}]


def test_preview_with_expenses():
    from bot import texts

    blocks = [{"livreur": "Livreur A", "lines": [], "expenses": [{"k": "charges", "x": 20.0, "m": "essence"},
                                                                 {"k": "paye", "x": 100.0, "m": ""}]}]
    text = texts.sales_preview(blocks, "Lundi").replace("\xa0", " ")
    assert "🧾 Charge 20 € — essence\n💸 Paye 100 €" in text
    assert "Dépenses : 🧾 Charge 20 € · 💸 Paye 100 €" in text and "Total :" not in text


async def test_check_marks_each_line(monkeypatch):
    """Vérification pendant la frappe : chaque ligne avec son état et ses raisons en clair."""
    from bot import config, db
    from bot.handlers import sales as h
    from bot.services import sheets

    async def users(**kw):
        return USERS

    async def catalog():
        return CAT

    monkeypatch.setattr(db, "list_users", users)
    monkeypatch.setattr(sheets, "load_catalog", catalog)
    import dataclasses

    config.set_config(dataclasses.replace(config.get(), livreur_names=tuple(NAMES)))
    out = await h.check("Livreur A\n2 US 60\n\n1 KT 30\nCB 1 DIV 40")
    assert [(x["state"], x["why"]) for x in out["lines"]] == [
        ("livreur", []), ("ok", []), ("blank", []), ("bad", ["« KT » n'est pas dans le catalogue des produits"]), ("ok", [])]
    assert (out["count"], out["total"]) == (2, 100.0)


def test_ravi_app_round_and_restock():
    """Appli du ravitailleur : tournée (beaucoup de cash, presque plus de stock) et réassort (sous le seuil,
    quantité proposée pour revenir à deux fois le seuil, coût avec les prix d'achat)."""
    from bot import web_ravi

    score, why = web_ravi._priority({"cash": 420.0, "on_duty": True, "units": 1})
    assert why == ["💶 420 € à récupérer", "📦 presque à court (1)"] and score > 5
    assert web_ravi._priority({"cash": 50.0, "on_duty": True, "units": 9})[1] == []
    assert web_ravi._priority({"cash": 0.0, "on_duty": True, "units": 0})[1] == ["📦 plus rien sur lui"]
    totals = [{"produit": "US", "box": 4, "livreurs": 0, "total": 4, "seuil": 6, "statut": ""},
              {"produit": "DIV", "box": 0, "livreurs": 0, "total": 0, "seuil": 5, "statut": ""},
              {"produit": "MSX", "box": 9, "livreurs": 3, "total": 12, "seuil": 5, "statut": ""}]
    out = web_ravi.restock(totals, {"us": 15.0})
    assert [(a["product"], a["buy"], a["empty"]) for a in out["alerts"]] == [("DIV", 10, True), ("US", 8, False)]
    assert out["cost"] == 8 * 15.0
    assert web_ravi.restock(totals, None)["cost"] is None


def test_parse_forgives_the_usual_typing():
    """L'exploitant : « je passe mon temps à rectifier les adresses, mettre des espaces, revenir à la ligne,
    supprimer le "à" devant le prix pour que le tableau le comprenne ». Tout ça est lu tel quel."""
    cat = Catalog([{"id": 1, "name": "US", "aliases": []}, {"id": 2, "name": "DIV", "aliases": []},
                   {"id": 3, "name": "Black Label", "aliases": []}])

    def one(line: str):
        out = sales.parse("Livreur A\n27 rue de la république 75016 paris\n" + line, cat, NAMES, USERS)
        assert out.errors == [], (line, out.errors)
        return [(x["q"], x["p"], x["x"]) for x in out.blocks[0].lines]

    for line in ("1 US à 50€", "1 US a 50", "1 US pour 50€", "1 US : 50€", "1 US = 50", "1 US au prix de 50",
                 "1 US 50 balles", "1 US,50€", "1US 50€", "1 US50€", "un US 50", "x1 US 50", "US x1 50€", "US 50€"):
        assert one(line) == [(1, "US", 50.0)]
    assert one("1 Black Label à 50€") == [(1, "Black Label", 50.0)]
    assert one("2 US à 50€ + 1 DIV à 30€") == [(2, "US", 50.0), (1, "DIV", 30.0)]
    assert one("CB 1 US à 50€") == [(1, "US", 50.0)]

    def addr(text: str) -> list:
        out = sales.parse("Livreur A\n" + text, cat, NAMES, USERS)
        assert out.errors == [], (text, out.errors)
        return [(x["q"], x["p"], x.get("a")) for b in out.blocks for x in b.lines]

    # espaces oubliés, ville en minuscules : l'adresse arrive propre dans le tableau
    assert addr("27rue de la république75016paris\n1 US 50") == [(1, "US", "27 rue de la république 75016 Paris")]
    # la vente puis l'adresse, sur la même ligne
    assert addr("1 US 50€ 27 rue de la république 75016 paris") == [(1, "US", "27 rue de la république 75016 Paris")]
    # le livreur, l'adresse et la vente sur une seule ligne
    assert addr("Livreur B 27 rue X 75016 1 US 50€") == [(1, "US", "27 rue X 75016")]
    # plusieurs ventes collées sur une ligne
    assert addr("27 rue X 75016 1 US 50€ 12 rue Y 75011 2 DIV 60€") == [(1, "US", "27 rue X 75016"),
                                                                       (2, "DIV", "12 rue Y 75011")]
    # complément d'adresse sur sa propre ligne
    assert addr("27 rue X 75016\nBât B code 1234\n3e étage\n1 US 50") == [(1, "US", "27 rue X 75016, Bât B code 1234, 3e étage")]
    # une ligne de charge garde son « = »
    out = sales.parse("Livreur A\ncharge = 20 essence\n1 US à 50€", cat, NAMES, USERS)
    assert out.errors == [] and out.blocks[0].expenses == [{"k": "charges", "x": 20.0, "m": "essence"}]
    # un vrai inconnu reste signalé
    out = sales.parse("Livreur A\n27 rue X 75016\n1 KT à 50€", cat, NAMES, USERS)
    assert out.errors == ["ligne 3 : produit inconnu « KT »"]


def test_clean_address():
    assert sales.clean_address("27rue de la république75016paris") == "27 rue de la république 75016 Paris"
    assert sales.clean_address(" 8 av. Foch ,, 94000 créteil , ") == "8 av. Foch, 94000 Créteil"
    assert sales.clean_address("3 allée X 94360 bry sur marne") == "3 allée X 94360 Bry sur Marne"
    assert sales.clean_address("27 rue X 94360 (Karim)") == "27 rue X 94360 (Karim)"


def test_fix_of_tells_the_app_how_to_repair_a_line():
    from bot.handlers.sales import fix_of

    assert fix_of("ligne 3 : produit inconnu « KT »") == {"kind": "product", "token": "KT"}
    assert fix_of("ligne 4 : prix 45 € — les prix vont de 10 en 10 €") == {"kind": "price", "value": 45.0}
    assert fix_of("ligne 1 : livreur inconnu « Livreur Z »") == {"kind": "livreur", "token": "Livreur Z"}
    assert fix_of("ligne 1 : écris d'abord le nom du livreur (ex. « Livreur A »)") == {"kind": "need_livreur"}
    assert fix_of("ligne 2 : adresse « 27 rue X » sans vente en dessous (ex. …)") == {"kind": "address"}
    assert fix_of("ligne 5 : « 2 US » — attendu : quantité, produit, prix") == {"kind": "format"}


def test_parse_the_operators_real_recap():
    """Un récap tel que l'exploitant l'écrit (produits remplacés) : prénom du client, deux « : », « a » devant le
    prix, et une coche ✅ au bout de chaque ligne."""
    cat = Catalog([{"id": 1, "name": "US", "aliases": []}, {"id": 2, "name": "DIV", "aliases": ["div d"]},
                   {"id": 3, "name": "MSX", "aliases": []}])
    text = ("/ventes Samedi \nLivreur A \n\nZz: 17 avenue Henri dunant 91200: 1 US a 60€✅\n\n"
            "Genc: 6 rue Reiter à saint Maur: 1 div d a 50€✅\n\nSylvain: 11 Paul Savary brie comte Robert: 1 MSX a 50€✅\n\n"
            "Dams : 2 rue neptune maison alfort : 3 US a 110€✅\n\nVictor : 25 Avenue Corentin Cariou 75019: 1 US  a 50€✅\n\n"
            "48 rue du chemin Vert 75011 : 1 US a 60€✅")
    out = sales.parse(text, cat, NAMES, USERS)
    assert out.errors == []
    assert [(x["q"], x["p"], x["x"], x["a"]) for x in out.blocks[0].lines] == [
        (1, "US", 60.0, "17 avenue Henri dunant 91200 (Zz)"),
        (1, "DIV", 50.0, "6 rue Reiter à saint Maur (Genc)"),
        (1, "MSX", 50.0, "11 Paul Savary brie comte Robert (Sylvain)"),
        (3, "US", 110.0, "2 rue neptune maison alfort (Dams)"),
        (1, "US", 50.0, "25 Avenue Corentin Cariou 75019 (Victor)"),
        (1, "US", 60.0, "48 rue du chemin Vert 75011")]
    assert sales.strip_marks("• ➡️ Livreur A ✔️") == "Livreur A" and sales.strip_marks("1 US 60€ 👍") == "1 US 60€"
