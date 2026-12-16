import {spawn} from "node:child_process";
const sleep=ms=>new Promise(r=>setTimeout(r,ms)), port=10000+(process.pid%20000);
const chrome=spawn(process.env.CHROMIUM_BIN||"/usr/bin/chromium",["--headless=new","--no-sandbox","--disable-gpu","--unsafely-treat-insecure-origin-as-secure=http://127.0.0.1:3010","--remote-debugging-address=127.0.0.1",`--remote-debugging-port=${port}`,`--user-data-dir=/tmp/slmc-chromium-${process.pid}`,"about:blank"],{stdio:"ignore"});
try {
 let info; for(let i=0;i<200;i++){try{info=await (await fetch(`http://127.0.0.1:${port}/json/version`)).json();break}catch{await sleep(100)}}
 if(!info) throw Error("Chromium-CDP nicht verfügbar");
 const tab=await (await fetch(`http://127.0.0.1:${port}/json/new?http://127.0.0.1:3010/`,{method:"PUT"})).json();
 const ws=new WebSocket(tab.webSocketDebuggerUrl); await new Promise((ok,no)=>{ws.onopen=ok;ws.onerror=no}); let id=0; const pending=new Map(), thrown=[]; ws.onmessage=e=>{const x=JSON.parse(e.data),p=pending.get(x.id);if(x.method==='Runtime.exceptionThrown')thrown.push(x.params.exceptionDetails.exception?.description||x.params.exceptionDetails.text);if(p){pending.delete(x.id);p(x)}};
 const evaluate=expression=>new Promise(resolve=>{const n=++id;pending.set(n,x=>resolve(x));ws.send(JSON.stringify({id:n,method:"Runtime.evaluate",params:{expression,awaitPromise:true,returnByValue:true}}))});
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
 await new Promise(resolve=>{const n=++id;pending.set(n,resolve);ws.send(JSON.stringify({id:n,method:"Emulation.setDeviceMetricsOverride",params:{width:390,height:800,deviceScaleFactor:1,mobile:true}}))});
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
 // Kartenströme: nachgestellte Verbindung mit echtem Videostrom (Canvas) und nachgestellter Server.
 const send=(method,params={})=>new Promise(resolve=>{const n=++id;pending.set(n,resolve);ws.send(JSON.stringify({id:n,method,params}))});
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
  const tags=[...document.querySelectorAll('.shot-kind')].map(x=>x.textContent),labels=tags.filter(x=>x==='Live').length===4&&tags.filter(x=>x==='Standbild').length===8;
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

 await check("Abmelden",`reset();await until(()=>live().length===4);const mark=T.log.length;q('#logout').click();await pause(1500);
  const after=T.log.slice(mark).map(x=>x[0]).join()==='delete,delete,delete,delete,logout';
  return {after,none:T.active.size===0&&!q('video[aria-label^="Live-Bild von"]')};`);
 if(thrown.length)throw Error("Unbehandelte Ausnahmen: "+JSON.stringify(thrown));
 ws.close(); console.log("Echter Browser-Test erfolgreich.");
} finally { chrome.kill("SIGTERM"); }
