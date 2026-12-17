import {spawn} from "node:child_process";
import {mkdtempSync,rmSync,mkdirSync,writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {createServer} from "node:net";
// Harness: jede Wartezeit ist begrenzt, der Browser wird in jedem Fall beendet, das Profil entfernt.
const sleep=ms=>new Promise(r=>setTimeout(r,ms)), appPort=process.env.SLMC_TEST_PORT||"3010", base=`http://127.0.0.1:${appPort}`;
const CALL_MS=Number(process.env.SLMC_CALL_TIMEOUT_MS||120000), TOTAL_MS=Number(process.env.SLMC_TOTAL_TIMEOUT_MS||900000), diagDir=process.env.SLMC_DIAG_DIR||"";
const freePort=()=>new Promise((ok,no)=>{const s=createServer();s.on("error",no);s.listen(0,"127.0.0.1",()=>{const p=s.address().port;s.close(()=>ok(p))})});
const profile=mkdtempSync(join(tmpdir(),"slmc-chromium-")), port=await freePort(), thrown=[], consoleErrors=[];
let chromeExit=null, ws=null, id=0, diagnosed=false; const pending=new Map();
const chrome=spawn(process.env.CHROMIUM_BIN||"/usr/bin/chromium",["--headless=new","--no-sandbox","--disable-gpu","--no-first-run","--no-default-browser-check","--disable-extensions",`--unsafely-treat-insecure-origin-as-secure=${base}`,"--remote-debugging-address=127.0.0.1",`--remote-debugging-port=${port}`,`--user-data-dir=${profile}`,"about:blank"],{stdio:"ignore"});
chrome.on("error",e=>{chromeExit="Start fehlgeschlagen: "+e.code;for(const p of pending.values())p({error:{message:chromeExit}})});
chrome.on("exit",(c,sig)=>{chromeExit=`beendet (Code ${c}, Signal ${sig})`;for(const p of pending.values())p({error:{message:"Browser "+chromeExit}})});
// Kein Zugangsdaten- oder Sitzungsinhalt: nur Titel, Ansicht, sichtbare Texte ohne Formularwerte.
const diagnose=async reason=>{if(diagnosed||!diagDir)return;diagnosed=true;try{mkdirSync(diagDir,{recursive:true});let page="";if(ws&&ws.readyState===1){const r=await Promise.race([rpc("Runtime.evaluate",{expression:"JSON.stringify({url:location.pathname,views:[...document.querySelectorAll('.view')].map(v=>v.id+':'+(v.classList.contains('hidden')?'hidden':'shown')),text:document.body.innerText.slice(0,2000)})",returnByValue:true}),sleep(5000).then(()=>null)]);page=r?.result?.result?.value||""}
 writeFileSync(join(diagDir,"browser-diagnose.json"),JSON.stringify({reason,chrome:chromeExit,exceptions:thrown.slice(0,20),console:consoleErrors.slice(0,20),page:page?JSON.parse(page):null},null,1))}catch{}};
const rpc=(method,params={},ms=CALL_MS)=>new Promise(resolve=>{if(chromeExit)return resolve({error:{message:"Browser "+chromeExit}});const n=++id,t=setTimeout(()=>{pending.delete(n);resolve({error:{message:`Zeitüberschreitung nach ${ms} ms: ${method}`}})},ms);pending.set(n,x=>{clearTimeout(t);resolve(x)});try{ws.send(JSON.stringify({id:n,method,params}))}catch(e){clearTimeout(t);pending.delete(n);resolve({error:{message:"Senden fehlgeschlagen: "+e.message}})}});
let finished=false;
const stopChrome=async()=>{if(chromeExit===null){chrome.kill("SIGTERM");for(let i=0;i<30&&chromeExit===null;i++)await sleep(100);if(chromeExit===null){chrome.kill("SIGKILL");for(let i=0;i<30&&chromeExit===null;i++)await sleep(100)}}try{rmSync(profile,{recursive:true,force:true,maxRetries:5,retryDelay:200})}catch{}};
const watchdog=setTimeout(async()=>{if(finished)return;console.error(`Gesamtzeitlimit (${TOTAL_MS} ms) überschritten`);await diagnose("Gesamtzeitlimit");await stopChrome();process.exit(124)},TOTAL_MS);
try {
 let info; for(let i=0;i<200&&!chromeExit;i++){try{info=await (await fetch(`http://127.0.0.1:${port}/json/version`,{signal:AbortSignal.timeout(2000)})).json();break}catch{await sleep(100)}}
 if(!info) throw Error("Chromium-CDP nicht verfügbar"+(chromeExit?": "+chromeExit:""));
 const tab=await (await fetch(`http://127.0.0.1:${port}/json/new?${base}/`,{method:"PUT",signal:AbortSignal.timeout(10000)})).json();
 ws=new WebSocket(tab.webSocketDebuggerUrl); await new Promise((ok,no)=>{const t=setTimeout(()=>no(Error("WebSocket-Aufbau Zeitüberschreitung")),10000);ws.onopen=()=>{clearTimeout(t);ok()};ws.onerror=()=>{clearTimeout(t);no(Error("WebSocket-Fehler"))}});
 ws.onmessage=e=>{const x=JSON.parse(e.data),p=pending.get(x.id);if(x.method==='Runtime.exceptionThrown')thrown.push(x.params.exceptionDetails.exception?.description||x.params.exceptionDetails.text);if(x.method==='Runtime.consoleAPICalled'&&x.params.type==='error')consoleErrors.push((x.params.args||[]).map(a=>String(a.value??a.description??"")).join(" ").slice(0,300));if(p){pending.delete(x.id);p(x)}};
 const evaluate=expression=>rpc("Runtime.evaluate",{expression,awaitPromise:true,returnByValue:true});
 let loaded=false; for(let i=0;i<200&&!loaded;i++){loaded=(await evaluate("document.readyState==='complete'&&!!document.querySelector('#login-form')")).result?.result?.value===true;if(!loaded)await sleep(100)}
 if(!loaded) throw Error("Anmeldeseite nicht geladen");
 const result=await evaluate(`(async()=>{const f=document.querySelector('#login-form');f.elements.username.value='admin';f.elements.password.value='SicheresTestpasswort!';f.requestSubmit();for(let i=0;i<40&&(document.querySelector('#dashboard-view').classList.contains('hidden')||!document.querySelector('.device-check'));i++)await new Promise(r=>setTimeout(r,100));document.querySelector('#select-all').click();document.querySelector('[data-view="files"]').click();const bar=document.querySelector('#selection-bar').textContent;return {bar:bar.includes('1 Gerät ausgewählt · Raum 1')&&!document.querySelector('#transfer-devices'),dashboard:!document.querySelector('#dashboard-view').classList.contains('hidden'),selected:document.querySelectorAll('.device-check:checked').length,view:!document.querySelector('#files').classList.contains('hidden'),upload:!!document.querySelector('#upload-files'),collect:!!document.querySelector('#collect-files'),css:[...document.styleSheets].some(x=>x.href.endsWith('/static/style.css')),script:!!document.querySelector('script[src="/static/app.js"]'),logout:!!document.querySelector('#logout'),error:document.querySelector('#login-error').textContent};})()`);
 const value=result.result?.result?.value;if(!value?.dashboard||!value.bar||value.selected!==1||!value.view||!value.upload||!value.collect||!value.css||!value.script||!value.logout)throw Error("Browser-Prüfung fehlgeschlagen: "+JSON.stringify(value??result.result?.exceptionDetails??result.error));
 const more=await evaluate(`(async()=>{const q=s=>document.querySelector(s),wait=async(f)=>{for(let i=0;i<40&&!f();i++)await new Promise(r=>setTimeout(r,100));};
  const buttons=['wake-selected','user-info','change-password'].every(i=>q('#'+i))&&['eingaben_sperren','eingaben_entsperren','abmelden'].every(a=>q('[data-action='+a+']'));
  q('[data-view=audit]').click();await wait(()=>q('#audit-table .state.loading')===null&&q('#audit-table').children.length>0);
  const auditView=!q('#audit').classList.contains('hidden')&&q('#page-title').textContent==='Protokoll'&&!q('#audit-table .state.error')&&!!(q('#audit-table table')||q('#audit-table .state.empty'));
  q('[data-view=devices]').click();const macColumn=[...document.querySelectorAll('#devices-table th')].some(h=>h.textContent==='MAC-Adresse');
  q('#change-password').click();const opened=q('#password-dialog').open;q('#pw-current').value='SicheresTestpasswort!';q('#pw-new').value='NeuesPasswort12345';q('#pw-repeat').value='AnderesPasswort12345';q('#password-form').requestSubmit();await new Promise(r=>setTimeout(r,200));const mismatch=q('#password-error').textContent.includes('stimmen nicht');q('#password-cancel').click();const closed=!q('#password-dialog').open;
  const noOverflow=document.documentElement.scrollWidth<=window.innerWidth+1;
  return {buttons,auditView,macColumn,opened,mismatch,closed,noOverflow};})()`);
 const extra=more.result?.result?.value;if(!extra||Object.values(extra).some(v=>v!==true))throw Error("Browser-Prüfung (Protokoll, Passwort, neue Aktionen) fehlgeschlagen: "+JSON.stringify(extra??more));
 await rpc("Emulation.setDeviceMetricsOverride",{width:390,height:800,deviceScaleFactor:1,mobile:true});
 const mobile=await evaluate(`(async()=>{const bad=[];for(const v of ['dashboard','files','exam','internet','devices','rooms','maintenance','users','audit']){document.querySelector('[data-view='+v+']').click();await new Promise(r=>setTimeout(r,250));if(document.documentElement.scrollWidth>window.innerWidth+1)bad.push(v+':'+document.documentElement.scrollWidth);}return bad;})()`);
 if(mobile.result?.result?.value?.length!==0)throw Error("Horizontaler Überlauf bei 390 px: "+JSON.stringify(mobile.result?.result?.value??mobile));
 const notices=await evaluate(`(async()=>{const out={};for(const [v,id] of [['files','#transfer-config'],['maintenance','#maint-config']]){document.querySelector('[data-view='+v+']').click();await new Promise(r=>setTimeout(r,400));const n=document.querySelector(id);out[v]=n.classList.contains('hidden')?'':n.textContent;}return out;})()`);
 const nv=notices.result?.result?.value||{};
 if(!/Dateiübertragung ist auf dem Server nicht eingerichtet/.test(nv.files||"")||!/Wartung ist auf dem Server nicht eingerichtet/.test(nv.maintenance||""))throw Error("Verbindungshinweise fehlen: "+JSON.stringify(nv));
 const reboot=await evaluate(`[runCell({status:'running',started_at:100,result:{phase:'reboot',since:100}}).textContent,runCell({status:'running',started_at:100,result:{}}).textContent,lastActionText({runs:{reboot:{status:'ok',started_at:100,finished_at:130,result:{ok:true,seconds:42}}}}).textContent]`);
 const rv=reboot.result?.result?.value||[];
 if(!/^Neustart läuft, Client offline seit .+…$/.test(rv[0]||"")||!/^läuft seit/.test(rv[1]||"")||!/Neustart erfolgreich.*wieder erreichbar nach 42 s/.test(rv[2]||""))throw Error("Neustart-Zustand falsch: "+JSON.stringify(rv));
 const previews=await evaluate(`(async()=>{const q=s=>document.querySelector(s),pause=ms=>new Promise(r=>setTimeout(r,ms)),img=id=>q('img[data-id="'+id+'"]');
  clearInterval(statusTimer);q('[data-view=dashboard]').click();
  const png=new Blob([Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='),c=>c.charCodeAt(0))],{type:'image/png'});
  const asked=[];screenBlob=async(id,o={})=>{asked.push([id,!!o.preview]);if(id===1001)throw Error('Testfehler');return png;};
  resetPreviews();devices=Array.from({length:60},(_,i)=>({id:1000+i,name:'T'+i,host:'t'+i,enabled:1,room_id:null}));status=new Map(devices.map(d=>[d.id,true]));scrollTo(0,0);render();
  await pause(2500);
  const onlyVisible=asked.length>1&&new Set(asked.map(x=>x[0])).size<60&&!asked.some(x=>x[0]===1059),previewSize=asked.every(x=>x[1]),loaded=!!img(1000).getAttribute('src');
  const failShown=/Kein Bild: Testfehler\\. Neuer Versuch nach 30 s/.test(img(1001).nextElementSibling.textContent),failOnce=asked.filter(x=>x[0]===1001).length===1;
  previewState.get(1001).at-=31000;await pause(1800);
  const backoff=asked.filter(x=>x[0]===1001).length===2&&/nach 60 s/.test(img(1001).nextElementSibling.textContent);
  scrollTo(0,document.body.scrollHeight);await pause(2000);const scrolled=!!img(1059).getAttribute('src');
  openLive(devices[0]);await pause(200);asked.length=0;previewState.clear();await pause(1500);const liveOnly=asked.every(x=>x[0]===1000&&!x[1]);
  q('#live-close').click();await pause(800);const resumed=asked.some(x=>x[1]);
  const realApi=api;previewCache.set(1000,{url:'data:,',at:Date.now()});api=async()=>({rooms:[],devices:devices.map(d=>d.id===1000?{...d,host:'neu'}:d)});screenBlob=()=>new Promise(()=>{});await load();api=realApi;const forgotten=!previewCache.has(1000);
  return {onlyVisible,previewSize,loaded,failShown,failOnce,backoff,scrolled,liveOnly,resumed,forgotten};})()`);
 const pv=previews.result?.result?.value;if(!pv||Object.values(pv).some(v=>v!==true))throw Error("Vorschau-Prüfung fehlgeschlagen: "+JSON.stringify(pv??previews));
 const exam=await evaluate(`(async()=>{const q=s=>document.querySelector(s);q('[data-view=exam]').click();await new Promise(r=>setTimeout(r,400));
  const f=q('#exam-form'),fields=!!f.auto_collect&&!!f.auto_lock&&!f.auto_collect.checked&&!f.auto_lock.checked;
  const card=(late)=>examCard({id:'a',title:'T',username:'admin',status:'running',started_at:0,ends_at:Math.floor(nowSec())-late,device_ids:[],results:{start:{auto_end:{collect:true,lock:true}}}});
  const announced=card(-600).textContent.includes('Endet automatisch nach Ablauf (einsammeln und sperren).');
  const c=card(200);document.body.append(c);const real=loadExams;let loads=0;loadExams=()=>{loads++};tick();tick();loadExams=real;
  const failed=loads===1&&c.textContent.includes('von Hand beenden');c.remove();return {fields,announced,failed,noOverflow:document.documentElement.scrollWidth<=window.innerWidth+1};})()`);
 const ev=exam.result?.result?.value;if(!ev||Object.values(ev).some(v=>v!==true))throw Error("Prüfungsende-Anzeige fehlgeschlagen: "+JSON.stringify(ev??exam));
 const net=await evaluate(`(async()=>{const q=s=>document.querySelector(s),pause=ms=>new Promise(r=>setTimeout(r,ms));q('[data-view=internet]').click();await pause(400);
  q('#internet-domains').value='https://Wikipedia.org/wiki';q('#internet-form').requestSubmit();await pause(500);const saved=q('#internet-domains').value==='wikipedia.org';
  const notReady=!q('#internet-config').classList.contains('hidden');selectedIds.clear();q('[data-internet=sperren]').click();await pause(100);const needsDevice=q('#internet-results').textContent.includes('mindestens ein Gerät');
  q('#internet-networks').value='10.1.1.26/24';q('#internet-net-form').requestSubmit();await pause(500);const networks=!q('#internet-net-form').classList.contains('hidden')&&q('#internet-networks').value==='10.1.1.0/24';
  const lines=internetLine({ok:true,blocked:true,filter_running:false,name:'T'})==='T: vollständig gesperrt, Filter läuft nicht';
  return {saved,networks,notReady,needsDevice,lines,noOverflow:document.documentElement.scrollWidth<=window.innerWidth+1};})()`);
 const iv=net.result?.result?.value;if(!iv||Object.values(iv).some(v=>v!==true))throw Error("Internetsperre-Ansicht fehlgeschlagen: "+JSON.stringify(iv??net));
 const live=await evaluate(`(async()=>{const q=s=>document.querySelector(s),pause=ms=>new Promise(r=>setTimeout(r,ms));q('[data-view=dashboard]').click();
  const d=devices[0];agents.set(Number(d.id),{state:'verbunden',capabilities:['live']});const offered=liveViaAgent(d);openLive(d);const video=!q('#live-video').classList.contains('hidden')&&q('#live-image').classList.contains('hidden');
  for(let i=0;i<150&&!q('#live-error').textContent.includes('Standbild');i++)await pause(100);
  const fallback=q('#live-video').classList.contains('hidden')&&!q('#live-image').classList.contains('hidden')&&q('#live-error').textContent.includes('Standbild');
  q('#live-dialog').close();await pause(100);return {offered,video,fallback,stopped:liveVideo===null};})()`);
 const lv=live.result?.result?.value;if(!lv||Object.values(lv).some(v=>v!==true))throw Error("Live-Ansicht fehlgeschlagen: "+JSON.stringify(lv??live));
 const collected=await evaluate(`(async()=>{const q=s=>document.querySelector(s),pause=ms=>new Promise(r=>setTimeout(r,ms));
  const evil='<img src=x onerror=alert(1)> Übung (1).odt',long='a'.repeat(120)+'.pdf';
  const results=[{id:1,name:'Voll',ok:true,files:['a.txt'],skipped:[]},{id:2,name:'Lücke',ok:true,files:['a.txt','b.txt'],skipped:[evil,long]},{id:3,name:'Teil',ok:false,files:['a.txt'],skipped:[],error:'1 Datei(en) nicht abgeholt: b.txt'},{id:4,name:'Weg',ok:false,files:[],skipped:[],error:'Zeitüberschreitung'}];
  const realApi=api;api=async(p,o)=>p==='/api/files/collect'?{results,download:'/api/files/collections/x.zip'}:realApi(p,o);
  q('[data-view=files]').click();selectedIds.clear();selectedIds.add(Number(devices[0].id));await collect();
  const lines=[...document.querySelectorAll('#collection-result p')];
  const full=lines[0].className==='success'&&lines[0].textContent==='Voll: 1 Datei(en)';
  const skipped=lines[1].className==='warn'&&lines[1].textContent.includes('2 Datei(en)')&&lines[1].textContent.includes('2 Dateien nicht eingesammelt: '+evil+', '+long)&&!q('#collection-result img');
  const partial=lines[2].className==='error'&&lines[2].textContent.includes('trotzdem eingesammelt: 1 Datei(en)')&&lines[3].textContent.includes('keine Datei eingesammelt');
  const summary=q('#status').textContent.includes('unvollständig')&&q('#status').textContent.includes('3 Gerät');
  const fits=document.documentElement.scrollWidth<=window.innerWidth+1;
  const capped=skippedNote({skipped:[...Array.from({length:200},(_,i)=>'f'+i),'… und 7 weitere']}).startsWith('207 Dateien nicht eingesammelt');
  resultLines(q('#collection-result'),[{id:5,name:'Aktion',ok:true},{id:6,ok:false,error:'x'}]);
  const others=q('#collection-result').textContent==='Aktion: erfolgreichGerät 6: Fehler – x';
  q('[data-view=exam]').click();await pause(400);
  const card=examCard({id:'e',title:'T',username:'admin',status:'ended',started_at:0,ends_at:1,device_ids:[],results:{end:{collection:{download:'#',results}}}});q('#exam-ended').replaceChildren(card);
  const exam=card.textContent.includes('1 von 4 Geräten vollständig eingesammelt')&&card.querySelectorAll('.transfer-result p').length===3&&card.textContent.includes('2 Dateien nicht eingesammelt')&&!card.querySelector('img');
  const examFits=document.documentElement.scrollWidth<=window.innerWidth+1;
  api=realApi;return {full,skipped,partial,summary,fits,capped,others,exam,examFits};})()`);
 const co=collected.result?.result?.value;if(!co||Object.values(co).some(v=>v!==true))throw Error("Einsammel-Anzeige fehlgeschlagen: "+JSON.stringify(co??collected));
 // Live-Ansicht mit nachgestellter Verbindung und Serverantworten: Aussetzer, 404, Neuaufbau.
 const stable=await evaluate(`(async()=>{const q=s=>document.querySelector(s),pause=ms=>new Promise(r=>setTimeout(r,ms)),until=async(f,ms=9000)=>{for(let i=0;i<ms/50&&!f();i++)await pause(50);return !!f();};
  const realApi=api,RealPC=window.RTCPeerConnection;let peers=[],posts=0,offline=0,renewals=[],renewed=0,deleted=0;
  window.RTCPeerConnection=class{constructor(){this.connectionState='new';this.iceGatheringState='complete';this.localDescription={sdp:'v=0'};peers.push(this);}addTransceiver(){}async createOffer(){return{};}async setLocalDescription(){setTimeout(()=>this.onicegatheringstatechange?.(),0);}async setRemoteDescription(){}close(){this.connectionState='closed';}async getStats(){return [];}set(s){this.connectionState=s;this.onconnectionstatechange();}};
  api=async(p,o={})=>{if(p==='/api/live-sessions'){posts++;if(offline>0){offline--;throw new TypeError('Failed to fetch');}return{id:'s'+posts,answer:'v=0',renew_after:0.3};}
   if(p.startsWith('/api/live-sessions/')){if(o.method==='DELETE'){deleted++;return{ok:true};}renewed++;const next=renewals.shift();if(next==='net')throw new TypeError('Failed to fetch');if(next===404)throw Object.assign(Error('Live-Ansicht ist beendet'),{status:404});return{ok:true};}return realApi(p,o);};
  const d=devices[0],note=()=>q('#live-error').textContent;agents.set(Number(d.id),{state:'verbunden',capabilities:['live']});
  const open=async()=>{if(q('#live-dialog').open){q('#live-dialog').close();await pause(50);}peers=[];posts=0;renewals=[];offline=0;openLive(d);await until(()=>liveVideo?.id&&peers.at(-1).onconnectionstatechange);peers.at(-1).set('connected');};
  await open();const first=liveVideo;renewals=['net',undefined,'net'];renewed=0;await until(()=>renewed>=5);const tolerates=liveVideo===first&&posts===1;
  renewals=['net','net'];const twice=await until(()=>liveVideo===null)&&note().startsWith('Verbindung zum Server verloren.')&&posts===1;
  await open();renewals=[404];renewed=0;await until(()=>liveVideo===null);await pause(2500);const gone=renewed===1&&posts===1&&note()==='Live-Ansicht ist beendet. Zum Fortsetzen neu öffnen.';
  await open();peers.at(-1).set('disconnected');const hint=note().includes('unterbrochen');await pause(500);peers.at(-1).set('connected');await pause(5200);const recovers=posts===1&&liveVideo!==null&&note()==='';
  await open();liveVideo.renewal=clearInterval(liveVideo.renewal);renewals=[404];peers.at(-1).set('disconnected');await until(()=>liveVideo===null);await pause(2500);const replaced=posts===1&&note().startsWith('Live-Ansicht ist beendet');
  await open();offline=3;peers.at(-1).set('failed');const back=await until(()=>posts===5&&liveVideo?.id,16000);if(back){peers.at(-1).set('connected');}const reconnects=back&&liveVideo.attempt===0&&note()==='';
  await open();peers.at(-1).set('failed');await until(()=>liveVideo===null);q('#live-dialog').close();await pause(2600);const cancelled=posts===1&&liveVideo===null&&note()==='';
  api=realApi;window.RTCPeerConnection=RealPC;return {tolerates,twice,gone,hint,recovers,replaced,reconnects,cancelled};})()`);
 const st=stable.result?.result?.value;if(!st||Object.values(st).some(v=>v!==true))throw Error("Live-Stabilität fehlgeschlagen: "+JSON.stringify(st??stable));
 const central=await evaluate(`(async()=>{const q=s=>document.querySelector(s),pause=ms=>new Promise(r=>setTimeout(r,ms));await load();q('[data-view=dashboard]').click();selectedIds.clear();render();selectionChanged();
  q('.device-check').click();await selectionSave;const stored=(await api('/api/device-selection')).device_ids.length===1;
  q('#room-filter').value='none';render();const keptWhenFiltered=selected().length===1;q('#room-filter').value='';
  selectedIds.clear();await loadSelection();const restored=selected().length===1;
  q('[data-view=maintenance]').click();await pause(500);const marked=q('#maint-table').textContent.includes('ausgewählt')&&!q('#maint-table input');
  q('[data-view=internet]').click();await pause(200);const shown=q('#internet-recipients').textContent==='Ausgewählt: 1 Gerät';
  q('#selection-change').click();const back=!q('#dashboard').classList.contains('hidden');
  q('#selection-clear').click();await selectionSave;const cleared=(await api('/api/device-selection')).device_ids.length===0&&!q('.device-check:checked');
  q('[data-view=users]').click();const hidden=q('#selection-bar').classList.contains('hidden');q('[data-view=dashboard]').click();
  return {stored,keptWhenFiltered,restored,marked,shown,back,cleared,hidden,noOverflow:document.documentElement.scrollWidth<=window.innerWidth+1};})()`);
 const cv=central.result?.result?.value;if(!cv||Object.values(cv).some(v=>v!==true))throw Error("Zentrale Geräteauswahl fehlgeschlagen: "+JSON.stringify(cv??central));
 const facts=await evaluate(`(async()=>{const q=s=>document.querySelector(s),id=Number(devices[0].id);q('[data-view=dashboard]').click();render();
  const labels=[...q('.device-card .facts').querySelectorAll('dt')].map(x=>x.textContent).join()==='Raum,IP,Benutzer,Agent,Internet,Steuerung,Bildstand';
  const value=(dl,k)=>{const i=[...dl.querySelectorAll('dt')].findIndex(x=>x.textContent===k);return dl.querySelectorAll('dd')[i].textContent};
  agents.clear();internetStates.clear();userInfo.clear();previewCache.delete(id);let dl=deviceFacts(devices[0]);
  const unknown=['Benutzer','Internet','Steuerung','Bildstand'].every(k=>value(dl,k)==='unbekannt');
  agents.set(id,{state:'verbunden',capabilities:['live']});internetStates.set(id,{blocked:true});userInfo.set(id,'schueler');previewCache.set(id,{url:'data:,',at:Date.now()-4000});
  dl=deviceFacts(devices[0]);const known=value(dl,'Benutzer')==='schueler'&&value(dl,'Internet')==='gesperrt'&&value(dl,'Steuerung')==='deaktiviert'&&/^vor [45] Sekunden$/.test(value(dl,'Bildstand'));
  agents.set(id,{state:'getrennt',capabilities:['control']});const detached=value(deviceFacts(devices[0]),'Steuerung')==='unbekannt';
  agents.set(id,{state:'verbunden',capabilities:['control']});const allowed=value(deviceFacts(devices[0]),'Steuerung')==='freigegeben';
  agents.clear();internetStates.clear();userInfo.clear();previewCache.delete(id);render();
  return {labels,unknown,known,detached,allowed,noOverflow:document.documentElement.scrollWidth<=window.innerWidth+1};})()`);
 const fv=facts.result?.result?.value;if(!fv||Object.values(fv).some(v=>v!==true))throw Error("Geräteinformationen fehlgeschlagen: "+JSON.stringify(fv??facts));
 const ipad=await evaluate(`(async()=>{const q=s=>document.querySelector(s),pause=ms=>new Promise(r=>setTimeout(r,ms)),d=devices[0];q('[data-view=dashboard]').click();
  const dialog=q('#live-dialog'),real=dialog.requestFullscreen;agents.clear();openLive(d);await pause(100);
  dialog.requestFullscreen=()=>Promise.reject(new TypeError('nicht erlaubt'));q('#live-fullscreen').click();await pause(100);const fallback=dialog.classList.contains('pseudo-fullscreen')&&q('#live-fullscreen').getAttribute('aria-pressed')==='true';
  q('#live-fullscreen').click();await pause(50);const left=!dialog.classList.contains('pseudo-fullscreen');
  dialog.requestFullscreen=undefined;q('#live-fullscreen').click();await pause(50);const noApi=dialog.classList.contains('pseudo-fullscreen');
  dialog.close();await pause(100);const reset=!dialog.classList.contains('pseudo-fullscreen');dialog.requestFullscreen=real;
  // Rückkehr aus dem Hintergrund und WLAN: hängende Verbindung sofort prüfen, verbundene unangetastet lassen.
  let checks=0;liveVideo={pc:{connectionState:'disconnected'},grace:setTimeout(()=>{},9e6),recheck(){checks++}};window.dispatchEvent(new Event('online'));const online=checks===1;document.dispatchEvent(new Event('visibilitychange'));const visible=checks===2;liveVideo=null;
  return {fallback,left,noApi,reset,online,visible};})()`);
 const iv2=ipad.result?.result?.value;if(!iv2||Object.values(iv2).some(v=>v!==true))throw Error("Vollbild-Ersatz fehlgeschlagen: "+JSON.stringify(iv2??ipad));
 // Fernsteuerung: das echte Angebot dieses Browsers muss die Prüfung des echten Servers bestehen.
 const realOffer=await evaluate(`(async()=>{const pause=ms=>new Promise(r=>setTimeout(r,ms)),realApi=api;let sdp='',answer='';
  api=async(p,o={})=>{if(p!=='/api/live-sessions')return realApi(p,o);sdp=JSON.parse(o.body).offer;try{return await realApi(p,o);}catch(e){answer=e.message;throw e;}};
  agents.set(Number(devices[0].id),{state:'verbunden',capabilities:['control']});await startControl(devices[0]);await pause(100);api=realApi;agents.clear();
  const media=sdp.split(/\\r?\\n/).filter(x=>x.startsWith('m='));
  return {media:media.length===2&&media[0].startsWith('m=video ')&&media[1].startsWith('m=application '),recvonly:sdp.includes('a=recvonly'),accepted:answer==='Für dieses Gerät ist die Fernsteuerung nicht verfügbar',ended:control===null,noteShown:document.querySelector('#control-note').textContent.startsWith('Fernsteuerung nicht gestartet')};})()`);
 const ro=realOffer.result?.result?.value;if(!ro||Object.values(ro).some(v=>v!==true))throw Error("Angebot zur Fernsteuerung fehlgeschlagen: "+JSON.stringify(ro??realOffer));
 // Kartenströme: nachgestellte Verbindung mit echtem Videostrom (Canvas) und nachgestellter Server.
 const send=(method,params={})=>rpc(method,params);
 const viewport=(width,height,touch=false)=>send("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:touch}).then(()=>send("Emulation.setTouchEmulationEnabled",{enabled:touch}));
 const check=async(name,expression)=>{const r=await evaluate(`(async()=>{const q=s=>document.querySelector(s),{pause,until,live,active,reset,posts}=T;${expression}})()`),v=r.result?.result?.value;
  if(!v||Object.values(v).some(x=>x!==true))throw Error(name+" fehlgeschlagen: "+JSON.stringify(v??r.result?.exceptionDetails??r));};
 await send("Runtime.enable");await viewport(1280,1400);
 await evaluate(`(()=>{const q=s=>document.querySelector(s),pause=ms=>new Promise(r=>setTimeout(r,ms));
  const canvas=document.createElement('canvas');canvas.width=480;canvas.height=270;let n=0;setInterval(()=>{const g=canvas.getContext('2d');g.fillStyle=n++%2?'#246':'#468';g.fillRect(0,0,480,270);},200);
  const png=new Blob([Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='),c=>c.charCodeAt(0))],{type:'image/png'});
  const T=window.T={pause,log:[],peers:[],active:new Map(),behaviour:new Map(),stills:[],ids:0,max:0,waiting:0,maxWaiting:0,hangOffer:0,hidden:false};
  T.until=async(f,ms=9000)=>{for(let i=0;i<ms/50&&!f();i++)await pause(50);return !!f();};
  T.live=()=>[...document.querySelectorAll('.view:not(.hidden) .shot.is-live')].map(b=>Number(b.firstChild.dataset.id));
  T.active_=()=>[...T.active.values()].sort();T.posts=(id,mode='vorschau')=>T.log.filter(x=>x[0]==='post'&&x[1]===id&&x[2]===mode).length;
  Object.defineProperty(document,'hidden',{configurable:true,get:()=>T.hidden});
  window.RTCPeerConnection=class{constructor(){this.connectionState='new';this.iceGatheringState='complete';this.localDescription={sdp:'v=0'};T.peers.push(this);}addTransceiver(){}
   createOffer(){if(T.hangOffer>0){T.hangOffer--;return new Promise(()=>{});}return Promise.resolve({});}
   async setLocalDescription(){setTimeout(()=>this.onicegatheringstatechange?.(),0);}
   async setRemoteDescription(a){this.device=Number(a.sdp);if(T.behaviour.get(this.device)==='noframe')return;this.ontrack({streams:[canvas.captureStream(5)]});this.set('connected');}
   close(){this.connectionState='closed';}async getStats(){return T.behaviour.get(this.device)==='frozen'?[{type:'inbound-rtp',framesDecoded:7}]:[];}
   set(s){this.connectionState=s;this.onconnectionstatechange?.();}};
  const realApi=api;
  api=async(p,o={})=>{
   if(p==='/api/live-sessions'){const b=JSON.parse(o.body),mode=b.mode||'ansehen';T.log.push(['post',b.device_id,mode]);T.waiting++;T.maxWaiting=Math.max(T.maxWaiting,T.waiting);await pause(60);T.waiting--;
    if(T.behaviour.get(b.device_id)==='refuse')throw Object.assign(Error('Höchstens 4 Live-Vorschauen gleichzeitig'),{status:400});
    const id='s'+(++T.ids);T.active.set(id,b.device_id);T.max=Math.max(T.max,T.active.size);return{id,answer:String(b.device_id),renew_after:.5};}
   if(p.startsWith('/api/live-sessions/')){const id=p.split('/').pop(),device=T.active.get(id);
    if(o.method==='DELETE'){T.log.push(['delete',device,!!o.keepalive]);T.active.delete(id);return{ok:true};}
    if(T.behaviour.get(device)==='gone'){T.active.delete(id);throw Object.assign(Error('Live-Ansicht ist beendet'),{status:404});}return{ok:true};}
   if(p==='/api/logout'){T.log.push(['logout']);return{ok:true};}
   if(p==='/api/exams')return{now:Date.now()/1000,exams:[{id:'x',title:'Test',username:'admin',status:'running',started_at:0,ends_at:Date.now()/1000+600,device_ids:[1000,1001,1002,1003,1004,1005],results:{}}]};
   return realApi(p,o);};
  screenBlob=async(id,o={})=>{T.stills.push(id);return png;};
  T.reset=(count=12,size='small',caps=['preview'])=>{resetPreviews();T.behaviour.clear();T.log.length=0;T.stills.length=0;T.max=T.active.size;q('#room-filter').value='';q('#size').value=size;
   devices=Array.from({length:count},(_,i)=>({id:1000+i,name:'T'+i,host:'t'+i,enabled:1,room_id:null}));status=new Map(devices.map(d=>[d.id,true]));
   agentsEnabled=true;agents=new Map(devices.map(d=>[d.id,{state:'verbunden',capabilities:caps}]));scrollTo(0,0);switchView('dashboard');render();};
  clearInterval(statusTimer);q('#live-dialog').close();})()`);

 await check("Höchstens vier Ströme",`reset();const four=await until(()=>live().length===4);await pause(1500);
  const firstOnes=live().join()==='1000,1001,1002,1003'&&T.active.size===4&&T.max===4,sequential=T.maxWaiting===1&&T.log.every(x=>x[0]==='post'&&x[2]==='vorschau');
  const video=q('.shot.is-live video'),safari=video.muted&&video.autoplay&&video.playsInline&&!video.controls&&!video.paused&&video.hasAttribute('playsinline')&&!!video.getAttribute('aria-label');
  const wantTags=()=>{const t=[...document.querySelectorAll('.shot-kind')].map(x=>x.textContent);return t.length===12&&t.filter(x=>x==='Live').length===4&&t.filter(x=>x==='Standbild').length>=4&&t.every(x=>x==='Live'||x==='Standbild'||x==='')};await until(wantTags,10000);const labels=wantTags()||[...document.querySelectorAll('.shot-kind')].map(x=>x.textContent).join('|');
  const tag=q('.shot.is-live .shot-kind');tag.scrollIntoView({block:'center'});tag.style.pointerEvents='auto';const at=tag.getBoundingClientRect(),onTop=document.elementFromPoint(at.x+at.width/2,at.y+at.height/2)===tag;tag.style.pointerEvents='';scrollTo(0,0);await pause(600);
  T.stills.length=0;previewState.clear();pumpPreviews();await pause(2500);const noStills=T.stills.length>0&&T.stills.every(x=>x>=1004);
  return {four,firstOnes,sequential,safari,labels,onTop,noStills};`);

 await check("Neuaufbau der Karten",`const videos=[...document.querySelectorAll('.shot.is-live video')],peers=T.peers.length,log=T.log.length;
  render();const moved=videos.every(v=>v.isConnected);await pause(100);render();await pause(1500);
  const now=[...document.querySelectorAll('.shot.is-live video')];
  return {moved,same:now.length===4&&now.every((v,i)=>v===videos[i]&&!v.paused),untouched:T.peers.length===peers&&T.log.length===log};`);

 await check("Sichtbarkeit",`reset(30,'large');await until(()=>live().length===4);const first=live();let log=T.log.length;
  scrollTo(0,document.body.scrollHeight);await pause(300);scrollTo(0,0);await pause(1500);const noChurn=T.log.length===log;
  scrollTo(0,document.body.scrollHeight);const moved=await until(()=>live().length>0&&live().every(x=>x>=1020)&&T.active_().every(x=>x>=1020),12000);
  const stopped=first.every(x=>T.log.some(e=>e[0]==='delete'&&e[1]===x)),limited=T.max<=4;return {noChurn,moved,stopped,limited};`);

 await check("Pausen",`reset();await until(()=>live().length===4);
  T.hidden=true;document.dispatchEvent(new Event('visibilitychange'));const hidden=T.active.size===0;let log=T.log.length;await pause(1200);const staysOff=T.log.length===log;
  T.hidden=false;document.dispatchEvent(new Event('visibilitychange'));const back=await until(()=>live().length===4);
  q('[data-view=files]').click();const view=await until(()=>T.active.size===0,3000);q('[data-view=dashboard]').click();await until(()=>live().length===4);
  q('#live-previews').click();const off=T.active.size===0&&localStorage.getItem('slmc-live-previews')==='0';log=T.log.length;await pause(1200);const offStays=T.log.length===log;
  q('#live-previews').click();const on=await until(()=>live().length===4)&&localStorage.getItem('slmc-live-previews')==='1';
  q('#auto-refresh').click();const manual=T.active.size===0;q('#auto-refresh').click();const auto=await until(()=>live().length===4);
  window.dispatchEvent(new Event('pagehide'));const left=T.active.size===0&&T.log.slice(-4).every(x=>x[0]==='delete'&&x[2]===true);
  return {hidden,staysOff,back,view,off,offStays,on,manual,auto,left};`);

 await check("Vorrang der Einzelansicht",`reset(12,'small',['preview','live']);await until(()=>live().length===4);const mark=T.log.length;
  openLive(devices[0]);await until(()=>posts(1000,'ansehen')===1);const order=T.log.slice(mark).map(x=>x[0]==='post'?x[2]:x[0]).join()==='delete,delete,delete,delete,ansehen';
  await pause(1500);const none=T.log.slice(mark+5).every(x=>x[0]!=='post')&&T.active.size===1;
  q('#live-close').click();const resumed=await until(()=>live().length===4)&&T.active.size===4;return {order,none,resumed};`);

 await check("Rückfall und Wartezeit",`reset(8);T.behaviour.set(1000,'refuse').set(1001,'noframe').set(1004,'frozen');agents.set(1002,{state:'verbunden',capabilities:['live']});
  const wait=id=>(streamFailures.get(id)?.until||0)-Date.now(),card=id=>q('img[data-id="'+id+'"]').parentNode;
  await until(()=>streamFailures.has(1000));const refused=posts(1000)===1&&!card(1000).classList.contains('is-live')&&wait(1000)>50000&&wait(1000)<=60000;
  const noFrame=await until(()=>streamFailures.has(1001),16000)&&posts(1001)===1&&T.log.some(x=>x[0]==='delete'&&x[1]===1001);
  const frozen=await until(()=>streamFailures.has(1004),20000);
  await until(()=>card(1001).querySelector('.shot-kind').textContent==='Standbild');const still=!!card(1001).firstChild.getAttribute('src')&&!card(1001).querySelector('video')&&card(1000).querySelector('.shot-kind').textContent==='Standbild';
  const noCapability=posts(1002)===0&&posts(1000)===1&&T.max<=4;
  // Gerätefehler: Abstand verdoppelt sich. Ablehnung des Servers: bleibt bei 60 s.
  streamFailures.get(1001).until=0;await until(()=>streamFailures.get(1001).count===2,16000);const grows=wait(1001)>110000&&wait(1001)<=120000;
  streamFailures.get(1000).until=0;await until(()=>posts(1000)===2&&wait(1000)>0);const flat=wait(1000)<=60000;
  await until(()=>streams.get(1003)?.playing);const old=streams.get(1003),n=posts(1003);old.started-=STREAM_RENEW_AFTER+1;
  const renewed=await until(()=>posts(1003)===n+1&&streams.get(1003)?.playing&&streams.get(1003)!==old)&&!streamFailures.has(1003);
  return {refused,noFrame,frozen,still,noCapability,grows,flat,renewed};`);

 await check("Ende und Unterbrechung",`reset(4);await until(()=>live().length===4);
  const card=id=>q('img[data-id="'+id+'"]').parentNode,tag=id=>card(id).querySelector('.shot-kind').textContent,peer=id=>T.peers.filter(x=>x.device===id).at(-1);
  T.behaviour.set(1000,'gone');const gone=await until(()=>!card(1000).classList.contains('is-live'),3000);await pause(2000);const cooled=posts(1000)===1;
  peer(1001).set('disconnected');const marked=tag(1001)==='Unterbrochen';await pause(1000);peer(1001).set('connected');await pause(5000);const recovers=tag(1001)==='Live'&&posts(1001)===1;
  peer(1002).set('disconnected');const falls=await until(()=>!card(1002).classList.contains('is-live'),7000)&&await until(()=>tag(1002)==='Standbild')&&streamFailures.has(1002);
  agents.set(1003,{state:'getrennt',capabilities:['preview']});const agentGone=await until(()=>!card(1003).classList.contains('is-live'),2000);
  return {gone,cooled,marked,recovers,falls,agentGone};`);

 // Ein geschlossenes RTCPeerConnection beantwortet laut Spezifikation nichts mehr: die Warteschlange darf nicht hängen.
 await check("Abbruch während des Aufbaus",`reset();T.hangOffer=1;await pause(1200);const stuck=live().length===0&&posts(1000)===0;
  q('#live-previews').click();q('#live-previews').click();const continues=await until(()=>live().length===4);return {stuck,continues};`);

 for(const [width,height,touch] of [[390,800,true],[810,1080,true],[1180,820,true],[1280,900,false]]){
  await viewport(width,height,touch);
  await check(`Layout ${width} px`,`reset(8,'medium');const playing=await until(()=>live().length>0);await pause(1500);
   const fits=()=>document.documentElement.scrollWidth<=window.innerWidth+1,overview=fits()&&T.max<=4;
   const button=q('.view-btn').getBoundingClientRect().height,target=${touch}?matchMedia('(pointer:coarse)').matches&&button>=44:true;
   const box=q('.shot.is-live'),video=box.querySelector('video').getBoundingClientRect(),image=box.firstChild.getBoundingClientRect(),covers=Math.abs(video.height-image.height)<1&&Math.abs(video.width-image.width)<1;
   q('[data-view=exam]').click();await pause(400);[...document.querySelectorAll('#exam-running button')].find(b=>b.textContent==='Aufsicht')?.click();
   const supervised=await until(()=>live().length>0&&!!q('.exam-grid .shot.is-live'));await pause(2000);
   const videos=[...document.querySelectorAll('.exam-grid .shot.is-live video')],log=T.log.length;renderExams();await pause(800);
   const kept=videos.length>0&&videos.every(v=>v.isConnected&&!v.paused&&v.closest('.exam-grid'))&&T.log.length===log,exam=fits()&&T.max<=4;
   superviseId=null;return {playing,overview,target,covers,supervised,kept,exam};`);
 }

 // Fernsteuerung (docs/REMOTE_CONTROL.md): nachgestellte Verbindung samt DataChannel, echte Maus-, Tasten- und Touch-Ereignisse.
 const run=async expression=>{const r=await evaluate(`(async()=>{const q=s=>document.querySelector(s),{pause,until,reset}=T;${expression}})()`);
  if(r.result?.exceptionDetails||r.error)throw Error("Fernsteuerung, Skriptfehler: "+JSON.stringify(r.result?.exceptionDetails??r.error));return r.result?.result?.value;};
 const expect=(name,value)=>{if(!value||Object.values(value).some(x=>x!==true))throw Error("Fernsteuerung, "+name+" fehlgeschlagen: "+JSON.stringify(value));};
 const wait=ms=>new Promise(r=>setTimeout(r,ms));
 const mouse=(type,p,extra={})=>send("Input.dispatchMouseEvent",{type,x:p.x,y:p.y,...extra});
 const VK={Enter:13,Escape:27,Tab:9,Backspace:8,ArrowLeft:37,F5:116,Shift:16,Control:17,Alt:18,Meta:91};
 const down=(key,code,{mods=0,location=0,typed}={})=>send("Input.dispatchKeyEvent",{type:typed?"keyDown":"rawKeyDown",key,code,modifiers:mods,location,windowsVirtualKeyCode:VK[key]||(key.length===1?key.toUpperCase().charCodeAt(0):0),...(typed?{text:typed,unmodifiedText:typed}:{})});
 const up=(key,code,{mods=0,location=0}={})=>send("Input.dispatchKeyEvent",{type:"keyUp",key,code,modifiers:mods,location,windowsVirtualKeyCode:VK[key]||0});
 const tap=async(key,code,options)=>{await down(key,code,options);await up(key,code,options);};
 const touch=(type,points=[])=>send("Input.dispatchTouchEvent",{type,touchPoints:points.map((p,i)=>({x:p.x,y:p.y,id:p.id??i}))});
 const sent=async(all=false)=>{await wait(120);const list=await run(`return C.sent.splice(0);`);return all?list:list.filter(m=>m.t!=='ping');};
 const same=(a,b)=>{const ok=JSON.stringify(a)===JSON.stringify(b);if(!ok)console.error('Erwartet',JSON.stringify(b),'erhalten',JSON.stringify(a));return ok;};
 const key=(k,d=true)=>({t:'k',k,d});

 await viewport(1280,900);
 await run(`resetPreviews();await pause(300);const canvas=document.createElement('canvas');canvas.width=480;canvas.height=270;let n=0;setInterval(()=>{const g=canvas.getContext('2d');g.fillStyle=n++%2?'#264':'#486';g.fillRect(0,0,480,270);},100);
  const C=window.C={sent:[],peers:[],posts:[],deletes:[],renew:[],answer:'ok',connect:true,ids:0,before:{api,pc:window.RTCPeerConnection},stills:0};
  window.RTCPeerConnection=class{constructor(){this.connectionState='new';this.iceGatheringState='complete';this.localDescription={sdp:'v=0'};this.order=[];C.peers.push(this);}
   addTransceiver(kind,o){this.order.push(kind+' '+o.direction);}
   createDataChannel(label,o){this.order.push('channel '+label+' '+o.ordered+' '+('maxRetransmits' in o));return this.channel={readyState:'connecting',send(s){if(this.readyState!=='open')throw Error('closed');if(s.length>512)throw Error('zu lang');C.sent.push(JSON.parse(s));},close(){this.readyState='closed';}};}
   async createOffer(){this.order.push('offer');return{};}
   async setLocalDescription(){setTimeout(()=>this.onicegatheringstatechange?.(),0);}
   async setRemoteDescription(){this.ontrack?.({streams:[canvas.captureStream(10)]});if(!C.connect)return;this.set('connected');if(this.channel){this.channel.readyState='open';this.channel.onopen?.();}}
   close(){this.connectionState='closed';}async getStats(){return [];}
   set(s){this.connectionState=s;this.onconnectionstatechange?.();}};
  api=async(p,o={})=>{
   if(p==='/api/live-sessions'){const b=JSON.parse(o.body),mode=b.mode||'ansehen';C.posts.push(mode);C.body=b;
    if(mode==='steuern'&&C.answer!=='ok')throw Object.assign(Error(C.answer===400?'Das Gerät wird bereits gesteuert':'Der Client hat nicht rechtzeitig geantwortet'),{status:C.answer});
    const id=(mode==='steuern'?'c':'v')+(++C.ids);return{id,answer:'v=0',renew_after:mode==='steuern'?.3:20};}
   if(p.startsWith('/api/live-sessions/')){const id=p.split('/').pop();if(o.method==='DELETE'){C.deletes.push(id);return{ok:true};}
    if(id[0]==='c'){const next=C.renew.shift();if(next==='net')throw new TypeError('Failed to fetch');if(next){C.renew.unshift(next);throw Object.assign(Error('Live-Ansicht ist beendet'),{status:next});}}return{ok:true};}
   return C.before.api(p,o);};
  screenBlob=async()=>{C.stills++;return new Blob([Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='),c=>c.charCodeAt(0))],{type:'image/png'});};
  C.open=async(caps=['preview','live','control'])=>{if(q('#live-dialog').open){q('#live-dialog').close();await pause(80);}
   C.renew.length=0;C.answer='ok';C.connect=true;reset(1,'medium',caps);openLive(devices[0]);await until(()=>liveVideo?.id||!caps.includes('live'));};
  C.confirm=async()=>{q('#control-start').click();q('#control-confirm button[value=ok]').click();};
  C.start=async()=>{await C.open();await C.confirm();const ok=await until(()=>control?.ready&&q('#live-video').videoWidth===480);C.sent.length=0;return ok;};
  `);

 expect("Knopf und Bestätigung",await run(`
  await C.open(['preview','live']);const hidden=q('#control-start').classList.contains('hidden');
  agents.set(Number(devices[0].id),{state:'getrennt',capabilities:['live','control']});syncControlButton();const offline=q('#control-start').classList.contains('hidden');
  await C.open();const shown=!q('#control-start').classList.contains('hidden');C.posts.length=0;
  q('#control-start').click();const text=q('#control-confirm').textContent.replace(/\\s+/g,' '),asks=q('#control-confirm').open&&C.posts.length===0&&['roter Hinweis','5 Minuten','protokolliert','niemals Passwörter'].every(x=>text.includes(x));
  q('#control-confirm button[value=cancel]').click();await pause(100);const cancelled=C.posts.length===0&&control===null&&!q('#control-confirm').open;
  return {hidden,offline,shown,asks,cancelled};`));
 // Esc im Bestätigungsdialog: auch nach einem früheren "ok" darf nichts starten.
 // Echter Klick wie bei der Lehrkraft: Ohne Nutzergeste schlösse Chrome mit einem Esc beide Dialoge.
 const click=async selector=>{const p=await run(`const r=q(${JSON.stringify(selector)}).getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};`);
  await mouse("mousePressed",p,{button:"left",buttons:1,clickCount:1});await mouse("mouseReleased",p,{button:"left",buttons:0,clickCount:1});await wait(150);};
 await run(`q('#control-confirm').returnValue='ok';`);await click('#control-start');await tap('Escape','Escape');await wait(150);
 expect("Esc in der Bestätigung",await run(`return {noPost:C.posts.length===0,idle:control===null,live:q('#live-dialog').open,confirmClosed:!q('#control-confirm').open};`));
 expect("Aufbau",await run(`
  // Headless-Chrome unter Linux meldet keinen feinen Zeiger; der Desktop-Pfad (Fokus auf das Eingabefeld) braucht ihn.
  const media=window.matchMedia;window.matchMedia=s=>s==='(pointer:fine)'?{matches:true,media:s}:media.call(window,s);
  await C.confirm();const ready=await until(()=>control?.ready),peer=C.peers.at(-1);
  const order=peer.order.join()==='video recvonly,channel input true false,offer',body=C.body.mode==='steuern'&&C.body.device_id===1000&&C.body.offer==='v=0';
  const bar=!q('#control-bar').classList.contains('hidden')&&q('#control-who').textContent==='● Du steuerst T0'&&/^(5:00|4:5\\d)$/.test(q('#control-time').textContent)&&q('#control-stop').textContent==='Steuerung beenden';
  const focus=document.activeElement===q('#control-input'),restored=(window.matchMedia=media,true),hiddenStart=q('#control-start').classList.contains('hidden');
  const ping=C.sent.some(m=>JSON.stringify(m)==='{"t":"ping","h":[],"m":[]}');const before=C.posts.length;await pause(1200);
  previewState.clear();pumpPreviews();await pause(300);const noPreviews=C.posts.length===before&&!C.posts.includes('vorschau');
  const counts=q('#control-time').textContent!=='5:00';C.sent.length=0;
  return {ready,order,body,bar,focus,hiddenStart,ping,noPreviews,counts};`));

 // Koordinaten: bezogen auf das Videobild (16:9), nicht auf das Element mit seinen Rändern.
 const frame=()=>run(`await pause(150);const r=q('#live-video').getBoundingClientRect(),w=Math.min(r.width,r.height*16/9),h=w*9/16;
  return {left:r.left+(r.width-w)/2,top:r.top+(r.height-h)/2,w,h,box:{left:r.left,top:r.top,width:r.width,height:r.height}};`);
 for(const [width,height,bars] of [[810,1080,'top'],[1400,520,'side']]){
  await viewport(width,height);const f=await frame(),at=(x,y)=>({x:f.left+f.w*x,y:f.top+f.h*y});
  expect("Ränder vorhanden "+bars,{bars:bars==='top'?f.box.height-f.h>40:f.box.width-f.w>40});
  await sent();await mouse("mouseMoved",at(.25,.75));const moved=await sent();
  await mouse("mousePressed",at(.5,.5),{button:"left",buttons:1,clickCount:1});await mouse("mouseReleased",at(.5,.5),{button:"left",buttons:0,clickCount:1});const clicked=await sent();
  const outside=bars==='top'?{x:f.left+f.w/2,y:f.box.top+5}:{x:f.box.left+5,y:f.top+f.h/2};
  await mouse("mouseMoved",outside);await mouse("mousePressed",outside,{button:"left",buttons:1,clickCount:1});await mouse("mouseReleased",outside,{button:"left",buttons:0,clickCount:1});
  await mouse("mouseWheel",outside,{deltaX:0,deltaY:120});const ignored=await sent();
  const near=(a,b)=>Math.abs(a-b)<.005;
  expect("Koordinaten "+bars,{move:moved.length===1&&moved[0].t==='m'&&near(moved[0].x,.25)&&near(moved[0].y,.75),
   click:same(clicked.filter(m=>m.t==='b').map(m=>[m.b,m.d,near(m.x,.5),near(m.y,.5)]),[[1,true,true,true],[1,false,true,true]]),ignored:ignored.length===0});
 }
 await viewport(1280,900);let f=await frame();const at=(x,y)=>({x:f.left+f.w*x,y:f.top+f.h*y});
 for(let i=0;i<30;i++)await mouse("mouseMoved",at(.1+i*.02,.5));
 const moves=await sent();
 expect("Bewegungen gebündelt",{few:moves.length>0&&moves.length<20&&moves.every(m=>m.t==='m'),last:Math.abs(moves.at(-1).x-.68)<.01});
 for(const [button,buttons] of [["right",2],["middle",4]]){await mouse("mousePressed",at(.5,.5),{button,buttons,clickCount:1});await mouse("mouseReleased",at(.5,.5),{button,buttons:0,clickCount:1});}
 const other=(await sent()).filter(m=>m.t==='b').map(m=>[m.b,m.d]);
 expect("Maustasten",{right:same(other,[[3,true],[3,false],[2,true],[2,false]])});
 expect("Kontextmenü",await run(`return {blocked:!q('#live-video').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}))};`));
 await wait(250);await mouse("mouseWheel",at(.5,.5),{deltaX:0,deltaY:120});const wheelDown=(await sent()).filter(m=>m.t==='w');
 await wait(250);await mouse("mouseWheel",at(.5,.5),{deltaX:-120,deltaY:0});const wheelLeft=(await sent()).filter(m=>m.t==='w');
 await wait(250);await mouse("mouseWheel",at(.5,.5),{deltaX:0,deltaY:-120,modifiers:2});const pinch=(await sent()).filter(m=>m.t==='w');
 expect("Mausrad",{down:same(wheelDown,[{t:'w',dx:0,dy:1}]),left:same(wheelLeft,[{t:'w',dx:-1,dy:0}]),pinch:pinch.length===0});

 await run(`q('#control-input').focus();controlMac=false;`);await sent();
 await tap('a','KeyA',{typed:'a'});await tap('@','KeyQ',{typed:'@'});await tap(' ','Space',{typed:' '});
 const typed=await sent();
 await down('Shift','ShiftLeft',{mods:8,location:1});await tap('A','KeyA',{mods:8,typed:'A'});await up('Shift','ShiftLeft',{location:1});const shifted=await sent();
 await down('Control','ControlLeft',{mods:2,location:1});await tap('c','KeyC',{mods:2});await up('Control','ControlLeft',{location:1});const combo=await sent();
 await tap('Enter','Enter',{typed:'\r'});await tap('ArrowLeft','ArrowLeft');await tap('Tab','Tab');await tap('Backspace','Backspace');await tap('F5','F5');const special=await sent();
 await tap('Escape','Escape');await tap('Escape','Escape');await tap('Escape','Escape');const escape=await sent();
 expect("Tastatur",{typed:same(typed,[{t:'text',s:'a'},{t:'text',s:'@'},{t:'text',s:' '}]),shifted:same(shifted,[key(0xffe1),{t:'text',s:'A'},key(0xffe1,false)]),
  combo:same(combo,[key(0xffe3),key(99),key(0xffe3,false)]),special:same(special,[key(0xff0d),key(0xff51),key(0xff09),key(0xff08),key(0xffc2)]),escape:same(escape,[key(0xff1b),key(0xff1b),key(0xff1b)])});
 expect("Esc schließt nicht",await run(`return {open:q('#live-dialog').open,controlling:!!control?.ready,stayed:document.activeElement===q('#control-input')};`));
 // AltGr unter Windows: Strg, dann AltGraph, dann das Zeichen mit Strg+Alt.
 await down('Control','ControlLeft',{mods:2,location:1});await down('AltGraph','AltRight',{mods:3,location:2});await tap('@','KeyQ',{mods:3,typed:'@'});await up('AltGraph','AltRight');await up('Control','ControlLeft');
 const altgr=await sent();
 expect("AltGr",{text:same(altgr,[key(0xffe3),key(0xffe3,false),{t:'text',s:'@'}])});
 // Mac: Cmd wird Strg, die Wahltaste tippt Zeichen ohne Alt am Gerät.
 await run(`controlMac=true;`);
 await down('Meta','MetaLeft',{mods:4,location:1});await tap('c','KeyC',{mods:4});await up('Meta','MetaLeft',{location:1});const cmd=await sent();
 await down('Alt','AltLeft',{mods:1,location:1});await tap('@','KeyL',{mods:1,typed:'@'});await up('Alt','AltLeft',{location:1});const option=await sent();
 await down('Alt','AltLeft',{mods:1,location:1});await tap('ArrowLeft','ArrowLeft',{mods:1});await up('Alt','AltLeft',{location:1});const optionArrow=await sent();
 expect("Mac",{cmd:same(cmd,[key(0xffe3),key(99),key(0xffe3,false)]),option:same(option,[{t:'text',s:'@'}]),arrow:same(optionArrow,[key(0xffe9),key(0xff51),key(0xffe9,false)])});
 await run(`controlMac=false;`);
 // Tote Tasten: nur das fertige Zeichen, genau einmal.
 await send("Input.imeSetComposition",{text:"´",selectionStart:1,selectionEnd:1});const composing=await sent();
 await send("Input.insertText",{text:"é"});const composed=await sent();
 expect("Komposition",{silent:composing.length===0,once:same(composed,[{t:'text',s:'é'}])});
 await send("Input.insertText",{text:"a b​\u0007c"});const cleaned=await sent();
 await send("Input.insertText",{text:"x".repeat(150)});const long=await sent();
 expect("Text bereinigt",{cleaned:same(cleaned,[{t:'text',s:'a bc'}]),chunks:same(long.map(m=>[m.t,m.s.length]),[['text',64],['text',64],['text',22]])});
 // Autokorrektur ersetzt ein Wort: Rücktasten und neuer Text.
 await run(`controlClearTyped();const a=q('#control-input');a.value='teh';a.dispatchEvent(new InputEvent('input'));a.value='the';a.dispatchEvent(new InputEvent('input'));a.value='the\\nx';a.dispatchEvent(new InputEvent('input'));`);
 const corrected=await sent();
 expect("Autokorrektur",{diff:same(corrected,[{t:'text',s:'teh'},key(0xff08),key(0xff08),{t:'text',s:'he'},key(0xff0d),{t:'text',s:'x'}])});

 // Lebenszeichen nennt Gehaltenes; blur, verborgene Seite und pointercancel lassen alles los.
 await down('Shift','ShiftLeft',{mods:8,location:1});await mouse("mousePressed",at(.5,.5),{button:"left",buttons:1,clickCount:1,modifiers:8});await wait(2100);
 const held=await sent(true);
 await run(`window.dispatchEvent(new Event('blur'));`);const blurred=await sent();
 await mouse("mouseReleased",at(.5,.5),{button:"left",buttons:0});await up('Shift','ShiftLeft',{location:1});const after=await sent();
 expect("Halten und blur",{ping:held.some(m=>m.t==='ping'&&same(m.h,[0xffe1])&&same(m.m,[1])),released:same(blurred.map(m=>[m.t,m.d]),[['b',false],['k',false]]),once:after.every(m=>m.t==='m')});
 await down('Control','ControlLeft',{mods:2,location:1});await sent();
 await run(`T.hidden=true;document.dispatchEvent(new Event('visibilitychange'));T.hidden=false;`);const hiddenRelease=await sent();await up('Control','ControlLeft');
 expect("verborgene Seite",{released:same(hiddenRelease,[key(0xffe3,false)])});
 expect("Rate",await run(`C.sent.length=0;await pause(1100);C.sent.length=0;for(let i=0;i<500;i++)controlPress(0xff51);const burst=C.sent.length;await pause(3600);const all=C.sent.filter(m=>m.t==='k').length;C.sent.length=0;return {limited:burst<=150,complete:all===500};`));
 await run(`q('#control-input').focus();`);
 await down('b','KeyB',{mods:11});await up('b','KeyB');await wait(100);
 expect("Tastatur lösen",await run(`return {button:document.activeElement===q('#control-stop'),running:!!control?.ready};`));

 // Beenden: loslassen, Sitzung löschen, zurück zur Ansicht. Esc auf dem Knopf geht ans Gerät.
 await sent();await tap('Escape','Escape');const onButton=await sent();
 await run(`controlHold('latch:Control',0xffe3);C.sent.length=0;C.posts.length=0;C.deletes.length=0;C.id=control.id;`);
 await run(`q('#control-stop').click();`);await wait(300);
 expect("Beenden",{escape:same(onButton,[key(0xff1b)]),...await run(`return {released:C.sent.some(m=>m.t==='k'&&m.k===0xffe3&&!m.d),deleted:C.deletes.includes(C.id),viewing:C.posts.join()==='ansehen'&&!!liveVideo,
  note:q('#control-note').textContent==='Steuerung beendet.',bar:q('#control-bar').classList.contains('hidden')&&!q('#live-dialog').classList.contains('controlling'),button:!q('#control-start').classList.contains('hidden'),open:q('#live-dialog').open};`)});

 // Kein automatischer Wiederaufbau.
 const endings=[
  ['getrennt',`C.peers.at(-1).set('disconnected');`,'Die Verbindung zum Gerät ist abgebrochen.',false],
  ['fehlgeschlagen',`C.peers.at(-1).set('failed');`,'Die Verbindung zum Gerät ist abgebrochen.',false],
  ['Kanal zu',`C.peers.at(-1).channel.onclose();`,'Das Gerät hat die Steuerung beendet',false],
  ['ersetzt',`C.renew.push(404);C.peers.at(-1).channel.onclose();`,'Das Gerät hat die Steuerung beendet',true],
  ['404',`C.renew.push(404);`,'Live-Ansicht ist beendet.',true],
  ['403',`C.renew.push(403);`,'Live-Ansicht ist beendet.',true],
  ['zweimal keine Verlängerung',`C.renew.push('net','net');`,'Verbindung zum Server verloren.',false],
  ['Zeit abgelaufen',`const now=Date.now;Date.now=()=>now()+300000;await pause(400);Date.now=now;`,'Die Höchstdauer von 5 Minuten',false]];
 for(const [name,trigger,reason,gone] of endings){
  expect(name,await run(`const started=await C.start(),id=control.id;C.posts.length=0;C.deletes.length=0;C.stills=0;const peers=C.peers.length;
   ${trigger}
   const ended=await until(()=>control===null,3000);await pause(1500);
   return {started,ended,reason:q('#control-note').textContent.startsWith(${JSON.stringify(reason)}),noRetry:!C.posts.includes('steuern'),
    session:C.deletes.includes(id)===${!gone},back:${gone}?C.posts.length===0&&C.stills>0&&!liveVideo:C.posts.join()==='ansehen',bar:q('#control-bar').classList.contains('hidden')};`));
 }
 expect("ein Aussetzer",await run(`await C.start();const c=control;C.renew.push('net');await pause(1200);return {stays:control===c&&c.misses===0};`));
 for(const [answer,message] of [[400,'Das Gerät wird bereits gesteuert'],[504,'Der Client hat nicht rechtzeitig geantwortet']]){
  expect("Ablehnung "+answer,await run(`await C.open();C.answer=${answer};C.posts.length=0;await C.confirm();await until(()=>control===null&&C.posts.includes('ansehen'));await pause(1000);
   return {once:C.posts.join()==='steuern,ansehen',shown:q('#control-note').textContent===${JSON.stringify("Fernsteuerung nicht gestartet: "+message+".")}};`));
 }
 expect("Dialog schließen",await run(`await C.start();const id=control.id;C.posts.length=0;q('#live-close').click();await pause(600);return {ended:control===null,deleted:C.deletes.includes(id),quiet:C.posts.every(m=>m==='vorschau'),clean:q('#control-note').textContent===''};`));
 expect("Seite verlassen",await run(`await C.start();const id=control.id;C.posts.length=0;window.dispatchEvent(new Event('pagehide'));await pause(400);return {ended:control===null,deleted:C.deletes.includes(id),quiet:C.posts.every(m=>m==='vorschau')};`));

 // Touch und Aufbau des Fensters auf Telefon und Tablet.
 for(const [width,height] of [[390,800],[810,1080],[1180,820]]){
  await viewport(width,height,true);await run(`await C.start();`);await wait(200);f=await frame();
  expect("Layout "+width,await run(`
   const dialog=q('#live-dialog'),buttons=[...dialog.querySelectorAll('button')].filter(b=>b.getClientRects().length),video=q('#live-video').getBoundingClientRect();
   return {coarse:matchMedia('(any-pointer:coarse)').matches,noKeyboard:document.activeElement!==q('#control-input'),
    noOverflow:document.documentElement.scrollWidth<=innerWidth&&dialog.scrollWidth<=dialog.clientWidth&&dialog.scrollHeight<=dialog.clientHeight,
    targets:buttons.length>=15&&buttons.every(b=>{const r=b.getBoundingClientRect();return r.width>=44&&r.height>=44&&r.left>=0&&r.right<=innerWidth+.5&&r.bottom<=innerHeight+.5;}),
    video:video.height>200&&video.width>300,noScroll:getComputedStyle(q('#live-stage')).touchAction==='none'};`));
  const at=(x,y)=>({x:f.left+f.w*x,y:f.top+f.h*y}),near=(a,b)=>Math.abs(a-b)<.01,brief=list=>list.filter(m=>m.t!=='m').map(m=>m.t==='b'?[m.b,m.d]:[m.t,m.dx,m.dy]);
  await sent();await touch("touchStart",[at(.3,.4)]);await touch("touchEnd");const tapped=await sent();
  await touch("touchStart",[at(.31,.4)]);await touch("touchEnd");const again=await sent();
  await wait(600);await touch("touchStart",[at(.6,.6)]);await wait(700);await touch("touchEnd");const held=await sent();
  await touch("touchStart",[at(.2,.2)]);await touch("touchMove",[at(.4,.3)]);await wait(60);await touch("touchMove",[at(.6,.5)]);await wait(60);await touch("touchEnd");const dragged=await sent();
  const a={...at(.4,.6),id:0},b={...at(.6,.6),id:1};
  await touch("touchStart",[a]);await touch("touchStart",[a,b]);await touch("touchMove",[{...a,y:a.y-50},{...b,y:b.y-50}]);await touch("touchEnd");const scrolled=await sent();
  await touch("touchStart",[at(.2,.2)]);await touch("touchMove",[at(.5,.5)]);await touch("touchCancel");const aborted=await sent();
  expect("Touch "+width,{tap:same(brief(tapped),[[1,true],[1,false]])&&near(tapped[0].x,.3)&&near(tapped[0].y,.4),double:again[0].x===tapped[0].x,
   longPress:same(brief(held),[[3,true],[3,false]]),drag:same(brief(dragged),[[1,true],[1,false]])&&near(dragged[0].x,.2)&&near(dragged.at(-1).x,.6)&&dragged.some(m=>m.t==='m'),
   wheel:same(brief(scrolled),[['w',0,1]]),cancel:same(brief(aborted),[[1,true],[1,false]])});
  // Bildschirmtastatur, rastende Tasten, Tastenleiste.
  const spot=async selector=>run(`const r=q(${JSON.stringify(selector)}).getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};`);
  const press=async selector=>{const p=await spot(selector);await touch("touchStart",[p]);await touch("touchEnd");await wait(150);};
  await sent();await press('#control-keyboard');const opened=await run(`return document.activeElement===q('#control-input')&&q('#control-keyboard').getAttribute('aria-pressed')==='true';`);
  await press('[data-latch=Control]');const latched=await sent();const stays=await run(`return document.activeElement===q('#control-input')&&q('[data-latch=Control]').getAttribute('aria-pressed')==='true';`);
  await send("Input.insertText",{text:"c"});const chord=await sent();
  await press('[data-latch=Control]');const unlatched=await sent();
  for(const name of ['Escape','Tab','Enter','Backspace','ArrowLeft','ArrowUp','ArrowDown','ArrowRight'])await press('[data-key='+name+']');
  const bar=await sent();await press('#control-keyboard');
  expect("Tasten "+width,{opened,latched:same(latched,[key(0xffe3)]),stays,chord:same(chord,[key(99)]),unlatched:same(unlatched,[key(0xffe3,false)]),
   bar:same(bar.map(m=>m.k),[0xff1b,0xff09,0xff0d,0xff08,0xff51,0xff52,0xff54,0xff53])});
  // Offene iPad-Tastatur: nur der sichtbare Teil zählt, das Bild bleibt darüber.
  expect("Tastatur offen "+width,await run(`
   q('#control-input').focus();const visible=Math.round(innerHeight*.55);
   Object.defineProperty(visualViewport,'height',{configurable:true,get:()=>visible});visualViewport.dispatchEvent(new Event('resize'));await pause(200);
   const video=q('#live-video').getBoundingClientRect(),keys=q('#control-keys').getBoundingClientRect(),stop=q('#control-stop').getBoundingClientRect(),dialog=q('#live-dialog');
   const out={fits:keys.bottom<=visible+.5&&stop.top>=0,video:video.height>=90&&video.bottom<=visible,compact:dialog.classList.contains('keyboard-open')&&!q('.dialog-actions #live-close').getClientRects().length};
   delete visualViewport.height;q('#live-stage').focus();visualViewport.dispatchEvent(new Event('resize'));await pause(100);return out;`));
 }
 await viewport(1280,900);
 await run(`q('#live-dialog').close();await pause(200);resetPreviews();await pause(300);api=C.before.api;window.RTCPeerConnection=C.before.pc;`);

 await check("Abmelden",`reset();await until(()=>live().length===4);const mark=T.log.length;q('#logout').click();await pause(1500);
  const after=T.log.slice(mark).map(x=>x[0]).join()==='delete,delete,delete,delete,logout';
  return {after,none:T.active.size===0&&!q('video[aria-label^="Live-Bild von"]')};`);
 if(thrown.length)throw Error("Unbehandelte Ausnahmen: "+JSON.stringify(thrown));
 ws.close(); finished=true; console.log("Echter Browser-Test erfolgreich.");
} catch(e) { console.error("Browser-Test fehlgeschlagen: "+(e?.message||e)); await diagnose(String(e?.message||e)); process.exitCode=1; } finally { finished=true; clearTimeout(watchdog); await stopChrome(); }
