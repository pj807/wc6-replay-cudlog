// READ-ONLY plan read for the WC6 Replay dashboard. Paste into the javascript tool on a GHL tab of the WUW sub-account
// (https://app.gohighlevel.com/v2/location/BDeGaczWUBVqlvyWoI7l/...), after starting:
//   python3 -I scripts/plan_receive.py data/raw/<YYYY-MM-DD>_plan-read.json
// It lists every workflow in the folder "2.0 - New Campaign" and reads each one's steps. Only GETs; nothing is saved to GHL.
const LOC = 'BDeGaczWUBVqlvyWoI7l', FOLDER = '38050eff-931e-4dbb-a82a-6931d52d02fa', PORT = 8766;
const here = (location.href.match(/\/location\/([A-Za-z0-9]+)/) || [])[1];
if (here !== LOC) throw new Error('Wrong sub-account: tab is on ' + here + ', expected ' + LOC + '. Stop.');
const http = window.SHELL_STORE.$http, B = 'https://backend.leadconnectorhq.com/workflow/' + LOC;
let folder = [], off = 0, name = null;
while (true) {   // the folder's own list (the official API has no folders)
  const d = (await http.get(`${B}/list?parentId=${FOLDER}&limit=50&offset=${off}&sortBy=name&sortOrder=asc`)).data;
  name = d.folderName || name;
  const rows = d.rows || [];
  folder.push(...rows.map(r => ({id: r._id || r.id, name: r.name, type: r.type, status: r.status})));
  if (rows.length < 50) break; off += 50;
}
const wfs = {};
for (const f of folder.filter(f => f.type !== 'directory')) {
  const d = (await http.get(`${B}/${f.id}`)).data;
  wfs[f.id] = {name: d.name, version: d.version, updatedAt: d.updatedAt, createdAt: d.createdAt, status: d.status,
    triggers: (d.triggers || []).length,
    templates: (d.workflowData?.templates || []).map(x => {
      const a = {...(x.attributes || {})}; delete a.html; if (x.type === 'email') delete a.body;
      return {id: x.id, order: x.order, name: x.name, type: x.type, parentKey: x.parentKey, parent: x.parent, next: x.next, attributes: a};
    })};
}
const r = await fetch(`http://127.0.0.1:${PORT}/`, {method: 'POST', headers: {'Content-Type': 'application/json'},
  body: JSON.stringify({read_at_utc: new Date().toISOString(), folder_id: FOLDER, folder_name: name, folder, workflows: wfs})});
folder.map(f => `${f.name} · ${f.status} · ${(wfs[f.id]?.templates || []).filter(t => ['email','sms'].includes(t.type)).length} msgs`).concat('saved: ' + r.status).join('\n');
