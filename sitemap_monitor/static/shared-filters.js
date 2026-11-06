const templateFilters = (() => {
  const key = 'template-inventory-filters-v1';
  const localValue = date => {
    const pad = n => String(n).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth()+1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  };
  const recent = () => { const end = new Date(); return {start: localValue(new Date(end.getTime() - 72*60*60*1000)), end: localValue(end), time_basis: 'earliest', include_popliqo: false}; };
  const read = () => { try { const x = JSON.parse(localStorage.getItem(key)); if (x && x.start && x.end && ['earliest','latest'].includes(x.time_basis) && typeof x.include_popliqo === 'boolean') return x; } catch (_) {} return recent(); };
  const write = value => { try { localStorage.setItem(key, JSON.stringify(value)); } catch (_) {} };
  const fromServer = x => ({start: localValue(new Date(x.start)), end: localValue(new Date(x.end)), time_basis: x.time_basis, include_popliqo: x.include_popliqo});
  const serverRead = async () => { const response = await fetch('/api/shared-filters'); if (!response.ok) throw new Error('无法读取服务器筛选条件'); return await response.json(); };
  const serverSave = async (value, status) => {
    const previous = await serverRead();
    const body = {start: new Date(value.start).toISOString(), end: new Date(value.end).toISOString(), time_basis: value.time_basis, include_popliqo: value.include_popliqo, status: status ?? previous?.status ?? 'active'};
    const response = await fetch('/api/shared-filters', {method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    if (!response.ok) throw new Error('无法保存服务器筛选条件');
    write(value);
    return await response.json();
  };
  const initialize = async () => { const saved = await serverRead(); if (saved && saved.start && saved.end) { const value = fromServer(saved); write(value); return {value, status:saved.status}; } const value = read(); await serverSave(value, 'active'); return {value, status:'active'}; };
  return {key, read, write, recent, serverRead, serverSave, initialize};
})();
