from datetime import date
from decimal import Decimal
import unittest
from pricewatch.comparison import comparison, sponsor_link, matched_history

def record(code, name, unit, city, amount, day="2026-09-15", typ="retail", category="Food"):
    return dict(product_code=code, commodity=name, unit=unit, market_code=city,
                market=("Test Market, Bo" if city.startswith("bo-site-") else city), price_nle=amount, date=day, price_type=typ, category=category,
                sources=[dict(source_name="Verified source",source_url="https://example.org/source")])

class MarketComparisonTests(unittest.TestCase):
    def setUp(self):
        self.rows=[]
        for code,name,unit,ft,kn in [
            ("rice-imported-kg","Imported rice","kg",16,20),
            ("rice-local-kg","Local rice","kg",24,18),
            ("onion-kg","Onion","kg",29,56)]:
            self.rows.extend([record(code,name,unit,"kenema",kn),record(code,name,unit,"freetown",ft)])
        self.rows.append(record("petrol-l","Petrol","litre","national",40,"2026-10-28","official","Fuel"))

    def data(self, **kwargs):
        return comparison(dict(as_of="2026-12-21",history=self.rows),**kwargs)

    def test_missing_bo_not_zero_and_national_separate(self):
        result=self.data()
        self.assertIsNone(result["selected"])
        self.assertEqual(result["rows"],[])
        self.assertEqual(result["indices"][0]["count"],0)
        self.assertIsNone(result["indices"][0]["index"])
        self.assertIsNone(result["indices"][1]["index"])
        self.assertEqual([i["code"] for i in result["indices"]],["bo","freetown"])
        self.assertEqual(result["national"],[])
        self.assertIsNone(result["age"])

    def test_no_cross_date_or_unit_or_official_local_inference(self):
        self.rows += [record("rice-imported-kg","Imported rice","kg","bo-site-a",15,"2026-09-14"),
                      record("rice-local-kg","Local rice","50 kg bag","bo-site-a",15),
                      record("onion-kg","Onion","kg","bo-site-a",15,typ="official")]
        data=self.data()
        self.assertEqual(data["indices"][0]["count"],0)
        self.assertEqual(self.data(selected_date="2026-09-14")["rows"],[])

    def test_exact_week_and_source_safety(self):
        self.rows.append(record("rice-imported-kg","Imported rice","kg","freetown",8,"2026-09-08"))
        invalid=record("rice-local-kg","Local rice","kg","bo-site-a",10)
        invalid["sources"]=[dict(source_name="bad",source_url="javascript:alert(1)")]
        self.rows.append(invalid)
        self.assertEqual(self.data()["rows"],[])
        self.rows.append(record("rice-imported-kg","Imported rice","kg","bo-site-a",12))
        row=self.data()["rows"][0]
        self.assertEqual(row["weekly"]["freetown"],"—")
        self.assertEqual(row["bo_ft"],"-25.0%")
        self.rows.append(record("rice-imported-kg","Imported rice","kg","bo-site-a",10,"2026-09-08"))
        self.assertEqual(self.data()["rows"][0]["weekly"]["freetown"],"+100.0%")

    def test_bo_comparison_and_minimum_basket(self):
        self.rows.append(record("rice-imported-kg","Imported rice","kg","bo-site-a",12))
        result=self.data(product="rice-imported-kg")
        self.assertEqual(result["featured"]["bo_ft_nle"],"-4.00")
        self.assertEqual(result["featured"]["bo_ft"],"-25.0%")
        self.assertIsNone(result["indices"][0]["index"])

    def test_named_bo_requirement_and_complete_one_market(self):
        for code,name,unit,amount in [("rice-imported-kg","Imported rice","kg",16),
                                     ("rice-local-kg","Local rice","kg",24),
                                     ("onion-kg","Onion","kg",29)]:
            self.rows.append(record(code,name,unit,"bo-site-a",amount))
        self.rows.append(record("rice-imported-kg","Imported rice","kg","bo",999))
        result=self.data()
        self.assertEqual(result["indices"][0]["index"],"100.0")
        self.assertEqual(result["indices"][1]["index"],"100.0")
        row=next(r for r in result["rows"] if r["code"]=="rice-imported-kg")
        self.assertEqual(row["cells"]["bo"]["basis"],"Test Market, Bo")
        self.assertEqual(len(row["cells"]["bo"]["sites"]),1)
        self.rows=[r for r in self.rows if r["market_code"]!="bo-site-a"]
        self.assertEqual(self.data()["indices"][0]["count"],0)

    def test_excludes_kenema_even_if_newer_or_named(self):
        self.rows.extend([record("rice-imported-kg","Imported rice","kg","kenema",999,"2026-12-20"),
                          dict(record("rice-imported-kg","Imported rice","kg","kenema-site-a",999,"2026-12-20"),market="Test Kenema market")])
        self.rows.append(record("rice-imported-kg","Imported rice","kg","bo-site-a",12))
        result=self.data()
        self.assertEqual(result["selected"],"2026-09-15")
        self.assertEqual([i["code"] for i in result["indices"]],["bo","freetown"])
        self.assertNotIn("2026-12-20",result["dates"])
        row=next(r for r in result["rows"] if r["code"]=="rice-imported-kg")
        self.assertEqual(row["cells"]["freetown"]["value"],Decimal(16))

    def test_new_pair_appears_and_unmatched_history_does_not_leak(self):
        self.rows += [record("rice-imported-25kg","Imported rice","25 kg bag","bo-site-a",430,"2026-12-20"),
                      record("rice-imported-50kg","Imported rice","50 kg bag","freetown",800,"2026-12-20"),
                      record("rice-imported-kg","Imported rice","kg","bo-site-a",12)]
        snap=dict(as_of="2026-12-21",history=self.rows)
        self.assertEqual(self.data()["selected"],"2026-09-15")
        self.assertEqual(len(matched_history(snap)["history"]),2)
        self.rows.append(record("rice-imported-25kg","Imported rice","25 kg bag","freetown",400,"2026-12-20"))
        self.assertEqual(self.data()["selected"],"2026-12-20")
        self.assertEqual(self.data()["rows"][0]["bo_ft"],"+7.5%")
        history=matched_history(snap)
        self.assertEqual(len(history["history"]),4)
        self.assertEqual({r["product_code"] for r in history["current"]},{"rice-imported-25kg"})
        self.assertEqual({r["market_code"] for r in history["current"]},{"bo","freetown"})

    def test_uncalibrated_local_units_do_not_enter_public_comparison(self):
        from pricewatch.catalog import LOCAL_PACKAGE_PRODUCTS
        for code,name,category,unit in LOCAL_PACKAGE_PRODUCTS:
            self.rows.extend([record(code,name,unit,"bo-site-a",20),record(code,name,unit,"freetown",25)])
        self.assertEqual(self.data()["rows"],[])
        self.assertEqual(matched_history(dict(as_of="2026-12-21",history=self.rows))["history"],[])

    def test_empty_and_sponsor_validation(self):
        result=comparison({"history":[]})
        self.assertIsNone(result["selected"])
        self.assertEqual(result["total"],0)
        self.assertIsNone(sponsor_link("javascript:alert(1)"))
        self.assertEqual(sponsor_link("https://example.org/partners"),"https://example.org/partners")

if __name__=="__main__":
    unittest.main()


