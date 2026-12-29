(() => {
  const section = document.getElementById('purchases');
  if (!section) return;
  const panel = document.createElement('div');
  panel.className = 'panel';
  panel.innerHTML = '<h2>Importar comprobante y stock (v0.2)</h2><p>Revisá los datos antes de confirmar. Los costos deben incluir los impuestos y descuentos que correspondan.</p>'+
    '<input type="file" id="ri-file" accept=".pdf,.png,.jpg,.jpeg,.webp">'+
    '<button id="ri-read" type="button">Leer comprobante</button>'+
    '<p id="ri-msg" role="status"></p><div id="ri-review" hidden>'+
    '<label>Proveedor<input id="ri-supplier"></label><label>Fecha<input type="date" id="ri-day"></label>'+
    '<label>Total abonado (ARS)<input type="number" min="0" step="0.01" id="ri-total"></label>'+
    '<details><summary>Texto reconocido</summary><pre id="ri-text" style="white-space:pre-wrap;max-height:300px;overflow:auto"></pre></details>'+
    '<div style="overflow:auto"><table><thead><tr><th>Producto</th><th>Código proveedor</th><th>Vincular inventario</th><th>Cantidad</th><th>Costo unitario final</th><th>Subtotal</th><th></th></tr></thead><tbody id="ri-rows"></tbody></table></div>'+
    '<button type="button" id="ri-add">Agregar línea</button><p id="ri-sum"></p>'+
    '<label><input type="checkbox" id="ri-difference"> Confirmo diferencia con el total (envío u otros conceptos no asignados al stock)</label>'+
    '<p id="ri-kind"></p><label><input type="checkbox" id="ri-paid"> Confirmo que la compra fue pagada y la mercadería recibida</label>'+
    '<button type="button" id="ri-save">Confirmar compra y actualizar stock</button></div>';
  section.insertBefore(panel, section.querySelector('.panel'));
  const $r = id => document.getElementById('ri-' + id);
  let fileData = null, busy = false;
  const msg = s => $r('msg').textContent = s;
  const n = v => Number(v);
  const currency = v => new Intl.NumberFormat('es-AR',{style:'currency',currency:'ARS'}).format(v);
  function lock(v) { busy = v; $r('read').disabled = v; $r('save').disabled = v; $r('file').disabled = v; }
  function sum() {
    let total = 0;
    for (const tr of $r('rows').rows) {
      const subtotal = n(tr.querySelector('.ri-qty').value) * n(tr.querySelector('.ri-cost').value);
      tr.querySelector('.ri-sub').textContent = currency(subtotal);
      total += subtotal;
    }
    $r('sum').textContent = 'Productos: ' + currency(total) + ' | Diferencia con total: ' + currency(n($r('total').value)-total);
  }
  function add(item={}) {
    const tr = $r('rows').insertRow();
    tr.innerHTML = '<td><input class="ri-name" required><div class="ri-pack"></div></td><td><input class="ri-code"></td><td><select class="ri-product"></select></td>'+
      '<td><input class="ri-qty" type="number" min="1" step="1" value="1"></td>'+
      '<td><input class="ri-cost" type="number" min="0.01" step="0.01"></td><td class="ri-sub"></td>'+
      '<td><button type="button">Quitar</button></td>';
    const field = c => tr.querySelector('.ri-' + c);
    field('name').value = item.name || '';
    field('code').value = item.code || '';
    if (Number.isInteger(item.pack_hint) && item.pack_hint > 1) {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = 'Desglosar bulto x' + item.pack_hint;
      field('pack').append(b);
      b.onclick = () => {
        const q = Number(field('qty').value), cents = Math.round(Number(field('cost').value)*100);
        if (!Number.isInteger(q) || q < 1 || cents <= 0 || cents % item.pack_hint)
          return msg('No se puede dividir exactamente en centavos; ajustá la línea manualmente.');
        if (!window.confirm('¿Vas a vender las unidades de este bulto por separado?')) return;
        field('qty').value = q * item.pack_hint;
        field('cost').value = (cents / item.pack_hint / 100).toFixed(2);
        field('product').value = '';
        field('pack').textContent = 'Bulto desglosado. Revisá nombre y producto vinculado.';
        sum();
      };
    }
    field('qty').value = item.qty || 1;
    field('cost').value = item.cost || '';
    const select = field('product');
    select.add(new Option('Crear producto nuevo', ''));
    for (const p of D.products) select.add(new Option(p.name + (p.sku ? ' ('+p.sku+')' : ''),p.id));
    const match = D.products.filter(p => p.name.trim().toLowerCase() === field('name').value.trim().toLowerCase());
    if (match.length === 1) select.value = match[0].id;
    select.onchange = () => {
      const p = D.products.find(p => String(p.id) === select.value);
      if (p) field('name').value = p.name;
    };
    tr.lastElementChild.querySelector('button').onclick = () => { tr.remove(); sum(); };
    tr.oninput = sum;
    sum();
  }
  function clear() { fileData = null; $r('review').hidden = true; $r('rows').replaceChildren(); $r('difference').checked = false; $r('paid').checked = false; }
  $r('file').onchange = clear;
  $r('total').oninput = sum;
  $r('add').onclick = () => add();
  $r('read').onclick = async () => {
    if (busy) return;
    clear();
    const f = $r('file').files[0];
    if (!f || f.size > 15*1024*1024) return msg('Seleccioná un archivo de hasta 15 MB.');
    lock(true); msg('Leyendo comprobante localmente...');
    try {
      const data = await new Promise((resolve,reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result).split(',')[1]);
        reader.onerror = reject;
        reader.readAsDataURL(f);
      });
      const payload = {filename:f.name,file:data};
      const r = await fetch('/api/receipt-preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      const j = await r.json();
      if (!r.ok) throw Error(j.error);
      await refresh();
      fileData = payload;
      $r('supplier').value = '';
      $r('day').value = j.day || today();
      $r('kind').textContent = j.kind === 'presupuesto' ? 'Documento identificado como presupuesto/remito. No es prueba de pago.' : 'Tipo de documento: ' + (j.kind || 'sin identificar');
      $r('total').value = j.total || '';
      $r('text').textContent = j.text;
      $r('review').hidden = false;
      for (const item of j.items) add(item);
      if (!j.items.length) add();
      msg(j.warning || (j.items.length ? 'Revisá las líneas sugeridas; pueden contener errores.' : 'No se detectaron líneas compatibles. Usá el texto para completarlas.'));
      sum();
    } catch(e) { msg(e.message || 'No se pudo leer el archivo.'); }
    finally { lock(false); }
  };
  $r('save').onclick = async () => {
    if (busy || !fileData) return;
    const items = Array.from($r('rows').rows).map(tr => ({
      name:tr.querySelector('.ri-name').value.trim(),
      code:tr.querySelector('.ri-code').value.trim(),
      product_id:tr.querySelector('.ri-product').value,
      qty:tr.querySelector('.ri-qty').valueAsNumber,
      cost:tr.querySelector('.ri-cost').value
    }));
    if (!$r('supplier').value.trim() || !$r('day').value || !(n($r('total').value)>0) ||
        !items.length || items.some(x=>!x.name||!Number.isInteger(x.qty)||x.qty<1||!(n(x.cost)>0)))
      return msg('Completá proveedor, fecha, total y todas las líneas.');
    if (!$r('paid').checked) return msg('Confirmá que la compra fue pagada y recibida.');
    if (!window.confirm('¿Registrar esta compra y sumar las cantidades al stock?')) return;
    lock(true);
    try {
      const r = await fetch('/api/receipt-confirm',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({...fileData,supplier:$r('supplier').value,day:$r('day').value,total:$r('total').value,
          accept_difference:$r('difference').checked,purchase_confirmed:$r('paid').checked,items})});
      const j = await r.json();
      if (!r.ok) throw Error(j.error);
      clear(); $r('file').value = '';
      msg('Compra registrada #' + j.id + '. Stock actualizado.');
      try { await refresh(); } catch(e) { msg('Compra registrada. Recargá la página para ver el stock.'); }
    } catch(e) { msg(e.message || 'Error al guardar.'); }
    finally { lock(false); }
  };
})();
