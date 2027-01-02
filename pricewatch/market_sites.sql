-- Narrow owner functions. Never grant direct market/assignment writes.
CREATE OR REPLACE FUNCTION pricewatch.ensure_city_site(city text, label text, kind text)
RETURNS text LANGUAGE plpgsql SET search_path = pg_catalog, pricewatch AS $$
DECLARE district text; suffix text; key text; existing text; slug text; result text;
BEGIN
    district := CASE city WHEN 'bo' THEN 'bo' WHEN 'freetown' THEN 'western-urban'
       WHEN 'kenema' THEN 'kenema' WHEN 'makeni' THEN 'bombali' WHEN 'koidu' THEN 'kono' END;
    label := btrim(label);
    IF district IS NULL OR kind NOT IN ('market','station') OR label IS NULL
       OR length(label) NOT BETWEEN 2 AND 100 OR label ~ '[[:cntrl:]]' THEN
       RAISE EXCEPTION 'invalid site' USING ERRCODE='22023';
    END IF;
    suffix := ' (' || kind || ', ' || initcap(city) || ')';
    key := regexp_replace(lower(label),'[^a-z0-9]','','g');
    IF city='bo' AND kind='market' AND key IN ('bocitycentralmarket','bobigmarket','bocentralmarketbobigmarket') THEN key:='bocentralmarket'; END IF;
    IF city='freetown' AND kind='market' AND key IN ('bigmarkit','bigmarketbigmarkit') THEN key:='bigmarket'; END IF;
    IF key='' OR key='other' THEN RAISE EXCEPTION 'invalid site' USING ERRCODE='22023'; END IF;
    PERFORM pg_advisory_xact_lock(hashtext('pricewatch-city-sites'));
    SELECT m.code INTO existing FROM pricewatch.markets m
     WHERE m.code LIKE city || '-site-%' AND right(m.name,length(suffix))=suffix
     AND CASE
       WHEN city='bo' AND kind='market' AND regexp_replace(lower(left(m.name,length(m.name)-length(suffix))),'[^a-z0-9]','','g') IN ('bocitycentralmarket','bobigmarket','bocentralmarketbobigmarket') THEN 'bocentralmarket'
       WHEN city='freetown' AND kind='market' AND regexp_replace(lower(left(m.name,length(m.name)-length(suffix))),'[^a-z0-9]','','g') IN ('bigmarkit','bigmarketbigmarkit') THEN 'bigmarket'
       ELSE regexp_replace(lower(left(m.name,length(m.name)-length(suffix))),'[^a-z0-9]','','g') END = key
     ORDER BY m.code LIMIT 1;
    IF existing IS NOT NULL THEN RETURN existing; END IF;
    slug := trim(both '-' from regexp_replace(lower(label),'[^a-z0-9]+','-','g'));
    result := city || '-site-' || left(slug,35) || '-' || left(md5(kind || ':' || key),10);
    INSERT INTO pricewatch.markets(code,district_code,name) VALUES(result,district,label || suffix);
    RETURN result;
END $$;
REVOKE ALL ON FUNCTION pricewatch.ensure_city_site(text,text,text) FROM PUBLIC;

CREATE OR REPLACE FUNCTION pricewatch.register_city_site(actor text, city text, label text, kind text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pricewatch AS $$
DECLARE result text;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pricewatch.portal_users WHERE username=actor AND role='admin' AND enabled) THEN
       RAISE EXCEPTION 'admin required' USING ERRCODE='22023';
    END IF;
    result := pricewatch.ensure_city_site(city,label,kind);
    INSERT INTO pricewatch.portal_audit(username,action,target) VALUES(actor,'city-site-registered',result);
    RETURN result;
END $$;

CREATE OR REPLACE FUNCTION pricewatch.assign_city_site(actor text, assignee text, site text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pricewatch AS $$
BEGIN
    IF actor=assignee OR NOT EXISTS (SELECT 1 FROM pricewatch.portal_users WHERE username=actor AND role='admin' AND enabled)
       OR NOT EXISTS (SELECT 1 FROM pricewatch.portal_users WHERE username=assignee AND role IN ('admin','reporter') AND enabled)
       OR site !~ '^(bo|freetown|kenema|makeni|koidu)-site-[a-z0-9][a-z0-9-]{0,49}$'
       OR NOT EXISTS (SELECT 1 FROM pricewatch.markets WHERE code=site) THEN
       RAISE EXCEPTION 'invalid independent assignment' USING ERRCODE='22023';
    END IF;
    INSERT INTO pricewatch.pilot_assignments(username,market_code,assigned_by,orientation_completed,consent_confirmed)
       VALUES(assignee,site,actor,true,true)
       ON CONFLICT(username,market_code) DO UPDATE SET active=true,assigned_by=EXCLUDED.assigned_by,
       assigned_at=now(),orientation_completed=true,consent_confirmed=true;
    INSERT INTO pricewatch.portal_audit(username,action,target) VALUES(actor,'pilot-assigned',assignee || ':' || site);
END $$;
