import unittest
from datetime import date
from decimal import Decimal
from pricewatch.field import normalize_phone, phone_alias, latest_sunday, site_code, site_city, validate_field_quote
from pricewatch.comparison import comparison

KEY="test-only-long-staff-key-not-for-production"

def quote(code,city,price,day="2026-12-20",typ="retail",name=None,category="Fuel",unit="litre"):
    return dict(product_code=code,market_code=city,market=name or city,price_type=typ,
                date=day,price_nle=price,category=category,unit=unit,
                sources=[dict(source_name="Test source",source_url="https://example.org/evidence")])

class FieldTests(unittest.TestCase):
    def test_phone_normalization_and_opaque_alias(self):
        self.assertEqual(normalize_phone("076 123 456"),"+23276123456")
        variants=["076123456","+232 76 123456","0023276123456","23276123456"]
        aliases={phone_alias(p,KEY) for p in variants}
        self.assertEqual(len(aliases),1)
        alias=aliases.pop()
        self.assertTrue(alias.startswith("field-"))
        self.assertNotIn("76123456",alias)
        self.assertNotEqual(alias,phone_alias(variants[0],KEY+"x"))
        for bad in ["+1 919 123 1234","07612345","abc","23200000000"]:
            with self.assertRaises(ValueError): normalize_phone(bad)
        with self.assertRaises(ValueError):phone_alias(variants[0],"short")

    def test_sunday_and_named_site_enforcement(self):
        sunday=date(2026,12,20)
        self.assertEqual(latest_sunday(sunday),sunday)
        self.assertEqual(latest_sunday(date(2026,12,26)),sunday)
        site=site_code("bo","test-market")
        self.assertEqual(site_city(site),"bo")
        self.assertIsNone(site_city("bonthe"))
        staff=phone_alias("076123456",KEY)
        validate_field_quote(staff,site,sunday,"retail")
        for market,day,typ in [("bo",sunday,"retail"),(site,date(2026,12,21),"retail"),(site,sunday,"official")]:
            with self.assertRaises(ValueError): validate_field_quote(staff,market,day,typ)
        validate_field_quote("phase5-collector","national",date(2026,12,21),"official")

    def test_local_fuel_median_and_actual_difference(self):
        records=[quote("petrol-l","bo-site-a",42,name="Test A"),quote("petrol-l","bo-site-b",44,name="Test B"),
                 quote("petrol-l","freetown-site-a",40,name="Test C"),
                 quote("petrol-l","bo",99),quote("petrol-l","national",40,typ="official"),
                 quote("diesel-l","national",45,typ="official"),quote("fuel-oil-l","national",33.59,typ="official"),quote("fuel-oil-l","bo-site-a",35)]
        data=comparison(dict(as_of="2026-12-21",history=records),"Fuel")
        petrol=next(r for r in data["rows"] if r["code"]=="petrol-l")
        self.assertEqual(petrol["cells"]["bo"]["value"],Decimal(43))
        self.assertEqual(len(petrol["cells"]["bo"]["sites"]),2)
        self.assertEqual(petrol["bo_ft"],"+7.5%")
        self.assertEqual(petrol["bo_ft_nle"],"+3.00")
        self.assertEqual({r["code"] for r in data["rows"]},{"petrol-l"})
        self.assertEqual(data["national"],[])
        self.assertNotIn("fuel-oil-l",{r["code"] for r in data["rows"]})

    def test_weekly_change_requires_same_site_set_and_same_day_city(self):
        records=[quote("petrol-l","bo-site-a",42,name="Test A"),quote("petrol-l","bo-site-b",44,name="Test B"),
                 quote("petrol-l","bo-site-a",40,day="2026-12-13",name="Test A"),
                 quote("petrol-l","freetown-site-a",40,day="2026-12-19",name="Test C")]
        data=comparison(dict(as_of="2026-12-21",history=records),"Fuel")
        self.assertEqual(data["rows"],[])
        records += [quote("petrol-l","freetown-site-a",40,name="Test C"),quote("petrol-l","freetown-site-a",39,day="2026-12-13",name="Test C")]
        data=comparison(dict(as_of="2026-12-21",history=records),"Fuel")
        petrol=data["rows"][0]
        self.assertEqual(petrol["weekly"]["bo"],"—")
        self.assertEqual(petrol["bo_ft"],"+7.5%")

if __name__=="__main__":unittest.main()


