"""Geometry-aware receipt parser. Never silently accepts ambiguous totals."""
import re
import unicodedata
from datetime import datetime
from decimal import Decimal


def norm(s):
    return ''.join(c for c in unicodedata.normalize('NFKD', s.upper()) if not unicodedata.combining(c))


def amount(s):
    # The last separator is decimal if followed by exactly two digits.
    s = s.strip().replace('$', '').replace('O', '0').replace('o', '0')
    if not re.fullmatch(r'\d+(?:[., ]\s*\d+)*', s):
        raise ValueError('Invalid amount')
    m = re.search(r'[., ]\s*(\d{2})$', s)
    if m:
        return Decimal(re.sub(r'[., ]', '', s[:m.start()]) + '.' + m[1])
    if re.fullmatch(r'\d+|\d{1,3}(?:[., ]\d{3})+', s):
        return Decimal(re.sub(r'[., ]', '', s))
    raise ValueError('Ambiguous amount')


def groups(words, tolerance=6.5):
    rows = []
    for w in sorted(words, key=lambda w: (w[1]+w[3])/2):
        y = (w[1]+w[3])/2
        if not rows or abs(y - rows[-1][0]) > tolerance:
            rows.append((y, [w]))
        else:
            rows[-1][1].append(w)
    return [' '.join(w[4] for w in sorted(ws,key=lambda w:w[0])) for _, ws in rows]


def parse_page(words, width):
    # Coordinates normalized by page width. Column bands are guarded by header signature.
    ws = [(x0/width*600,y0/width*600,x1/width*600,y1/width*600,t) for x0,y0,x1,y1,t,*_ in words]
    tokens = [norm(w[4]) for w in ws]
    text = ' '.join(tokens)
    budget = 'PRESUPUESTO' in tokens or 'REMITO' in tokens
    kind = 'presupuesto' if budget else 'nota de artículos' if 'ARTICULOS' in tokens else 'comprobante'
    dates = re.findall(r'\b\d{1,2}/\d{1,2}/\d{4}\b', text)
    day = ''
    if dates:
        try: day = datetime.strptime(dates[0],'%d/%m/%Y').date().isoformat()
        except ValueError: pass
    result = dict(items=[],total='',day=day,kind=kind,warning='')
    def cx(w): return (w[0]+w[2])/2
    def cy(w): return (w[1]+w[3])/2
    headers = [w for w in ws if norm(w[4])=='CANTIDAD']
    if not headers: return result
    header = min(headers,key=cy)
    if 'PARCIAL' in tokens and 'DESCRIPCION' in tokens:
        bands = [(20,73),(73,120),(120,360),(370,465),(480,600)]
        layout='decimal'
    elif 'DETALLE' in tokens and 'P.UNIT' in tokens and 'REMITO' in tokens:
        bands = [(46,95),(95,155),(155,409),(409,465),(500,600)]
        layout='remito'
    elif 'DETALLE' in tokens and 'BON.' in tokens:
        bands = [(100,174),(32,99),(175,425),(425,490),(509,600)]
        layout='codigo'
    else: return result
    # Last TOTAL after header (not a header TOTAL or SUBTOTAL).
    total_labels = [w for w in ws if norm(w[4])=='TOTAL' and cy(w)>cy(header)+20]
    if not total_labels: return result
    label=max(total_labels,key=cy)
    total_words=[w for w in ws if cx(w)>cx(label)+30 and abs(cy(w)-cy(label))<20 and re.search(r'\d',w[4])]
    try: result['total']=str(amount(' '.join(w[4] for w in sorted(total_words,key=lambda w:w[0]))))
    except ValueError: pass
    # Stop at first subtotal/footer, not final total, to avoid summary amounts.
    footers = [cy(w) for w in ws if norm(w[4])=='SUBTOTAL' and cy(w)>cy(header)+20]
    bottom=min([cy(label)-12]+[y-12 for y in footers])
    header_end=max(cy(w) for w in ws if abs(cy(w)-cy(header))<15 and norm(w[4]) in {"CANTIDAD","CODIGO","DETALLE","DESCRIPCION","PRECIO","PARCIAL","P.UNIT","P.","UNIT.","BON.","TOTAL","DTO"})
    cols=[]
    for lo,hi in bands:
        cols.append(groups([w for w in ws if lo<=cx(w)<hi and header_end+2<cy(w)<bottom]))
    if not cols[0] or len({len(c) for c in cols})!=1:
        result['warning']='Columnas incompletas o ambiguas: revisá el comprobante y completá manualmente.'
        return result
    for q,code,name,unit,subtotal in zip(*cols):
        try:
            q=q.strip()
            if layout=='decimal':
                m=re.fullmatch(r'(\d+)(?:[., ]00)?',q)
                if not m: raise ValueError('Quantity')
                q=m[1]
            if not q.isdigit() or int(q)<1: raise ValueError('Quantity')
            qty=int(q); cost=amount(unit); sub=amount(subtotal)
            if cost<=0 or abs(qty*cost-sub)>Decimal('0.01'): raise ValueError('Subtotal')
            code=re.sub(r'\s+','',code).lstrip('|')
            if not re.fullmatch(r'[A-Za-z0-9-]+',code): raise ValueError('Code')
            pack=re.search(r'\bX\s*(\d+)\s*UNIDAD',norm(name))
            result['items'].append(dict(name=name,qty=qty,cost=str(cost),code=code,pack_hint=int(pack[1]) if pack else 1))
        except ValueError:
            result['warning']='Una o más líneas no cuadran: revisá el texto y completá las faltantes.'
    if result['total'] and sum((Decimal(i['cost'])*i['qty'] for i in result['items']),Decimal(0))!=Decimal(result['total']):
        result['warning']='La suma de las líneas no coincide con el total: revisión obligatoria.'
    return result
