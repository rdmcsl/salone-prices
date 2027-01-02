import csv,io,unittest
from datetime import date
from pricewatch import bulk_market, field, field_evidence

TODAY=date(2027,1,2)
MARKETS=[
    {"code":"bo-site-central","name":"Bo City Central Market (market, Bo)"},
    {"code":"freetown-site-ogoo","name":"Ogoo Farm Market (market, Freetown)"},
    {"code":"makeni-site-market","name":"Makeni Market (market, Makeni)"},
    {"code":"kenema-site-central","name":"Kenema Central Market (market, Kenema)"},
    {"code":"bo-site-bp","name":"BP (station, Bo)"},
]

def make(*rows):
    buf=io.StringIO()
    w=csv.DictWriter(buf,fieldnames=bulk_market.HEADER)
    w.writeheader()
    for row in rows: w.writerow(row)
    return buf.getvalue()

def row(city="Bo",market="Bo Central Market",day="2026-12-30",**prices):
    return dict(observation_date=day,city=city,market=market,**prices)

class BulkMarketTests(unittest.TestCase):
    def test_basket_codes(self):
        self.assertEqual(len(bulk_market.CODES),31)
        self.assertEqual(len(set(bulk_market.CODES)),31)
    def test_cities_and_aliases(self):
        data=make(row(**{"rice-imported-50kg":"800|820|850"}),row("Makeni","Makeni Market",**{"salt-25kg":"170"}),row("Kenema","Kenema Central Market",**{"maize-cup":"12"}))
        batches=bulk_market.reports(data,MARKETS,TODAY)
        self.assertEqual(len(batches),1)
        parsed=field_evidence.parse(batches[0][1],batches[0][0],TODAY)
        self.assertEqual(parsed[0][0],"bo-site-central")
        self.assertEqual(parsed[0][3],820)
        self.assertEqual(field.site_city(parsed[1][0]),"makeni")
    def test_wrong_site_and_type(self):
        for value in (row("Freetown","Bo Central Market",**{"salt-25kg":"170"}),
                      row(**{"petrol-l":"40"}),row("Bo","BP",**{"maize-cup":"12"}),
                      row("Bo","Other",**{"salt-25kg":"170"})):
            with self.assertRaises(ValueError):bulk_market.reports(make(value),MARKETS,TODAY)
    def test_blank_and_duplicates_and_future(self):
        good=row(**{"salt-25kg":"170"})
        self.assertEqual(len(bulk_market.reports(make(row(day=""),good),MARKETS,TODAY)),1)
        for rows in ((good,good),(row(day="2027-01-03",**{"salt-25kg":"170"}),),(row(**{"salt-25kg":"0"}),),(row(),)):
            with self.assertRaises(ValueError):bulk_market.reports(make(*rows),MARKETS,TODAY)
    def test_fuel_site(self):
        self.assertEqual(len(bulk_market.reports(make(row("Bo","BP",**{"petrol-l":"40","diesel-l":"45"})),MARKETS,TODAY)),1)
