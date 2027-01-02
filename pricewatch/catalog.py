"""Pilot master data. No invented price observations or pre-approved sources."""
DISTRICTS = (
    ("bo", "Bo"), ("bombali", "Bombali"), ("bonthe", "Bonthe"),
    ("falaba", "Falaba"), ("kailahun", "Kailahun"), ("kambia", "Kambia"),
    ("karene", "Karene"), ("kenema", "Kenema"), ("koinadugu", "Koinadugu"),
    ("kono", "Kono"), ("moyamba", "Moyamba"), ("port-loko", "Port Loko"),
    ("pujehun", "Pujehun"), ("tonkolili", "Tonkolili"),
    ("western-rural", "Western Area Rural"), ("western-urban", "Western Area Urban"),
)
MARKETS = (
    ("freetown", "western-urban", "Freetown"),
    ("bo", "bo", "Bo"), ("kenema", "kenema", "Kenema"),
    ("makeni", "bombali", "Makeni"), ("koidu", "kono", "Koidu"),
)
PRODUCTS = (
    ("rice-imported-25kg", "Imported rice", "Food", "25 kg bag"),
    ("onion-25kg", "Onion", "Food", "25 kg bag"),
    ("salt-25kg", "Salt", "Food", "25 kg package"),
    ("rice-imported-50kg", "Imported rice", "Food", "50 kg bag"),
    ("rice-local-50kg", "Local rice", "Food", "50 kg bag"),
    ("rice-imported-kg", "Imported rice", "Food", "kg"),
    ("rice-local-kg", "Local rice", "Food", "kg"),
    ("cassava-kg", "Cassava", "Food", "kg"),
    ("maize-kg", "Maize", "Food", "kg"),
    ("onion-kg", "Onion", "Food", "kg"),
    ("pepper-kg", "Pepper", "Food", "kg"),
    ("tomato-kg", "Tomato", "Food", "kg"),
    ("groundnut-kg", "Groundnut", "Food", "kg"),
    ("palm-oil-l", "Palm oil", "Food", "litre"),
    ("vegetable-oil-l", "Vegetable oil", "Food", "litre"),
    ("cooking-oil-l", "Cooking oil", "Food", "litre"),
    ("sugar-kg", "Sugar", "Food", "kg"),
    ("salt-kg", "Salt", "Food", "kg"),
    ("flour-kg", "Wheat flour", "Food", "kg"),
    ("bonga-fish-kg", "Bonga fish", "Food", "kg"),
    ("sweet-potato-kg", "Sweet potato", "Food", "kg"),
    ("petrol-l", "Petrol", "Fuel", "litre"),
    ("diesel-l", "Diesel", "Fuel", "litre"),
    ("fuel-oil-l", "Fuel oil", "Fuel", "litre"),
    ("kerosene-l", "Kerosene", "Fuel", "litre"),
    ("cement-imported-425r-50kg", "Imported cement 42.5R", "Construction", "50 kg bag"),
    ("cement-local-325r-50kg", "Local cement 32.5R", "Construction", "50 kg bag"),
)


# Field packages as quoted locally. No conversion to litres/kg is inferred.
# Nominal volume/weight must be calibrated before cross-city comparison.
LOCAL_PACKAGE_PRODUCTS = (
    ("vegetable-oil-batta", "Vegetable oil", "Food", "1 batta (local measure)"),
    ("vegetable-oil-2gal", "Vegetable oil", "Food", "2 gallons (local measure)"),
    ("vegetable-oil-1gal", "Vegetable oil", "Food", "1 gallon (local measure)"),
    ("onion-full-bag", "Onion", "Food", "full bag (weight unconfirmed)"),
    ("pepper-dry-cup", "Dry pepper", "Food", "cup (local measure)"),
    ("pepper-raw-cup", "Raw pepper", "Food", "cup (local measure)"),
    ("pepper-dry-full-bag", "Dry pepper", "Food", "full bag (weight unconfirmed)"),
    ("rice-local-ruff-cup", "Native (ruff) rice", "Food", "cup (local measure)"),
    ("maize-cup", "Maize", "Food", "cup (local measure)"),
)
PRODUCTS += LOCAL_PACKAGE_PRODUCTS
# Extra Freetown report packages. Unspecified grades/sizes stay report-only.
ADDITIONAL_FIELD_PRODUCTS = (
    ("vegetable-oil-20l", "Vegetable oil", "Food", "20 litres"),
    ("palm-oil-20l", "Palm oil", "Food", "20 litres"),
    ("oil-unspecified-20l", "Oil (type not supplied)", "Food", "20 litres"),
    ("rice-unspecified-50kg", "Rice (type not supplied)", "Food", "50 kg bag"),
    ("rice-unspecified-25kg", "Rice (type not supplied)", "Food", "25 kg bag"),
    ("rice-unspecified-cup", "Rice (type not supplied)", "Food", "cup (local measure)"),
    ("pepper-unspecified-cup", "Pepper (type not supplied)", "Food", "cup (local measure)"),
    ("tomato-tin-unspecified", "Tin tomato", "Food", "tin (size not supplied)"),
    ("salt-sachet-unspecified", "Salt", "Food", "sachet (weight not supplied)"),
    ("sugar-50kg", "Sugar", "Food", "50 kg bag"),
    ("sugar-25kg", "Sugar", "Food", "25 kg bag"),
    ("cement-imported-unspecified", "Imported cement", "Construction", "package/grade not supplied"),
    ("cement-local-unspecified", "Local cement", "Construction", "package/grade not supplied"),
)
PRODUCTS += ADDITIONAL_FIELD_PRODUCTS
UNCALIBRATED_PACKAGES = frozenset(p[0] for p in LOCAL_PACKAGE_PRODUCTS) | frozenset(
    p[0] for p in ADDITIONAL_FIELD_PRODUCTS if "unspecified" in p[0]
)

# One canonical code per package; existing codes are reused, not duplicated.
FIELD_BASKET = (
    ("Cooking oil", ("vegetable-oil-batta", "vegetable-oil-2gal", "vegetable-oil-1gal", "vegetable-oil-20l", "palm-oil-20l", "oil-unspecified-20l")),
    ("Salt", ("salt-25kg", "salt-sachet-unspecified")),
    ("Pantry", ("tomato-tin-unspecified", "sugar-50kg", "sugar-25kg")),
    ("Onions and peppers", ("onion-full-bag", "onion-25kg", "pepper-dry-cup", "pepper-raw-cup", "pepper-dry-full-bag", "pepper-unspecified-cup")),
    ("Rice and grains", ("rice-imported-50kg", "rice-imported-25kg", "rice-local-ruff-cup", "maize-cup", "rice-unspecified-50kg", "rice-unspecified-25kg", "rice-unspecified-cup")),
    ("Petroleum", ("petrol-l", "diesel-l", "kerosene-l")),
    ("Construction", ("cement-imported-425r-50kg", "cement-local-325r-50kg", "cement-imported-unspecified", "cement-local-unspecified")),
)
