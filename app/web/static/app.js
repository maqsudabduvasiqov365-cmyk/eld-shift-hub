const $ = (s) => document.querySelector(s);
const esc = (v='') => String(v ?? '').replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
const fmt = (iso) => iso ? new Date(iso).toLocaleString() : '—';
let memberCache = [];

function syncThemeIcon(){
  const isDark = document.documentElement.getAttribute('data-theme') === 'dark';
  const btn = $('#themeToggle'); if (btn) btn.textContent = isDark ? '☀️' : '🌙';
}
function toggleTheme(){
  const next = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', next);
  try { localStorage.setItem('theme', next); } catch (e) {}
  syncThemeIcon();
}
syncThemeIcon();

async function api(url, options={}) {
  const res = await fetch(url, {headers:{'Content-Type':'application/json', ...(options.headers||{})}, ...options});
  if (!res.ok) throw new Error((await res.json().catch(()=>({}))).detail || `HTTP ${res.status}`);
  return res.json();
}

function badge(value){ return `<span class="badge ${esc(value)}">${esc(String(value).replaceAll('_',' '))}</span>`; }

function showView(name){
  document.querySelectorAll('.view').forEach(v=>v.classList.remove('active'));
  document.querySelectorAll('.nav').forEach(v=>v.classList.remove('active'));
  $(`#view-${name}`).classList.add('active');
  document.querySelector(`.nav[data-view="${name}"]`)?.classList.add('active');
  if(name==='cases') loadCases(); if(name==='members') loadMembers();
}

document.querySelectorAll('.nav').forEach(b=>b.onclick=()=>showView(b.dataset.view));

async function loadStats(){
  const s = await api('/api/stats');
  const cards = [['Total',s.total],['Open',s.open],['In Progress',s.in_progress],['Handover',s.handover],['Waiting',s.waiting],['Done Today',s.done_today]];
  $('#stats').innerHTML = cards.map(([k,v])=>`<div class="stat"><span>${k}</span><strong>${v}</strong></div>`).join('');
}

async function loadWorkSession(){
  const w = await api('/api/work-session');
  if(!w.configured){ $('#workSession').innerHTML=`<div class="work-card">⚠️ ${esc(w.message)}</div>`; return; }
  const members = await api('/api/members');
  $('#workSession').innerHTML = `<div class="work-card"><b>Active member:</b> ${esc(w.active_member_name || 'Not selected')}<br><b>Shift:</b> ${esc(w.shift_name || '—')}</div>
  <div class="filters"><select id="wsMember">${members.filter(m=>m.active).map(m=>`<option value="${m.id}">${esc(m.name)}</option>`).join('')}</select>
  <select id="wsShift"><option>DAY SHIFT</option><option>MAIN SHIFT</option><option>NIGHT SHIFT</option></select><button onclick="activateWorkSession()">Activate</button></div>`;
}

async function activateWorkSession(){
  const member_id = Number($('#wsMember').value), shift_name = $('#wsShift').value;
  await api('/api/work-session/activate',{method:'POST',body:JSON.stringify({member_id,shift_name})});
  await loadWorkSession();
}

function typeIcon(c){ return c.entry_type==='announcement' ? '📢' : (c.priority==='high' && c.status!=='done' ? '🔴' : '🚨'); }
function row(c, action=false){
  return `<tr><td>${typeIcon(c)} <b>${esc(c.public_id)}</b></td><td>${esc(c.truck_number||'—')}</td><td>${esc(c.summary)}</td><td>${badge(c.status)}</td><td>${badge(c.priority)}</td><td>${esc(c.owner_name||'Unassigned')}</td><td>${esc(c.shift_name)}</td>${action?`<td><button class="secondary" onclick="openCase(${c.id})">Open</button></td>`:`<td>${fmt(c.created_at)}</td>`}</tr>`;
}

async function loadRecent(){ const cases = await api('/api/cases'); $('#recentCases').innerHTML = cases.slice(0,8).map(c=>row(c,false)).join(''); }
async function loadCases(){
  const status = $('#caseStatusFilter')?.value || '', shift = $('#caseShiftFilter')?.value || '';
  const q = new URLSearchParams(); if(status)q.set('status',status); if(shift)q.set('shift',shift);
  const cases = await api('/api/cases?'+q.toString()); $('#allCases').innerHTML = cases.map(c=>row(c,true)).join('');
}

async function openCase(id){
  const [c, members] = await Promise.all([api(`/api/cases/${id}`), api('/api/members')]); memberCache = members; $('#dialogTitle').textContent = c.public_id;
  $('#caseDetail').innerHTML = `<p><b>${esc(c.summary)}</b></p><p>Truck: ${esc(c.truck_number||'—')} • Owner: ${esc(c.owner_name||'Unassigned')} • ${esc(c.shift_name)}</p>
  <p>${badge(c.status)} ${badge(c.priority)} <span class="badge">${esc(c.issue_type)}</span></p>
  <div class="case-actions"><button class="progress-btn" onclick="setStatus(${c.id},'in_progress')">In Progress</button><button class="handover-btn" onclick="setStatus(${c.id},'handover')">Handover</button><button class="done-btn" onclick="setStatus(${c.id},'done')">Done</button></div>
  <div class="filters"><select id="caseOwner"><option value="">Assign owner…</option>${members.filter(m=>m.active).map(m=>`<option value="${m.id}" ${m.id===c.owner_id?'selected':''}>${esc(m.name)}</option>`).join('')}</select><button onclick="assignOwner(${c.id})">Assign</button></div>
  <h3>Raw input</h3><p>${esc(c.raw_input||'—')}</p><h3>Timeline</h3><div class="timeline">${c.events.map(e=>`<div class="event"><b>${esc(e.event_type)}</b> — ${esc(e.note)}<br><small>${esc(e.actor||'System')} • ${fmt(e.created_at)}</small></div>`).join('')}</div>`;
  caseDialog.showModal();
}

async function assignOwner(id){ const owner_id=Number($('#caseOwner').value); if(!owner_id)return; await api(`/api/cases/${id}`,{method:'PATCH',body:JSON.stringify({owner_id,note:'Owner assigned from Main Platform'})}); await openCase(id); await loadAll(); }

async function setStatus(id,status){ await api(`/api/cases/${id}`,{method:'PATCH',body:JSON.stringify({status,note:`Status changed from Main Platform to ${status}`})}); await openCase(id); await loadAll(); }

async function loadMembers(){
  const members = await api('/api/members'); memberCache = members;
  $('#membersList').innerHTML = members.map(m=>`<div class="member"><div><b>${esc(m.name)}</b><small>${esc(m.shift_name)} • ${m.bot_username?'@'+esc(m.bot_username)+(m.personal_chat_id?' (linked)':' (not started yet)'):'no personal bot'}</small></div><div><button class="secondary" onclick="editMember(${m.id})">Edit</button> <button class="secondary" onclick="deleteMember(${m.id})">Delete</button> ${m.active?'🟢':'⚪'}</div></div>`).join('');
}

async function deleteMember(id){
  const m=memberCache.find(x=>x.id===id); if(!m)return;
  if(!confirm(`Delete member "${m.name}"? This cannot be undone.`))return;
  await api(`/api/members/${id}`,{method:'DELETE'});
  await loadMembers(); await loadWorkSession();
}

async function editMember(id){
  const m=memberCache.find(x=>x.id===id); if(!m)return;
  const shift=prompt('Shift (DAY SHIFT, MAIN SHIFT, NIGHT SHIFT):',m.shift_name); if(shift===null)return;
  const bot_username=prompt('Personal Bot Username:', m.bot_username||''); if(bot_username===null)return;
  const bot_token=prompt('Personal Bot Token:', m.bot_token||''); if(bot_token===null)return;
  await api(`/api/members/${id}`,{method:'PATCH',body:JSON.stringify({shift_name:shift,bot_username,bot_token})});
  await loadMembers(); await loadWorkSession();
}

$('#memberForm').addEventListener('submit', async e=>{
  e.preventDefault();
  const payload={name:$('#memberName').value.trim(),shift_name:$('#memberShift').value,bot_username:$('#memberBotUsername').value.trim(),bot_token:$('#memberBotToken').value.trim()};
  await api('/api/members',{method:'POST',body:JSON.stringify(payload)}); e.target.reset(); await loadMembers(); await loadWorkSession();
});

async function loadAll(){ await Promise.all([loadStats(),loadRecent(),loadWorkSession(),loadMembers()]); }
loadAll().catch(e=>alert(e.message));

async function refreshDashboard(){
  const btn = $('#refreshBtn'); if (btn) btn.classList.add('spinning');
  try {
    await loadAll();
    const active = document.querySelector('.nav.active')?.dataset.view;
    if (active === 'cases') await loadCases();
  } catch (e) { alert(e.message); }
  finally { if (btn) setTimeout(()=>btn.classList.remove('spinning'), 400); }
}
