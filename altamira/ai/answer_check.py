"""Compare the model's prose with what the engine read. Python states facts; the model writes text.

Only plain contradictions are reported, each one against data of the same turn. Nothing here
changes a state, a draft or an authorization.
"""
import re

from altamira.ads.keyword_guard import accentless

_ON = re.compile(r'\b(?:activas?|activad[ao]s?|en marcha|en funcionamiento|publicad[ao]s?|lanzad[ao]s?|en circulacion|sirviendo|enabled)\b')
_OFF = re.compile(r'\b(?:pausad[ao]s?|en pausa|detenid[ao]s?|parad[ao]s?|inactiv[ao]s?|paused)\b')
# Advice, conditions and denials are not claims about the present state.
_NOT_A_CLAIM = re.compile(r'\b(?:no|ni|sin|nunca|cuando|si|antes de|para|una vez|hasta|activar|activarla|pausar|pausarla|recomiendo|recomendacion|propongo|deberia|podria|conviene|quieres|estaba|estuvo)\b|\?')
_NO_ADS = re.compile(r'\b(?:no (?:hay|existen|tiene|incluye|se han (?:generado|creado|redactado)|consta[n]?)|sin|faltan?(?: por)?(?: crear| redactar)?)\s+(?:ningun(?:os)?\s+|los\s+)?(?:anuncios?|rsas?|creatividades)\b')
_NO_MEASURE = re.compile(r'\b(?:no (?:he|se ha|hemos|pude|he podido|se ha podido|tengo)(?: podido)?\s*(?:consultad[oa]|consultar|revisad[oa]|revisar|leid[oa]|leer|acceso a|datos de)|sin (?:consultar|revisar|datos de))\s+(?:la |los |las |el )?(?:medicion|conversiones|objetivos)\b')
_WHOLE = re.compile(r'\b(?:tod[oa]s? (?:el estudio|la investigacion|las keywords|las palabras clave|los terminos)|(?:el estudio|la investigacion) (?:complet[oa]|enter[oa])|analisis (?:completo|exhaustivo) del estudio)\b')
_SPLIT = re.compile(r'(?<=[.!?;])\s+|\n+')

SOURCES = (('Google Ads', re.compile(r'^(?:read_ads|read_detail|diagnose_account|review_ads|campaign_settings|compare_research|keyword_planner|creative_audit|sem_)')),
           ('objetivos y medición', re.compile(r'^(?:measurement|prepare_measurement|read_ads_conversions|diagnose_account)')), ('GA4', re.compile(r'^read_ga4')), ('GTM', re.compile(r'^(?:read_gtm|gtm_)')),
           ('Search Console', re.compile(r'^(?:read_gsc|inspect_index)')), ('estudio importado', re.compile(r'^(?:read_research|search_research|get_research_section|compare_research)')),
           ('documentos', re.compile(r'^(?:get|list)_client_document')), ('landings', re.compile(r'^(?:check_landing|browse_landing|audit_landing|capture_)')))
STATE = {'DRAFT': 'borrador guardado, sin validar', 'VALIDATED': 'validado por Google, sin aplicar', 'APPLYING': 'envío en curso', 'CREATED_PAUSED': 'campaña creada en pausa, pendiente de comprobar', 'VERIFIED_PAUSED': 'campaña creada en pausa y comprobada',
         'APPLIED': 'aplicado, pendiente de comprobar', 'VERIFIED': 'aplicado y comprobado', 'REVIEW_REQUIRED': 'requiere revisión: resultado no confirmado', 'SUPERSEDED': 'sustituido por una revisión'}


def campaigns(captures):
    """{id: (name, status)} from live configuration rows of this turn."""
    out = {}
    for rows in captures:
        for r in rows or []:
            c = r.get('campaign') if isinstance(r, dict) else None
            if isinstance(c, dict) and c.get('id') and c.get('status') in ('ENABLED', 'PAUSED'):
                out[str(c['id'])] = (str(c.get('name') or c['id']), c['status'])
    return out


def contradictions(text, *, known=None, ads=0, measured=False, sample=None):
    """Lines that correct the text. `sample` is (rows shown to the model, rows of the study)."""
    out, known = [], known or {}
    for part in _SPLIT.split(text):
        plain = accentless(part)
        if not plain:
            continue
        if known and not _NOT_A_CLAIM.search(plain):
            on, off = bool(_ON.search(plain)), bool(_OFF.search(plain))
            named = [v for k, v in known.items() if k in plain or accentless(v[0]) in plain]
            # Without a name, the sentence can only be settled when every campaign read has the same state.
            if not named and re.search(r'\b(?:la|tu|esta) campana\b', plain) and len({v[1] for v in known.values()}) == 1:
                named = list(known.values())[:1] if len(known) == 1 else []
            for name, status in named if len(named) == 1 and on != off else []:
                if on and status == 'PAUSED':
                    out.append('«' + name + '» está en pausa en Google Ads, no activa.')
                elif off and status == 'ENABLED':
                    out.append('«' + name + '» está activa en Google Ads, no en pausa.')
        if ads and _NO_ADS.search(plain):
            out.append('El diseño sí incluye anuncios: ' + str(ads) + ' RSA.')
        if measured and _NO_MEASURE.search(plain):
            out.append('La medición y los objetivos de Google Ads sí se han consultado en este turno.')
        if sample and sample[0] < sample[1] and _WHOLE.search(plain):
            out.append('El modelo ha visto ' + str(sample[0]) + ' de ' + str(sample[1]) + ' términos del estudio; los recuentos totales los calcula el motor.')
    return list(dict.fromkeys(out))


def consulted(trace):
    """(sources read, sources that failed) in plain names, from the tool record."""
    good, bad = [], []
    for name, pattern in SOURCES:
        states = [t['status'] for t in trace if pattern.match(str(t.get('tool', '')))]
        if states:
            (good if 'ok' in states or 'partial' in states else bad).append(name)
    return good, bad


def state(code):
    return STATE.get(code, 'estado ' + str(code))
