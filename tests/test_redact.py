"""PII masking runs before extraction and leaves nothing behind (synthetic text, invented names)."""
import pytest

pytest.importorskip("spacy")

from etl.pipelines.ltb_order_details import count_schedule_units, parse  # noqa: E402
from etl.redact import party_names, persons_left, redact, shapes_left  # noqa: E402

L_ORDER = """Order under Section 69
Residential Tenancies Act, 2006
Citation: Maplecrest Holdings Inc. v Okonkwo, 2026 ONLTB 12345
Date: 2026-02-03
File Number: LTB-L-012345-25
In the matter of: 1204, 55 Example Street
Toronto ON M4N9Z6

Between:
Maplecrest Holdings Inc.
Landlord
And
Adaeze Okonkwo and Wei Li
Tenants
Maplecrest Holdings Inc. (the 'Landlord') applied for an order to terminate the tenancy and evict
Adaeze Okonkwo and Wei Li (the 'Tenants') because the Tenants did not pay the rent that the Tenants owe.
This application was heard by videoconference on January 20, 2026.
The Landlord's legal representative, D. Alton, and the Tenant OKONKWO attended the hearing. Ms. Li did not attend.
Unit 1204 and apartment #7 were inspected by Priya Raman. Li said the rent of $1,850.00 was owed.
Determinations:
1. The Tenants owe $5,550.00 in arrears.
"""

T_ORDER = """Citation: Starecky v Acme Rentals Ltd, 2026 ONLTB 222
File Number: LTB-T-000222-25
Between:
Ann Starecky
Tenant
and
Acme Rentals Ltd
Landlord
The application was heard by videoconference. The Tenant Starecky attended.
"""

NAMES = ["Okonkwo", "OKONKWO", "Adaeze", "Wei Li", "Alton", "Priya", "Raman", "Maplecrest", "Starecky", "Ann "]


def test_names_and_units_are_masked_and_role_words_kept():
    red, counts = redact(L_ORDER)
    for n in NAMES[:8]:
        assert n not in red, n
    assert " Li " not in red and "Ms. Li" not in red
    assert "1204" not in red and "#7" not in red and "55 Example" not in red
    assert "the Tenants did not pay" in red and "Landlord's legal representative" in red
    assert counts["unit"] >= 2 and counts["party_block"] == 1
    assert persons_left(red) == [] and shapes_left(red) == 0


def test_masking_does_not_change_what_the_rules_extract():
    red, _ = redact(L_ORDER)
    before, after = parse(L_ORDER, ["L1"]), parse(red, ["L1"])
    for k in ("hearing", "arrears", "rent", "outcome", "grounds"):
        assert before.get(k) == after.get(k), k
    assert after["hearing"] == "video" and after["arrears"] == 5550.0


def test_tenant_applications_name_the_tenant_first():
    tenants, landlords = party_names(T_ORDER)
    assert "Ann Starecky" in tenants and "Starecky" in tenants and "Acme Rentals Ltd" in landlords
    red, _ = redact(T_ORDER)
    assert "Starecky" not in red and "Acme Rentals" not in red
    assert "heard by videoconference" in red   # a reversed party block never swallows the body


def test_units_are_still_counted_after_masking():
    text = ("Schedule 1 - Units affected\n100 Example Avenue, Toronto ON\n101\n102\n1503\nUnit 7B\n"
            "Schedule 2 - Other\n")
    red, counts = redact(text)
    assert "1503" not in red and "7B" not in red
    assert count_schedule_units(red) == count_schedule_units(text) == 4


def test_layout_lines_survive_masking_so_long_schedules_count_fully():
    # spaCy tagged "Order Page 4" and schedule headings as PERSON in real orders, which cut unit counts
    # short (714 -> 367 units in one order). Page footers and headings are kept; units are still masked.
    units = "\n".join(str(n) for n in range(101, 121))
    text = ("Schedule 1 - Units Affected by this Order\n17 Example Boulevard, Toronto, ON, M4V 9Z5\n"
            f"{units}\nFile Number: LTB-L-990005-24\nOrder Page 4 of 15\n{units.replace('1', '2', 1)}\n"
            "Schedule 2 - Tenants who are Affected by this Order\n")
    red, _ = redact(text)
    assert "Order Page 4 of 15" in red and "Schedule 1 - Units Affected by this Order" in red
    assert "115" not in red
    assert count_schedule_units(red) == count_schedule_units(text) == 40
