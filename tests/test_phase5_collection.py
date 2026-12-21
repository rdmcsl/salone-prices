"""Offline fixtures only: never publish synthetic records."""
import csv
from datetime import date
from decimal import Decimal
import io
import unittest
from pricewatch.collect import REQUIRED, adapt, adapt_npra, RESOURCE, ResourceRedirect, MAX_BYTES
from pricewatch.model import validate, report
from pricewatch.catalog import PRODUCTS

DAY = date(2026, 12, 21)
BASE = dict(date="2026-12-15", admin2="Western Urban", market="Freetown",
            market_id="1772", commodity="Rice (imported)", commodity_id="64", unit="KG",
            priceflag="actual", pricetype="Retail", currency="SLL", price="16000")


def fixture(*rows):
    s = io.StringIO()
    w = csv.DictWriter(s, fieldnames=sorted(REQUIRED))
    w.writeheader()
    w.writerows(rows)
    return s.getvalue().encode()


def parse(*rows):
    return adapt(fixture(*rows), date(2026, 1, 1), DAY)


class CollectionTest(unittest.TestCase):
    def test_currency_source_and_canonical_unit(self):
        rows, stats = parse(BASE)
        self.assertEqual(stats["candidate_rows"], 1)
        self.assertEqual(rows[0]["source_url"], RESOURCE)
        self.assertEqual(rows[0]["currency"], "SLL")
        self.assertEqual(validate(rows[0], DAY)["price_sle"], Decimal("16"))
        self.assertEqual(rows[0]["unit"], "kg")

    def test_sle_not_divided_again(self):
        rows, _ = parse(dict(BASE, currency="SLE", price="16"))
        self.assertEqual(validate(rows[0], DAY)["price_sle"], Decimal("16"))

    def test_locations_not_inferred(self):
        rows, stats = parse(dict(BASE, market="Bo", market_id="341", admin2="Bonthe"),
                            dict(BASE, market="Bombali", market_id="349", admin2="Bombali"))
        self.assertEqual(rows, [])
        self.assertEqual(stats["unmapped"], 2)

    def test_ambiguous_or_unusable_values_are_excluded(self):
        rows, stats = parse(dict(BASE, unit="50 KG"), dict(BASE, currency="NLE"),
                            dict(BASE, priceflag="forecast"), dict(BASE, date="2026-12-22"),
                            dict(BASE, price="0"), dict(BASE, pricetype="Wholesale"))
        self.assertEqual(rows, [])
        self.assertEqual(stats["unmapped"], 1)
        self.assertEqual(stats["non_actual"], 2)
        self.assertEqual(stats["invalid"], 2)
        self.assertEqual(stats["outside_window"], 1)

    def test_conflict_and_exact_duplicate(self):
        rows, stats = parse(BASE, BASE, dict(BASE, price="17000"))
        self.assertEqual(rows, [])
        self.assertEqual(stats["duplicates"], 1)
        self.assertEqual(stats["conflict_series"], 1)

    def test_vegetable_oil_not_generic_oil(self):
        rows, _ = parse(dict(BASE, commodity="Oil (vegetable)", commodity_id="96", unit="L"))
        self.assertEqual(rows[0]["product_code"], "vegetable-oil-l")
        self.assertIn(("vegetable-oil-l", "Vegetable oil", "Food", "litre"), PRODUCTS)

    def test_npra_effective_date_and_national_scope(self):
        body = "<h2>Official petroleum prices</h2><div>Effective date</div><div>28 October 2026</div>"
        for label, price in [("Petrol", "40"), ("Diesel", "45"), ("Kerosene", "44.24"), ("Fuel Oil", "33.59")]:
            body += "".join("<span>"+x+"</span>" for x in [label, "Official", "NLe", price, "per", "Litre"])
        body += "<h2>How we help the public</h2>"
        rows, stats = adapt_npra(body.encode(), date(2026, 1, 1), DAY)
        self.assertEqual(stats["effective_date"], "2026-10-28")
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]["market_code"], "national")
        self.assertEqual(rows[0]["price_type"], "official")
        self.assertEqual(validate(rows[2], DAY)["price_sle"], Decimal("44.24"))
        with self.assertRaises(ValueError):
            validate(dict(rows[0], price_type="retail"), DAY)
        with self.assertRaises(ValueError):
            adapt_npra(body.replace("NLe", "USD").encode(), date(2026, 1, 1), DAY)
        with self.assertRaises(ValueError):
            adapt_npra(body.replace("28 October 2026", "28 October 2027").encode(), date(2026, 1, 1), DAY)

    def test_schema_and_redirect_fail_closed(self):
        with self.assertRaises(ValueError):
            adapt(b"name,price\nrice,5", DAY, DAY)
        with self.assertRaises(ValueError):
            ResourceRedirect().redirect_request(None, None, 302, "", {}, "https://example.org/evil")

    def test_weekly_comparison_has_prior_citation_and_no_stale_baseline(self):
        row = dict(product_code="rice-imported-kg", market_code="freetown",
                   price_type="retail", commodity="Imported rice", market="Freetown",
                   district="Western Area Urban", unit="kg", category="Food",
                   source_name="WFP", source_code="wfp-hdx", source_url=RESOURCE)
        latest = dict(row, observed_on=date(2026, 12, 18), price_sle=Decimal("20"))
        prior = dict(row, observed_on=date(2026, 12, 10), price_sle=Decimal("16"))
        result = report([latest, prior], DAY)["current"][0]
        self.assertEqual(result["change_pct"], 25)
        self.assertEqual(result["change_nle"], 4)
        self.assertEqual(result["previous_sources"][0]["source_url"], RESOURCE)
        old = dict(prior, observed_on=date(2026, 9, 15))
        result = report([latest, old], DAY)["current"][0]
        self.assertEqual(result["status"], "BASELINE")
        self.assertIsNone(result["change_pct"])
        self.assertFalse(report([old], DAY)["current"])


if __name__ == "__main__":
    unittest.main()
