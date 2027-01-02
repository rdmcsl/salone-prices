import unittest
from datetime import date
from pricewatch.weekly import weekly_dashboard, gap
from decimal import Decimal

class WeeklyDashboardTests(unittest.TestCase):
    def test_field_snapshot_never_creates_approved_pairs(self):
        snap={"as_of":"2027-01-02","history":[]}
        w=weekly_dashboard(snap,date(2027,1,2))
        self.assertEqual((w["start"],w["end"]),("2026-12-28","2027-01-03"))
        self.assertEqual(w["rows"],[])
        self.assertEqual([r["higher"] for r in w["field"]["fuel"]],["Equal","Equal"])
        self.assertEqual([r["low_gap"]["delta"] for r in w["field"]["fuel"]],["1.00","1.00"])
        self.assertEqual([r["low_gap"]["pct"] for r in w["field"]["fuel"]],["2.56%","2.27%"])
        self.assertEqual([r["delta"] for r in w["field"]["provisional"]],["40.00","50.00"])
        self.assertEqual([r["higher"] for r in w["field"]["provisional"]],["Freetown","Freetown"])
        matrix=w["field"]["matrix"]
        self.assertEqual(len(matrix),23)
        self.assertEqual(sum(bool(r["bo"]) for r in matrix),16)
        self.assertEqual(sum(bool(r["ft"]) for r in matrix),14)
        self.assertEqual(sum(r["missing_price"] for r in matrix),1)
        self.assertIsNone(next(r for r in matrix if r["code"]=="onion-full-bag")["comparison"])
        self.assertIsNone(weekly_dashboard(snap,date(2027,1,1))["field"])

    def test_exact_week_no_carry_forward(self):
        def row(city,day,price):
            return dict(product_code="petrol-l",market_code=city,market="Named site",date=day,price_nle=price,
              price_type="retail",unit="litre",category="Fuel",sources=[{"source_name":"Test","source_url":"https://example.org/quotes"}])
        # Use the registered city site prefix and Freetown city-level source.
        snap={"as_of":"2027-01-10","history":[row("bo-site-test","2027-01-04",40),row("freetown","2027-01-10",39),
              row("freetown","2027-01-03",43)]}
        w=weekly_dashboard(snap,date(2027,1,10),"2027-01-04")
        self.assertEqual(len(w["rows"]),1)
        self.assertEqual(w["rows"][0]["higher"],"Bo")
        self.assertEqual(w["rows"][0]["ft"]["date"],"2027-01-10")
        self.assertIsNone(w["field"])
        old=weekly_dashboard(snap,date(2027,1,10),"2026-12-28")
        self.assertEqual(old["rows"],[])
