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
                      "unknown-site-x,petrol-l,40","bo-site-market,fuel-oil-l,42"):
            with self.subTest(value=value),self.assertRaises(ValueError):
                field_evidence.parse(HEADER+value,DAY,DAY)
        with self.assertRaises(ValueError):
            field_evidence.parse(HEADER+"bo-site-market,petrol-l,40",DAY,date(2026,12,29))

    def test_grouped_basket_keeps_31_distinct_packages(self):
        from pricewatch.catalog import FIELD_BASKET, PRODUCTS, UNCALIBRATED_PACKAGES
        codes=[code for _,group in FIELD_BASKET for code in group]
        self.assertEqual(len(codes),31)
        self.assertEqual(len(set(codes)),31)
        self.assertEqual(len({p[0] for p in PRODUCTS}),len(PRODUCTS))
        self.assertEqual(len(UNCALIBRATED_PACKAGES),18)
        self.assertTrue({"rice-unspecified-50kg","salt-sachet-unspecified","cement-local-unspecified"} <= UNCALIBRATED_PACKAGES)
        self.assertTrue({"palm-oil-20l","sugar-25kg"} <= set(codes))
        form={"food_market":"bo-site-market","fuel_market":"bo-site-bp",
              "quote_rice-imported-50kg":"850/820/800","quote_vegetable-oil-batta":"870",
              "quote_pepper-raw-cup":"15","quote_petrol-l":"40",
              "quote_maize-cup":""}
        raw=field_evidence.basket_csv(form,set(codes),{"bo-site-market"},{"bo-site-bp"})
        rows=field_evidence.parse(raw,DAY,DAY)
        self.assertEqual(len(rows),4)
        self.assertEqual({r[1]:r[3] for r in rows}["rice-imported-50kg"],Decimal(820))
        self.assertEqual(next(r[0] for r in rows if r[1]=="petrol-l"),"bo-site-bp")
        self.assertEqual(next(r[0] for r in rows if r[1]=="pepper-raw-cup"),"bo-site-market")
        with self.assertRaises(ValueError):
            field_evidence.basket_csv(dict(form,fuel_market="bo-site-market"),set(codes),{"bo-site-market"},{"bo-site-bp"})
        with self.assertRaises(ValueError):
            field_evidence.basket_csv(dict(form,fuel_market="freetown-site-zala"),set(codes),{"bo-site-market"},{"freetown-site-zala"})
        with self.assertRaises(ValueError):
            field_evidence.basket_csv(form,set(codes)-{"vegetable-oil-batta"},{"bo-site-market"},{"bo-site-bp"})

    def test_manual_admin_does_not_relax_field_staff_or_official_scope(self):
        site="bo-site-market"
        field.validate_field_quote("admin",site,DAY,"retail",manual_admin=True)
        for user,typ,manual in [("admin","retail",False),("admin","official",True),
                                ("field-"+"a"*40,"retail",True)]:
            with self.assertRaises(ValueError):
                field.validate_field_quote(user,site,DAY,typ,manual_admin=manual)

if __name__ == "__main__":
    unittest.main()

