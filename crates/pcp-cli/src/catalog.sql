-- Hash identities and definitions separately in the collector. No relation data is returned.
WITH rel AS (
  SELECT c.oid,c.relname,c.relkind,c.relpersistence,c.relrowsecurity,c.relforcerowsecurity
  FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
  WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f')
)
SELECT 'relation',json_build_array(relname)::text,
       json_build_array(relkind,relpersistence,relrowsecurity,relforcerowsecurity,
         CASE WHEN relkind IN ('v','m') THEN pg_get_viewdef(oid,false) END,
         CASE WHEN relkind='p' THEN pg_get_partkeydef(oid) END)::text
  FROM rel
UNION ALL
SELECT 'column',json_build_array(r.relname,a.attname)::text,
       json_build_array(row_number() OVER(PARTITION BY r.oid ORDER BY a.attnum),
         format_type(a.atttypid,a.atttypmod),a.attnotnull,a.attidentity,a.attgenerated,
         pg_get_expr(d.adbin,d.adrelid),a.attcollation::regcollation::text)::text
  FROM rel r JOIN pg_attribute a ON a.attrelid=r.oid
  LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
  WHERE a.attnum>0 AND NOT a.attisdropped
UNION ALL
SELECT 'constraint',json_build_array(r.relname,c.conname)::text,
       json_build_array(pg_get_constraintdef(c.oid,false),c.convalidated,c.condeferrable,c.condeferred)::text
  FROM rel r JOIN pg_constraint c ON c.conrelid=r.oid
  WHERE c.contype<>'n'
UNION ALL
SELECT 'index',json_build_array(r.relname,c.relname)::text,
       json_build_array(pg_get_indexdef(i.indexrelid),i.indisvalid,i.indisready)::text
  FROM rel r JOIN pg_index i ON i.indrelid=r.oid JOIN pg_class c ON c.oid=i.indexrelid
UNION ALL
SELECT 'trigger',json_build_array(r.relname,t.tgname)::text,
       json_build_array(pg_get_triggerdef(t.oid,false),t.tgenabled)::text
  FROM rel r JOIN pg_trigger t ON t.tgrelid=r.oid WHERE NOT t.tgisinternal
LIMIT 4097
