import unittest
from datetime import date
from pricewatch.city_reports import bo_bulletin,freetown_bulletin,latest_city_prices
from pricewatch.comparison import comparison,matched_history

class CityReportsTests(unittest.TestCase):
    def test_report_preserves_original_quotes_and_separate_status(self):
        self.assertEqual(bo_bulletin(date(2026,12,29)),[])
        rows=bo_bulletin(date(2026,12,30))
        self.assertEqual(len(rows),16)
        self.assertEqual(len({r["code"] for r in rows}),16)
        by={r["code"]:r for r in rows}
        self.assertEqual(by["rice-imported-50kg"]["originals"],["850.00","820.00","800.00"])
        self.assertEqual(by["rice-imported-25kg"]["median"],"430.00")
        self.assertEqual(by["onion-full-bag"]["median"],"825.00")
        self.assertEqual(by["petrol-l"]["location"],"BP")
        self.assertTrue(by["pepper-raw-cup"]["uncalibrated"])
        empty={"as_of":"2026-12-31","history":[]}
        self.assertEqual(comparison(empty)["rows"],[])
        self.assertEqual(matched_history(empty)["history"],[])

    def test_freetown_report_preserves_unknowns_and_all_named_stations(self):
        self.assertIsNone(freetown_bulletin(date(2027,1,1)))
        report=freetown_bulletin(date(2027,1,2))
        self.assertEqual((report["priced"],report["missing"]),(22,1))
        by={r["code"]:r for r in report["rows"]}
        self.assertIsNone(by["ft-sugar-25kg"]["quoted"])
        self.assertEqual(by["ft-oil-20l"]["quoted"],"860.00")
        self.assertIn("type not supplied",by["ft-rice-50kg"]["name"])
        self.assertEqual([(s["name"],s["petrol"],s["diesel"]) for s in report["stations"]],
                         [("Zala","39.00","44.00")]+[(s,"40.00","45.00") for s in ("Aminata","NP","Leonco","Conex")])

    def test_latest_approved_city_prices_without_inventing_pairs(self):
        def row(code="rice-imported-50kg",market="freetown",day="2026-12-15",amount=800,price_type="retail",unit="50 kg bag",category="Food",sources=None):
            return dict(product_code=code,date=day,market_code=market,market="Example market",price_nle=amount,
                price_type=price_type,unit=unit,category=category,
                sources=sources if sources is not None else [{"source_name":"Test survey","source_url":"https://example.org/report"}])
        snap={"as_of":"2026-12-31","history":[row(),row(day="2026-12-20",amount=810),
            row(market="kenema"),row(market="bo"),
            row(market="national",price_type="official"),
            row(code="diesel-l",unit="litre",category="Fuel",sources=[]),
            row(market="freetown",day="2027-01-01",amount=999)]}
        result=latest_city_prices(snap)
        self.assertEqual(result["bo"],[])
        self.assertEqual(len(result["freetown"]),1)
        self.assertEqual(result["freetown"][0]["price"],"810.00")
        self.assertEqual(result["freetown"][0]["date"],"2026-12-20")
        self.assertEqual(comparison(snap,category="All")["rows"],[])
        self.assertEqual(matched_history(snap)["history"],[])

if __name__=="__main__":
    unittest.main()
