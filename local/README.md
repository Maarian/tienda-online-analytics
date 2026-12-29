# Gestión Comercial local — extensión v0.2 (experimental)

Este directorio complementa el ZIP **Gestion_Comercial_Local v0.1**, no sustituye la página pública del proyecto. No contiene la app base ni datos comerciales.

## Windows, sin Docker
1. Cerrá la versión v0.1 y respaldá toda su carpeta datos.
2. Copiá los archivos de este directorio en la misma carpeta que app.py, index.html e Iniciar.bat de v0.1. No reemplaces el index.html.
3. Instalá Python 3.10 o superior (incluyendo el launcher py). Para fotos y PDF escaneados, instalá Tesseract OCR con idioma español (spa) y agregalo al PATH, o dejalo en Program Files/Tesseract-OCR. Los PDF de texto no requieren Tesseract.
4. Ejecutá Iniciar-v02.bat. La primera ejecución descarga dependencias a un entorno virtual local.
5. Abrí Compras y gastos > Importar comprobante y stock.

## Flujo
Seleccioná un comprobante, leé el texto, corregí las líneas, elegí el producto existente o creá uno nuevo, revisá proveedor, fecha, total y confirmá. Se registra una compra, su archivo, sus líneas históricas y movimientos de stock en una transacción. El costo de inventario existente usa promedio ponderado. Ingresá costo unitario final (IVA, bonificaciones incluidos). Si hay diferencia con el total, se exige confirmación explícita; esa diferencia queda en el gasto, no se distribuye automáticamente al inventario.

El parser inicial solo sugiere líneas compatibles con cantidad / descripción / precio unitario / subtotal. Otros formatos se completan manualmente a partir del texto. OCR no equivale a una lectura exacta; la revisión es obligatoria. Se detectan archivos idénticos por SHA-256, no fotografías distintas del mismo comprobante. No se infiere proveedor o fecha automáticamente.

Las compras importadas no se pueden editar ni eliminar desde el formulario manual; todavía no existe una reversión de compra integrada. Los productos con historial importado no se pueden eliminar. Usá el arranque v0.2, no el anterior, para evitar que el código antiguo intente eliminar el archivo antes de que SQLite rechace la operación.

Sin API de Mercado Libre y sin enviar documentos a terceros. El servidor escucha solo en 127.0.0.1. Esta versión no está validada todavía con facturas reales ni con Windows. No subas datos/, archivos de comprobantes, credenciales ni bases de datos al repositorio.

## Pruebas
Desde la carpeta local con app.py, ejecutá `py -3 -m unittest test_receipt_import.py`. Las pruebas de parser y transacciones usan datos ficticios y una base temporal.
