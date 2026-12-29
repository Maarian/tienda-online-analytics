"""Extension local para Gestion Comercial v0.1; colocar junto a app.py."""
import base64
import hashlib
import io
import json
import re
import sqlite3
import threading
import uuid
import webbrowser
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import urlparse
from http.server import ThreadingHTTPServer

import app
from receipt_layout import parse_page

MAX_BYTES = 15 * 1024 * 1024
CENT = Decimal("0.01")


def decode_file(d):
    name = Path(str(d.get("filename", "")).replace("\\", "/")).name
    ext = Path(name).suffix.lower()
    if ext not in {".pdf", ".jpg", ".jpeg", ".png", ".webp"}:
        raise ValueError("Selecciona un PDF o imagen.")
    raw = base64.b64decode(d.get("file", ""), validate=True)
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("El archivo debe pesar entre 1 byte y 15 MB.")
    return name, ext, raw, hashlib.sha256(raw).hexdigest()


def money(x):
    try:
        n = Decimal(str(x))
        if not n.is_finite() or n < 0 or n > 1_000_000_000_000:
            raise ValueError("Importe invalido.")
        return n.quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError):
        raise ValueError("Importe invalido.") from None


def ar_money(s):
    s = s.replace("$", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", s):
        s = s.replace(".", "")
    return money(s)


AMOUNT = r"\$?\s*\d+(?:[.,]\d+)*"
LINE = re.compile(r"^\s*(\d{1,6})\s+(.+?)\s+(" + AMOUNT +
                  r")\s+(" + AMOUNT + r")\s*$")
TOTAL = re.compile(r"^\s*total(?:\s+a\s+pagar)?\s*:?\s*(" + AMOUNT + r")\s*$", re.I)


def suggest(text):
    """Formato inicial: cantidad descripcion precio_unitario subtotal."""
    items, totals = [], []
    for line in text.splitlines():
        m = TOTAL.fullmatch(line)
        if m:
            try:
                totals.append(str(ar_money(m[1])))
            except ValueError:
                pass
            continue
        m = LINE.fullmatch(line)
        if not m or re.search(r"\b(?:subtotal|iva|total|cuit|fecha|descuento)\b", m[2], re.I):
            continue
        try:
            qty, unit, subtotal = int(m[1]), ar_money(m[3]), ar_money(m[4])
            if qty > 0 and unit > 0 and abs(qty * unit - subtotal) <= CENT:
                items.append(dict(name=m[2].strip(), qty=qty, cost=str(unit)))
        except ValueError:
            continue
    return {"items": items, "total": totals[0] if len(totals) == 1 else ""}


def extract_text(raw, ext):
    import pymupdf
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 25_000_000
    def ocr(img):
        import pytesseract
        import os
        path = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Tesseract-OCR" / "tesseract.exe"
        if path.is_file():
            pytesseract.pytesseract.tesseract_cmd = str(path)
        return pytesseract.image_to_string(img, lang="spa", timeout=45)
    if ext == ".pdf":
        out = []
        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            if doc.needs_pass or len(doc) > 10:
                raise ValueError("Usa un PDF sin clave y de hasta 10 paginas.")
            for page in doc:
                text = page.get_text(sort=True)
                if len(text.strip()) < 30:
                    pix = page.get_pixmap(dpi=180, colorspace=pymupdf.csRGB, alpha=False)
                    with Image.frombytes("RGB", [pix.width, pix.height], pix.samples) as im:
                        text = ocr(im)
                out.append(text)
        return "\n".join(out)
    with Image.open(io.BytesIO(raw)) as img:
        return ocr(img.convert("RGB"))


def layout_preview(raw, ext):
    if ext != ".pdf":
        return {}
    import pymupdf
    with pymupdf.open(stream=raw, filetype="pdf") as doc:
        if doc.needs_pass or len(doc) != 1:
            return {}
        page = doc[0]
        return parse_page(page.get_text("words"), page.rect.width)


def migrate():
    with app.connect() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS receipt_imports(
            purchase_id INTEGER PRIMARY KEY REFERENCES purchases(id) ON DELETE RESTRICT,
            digest TEXT NOT NULL UNIQUE
        );
        CREATE TABLE IF NOT EXISTS receipt_lines(
            id INTEGER PRIMARY KEY,
            purchase_id INTEGER NOT NULL REFERENCES receipt_imports(purchase_id) ON DELETE RESTRICT,
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            unit_cost TEXT NOT NULL
        );
        CREATE TRIGGER IF NOT EXISTS imported_purchase_update
        BEFORE UPDATE ON purchases WHEN EXISTS(
            SELECT 1 FROM receipt_imports WHERE purchase_id=OLD.id
        ) BEGIN SELECT RAISE(ABORT, 'Compra importada: no editar desde el formulario manual'); END;
        CREATE TRIGGER IF NOT EXISTS imported_purchase_delete
        BEFORE DELETE ON purchases WHEN EXISTS(
            SELECT 1 FROM receipt_imports WHERE purchase_id=OLD.id
        ) BEGIN SELECT RAISE(ABORT, 'Compra importada: no eliminar desde el formulario manual'); END;
        """)
        if "supplier_code" not in {r[1] for r in c.execute("PRAGMA table_info(receipt_lines)")}:
            c.execute("ALTER TABLE receipt_lines ADD COLUMN supplier_code TEXT NOT NULL DEFAULT ''")


def duplicate(c, digest):
    if c.execute("SELECT 1 FROM receipt_imports WHERE digest=?", (digest,)).fetchone():
        return True
    # Incluye comprobantes cargados manualmente en v0.1.
    for row in c.execute("SELECT stored FROM purchases WHERE stored IS NOT NULL"):
        path = app.UPLOAD / Path(row["stored"]).name
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
            return True
    return False


def confirm(d):
    name, ext, raw, digest = decode_file(d)
    supplier = str(d.get("supplier", "")).strip()
    day = date.fromisoformat(str(d.get("day", ""))).isoformat()
    total = money(d.get("total"))
    if d.get("purchase_confirmed") is not True:
        raise ValueError("Confirma que la compra fue pagada y recibida.")
    if not supplier or total <= 0:
        raise ValueError("Indica proveedor e importe total positivo.")
    lines = d.get("items", [])
    if not isinstance(lines, list) or not 1 <= len(lines) <= 500:
        raise ValueError("Agrega entre 1 y 500 productos.")
    clean = []
    for line in lines:
        title = str(line.get("name", "")).strip()
        qty = app.num(line, "qty", integer=True)
        supplier_code = str(line.get("code") or "").strip()[:100]
        cost = money(line.get("cost"))
        product_id = int(line.get("product_id") or 0)
        if not title or not 1 <= qty <= 1_000_000 or cost <= 0 or product_id < 0:
            raise ValueError("Revisa nombre, cantidad y costo de cada linea.")
        clean.append((title, qty, cost, product_id, supplier_code))
    difference = total - sum((q * cost for _, q, cost, _, _ in clean), Decimal(0))
    if difference and d.get("accept_difference") is not True:
        raise ValueError("Los productos no suman el total. Revisa o confirma la diferencia.")
    stored = uuid.uuid4().hex + ext
    path = app.UPLOAD / stored
    written = False
    try:
        with app.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            if duplicate(c, digest):
                raise ValueError("Este archivo ya fue registrado.")
            path.write_bytes(raw)
            written = True
            note = "Importacion revisada. Diferencia total vs lineas: " + str(difference)
            pid = c.execute("INSERT INTO purchases(day,supplier,total,note,filename,stored) VALUES(?,?,?,?,?,?)",
                            (day, supplier, float(total), note, name, stored)).lastrowid
            c.execute("INSERT INTO receipt_imports VALUES(?,?)", (pid, digest))
            for title, qty, cost, product_id, supplier_code in clean:
                if product_id:
                    old = c.execute("SELECT stock,cost FROM products WHERE id=?", (product_id,)).fetchone()
                    if old is None:
                        raise ValueError("Producto seleccionado no existe.")
                    # Costo promedio ponderado del inventario disponible.
                    weighted = (old["stock"] * money(old["cost"]) + qty * cost) / (old["stock"] + qty)
                    c.execute("UPDATE products SET stock=stock+?,cost=? WHERE id=?",
                              (qty, float(money(weighted)), product_id))
                else:
                    product_id = c.execute("INSERT INTO products(name,supplier,cost,stock) VALUES(?,?,?,?)",
                                           (title, supplier, float(cost), qty)).lastrowid
                c.execute("INSERT INTO receipt_lines(purchase_id,product_id,quantity,unit_cost,supplier_code) VALUES(?,?,?,?,?)",
                          (pid, product_id, qty, str(cost), supplier_code))
                c.execute("INSERT INTO movements(product_id,day,delta,note) VALUES(?,?,?,?)",
                          (product_id, day, qty, "Compra importada #" + str(pid)))
        return {"ok": True, "id": pid}
    except Exception:
        if written:
            path.unlink(missing_ok=True)
        raise


class Handler(app.Handler):
    def do_GET(self):
        p = urlparse(self.path).path
        if p == "/":
            html = (app.ROOT / "index.html").read_text(encoding="utf-8")
            html = html.replace("</body>", '<script src="/receipt-import.js"></script></body>')
            return self.send_bytes(html.encode(), "text/html; charset=utf-8")
        if p == "/receipt-import.js":
            return self.send_bytes(Path(__file__).with_name("receipt-import.js").read_bytes(),
                                   "text/javascript; charset=utf-8")
        return super().do_GET()

    def do_POST(self):
        p = urlparse(self.path).path
        if p not in {"/api/receipt-preview", "/api/receipt-confirm", "/api/delete", "/api/purchase"}:
            return super().do_POST()
        try:
            if self.headers.get("Origin") not in (None, "http://127.0.0.1:8765", "http://localhost:8765"):
                return self.js({"error": "Origen no permitido"}, 403)
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 24_000_000 or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                raise ValueError("Solicitud invalida.")
            body = self.rfile.read(n)
            d = json.loads(body)
            if p in {"/api/delete", "/api/purchase"}:
                # v0.1 borra archivos antes de confirmar SQL; interceptar antes.
                if d.get("id") and (p == "/api/purchase" or d.get("table") == "purchases"):
                    with app.connect() as c:
                        if c.execute("SELECT 1 FROM receipt_imports WHERE purchase_id=?", (int(d["id"]),)).fetchone():
                            raise ValueError("Compra importada: no modificar ni eliminar desde el formulario manual.")
                original = self.rfile
                try:
                    self.rfile = io.BytesIO(body)
                    return super().do_POST()
                finally:
                    self.rfile = original
            if p == "/api/receipt-confirm":
                return self.js(confirm(d))
            name, ext, raw, digest = decode_file(d)
            with app.connect() as c:
                if duplicate(c, digest):
                    raise ValueError("Este archivo ya fue registrado.")
            try:
                text = extract_text(raw, ext)
                warning = "" if text.strip() else "No se reconocio texto; completa las lineas manualmente."
            except Exception as e:
                text = ""
                warning = "No se pudo extraer texto: " + str(e)[:300] + ". Puedes completar manualmente."
            try:
                layout = layout_preview(raw, ext)
            except Exception:
                layout = {}
            result = suggest(text)
            if layout.get("items") or layout.get("warning"):
                result.update(layout)
            else:
                result.update({k: v for k, v in layout.items() if k in {"day", "kind"} or k == "total" and v})
            result["text"] = text
            result["warning"] = " ".join(filter(None, [warning, result.get("warning", "")]))
            return self.js(result)
        except (ValueError, KeyError, TypeError, sqlite3.Error, OverflowError) as e:
            return self.js({"error": str(e)}, 400)
        except Exception:
            return self.js({"error": "No se pudo procesar el comprobante."}, 500)


if __name__ == "__main__":
    migrate()
    server = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    print("Gestion local v0.2 - http://127.0.0.1:8765", flush=True)
    threading.Timer(.6, lambda: webbrowser.open("http://127.0.0.1:8765")).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
