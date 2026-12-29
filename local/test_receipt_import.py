import base64
import sqlite3
import tempfile
import unittest
from pathlib import Path
import v02

class TestImport(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db, self.old_upload = v02.app.DB, v02.app.UPLOAD
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(setattr, v02.app, "DB", self.old_db)
        self.addCleanup(setattr, v02.app, "UPLOAD", self.old_upload)
        root = Path(self.temp.name)
        v02.app.DB, v02.app.UPLOAD = root / "test.db", root / "receipts"
        v02.app.UPLOAD.mkdir()
        with v02.app.connect() as c:
            c.executescript("""
            CREATE TABLE products(id INTEGER PRIMARY KEY,name TEXT,supplier TEXT,cost REAL,stock INTEGER);
            CREATE TABLE purchases(id INTEGER PRIMARY KEY,day TEXT,supplier TEXT,total REAL,note TEXT,filename TEXT,stored TEXT);
            CREATE TABLE movements(id INTEGER PRIMARY KEY,product_id INTEGER,day TEXT,delta INTEGER,note TEXT);
            """)
        v02.migrate()

    def payload(self):
        return dict(filename="fixture.pdf",file=base64.b64encode(b"synthetic").decode(),
                    supplier="Proveedor ficticio",day="2026-01-01",total="2000",purchase_confirmed=True,
                    items=[dict(name="Mazo",qty=2,cost="1000")])

    def test_parse(self):
        r=v02.suggest("2 Mazo 1.000,00 2.000,00\nTOTAL $ 2.000,00")
        self.assertEqual(r["total"],"2000.00")
        self.assertEqual(r["items"],[dict(name="Mazo",qty=2,cost="1000.00")])

    def test_duplicate(self):
        v02.confirm(self.payload())
        with self.assertRaises(ValueError):
            v02.confirm(self.payload())
        with v02.app.connect() as c:
            self.assertEqual(c.execute("SELECT stock FROM products").fetchone()[0],2)

    def test_rollback(self):
        d=self.payload()
        d["items"].append(dict(name="X",qty=1,cost="10",product_id=999))
        d["total"]="2010"
        with self.assertRaises(ValueError):
            v02.confirm(d)
        with v02.app.connect() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM purchases").fetchone()[0],0)
            self.assertEqual(c.execute("SELECT count(*) FROM products").fetchone()[0],0)
        self.assertEqual(list(v02.app.UPLOAD.iterdir()),[])

    def test_difference_requires_confirmation(self):
        d=self.payload(); d["total"]="2500"
        with self.assertRaises(ValueError):
            v02.confirm(d)
        d["accept_difference"]=True
        v02.confirm(d)

if __name__ == "__main__":
    unittest.main()
