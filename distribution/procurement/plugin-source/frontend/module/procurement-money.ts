// The API returns decimal strings. Keep every paisa, even for totals larger
// than Number.MAX_SAFE_INTEGER. Quantities have three places, rates two.
export function npr(value:string|null|undefined):string {
  if (value === null || value === undefined || value === '') return '—';
  const [whole, fraction = ''] = value.split('.');
  const head = whole.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ',');
  return 'NPR ' + (head ? head + ',' : '') + whole.slice(-3) + '.' + fraction.padEnd(2, '0');
}

function scaled(value:string, places:number):bigint {
  const [whole, fraction = ''] = value.split('.');
  return BigInt(whole + fraction.padEnd(places, '0'));
}

function roundedAmount(units:bigint):string {
  const paisa = (units + BigInt(500)) / BigInt(1000);
  return (paisa / BigInt(100)).toString() + '.' + (paisa % BigInt(100)).toString().padStart(2, '0');
}

export function estimate(items:ReadonlyArray<{ quantity:string; estimated_unit_rate:string|null }>):string|null {
  if (!items.length) return null;
  let total = BigInt(0);
  for (const item of items) {
    const quantity = item.quantity.trim();
    const rate = item.estimated_unit_rate?.trim();
    if (!rate || !/^\d{1,12}(?:\.\d{1,2})?$/.test(rate) || !/^\d{1,11}(?:\.\d{1,3})?$/.test(quantity)) return null;
    const units = scaled(quantity, 3);
    if (units === BigInt(0)) return null;
    total += units * scaled(rate, 2);
  }
  // Round the sum once, like drafts.detail in the procurement service.
  return roundedAmount(total);
}

export function sumEstimates(rows:ReadonlyArray<{ estimated_total:string|null }>):string {
  const paisa = rows.reduce((sum, row) => sum + scaled(row.estimated_total ?? '0', 2), BigInt(0));
  return roundedAmount(paisa * BigInt(1000));
}

export function compareEstimates(a:string, b:string):number {
  const left = scaled(a, 2);
  const right = scaled(b, 2);
  return left === right ? 0 : left < right ? -1 : 1;
}
