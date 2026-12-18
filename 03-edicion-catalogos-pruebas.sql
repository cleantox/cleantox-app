-- Edición de fichas existentes. Solo almacen_pruebas; no modifica saldos ni el respaldo.
BEGIN;
SELECT pg_advisory_xact_lock(17861218);
SET LOCAL search_path=almacen_pruebas,pg_catalog;
DO $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM _config WHERE id=1 AND entorno='pruebas' AND origen_sha256='0dc5994c25a8f6fa99fbe683233881eeb8b3fb617b9381c17e0de172d6355df4') THEN RAISE EXCEPTION 'CT: Falta preparar las pruebas.'; END IF;
END $$;
CREATE TABLE IF NOT EXISTS _catalogo_ediciones(
 id text PRIMARY KEY, entidad text NOT NULL, registro text NOT NULL, actor text NOT NULL,
 motivo text NOT NULL, antes jsonb NOT NULL, despues jsonb NOT NULL, creado timestamptz NOT NULL DEFAULT now());
ALTER TABLE _catalogo_ediciones ENABLE ROW LEVEL SECURITY;
CREATE OR REPLACE FUNCTION editar_ficha(actor text,solicitud text,entidad text,registro text,esperado jsonb,cambios jsonb,motivo text)
RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path=almacen_pruebas,pg_catalog AS $$
DECLARE actual jsonb; nuevo jsonb; peticion jsonb; previo _solicitudes; resultado jsonb;
 p products; a assets; k text; valor text; permitidos text[]; tiene_historial boolean;
BEGIN
 PERFORM _autorizar(actor);
 PERFORM pg_advisory_xact_lock(17861218);
 IF entidad IS NULL OR entidad NOT IN ('product','asset') THEN RAISE EXCEPTION 'CT: Catálogo inválido.'; END IF;
 IF solicitud IS NULL OR solicitud !~ '^[0-9a-f-]{36}$' THEN RAISE EXCEPTION 'CT: Solicitud inválida.'; END IF;
 peticion=jsonb_build_object('accion','editar_ficha','entidad',entidad,'registro',registro,'esperado',esperado,'cambios',cambios,'motivo',motivo);
 SELECT * INTO previo FROM _solicitudes WHERE id=solicitud;
 IF FOUND THEN
  IF previo.actor=actor AND previo.datos=peticion THEN RETURN previo.resultado; END IF;
  RAISE EXCEPTION 'CT: Esta solicitud ya se utilizó con otros datos.';
 END IF;
 IF motivo IS NULL OR length(trim(motivo))=0 OR length(motivo)>500 THEN RAISE EXCEPTION 'CT: Escribe el motivo de la edición.'; END IF;
 IF jsonb_typeof(cambios) IS DISTINCT FROM 'object' OR cambios='{}'::jsonb THEN RAISE EXCEPTION 'CT: No hay cambios por guardar.'; END IF;
 IF EXISTS(SELECT 1 FROM catalog_status s WHERE s.entity=entidad AND s.record_id=registro AND s.inactive=1) THEN RAISE EXCEPTION 'CT: La ficha está oculta. No se modifica en esta etapa.'; END IF;
 IF entidad='product' THEN
  SELECT to_jsonb(t) INTO actual FROM products t WHERE t.id=registro FOR UPDATE;
  permitidos=ARRAY['name','code','brand','supplier','unit','category','minimum','target','pack','cost','location','presentation','bulk_product_id'];
 ELSE
  SELECT to_jsonb(t) INTO actual FROM assets t WHERE t.id=registro FOR UPDATE;
  permitidos=ARRAY['name','code','brand','purchase_date','serial','initial_state','initial_note','model','subbrand','tax_status','verification_month','verification_status','last_service','next_service','shelf','quantity','repair_quantity','machine_id','machine_ids'];
 END IF;
 IF actual IS NULL THEN RAISE EXCEPTION 'CT: No se encontró la ficha.'; END IF;
 IF esperado IS DISTINCT FROM actual THEN RAISE EXCEPTION 'CT: La ficha cambió. Vuelve a abrir la edición.'; END IF;
 FOR k IN SELECT jsonb_object_keys(cambios) LOOP
  IF NOT(k=ANY(permitidos)) OR cambios->k='null'::jsonb THEN RAISE EXCEPTION 'CT: Campo no editable.'; END IF;
 END LOOP;
 nuevo=actual||cambios;
 IF nuevo=actual THEN RAISE EXCEPTION 'CT: No hay cambios por guardar.'; END IF;
 IF length(trim(nuevo->>'name'))=0 OR length(nuevo->>'name')>300 OR length(trim(nuevo->>'code'))=0 OR length(nuevo->>'code')>80 THEN RAISE EXCEPTION 'CT: Revisa el nombre y el identificador.'; END IF;
 FOR k IN SELECT jsonb_object_keys(cambios) LOOP
  IF jsonb_typeof(cambios->k)='string' AND length(cambios->>k)>(CASE WHEN k='initial_note' THEN 500 WHEN k='name' THEN 300 ELSE 100 END) THEN RAISE EXCEPTION 'CT: El texto de un campo es demasiado largo.'; END IF;
 END LOOP;
 IF entidad='product' THEN
  p=jsonb_populate_record(NULL::products,nuevo);
  IF p.category NOT IN ('Líquidos','Herramientas') OR p.presentation NOT IN ('','Granel','Botella') THEN RAISE EXCEPTION 'CT: Categoría o presentación inválida.'; END IF;
  IF (p.category='Líquidos' AND p.unit NOT IN ('ml','g')) OR (p.category='Herramientas' AND (p.unit NOT IN ('pieza','par','paquete','rollo','bolsa','g','kg') OR p.presentation<>'')) THEN RAISE EXCEPTION 'CT: Unidad incompatible con la categoría.'; END IF;
  IF p.minimum<0 OR p.target<p.minimum OR p.pack<=0 OR p.cost<0 OR p.minimum>1e9 OR p.target>1e9 OR p.pack>1e9 OR p.cost>1e9
   OR p.minimum::text IN ('NaN','Infinity','-Infinity') OR p.target::text IN ('NaN','Infinity','-Infinity') OR p.pack::text IN ('NaN','Infinity','-Infinity') OR p.cost::text IN ('NaN','Infinity','-Infinity') THEN RAISE EXCEPTION 'CT: Revisa cantidades, costo y mínimos.'; END IF;
  IF EXISTS(SELECT 1 FROM products x WHERE x.id<>registro AND lower(trim(x.code))=lower(trim(p.code))) THEN RAISE EXCEPTION 'CT: Ese identificador ya existe.'; END IF;
  tiene_historial=EXISTS(SELECT 1 FROM movements WHERE product_id=registro) OR EXISTS(SELECT 1 FROM purchase_lines WHERE product_id=registro) OR EXISTS(SELECT 1 FROM monthly_plans WHERE product_id=registro);
  IF tiene_historial AND (p.unit<>actual->>'unit' OR p.category<>actual->>'category' OR p.presentation<>actual->>'presentation' OR ((actual->>'presentation')='Botella' AND p.pack<>(actual->>'pack')::double precision)) THEN RAISE EXCEPTION 'CT: La unidad, categoría, presentación y contenido de botellas con historial se conservan. Crea otra presentación para reenvasar.'; END IF;
  IF p.bulk_product_id<>actual->>'bulk_product_id' AND EXISTS(SELECT 1 FROM movements WHERE product_id=registro AND transfer_id<>'') THEN RAISE EXCEPTION 'CT: El vínculo de un rellenado con historial se conserva.'; END IF;
  IF p.presentation='Botella' THEN
   IF NOT EXISTS(SELECT 1 FROM products g WHERE g.id=p.bulk_product_id AND g.id<>registro AND g.presentation='Granel' AND g.unit=p.unit AND g.category='Líquidos' AND NOT EXISTS(SELECT 1 FROM catalog_status s WHERE s.entity='product' AND s.record_id=g.id AND s.inactive=1)) THEN RAISE EXCEPTION 'CT: Selecciona un granel activo y compatible.'; END IF;
  ELSIF p.bulk_product_id<>'' THEN RAISE EXCEPTION 'CT: Solo las botellas se vinculan a un granel.';
  END IF;
  IF EXISTS(SELECT 1 FROM products b WHERE b.bulk_product_id=registro AND (p.presentation<>'Granel' OR b.unit<>p.unit OR p.category<>'Líquidos')) THEN RAISE EXCEPTION 'CT: Este granel tiene botellas vinculadas.'; END IF;
  UPDATE products SET name=p.name,code=p.code,brand=p.brand,supplier=p.supplier,unit=p.unit,category=p.category,minimum=p.minimum,target=p.target,pack=p.pack,cost=p.cost,location=p.location,presentation=p.presentation,bulk_product_id=p.bulk_product_id WHERE id=registro;
 ELSE
  a=jsonb_populate_record(NULL::assets,nuevo);
  IF EXISTS(SELECT 1 FROM assets x WHERE x.id<>registro AND x.kind=a.kind AND lower(trim(x.code))=lower(trim(a.code))) THEN RAISE EXCEPTION 'CT: Ese identificador ya existe.'; END IF;
  FOREACH k IN ARRAY ARRAY['purchase_date','last_service','next_service'] LOOP
   valor=nuevo->>k;
   IF valor<>'' THEN PERFORM _fecha(valor); END IF;
  END LOOP;
  IF a.quantity<0 OR a.repair_quantity<0 OR a.repair_quantity>a.quantity OR a.quantity>1e9 THEN RAISE EXCEPTION 'CT: La cantidad por reparar no puede superar el total.'; END IF;
  IF a.kind='Accesorio' THEN
   IF jsonb_typeof(a.machine_ids::jsonb)<>'array' OR EXISTS(SELECT 1 FROM jsonb_array_elements(a.machine_ids::jsonb) x WHERE jsonb_typeof(x)<>'string') THEN RAISE EXCEPTION 'CT: Revisa las máquinas asociadas.'; END IF;
   IF EXISTS(SELECT 1 FROM jsonb_array_elements_text(a.machine_ids::jsonb) x WHERE NOT EXISTS(SELECT 1 FROM assets m WHERE m.id=x AND m.kind='Máquina' AND NOT EXISTS(SELECT 1 FROM catalog_status s WHERE s.entity='asset' AND s.record_id=m.id AND s.inactive=1))) THEN RAISE EXCEPTION 'CT: Selecciona máquinas activas.'; END IF;
   IF a.machine_id<>'' AND NOT EXISTS(SELECT 1 FROM assets m WHERE m.id=a.machine_id AND m.kind='Máquina' AND NOT EXISTS(SELECT 1 FROM catalog_status s WHERE s.entity='asset' AND s.record_id=m.id AND s.inactive=1)) THEN RAISE EXCEPTION 'CT: Selecciona una máquina activa.'; END IF;
   IF a.machine_id='' AND jsonb_array_length(a.machine_ids::jsonb)=0 THEN RAISE EXCEPTION 'CT: Asocia el accesorio a una máquina.'; END IF;
  ELSIF a.quantity<>(actual->>'quantity')::integer OR a.repair_quantity<>(actual->>'repair_quantity')::integer OR a.machine_id<>actual->>'machine_id' OR a.machine_ids<>actual->>'machine_ids' THEN RAISE EXCEPTION 'CT: Las cantidades y asociaciones corresponden a accesorios.';
  END IF;
  UPDATE assets SET name=a.name,code=a.code,brand=a.brand,purchase_date=a.purchase_date,serial=a.serial,initial_state=a.initial_state,initial_note=a.initial_note,model=a.model,subbrand=a.subbrand,tax_status=a.tax_status,verification_month=a.verification_month,verification_status=a.verification_status,last_service=a.last_service,next_service=a.next_service,shelf=a.shelf,quantity=a.quantity,repair_quantity=a.repair_quantity,machine_id=a.machine_id,machine_ids=a.machine_ids WHERE id=registro;
 END IF;
 INSERT INTO _catalogo_ediciones(id,entidad,registro,actor,motivo,antes,despues) VALUES(solicitud,entidad,registro,actor,trim(motivo),actual,nuevo);
 resultado=jsonb_build_object('ok',true,'id',registro);
 INSERT INTO _solicitudes(id,actor,datos,resultado) VALUES(solicitud,actor,peticion,resultado);
 RETURN resultado;
END $$;
REVOKE ALL ON _catalogo_ediciones FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON FUNCTION editar_ficha(text,text,text,text,jsonb,jsonb,text) FROM PUBLIC,anon,authenticated,service_role;
COMMIT;
SELECT 'pruebas' AS entorno, 'Edición de fichas preparada' AS resultado;
