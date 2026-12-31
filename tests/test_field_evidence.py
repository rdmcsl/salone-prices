import unittest
from datetime import date
from decimal import Decimal
from pricewatch import field, field_evidence

DAY = date(2026, 12, 30)
HEADER = "market_code,product_code,quotes_nle\n"

class ReportTests(unittest.TestCase):
    def test_multiple_actual_quotes_and_even_median(self):
        rows=field_evidence.parse(HEADER+"bo-site-market,rice-imported-50kg,850|820|800\nbo-site-market,rice-imported-25kg,440|420", DAY, DAY)
        self.assertEqual(rows[0][2],[Decimal(800),Decimal(820),Decimal(850)])
        self.assertEqual(rows[0][3],Decimal(820))
        self.assertEqual(rows[1][3],Decimal(430))

    def test_validate_exact_units_and_reject_bad_input(self):
        for value in ("bo,rice-imported-50kg,800","bo-site-market,pepper-cup,7",
                      "bo-site-market,petrol-l,NaN","bo-site-market,petrol-l,-2",
                      "bo-site-market,petrol-l,40,extra",
                      "bo-site-market,petrol-l,40\nbo-site-market,petrol-l,45",
                      "kenema-site-x,petrol-l,40","bo-site-market,fuel-oil-l,42"):
            with self.subTest(value=value),self.assertRaises(ValueError):
                field_evidence.parse(HEADER+value,DAY,DAY)
        with self.assertRaises(ValueError):
            field_evidence.parse(HEADER+"bo-site-market,petrol-l,40",DAY,date(2026,12,29))

    def test_manual_admin_does_not_relax_field_staff_or_official_scope(self):
        site="bo-site-market"
        field.validate_field_quote("admin",site,DAY,"retail",manual_admin=True)
        for user,typ,manual in [("admin","retail",False),("admin","official",True),
                                ("field-"+"a"*40,"retail",True)]:
            with self.assertRaises(ValueError):
                field.validate_field_quote(user,site,DAY,typ,manual_admin=manual)

if __name__ == "__main__":
    unittest.main()
