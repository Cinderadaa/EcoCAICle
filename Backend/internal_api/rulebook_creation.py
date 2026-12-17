"""Bounded Rulebook form/file conversion. No inferred bins, aliases or RDF allowlists."""
import base64
import binascii
import csv
import io
import json
import math
import posixpath
import zipfile
import xml.etree.ElementTree as ET
from fastapi import HTTPException
from . import back_office_config, kiosk_configuration
from .database import connect_database
from .mapping_config import MAPPABLE_WASTE_CATEGORIES, _reject_duplicate_json_keys

HEADERS = ['kind', 'key', 'bin_id', 'value']
MAX_BYTES = 700_000


def invalid(message):
    raise HTTPException(422, detail={'error': 'invalid_rulebook_import', 'message': message})


def xml(data):
    if b'\x00' in data or b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
        invalid('XML entities are not supported')
    return ET.fromstring(data)


def xlsx_rows(data):
    ns = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        entries = book.infolist()
        if len(entries) > 128 or len({e.filename for e in entries}) != len(entries) or sum(e.file_size for e in entries) > 4_000_000:
            invalid('Workbook exceeds expanded size/file limits')
        sheets = xml(book.read('xl/workbook.xml')).findall('m:sheets/m:sheet', ns)
        if len(sheets) != 1:
            invalid('Use a workbook containing exactly one sheet')
        rel_id = sheets[0].get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
        rels = xml(book.read('xl/_rels/workbook.xml.rels'))
        relation = next((r for r in rels if r.get('Id') == rel_id and r.get('TargetMode') != 'External'), None)
        if relation is None:
            invalid('Invalid worksheet relationship')
        target = relation.get('Target', '')
        path = target.lstrip('/') if target.startswith('/') else posixpath.normpath('xl/' + target)
        if not path.startswith('xl/worksheets/') or '..' in path:
            invalid('Invalid worksheet path')
        shared = []
        if 'xl/sharedStrings.xml' in book.namelist():
            shared = [''.join(t.text or '' for t in si.findall('.//m:t', ns)) for si in xml(book.read('xl/sharedStrings.xml'))]
        result = []
        for row in xml(book.read(path)).findall('m:sheetData/m:row', ns):
            cells = ['', '', '', '']
            seen = set()
            for cell in row:
                if cell.find('m:f', ns) is not None:
                    invalid('Formula cells are not allowed')
                reference = cell.get('r', '')
                column = ''.join(c for c in reference if c.isalpha())
                if column not in 'ABCD' or len(column) != 1 or column in seen:
                    invalid('Only unique columns A-D are supported')
                seen.add(column)
                value = cell.find('m:v', ns)
                text = value.text or '' if value is not None else ''
                if cell.get('t') == 's':
                    text = shared[int(text)]
                elif cell.get('t') == 'inlineStr':
                    text = ''.join(t.text or '' for t in cell.findall('m:is//m:t', ns))
                cells[ord(column)-65] = text
            result.append(cells)
        return table_rows(result)


def table_rows(table):
    if not table or table[0] != HEADERS or len(table) > 256:
        invalid('Expected header kind,key,bin_id,value and at most 255 data rows')
    rows = []
    for values in table[1:]:
        if len(values) != 4 or any(len(str(v)) > 4096 for v in values):
            invalid('Each row must contain four bounded columns')
        if any(str(v).strip() for v in values):
            rows.append(dict(zip(HEADERS, [str(v).strip() for v in values])))
    return rows


def form_config(location, rows):
    if not isinstance(rows, list) or not rows or len(rows) > 255:
        invalid('Provide category destinations and explicit settings')
    categories, settings = {}, {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != set(HEADERS):
            invalid('Each row requires kind,key,bin_id,value')
        if any(not isinstance(v, str) for v in row.values()):
            invalid('Table cells must be text')
        kind, key, bin_id, value = (row[k].strip() for k in HEADERS)
        if kind == 'category' and key in MAPPABLE_WASTE_CATEGORIES and not value:
            if key in categories: invalid('Duplicate category: ' + key)
            categories[key] = bin_id
        elif kind == 'setting' and key in {'confidence_threshold', 'fallback_bin_id'}:
            if key in settings: invalid('Duplicate setting: ' + key)
            if key == 'fallback_bin_id' and not value: settings[key] = bin_id
            elif key == 'confidence_threshold' and not bin_id: settings[key] = value
            else: invalid('Invalid setting columns')
        else:
            invalid('Unknown row kind/key or unsupported value')
    if set(categories) != set(MAPPABLE_WASTE_CATEGORIES) or set(settings) != {'confidence_threshold','fallback_bin_id'}:
        invalid('Every category, fallback_bin_id and confidence_threshold must be explicitly supplied')
    try: threshold = float(settings['confidence_threshold'])
    except ValueError: invalid('Invalid confidence threshold')
    if not math.isfinite(threshold) or not 0 <= threshold <= 1: invalid('Confidence threshold must be 0-1')
    # These are the existing mandatory medicine/safety engine rules, not a copy
    # of ICT-001's aliases or location-specific RDF exception. Destinations are
    # always supplied by the administrator and checked by the existing validator.
    rules = [
        {'id':'medicine_blister_hazardous','bin_id':categories['hazardous'],'material_subtypes':['medicine_blister_pack'], 'medicine_remaining_values':['present','unknown'],'mapping_reason':'medicine_blister_hazardous'},
        {'id':'medicine_blister_empty','bin_id':categories['general'],'material_subtypes':['medicine_blister_pack'],'medicine_remaining_values':['empty'],'mapping_reason':'medicine_blister_empty'},
    ]
    for name, category in [('infectious','infectious'),('hazardous','hazardous'),('e_waste','ewaste')]:
        rules.append({'id':name,'waste_categories':[category],'bin_id':categories[category],'mapping_reason':name})
    # The form explicitly specifies category routing for clean/dry items only.
    # No material identities, contaminated preparation paths or name aliases are inferred.
    for category in sorted(set(categories)-{'infectious','hazardous','ewaste'}):
        rules.append({'id':'custom_category_'+category,'rule_type':'custom','conditions':{'waste_categories':[category],'visible_conditions':['clean_dry']},'bin_id':categories[category],'mapping_reason':'admin_category_'+category})
    rules.extend([
        {'id':'clean_recyclable_material','visible_conditions':['clean_dry'],'mapping_reason':'clean_recyclable_material'},
        {'id':'rdf_fuel','bin_id':categories['fuel'],'eligible_material_subtypes':[], 'eligible_object_names_th':[], 'visible_conditions':['clean_dry'],'mapping_reason':'rdf_allowlist_match'},
        {'id':'fallback','bin_id':settings['fallback_bin_id'],'mapping_reason':'admin_explicit_fallback'},
    ])
    return {'schema_version':'1.0','location_id':location['id'],'location_name':location['name'], 'mapping_version':'draft-created',
            'enabled':True,'bins':[{'bin_id':b['id'],'bin_number':int(b['bin_number']),'bin_name':b['name'],'enabled':bool(b['active'])} for b in location['bins']],
            'classification_policy':{'confidence_threshold':threshold,'unknown_fallback':{'enabled':True,'bin_id':settings['fallback_bin_id'],'applies_to':['unknown','low_confidence']}},
            'category_mapping':categories,'mapping_rulebook':{'version':'draft-created','ordered_rules':rules,'confidence_overrides':[]}}


def preview(location_id, payload):
    location = back_office_config.get_location(location_id)
    try:
        if set(payload) == {'rows'}:
            raw = form_config(location, payload['rows'])
        elif set(payload) == {'filename','content_base64'}:
            data = base64.b64decode(payload['content_base64'], validate=True)
            if not data or len(data) > MAX_BYTES: invalid('File must be 1-700000 bytes')
            suffix = str(payload['filename']).lower().rsplit('.',1)[-1]
            if suffix == 'json':
                raw = json.loads(data.decode('utf-8-sig'), object_pairs_hook=_reject_duplicate_json_keys)
                if isinstance(raw, list): raw = form_config(location, raw)
            elif suffix == 'csv':
                raw = form_config(location, table_rows(list(csv.reader(io.StringIO(data.decode('utf-8-sig')), strict=True))))
            elif suffix == 'xlsx': raw = form_config(location, xlsx_rows(data))
            else: invalid('Supported file types: .xlsx, .csv, .json')
        else: invalid('Provide rows or filename/content_base64')
        db = connect_database()
        try: kiosk_configuration.validate_mapping(db, location_id, raw)
        finally: db.close()
        result = back_office_config.validate_draft(location_id, raw)
        return {**result, 'config': raw, 'preview_only': True}
    except HTTPException: raise
    except (ValueError, TypeError, KeyError, IndexError, OverflowError, RuntimeError, RecursionError, binascii.Error, zipfile.BadZipFile, ET.ParseError, csv.Error) as exc:
        invalid('Malformed or incompatible import: ' + type(exc).__name__)
