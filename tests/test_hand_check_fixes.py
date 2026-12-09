"""Errors found by the 60-order check of 2026-12-04 (data/nlp/review), one test each.
Synthetic text with invented names; the wording copies the patterns seen in real orders."""
import pytest

from etl.pipelines.ltb_order_details import garbled, parse, tenant_attended

HEAD = ("Order under Section 69\nIn the matter of: [ADDRESS] M6E\nBetween:\n[LANDLORD]\nLandlord\nAnd\n[TENANT]\n"
        "Tenant\n[LANDLORD] (the 'Landlord') applied for an order to terminate the tenancy and evict [TENANT] "
        "(the 'Tenant') because the Tenant did not pay the rent that the Tenant owes.\n")


@pytest.mark.parametrize("sentence, expected", [
    ("The Landlord's Representative, [LANDLORD], and the Tenant were present.", True),
    ("The following parties participated in the mediation: The Landlord's representative, [PERSON] and the "
     "Tenant, [TENANT].", True),
    ("[PERSON] appeared as agent for the Landlord. [TENANT] appeared on behalf of both Tenants.", True),
    ("[TENANT] attended the meeting on behalf of both Tenants and was self-represented.", True),
    ("The Landlord and the Tenant, E. [TENANT], attended the hearing.", True),
    ("The Tenant, the Landlord's agent, [PERSON], and the Landlord's legal representative, [PERSON], attended "
     "the hearing.", True),
    ("Only the Tenant, who was joined by the other Tenant not named in the Application, [PERSON], attended the "
     "hearing. As of 9.31 a.m., the Landlord was not present.", True),
    ("Only the legal representative attended for the Co-op. As of 11:19 am, the Co-op Member was not present "
     "or represented at the hearing.", False),
    ("Neither the Landlord nor the Tenant were present or represented at the hearing.", False),
    ("Only the Landlord's representative attended the hearing. As of 9:30 a.m., the Tenants were not present.", False),
    ("The Landlord's Representative and the Tenant, [TENANT] (RA), attended the hearing. As of 3:33 p.m., the "
     "other named Tenant was not present.", True),
    ("The application was resolved through Online Dispute Resolution.", None),
])
def test_attendance_wordings(sentence, expected):
    low = (HEAD + "This application was heard by videoconference on April 27, 2026.\n" + sentence +
           "\nDeterminations:\n1. The lawful rent is $1,000.00.").lower()
    assert tenant_attended(low) is expected


def test_consent_not_triggered_by_immediately_or_an_old_mediated_settlement():
    body = HEAD + ("because the Tenant did not meet a condition specified in the mediated settlement signed by the "
                   "parties. It is ordered that: 1. The stay of the order is lifted immediately.")
    assert parse(body, ["L4"])["consent"] is False
    assert parse(HEAD + "The parties before the LTB consented to the following order: It is ordered that: 1.",
                 ["L4"])["consent"] is True


def test_non_voidable_order_is_not_voidable():
    body = HEAD + ("9. The parties agreed to a final, non-voidable eviction order. Therefore, the Tenants do not "
                   "have the option to void the order by paying the arrears. It is ordered on consent that: "
                   "1. The tenancy between the Landlord and the Tenants is terminated.")
    out = parse(body, ["L1"])
    assert out["voidable"] is False and out["outcome"] == "eviction"


def test_money_wordings():
    assert parse(HEAD + "It is ordered on consent that: 1. The Tenant shall pay to the Landlord $1, 314.72 for "
                 "arrears of rent up to April 30, 2026, and costs.", ["L1"])["arrears"] == 1314.72
    assert parse(HEAD + "3. The Tenant shall pay to the Landlord $3,697.48, which represents the arrears of rent "
                 "and costs.", ["L4"])["arrears"] == 3697.48
    assert parse(HEAD + "The Tenant failed to pay to the Landlord the lawful rent of $1,561.38 in full.",
                 ["L4"])["rent"] == 1561.38


def test_grounds_coop_charges_and_negligent_damage():
    coop = ("The Co-op applied for an order to end the occupancy because the Co-op Member did not pay the regular "
            "monthly housing charges that the Co-op Member owes and persistently failed to pay the regular monthly "
            "housing charges on the date. Determinations: It is ordered that:")
    assert set(parse(coop, ["C1", "C2"])["grounds"]) == {"nonpayment", "persistentlate"}
    dmg = ("applied for an order because the Tenants have wilfully or negligently caused damage to the premises. "
           "It is ordered that:")
    assert "damage" in parse(dmg, ["L2"])["grounds"]


def test_glyph_code_text_is_sent_to_ocr():
    assert garbled("/0/1/2/3/1/4/5/i255/7/8/9/i255/10/11 /15/9 /16/1/9/i255\n/17/18/19/20/21/22/23/19/24/25")
    assert not garbled("This application was heard by videoconference on April 27, 2026. Page 1/2")


# ---------------------------------------------------------------- masking gaps (needs spaCy)
def _redact():
    pytest.importorskip("spacy")
    from etl.redact import redact
    return redact


def test_discontinuance_form_fields_are_masked():
    form = ("REQUEST FOR A DISCONTINUANCE ORDER WITHOUT A HEARING\n1. I , am the Landlord\nOrder under Section 74(2)\n"
            "The Landlord's application is discontinued.\nPage 1 of 1\nQUENTIN HARLOWE\nLTB-L-990001-26\n28/02/2026\n"
            "[UNIT], 41 BRAMBLEWOOD AVE, TORONTO, ON, M4K9Z8\nOAKVALE HOLDINGS PARTNERSHIP\nWINIFRED STROUD\n"
            "Ottilie Marchbanks April 24, 2026\n")
    red, _ = _redact()(form)
    for leaked in ("HARLOWE", "BRAMBLEWOOD", "M4K9Z8", "STROUD", "Marchbanks"):
        assert leaked not in red
    assert "LTB-L-990001-26" in red and "discontinued" in red


def test_split_matter_line_keeps_only_the_postal_area():
    text = ("File Number: LTB-L-990002-25\nIn the matter \nof: \n908, 77 HAWTHORNE DR \nSCARBOROUGH ON M1K9Z9 \n"
            "Between: \n[LANDLORD] \nLandlord \nAnd \n[TENANT] \nTenant \n")
    red, _ = _redact()(text)
    assert "HAWTHORNE" not in red and "M1K9Z9" not in red and "908" not in red and "M1K" in red


def test_names_next_to_masks_roles_and_date_issued_are_masked():
    text = ("Stellan Oduya appeared as agent for the Landlord.\nThe Landlord's Legal Representative Corwin Halvey "
            "and the Tenant attended the hearing.\nThe Landlord amended the application to remove the other Tenant, "
            "Brannoch Tessaly from the L1 application.\nThe Landlord's Manager of Supports, Philippa Wrenfield, also "
            "attended as witness.\nMarch 6, 2026 ____\nDate Issued \n \n    Rosalind Quintero \nMember, Landlord and "
            "Tenant Board\n")
    red, _ = _redact()(text)
    for leaked in ("Oduya", "Halvey", "Brannoch", "Tessaly", "Wrenfield", "Quintero"):
        assert leaked not in red, leaked
    assert "Member, Landlord and Tenant Board" in red and "the Tenant attended the hearing" in red


def test_l5_tenant_schedule_and_unit_address_rows_are_masked():
    text = ("the following parties attended the hearing: 202 - T. Varga; 514 - Ilse Brandvold.\n"
            "this order does not apply to the following units: 0106, 0111, 0204 and 1011.\n"
            "Schedule 2 - Tenants who are Affected by this Order:\nVarga, Tibor\nBrandvold, Ilse\n"
            "Schedule 3 - Ordered Rent Increase Above the Guideline\n"
            "0101, 24 Larchmere Road 3.00% 3.00% 2.70% 2.70% 10 8.70%\n")
    red, _ = _redact()(text)
    for leaked in ("Varga", "Brandvold", "Larchmere", "0106", "1011", "0101", "202 -", "514 -"):
        assert leaked not in red, leaked
    assert "3.00% 3.00% 2.70%" in red
