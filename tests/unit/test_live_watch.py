"""The plain-code parts of the live watch. No network, no model."""

from __future__ import annotations

from pullsheet.live import feed, reader, sources
from pullsheet.recalls.parse import parse_record

FDA = "https://www.fda.gov/safety/recalls-market-withdrawals-safety-alerts"


def test_fsis_listing_is_absolute_and_lists_each_notice_once():
    page = ("[Food Safety](/food-safety)\n"
            "[ALERT: Acme Recalls... See more details](/recalls-alerts/acme-recalls-beef)\n"
            "[Acme Recalls Beef Products](/recalls-alerts/acme-recalls-beef)\n")
    assert sources.list_items("fsis", page) == [
        {"url": "https://www.fsis.usda.gov/recalls-alerts/acme-recalls-beef",
         "title": "Acme Recalls Beef Products"}]


def test_fda_listing_keeps_food_and_skips_drugs():
    page = (f"| 12/01/2026 | [Acme]({FDA}/acme-recalls-cereal) | Cereal | Food & Beverages "
            f"| Choking hazard | Acme Inc |\n"
            f"| 12/01/2026 | [Pharma]({FDA}/pharma-recalls-injection) | Injection | Drugs "
            f"| Glass | Pharma Ltd |\n"
            f"[Additional information about recalls]({FDA}/additional-information-about-recalls)\n")
    assert [item["url"] for item in sources.list_items("fda", page)] == [
        f"{FDA}/acme-recalls-cereal"]


def test_fda_row_with_no_product_type_is_kept():
    # Widen, never narrow: an empty type cell is not proof that it is not food.
    page = f"| | [Herbs Co]({FDA}/herbs-co-recalls-powder) | Neem powder | | Salmonella | Herbs Co |\n"
    assert len(sources.list_items("fda", page)) == 1


def test_state_page_unwraps_mailing_list_links_and_drops_tracking():
    page = ("Last Update: October 23, 2026\n"
            "[WinCo Foods Issues Allergy Alert | FDA](https://links-2.govdelivery.com/CL0/"
            "https:%2F%2Fwww.fda.gov%2Fsafety%2Frecalls-market-withdrawals-safety-alerts"
            "%2Fwinco-hoagie-rolls/1/0101-abc/XYZ=452)\n"
            f"[KIND Recalls Granola | FDA]({FDA}/kind-granola?utm_medium=email)\n"
            "[Learn more about food recalls](https://doh.wa.gov/food-safety/recalls/about)\n")
    items = sources.list_items("wa_doh", page)
    assert [item["url"] for item in items] == [f"{FDA}/winco-hoagie-rolls", f"{FDA}/kind-granola"]
    assert items[1]["title"] == "KIND Recalls Granola"


def test_a_notice_already_in_the_baseline_has_the_same_address_on_every_page():
    # The state page and the FDA page link the same notice differently; the
    # baseline is keyed on the cleaned address, so it is one notice, not two.
    direct = sources.clean_url(f"{FDA}/kind-granola/", FDA)
    tracked = sources.clean_url(f"{FDA}/kind-granola?utm_source=govdelivery", "https://doh.wa.gov")
    assert direct == tracked


def test_a_code_that_is_not_on_the_page_is_dropped():
    fields = {"products": [{"description": "Cereal", "upcs": ["0 12345 67890 5", "9 99999 99999 9"],
                            "lot_codes": ["AB123"], "item_codes": []}]}
    dropped = reader.verify_codes(fields, "UPC 0-12345-67890-5, lot code ab123.")
    assert fields["products"][0]["upcs"] == ["0 12345 67890 5"]
    assert fields["products"][0]["lot_codes"] == ["AB123"]
    assert [d["code"] for d in dropped] == ["9 99999 99999 9"]


def test_codes_are_handed_to_sifts_own_parser():
    info = reader.code_info({"upcs": ["0 12345 67890 5"], "lot_codes": ["L2345A", "L2346B"],
                             "item_codes": [], "date_codes": ["12/01/2027"]})
    parsed = parse_record("Toasted oat cereal 12 oz", info)
    assert "012345678905" in parsed["upcs"]
    assert {"L2345A", "L2346B"} <= set(parsed["lots"])
    assert parsed["unparsed"] is False


def test_a_product_with_no_codes_stays_unparsed_so_it_can_only_be_held():
    parsed = parse_record("Broccoli sprouts", reader.code_info(
        {"upcs": [], "lot_codes": [], "item_codes": [], "date_codes": []}))
    assert parsed["unparsed"] is True


def test_meat_and_poultry_notices_are_never_in_the_data_feed():
    result = feed.check("Any Meat Company", "fsis")
    assert result["in_feed"] is False and result["feed_records"] == 0


def test_notice_text_keeps_the_notice_and_drops_the_navigation():
    page = "[Home](/)\n" * 200 + "# Acme Recalls Cereal\n\nLot 12345 is affected.\n"
    assert sources.main_text(page).startswith("# Acme Recalls Cereal")
