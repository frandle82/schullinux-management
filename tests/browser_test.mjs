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
 const result=await evaluate(`(async()=>{const f=document.querySelector('#login-form');f.elements.username.value='admin';f.elements.password.value='SicheresTestpasswort!';f.requestSubmit();for(let i=0;i<40&&(document.querySelector('#dashboard-view').classList.contains('hidden')||!document.querySelector('.device-check'));i++)await new Promise(r=>setTimeout(r,100));document.querySelector('#select-all').click();document.querySelector('[data-view="files"]').click();const bar=document.querySelector('#selection-bar').textContent;return {bar:bar.includes('2 Geräte ausgewählt · Raum 1')&&!document.querySelector('#transfer-devices'),dashboard:!document.querySelector('#dashboard-view').classList.contains('hidden'),selected:document.querySelectorAll('.device-check:checked').length,view:!document.querySelector('#files').classList.contains('hidden'),upload:!!document.querySelector('#upload-files'),collect:!!document.querySelector('#collect-files'),css:[...document.styleSheets].some(x=>x.href.endsWith('/static/style.css')),script:!!document.querySelector('script[src="/static/app.js"]'),logout:!!document.querySelector('#logout'),error:document.querySelector('#login-error').textContent};})()`);
 const value=result.result?.result?.value;if(!value?.dashboard||!value.bar||value.selected!==2||!value.view||!value.upload||!value.collect||!value.css||!value.script||!value.logout)throw Error("Browser-Prüfung fehlgeschlagen: "+JSON.stringify(value??result.result?.exceptionDetails??result.error));
 const more=await evaluate(`(async()=>{const q=s=>document.querySelector(s),wait=async(f)=>{for(let i=0;i<40&&!f();i++)await new Promise(r=>setTimeout(r,100));};
  const buttons=['wake-selected','change-password'].every(i=>q('#'+i))&&['eingaben_sperren','eingaben_entsperren','abmelden'].every(a=>q('[data-action='+a+']'));
  q('[data-view=audit]').click();await wait(()=>q('#audit-table .state.loading')===null&&q('#audit-table').children.length>0);
  const auditView=!q('#audit').classList.contains('hidden')&&q('#page-title').textContent==='Protokoll'&&!q('#audit-table .state.error')&&!!(q('#audit-table table')||q('#audit-table .state.empty'));
  q('[data-view=devices]').click();const macColumn=[...document.querySelectorAll('#devices-table th')].some(h=>h.textContent==='MAC-Adresse');
  q('#change-password').click();const opened=q('#password-dialog').open;q('#pw-current').value='SicheresTestpasswort!';q('#pw-new').value='NeuesPasswort12345';q('#pw-repeat').value='AnderesPasswort12345';q('#password-form').requestSubmit();await new Promise(r=>setTimeout(r,200));const mismatch=q('#password-error').textContent.includes('stimmen nicht');q('#password-cancel').click();const closed=!q('#password-dialog').open;
  const noOverflow=document.documentElement.scrollWidth<=window.innerWidth+1;
  return {buttons,auditView,macColumn,opened,mismatch,closed,noOverflow};})()`);
 const extra=more.result?.result?.value;if(!extra||Object.values(extra).some(v=>v!==true))throw Error("Browser-Prüfung (Protokoll, Passwort, neue Aktionen) fehlgeschlagen: "+JSON.stringify(extra??more));
 await rpc("Emulation.setDeviceMetricsOverride",{width:390,height:800,deviceScaleFactor:1,mobile:true});
 // 0.14: Geräteeinrichtung (echter Server, kein Client: Assistent bis zum Code, Serienanlage, vorbereiteter Datensatz für Schritt 5 und Diagnose).
 await rpc("Emulation.setDeviceMetricsOverride",{width:820,height:1180,deviceScaleFactor:1,mobile:true});
 const eg=await evaluate(`(async()=>{const q=s=>document.querySelector(s),qa=s=>[...document.querySelectorAll(s)],wait=async(f,n=80)=>{for(let i=0;i<n&&!f();i++)await new Promise(r=>setTimeout(r,100));return !!f();},o={};
  window.confirm=()=>true;const noScroll=()=>document.documentElement.scrollWidth<=window.innerWidth+1;const codeRe=/^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$/;
  q('[data-view=einrichtung]').click();await wait(()=>q('#eg-list table'));
  o.hub=!q('#einrichtung').classList.contains('hidden')&&q('#page-title').textContent==='Geräteeinrichtung'&&qa('.eg-tab').length===7&&q('.eg-tab[aria-current=page]').dataset.pane==='overview'&&!q('[data-view=agentverwaltung]')&&!q('[data-view=registrierungen]');
  o.overview=q('#eg-list').textContent.includes('Terra-Alt')&&q('#eg-list').textContent.includes('Eingerichtet')&&q('#eg-rooms').children.length>0;
  q('#eg-start').click();await wait(()=>q('#eg-stage .eg-checks'));
  const pre=await api('/api/onboarding/preflight');
  o.step1=qa('#eg-steps li').length===4&&q('#eg-steps [aria-current=step]').textContent.includes('Voraussetzungen')&&qa('#eg-stage .eg-check').length===pre.checks.length&&pre.ready===true&&[...qa('#eg-stage button')].find(b=>b.textContent==='Weiter').disabled===false;
  qa('#eg-stage button').find(b=>b.textContent==='Weiter').click();await wait(()=>q('#wiz-name'));
  o.step2=!!q('#wiz-name')&&qa('#eg-stage input[type=checkbox]').length>=5;
  const screen=q('input[name=screen]'),control=q('input[name=control]');screen.checked=true;screen.dispatchEvent(new Event('change'));
  const controlFree=!control.disabled;screen.checked=false;screen.dispatchEvent(new Event('change'));o.dependency=controlFree&&control.disabled&&!control.checked;screen.checked=true;screen.dispatchEvent(new Event('change'));
  o.unavailable=qa('#eg-stage input:disabled').length===0||qa('#eg-stage .choice-help.blocked').length>0;
  q('#wiz-name').value='terra-alt';q('#eg-stage form').requestSubmit();await wait(()=>q('#eg-stage output.error').textContent);o.duplicate=/bereits vergeben/.test(q('#eg-stage output.error').textContent);
  q('#wiz-name').value='Terra-Test';q('#eg-stage form').requestSubmit();await wait(()=>qa('#eg-stage button').some(b=>b.textContent==='Code erzeugen'));
  o.codeFirst=!q('#eg-stage .eg-url')&&!q('.eg-code');
  qa('#eg-stage button').find(b=>b.textContent==='Code erzeugen').click();await wait(()=>q('.eg-code'));
  o.step3=q('#eg-stage .eg-url').textContent===location.origin+'/setup'&&!!q('#eg-stage .eg-qr svg[role=img]')&&qa('#eg-stage .eg-todo li').length===3&&!/curl[^\\n]*\\|\\s*(sudo\\s+)?bash/.test(q('#eg-stage').textContent);
  const first=q('.eg-code').textContent;o.code=codeRe.test(first)&&!location.href.includes(first)&&!JSON.stringify(sessionStorage).includes(first)&&!document.cookie.includes(first)&&q('#eg-stage [role=timer]').textContent.match(/^1?[0-9]:[0-9]{2}$/)!==null;
  qa('#eg-stage button').find(b=>b.textContent==='Neuen Code erzeugen').click();await wait(()=>q('.eg-code')&&q('.eg-code').textContent!==first);o.renewed=codeRe.test(q('.eg-code').textContent)&&q('.eg-code').textContent!==first;
  o.progress=qa('#eg-stage .eg-check').length===10&&q('#eg-stage').textContent.includes('Registrierungscode bestätigt');
  const second=q('.eg-code').textContent;wizReset();await wizEnter();await wait(()=>q('#eg-stage'));o.noRecovery=!q('.eg-code')&&q('#eg-stage').textContent.includes('nicht erneut angezeigt')&&!q('#eg-stage').textContent.includes(second);
  o.noOverflowWizard=noScroll();
  qa('#eg-stage button').find(b=>b.textContent==='Neuen Code erzeugen').click();await wait(()=>q('.eg-code'));qa('#eg-stage button').find(b=>b.textContent.startsWith('Abbrechen')).click();await wait(()=>qa('#eg-stage button').some(b=>b.textContent==='Code erzeugen'));
  q('[data-pane=running]').click();await wait(()=>q('#run-list .state, #run-list table'));o.runningEmpty=!!q('#run-list .state.empty')||!q('#run-list').textContent.includes('Code aktiv');
  q('[data-pane=overview]').click();await wait(()=>q('#eg-list').textContent.includes('Terra-Test'));o.prepared=q('#eg-list').textContent.includes('Terra-Test')&&q('#eg-list').textContent.includes('Vorbereitet');
  const xss=await fetch('/api/onboarding/prepare',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify({name:'<img src=x onerror=window.__xss=1>'})});q('#eg-reload').click();await new Promise(r=>setTimeout(r,500));o.xss=window.__xss===undefined&&!q('#eg-list img');
  q('[data-pane=bulk]').click();await wait(()=>q('#bulk-features input'));q('#bulk-pattern').value='PC-{nummer}';q('#bulk-count').value='3';q('#bulk-check').click();await wait(()=>q('#bulk-preview').textContent||q('#bulk-error').textContent);o.bulkPreview=q('#bulk-preview').textContent.includes('PC-01')&&q('#bulk-preview').textContent.includes('PC-03');
  q('#bulk-form').requestSubmit();await wait(()=>qa('#bulk-result tbody tr').length===3);o.bulkCreated=qa('#bulk-result tbody tr').length===3&&qa('#bulk-result tbody tr th').every(t=>t.textContent.startsWith('PC-'));
  qa('#bulk-result button').find(b=>b.textContent==='Alle Codes erzeugen').click();await wait(()=>qa('#bulk-result .eg-codecell').filter(c=>/^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4} /.test(c.textContent)).length===3);o.bulkCodes=qa('#bulk-result .eg-codecell').filter(c=>/^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4} /.test(c.textContent)).length===3&&q('#bulk-result').textContent.includes('15 Minuten')&&qa('#bulk-result button').find(b=>b.textContent==='Liste drucken').disabled===false;
  o.bulkStorage=!/[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}/.test(JSON.stringify(sessionStorage)+JSON.stringify(localStorage));o.noOverflowBulk=noScroll();
  q('[data-pane=packages]').click();await wait(()=>q('#pkg-info .eg-qr'));o.packages=!!q('#pkg-info .eg-qr svg')&&q('#pkg-info a[href="/setup"]')!==null&&q('#pkg-info').textContent.includes('Methode A')&&qa('#pkg-info .eg-help').length===3;
  q('[data-pane=agents]').click();await wait(()=>q('#au-table').children.length>0&&!q('#au-table .state.loading'));o.agents=q('#au-metrics').children.length===6&&q('#au-start-outdated').disabled&&!q('#au-table .state.error');
  q('[data-pane=diag]').click();await wait(()=>q('#diag-list .eg-diag-card, #diag-list .state.empty, #diag-list .state.error'));o.diag=q('#diag-list').textContent.includes('Terra-Alt')&&qa('#diag-list .eg-help').length>=3;
  q('[data-pane=overview]').click();await wait(()=>q('#eg-list table'));qa('#eg-list button').find(b=>b.getAttribute('aria-label')==='Funktionen von Terra-Alt prüfen').click();await wait(()=>q('#eg-stage .eg-group'));
  const t5=q('#eg-stage').textContent;o.step5=t5.includes('Stufe: konfiguriert')&&t5.includes('Verbindung abgelehnt')&&t5.includes('Der Sitzungsdienst wird nach der nächsten Anmeldung des Schülers verfügbar')&&qa('#eg-stage .chip.bad').length>0&&qa('#eg-stage .chip.warn').length>0&&['Erneut prüfen','Fehler beheben','Weiteren Computer einrichten','Fertigstellen'].every(l=>qa('#eg-stage button').some(b=>b.textContent===l));
  for(const pane of ['overview','new','bulk','running','agents','packages','diag']){q('[data-pane='+pane+']').click();await new Promise(r=>setTimeout(r,500));if(!noScroll())o['overflow_'+pane]=false;}
  q('[data-pane=overview]').click();
  return o;})()`);
 const egv=eg.result?.result?.value;if(!egv||Object.values(egv).some(v=>v!==true))throw Error("Browser-Prüfung (Geräteeinrichtung) fehlgeschlagen: "+JSON.stringify(egv??eg));
 await rpc("Emulation.setDeviceMetricsOverride",{width:390,height:800,deviceScaleFactor:1,mobile:true});
 const mobile=await evaluate(`(async()=>{const bad=[];for(const v of ['dashboard','files','exam','internet','devices','rooms','maintenance','einrichtung','users','audit']){document.querySelector('[data-view='+v+']').click();await new Promise(r=>setTimeout(r,250));if(document.documentElement.scrollWidth>window.innerWidth+1)bad.push(v+':'+document.documentElement.scrollWidth);}return bad;})()`);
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
  const failed=loads===1&&c.textContent.includes('von Hand beenden');c.remove();
  const start=results=>examCard({id:'s',title:'T',username:'admin',status:'running',started_at:0,ends_at:Math.floor(nowSec())+600,device_ids:[1],results:{start:{submission_results:results}}}).textContent;
  const uncleared=start([{id:1,ok:false}]).includes('Alte Abgaben nicht weggesichert'),cleared=!start([{id:1,ok:true,moved:2}]).includes('Alte Abgaben');
  const note=message_results=>examCard({id:'s',title:'T',username:'admin',status:'running',started_at:0,ends_at:Math.floor(nowSec())+600,device_ids:[1],results:{start:{message_results}}}).textContent;
  const open=note([{id:1,ok:null,job:'j'}]),waiting=open.includes('steht noch aus')&&!open.includes('nicht erreicht');
  const unreached=note([{id:1,ok:false}]).includes('Beim Start nicht erreicht');
  const reached=!/nicht erreicht|steht noch aus/.test(note([{id:1,ok:true}]));
  const realApi=api,realExams=exams,pending={id:'p',title:'T',username:'admin',status:'running',started_at:0,ends_at:Math.floor(nowSec())+600,device_ids:[1],results:{start:{message_results:[{id:1,ok:null,job:'j'}]}}};
  exams=[pending];examState='idle';renderExams();const button=q('#exam-running button');button.focus();
  api=async p=>p==='/api/exams'?{now:nowSec(),exams:[{...pending,results:{start:{message_results:[{id:1,ok:true}]}}}]}:realApi(p);
  await new Promise(r=>setTimeout(r,3500));
  const followed=!q('#exam-running').textContent.includes('steht noch aus')&&document.activeElement===button;api=realApi;exams=realExams;renderExams();
  const realMessage=message;let said=[];message=(t,bad)=>said=[t,bad];
  api=async()=>({results:[{id:1,ok:null},{id:2,ok:true}]});openNote({device_ids:[1,2]});q('#exam-note-text').value='x';q('#exam-note-submit').click();
  await new Promise(r=>setTimeout(r,200));const noteSent=said[0]==='Hinweis an 2 von 2 Geräten übergeben'&&said[1]===false&&!q('#exam-note-dialog').open;said=[];api=async()=>({results:[{id:1,ok:null},{id:2,ok:false}]});openNote({device_ids:[1,2]});q('#exam-note-text').value='y';q('#exam-note-submit').click();
  await new Promise(r=>setTimeout(r,200));const noteMissed=said[0]?.startsWith('Hinweis an 1 von 2 Geräten übergeben. Nicht erreicht: ')&&said[0].length>'Hinweis an 1 von 2 Geräten übergeben. Nicht erreicht: '.length&&said[1]===true;
  message=realMessage;api=realApi;
  const brandVersion=/^Management Center( [0-9]+([.][0-9]+)+)?$/.test(q('#app-version').textContent.trim());
  return {fields,announced,failed,uncleared,cleared,waiting,unreached,reached,followed,noteSent,noteMissed,brandVersion,noOverflow:document.documentElement.scrollWidth<=window.innerWidth+1};})()`);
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
  const realApi=api;q('[data-view=files]').click();resultLines(q('#collection-result'),results);
  const lines=[...document.querySelectorAll('#collection-result p')];
  const full=lines[0].className==='success'&&lines[0].textContent==='Voll: 1 Datei(en)';
  const skipped=lines[1].className==='warn'&&lines[1].textContent.includes('2 Datei(en)')&&lines[1].textContent.includes('2 Dateien nicht eingesammelt: '+evil+', '+long)&&!q('#collection-result img');
  const partial=lines[2].className==='error'&&lines[2].textContent.includes('trotzdem eingesammelt: 1 Datei(en)')&&lines[3].textContent.includes('keine Datei eingesammelt');
  const fits=document.documentElement.scrollWidth<=window.innerWidth+1;
  const capped=skippedNote({skipped:[...Array.from({length:200},(_,i)=>'f'+i),'… und 7 weitere']}).startsWith('207 Dateien nicht eingesammelt');
  resultLines(q('#collection-result'),[{id:5,name:'Aktion',ok:true},{id:6,ok:false,error:'x'}]);
  const others=q('#collection-result').textContent==='Aktion: erfolgreichGerät 6: Fehler – x';
  q('[data-view=exam]').click();await pause(400);
  const card=examCard({id:'e',title:'T',username:'admin',status:'ended',started_at:0,ends_at:1,device_ids:[],results:{end:{collection:{download:'#',results}}}});q('#exam-ended').replaceChildren(card);
  const exam=card.textContent.includes('1 von 4 Geräten vollständig eingesammelt')&&card.querySelectorAll('.transfer-result p').length===3&&card.textContent.includes('2 Dateien nicht eingesammelt')&&!card.querySelector('img');
  const examFits=document.documentElement.scrollWidth<=window.innerWidth+1;
  const locked=examCard({id:'l',title:'T',username:'admin',status:'ended',started_at:0,ends_at:1,device_ids:[1,2],results:{end:{lock_results:[{id:1,ok:false},{id:2,ok:null}]}}});
  const lockNote=locked.textContent.includes('Am Ende nicht gesperrt: ')&&locked.textContent.includes('Sperre noch nicht bestätigt: ')&&!!locked.querySelector('[role=alert]');
  api=realApi;return {full,skipped,partial,fits,capped,others,exam,examFits,lockNote};})()`);
 const co=collected.result?.result?.value;if(!co||Object.values(co).some(v=>v!==true))throw Error("Einsammel-Anzeige fehlgeschlagen: "+JSON.stringify(co??collected));
 // 0.17: Dateiverwaltung, Bibliothek, Prüfungsübersicht, Systemzustand, Speicher. Serverrouten, die es im Testserver nicht gibt, werden im Browser durch Attrappen ersetzt (fetch); der Upload läuft gegen den echten Server.
 const chk=(name,r)=>{const v=r.result?.result?.value;if(r.result?.exceptionDetails||!v||!Object.keys(v).length||Object.values(v).some(x=>x!==true))throw Error(name+" fehlgeschlagen: "+JSON.stringify(r.result?.exceptionDetails?.exception?.description??v??r));};
 chk("SHA-256",await evaluate(`(async()=>{const o={},hex=b=>[...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,'0')).join(''),enc=s=>new TextEncoder().encode(s);
  o.empty=SLSha256.bytes(new Uint8Array(0))==='e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855';
  o.abc=SLSha256.bytes(enc('abc'))==='ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad';
  o.two=SLSha256.bytes(enc('abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq'))==='248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1';
  const h=SLSha256.create(),a=enc('a'.repeat(1000));for(let i=0;i<1000;i++)h.update(a);o.million=h.hex()==='cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0';
  let edge=true;for(const n of [55,56,57,63,64,65,119,120,128,1000]){const u=new Uint8Array(n).map((_,i)=>(i*7+n)&255);if(SLSha256.bytes(u)!==hex(await crypto.subtle.digest('SHA-256',u)))edge=false;}o.edge=edge;
  const big=new Uint8Array(9*1048576+13);for(let i=0;i<big.length;i++)big[i]=(i*31+(i>>>8))&255;const f=new File([big],'x.bin'),prog=[];
  o.file=(await SLSha256.file(f,{block:1048576,onProgress:p=>prog.push(p)}))===hex(await crypto.subtle.digest('SHA-256',big));o.progress=prog.length===10&&prog[9]===1;
  const ac=new AbortController();ac.abort();o.abort=await SLSha256.file(f,{signal:ac.signal}).then(()=>false,e=>e.name==='AbortError');return o;})()`));
 chk("Dateiverwaltung (Reiter, Aufträge, Abruf)",await evaluate(`(async()=>{const q=s=>document.querySelector(s),qa=s=>[...document.querySelectorAll(s)],pause=ms=>new Promise(r=>setTimeout(r,ms)),until=async(f,ms=6000)=>{for(let i=0;i<ms/25&&!f();i++)await pause(25);return !!f()},o={};
  const id=c=>c.repeat(32),S=window.__S={active:true,fail:false,items:[{id:id('1'),title:'Arbeitsblatt Brüche',description:'Klasse 6',category:'Mathe',owner:'lehrerin',current_version:2,size:2048,sha256:'ab'.repeat(32),versions:[{version:1,filename:'bruch-v1.pdf',size:1000,sha256:'cd'.repeat(32),created_at:1700000000,created_by:'lehrerin'},{version:2,filename:'bruch.pdf',size:2048,sha256:'ab'.repeat(32),created_at:1700100000,created_by:'lehrerin'}],created_at:1700000000,updated_at:1700100000},{id:id('2'),title:'Gedichte',description:'',category:'Deutsch',owner:'admin',current_version:1,size:10,sha256:'ef'.repeat(32),versions:[{version:1,filename:'g.txt',size:10,sha256:'ef'.repeat(32),created_at:1700000000,created_by:'admin'}],created_at:1,updated_at:1}]};
  const res=(n,st,ok)=>({id:n,name:'PC-0'+n,file:'a.pdf',state:st,ok:ok,bytes_done:ok?50:0,size:50,sha256:'x',verification:'sha256',error_code:null,error:null});
  const base=(c,kind,state,extra)=>Object.assign({id:id(c),kind:kind,state:state,priority:5,owner:'admin',retry_of:null,archive_id:null,download:null,created_at:1700000000,started_at:1700000001,finished_at:null,error_code:null,error:null,bytes_done:50,bytes_total:100,items_done:1,items_total:2,finished:false},extra||{});
  const all=()=>[base('a','distribute',S.active?'running':'done',{results:[res(1,'ok',true),res(2,S.active?'running':'ok',!S.active)]}),base('b','collect','done',{finished:true,download:'/api/files/collections/x.zip',results:[res(3,'ok',true)]}),base('c','distribute','unknown',{finished:true,results:[res(4,'unknown',false)]})];
  const brief=t=>{const c=Object.assign({},t);delete c.results;return c;},J=window.__json=(b,s)=>new Response(JSON.stringify(b),{status:s||200,headers:{'Content-Type':'application/json'}});
  const realFetch=window.__real=window.fetch.bind(window),log=window.__log=[];
  const R=[[/\\/api\\/transfers$/,'GET',()=>S.fail?J({error:'Testfehler'},500):J({transfers:all().map(brief)})],[/\\/api\\/transfers\\/[0-9a-f]{32}$/,'GET',u=>J(all().find(t=>u.endsWith(t.id))||{})],[/\\/cancel$/,'POST',()=>J({state:'cancelling'})],[/\\/retry$/,'POST',()=>J({id:id('d'),state:'queued'},202)],
   [/\\/api\\/files\\/collect$/,'POST',()=>J({id:id('e'),state:'queued',status:'/api/transfers/'+id('e')},202)],[/\\/api\\/files\\/distribute$/,'POST',()=>J({id:id('f'),state:'queued'},202)],
   [/\\/api\\/library\\/usage$/,'GET',()=>J({total_bytes:2058,quota_total:1048576,by_owner:[{owner:'lehrerin',bytes:2048,quota:524288},{owner:'admin',bytes:10,quota:524288}]})],
   [/\\/api\\/library(\\?.*)?$/,'GET',u=>{const qq=new URLSearchParams(u.split('?')[1]||'').get('q')||'',it=S.items.filter(x=>x.title.toLowerCase().includes(qq.toLowerCase()));return J({total:it.length,items:it})}],[/\\/verify$/,'POST',()=>J({status:'ok',version:1})],[/\\/api\\/library\\/[0-9a-f]{32}\\/distribute$/,'POST',()=>J({id:id('g'),state:'queued'},202)],[/\\/api\\/library\\/[0-9a-f]{32}$/,'DELETE',()=>J({ok:true})]];
  window.fetch=async(url,opt)=>{const u=String(url),m=((opt&&opt.method)||'GET').toUpperCase();log.push({u:u,m:m,body:opt&&typeof opt.body==='string'?opt.body:null,at:performance.now()});for(const r of R)if(r[1]===m&&r[0].test(u))return r[2](u,opt);return realFetch(url,opt)};
  const n=()=>log.filter(x=>x.m==='GET'&&x.u.split('?')[0]==='/api/transfers').length;
  q('[data-view=files]').click();o.loaded=await until(()=>qa('#tr-list .tr').length===3);
  o.tabs=qa('#fb-tabs button').map(b=>b.textContent).join('|')==='Übertragungen|Materialbibliothek|Abgaben'&&q('#fb-tabs [aria-current=page]').dataset.fbpane==='transfers';
  const txt=q('#tr-list').textContent;o.labels=txt.includes('In Bearbeitung')&&txt.includes('Erfolgreich')&&txt.includes('Unbekannter Ausführungszustand')&&txt.includes('nicht automatisch wiederholt')&&qa('#tr-list progress').length>=3;
  q('#tr-list .tr [aria-expanded]').click();o.devices=await until(()=>qa('#tr-list .tr table tbody tr').length===2)&&q('#tr-list .tr table').textContent.includes('Läuft')&&q('#tr-list .tr table').textContent.includes('Erfolgreich');
  const c0=n();await pause(4500);const polls=n()-c0;o.polling=polls>=2&&polls<=3;
  qa('.tr[data-state=unknown] button').find(b=>b.textContent==='Fehlgeschlagene wiederholen').click();await until(()=>log.some(x=>x.m==='POST'&&x.u.endsWith('/retry')));o.retry=log.filter(x=>x.u.endsWith('/retry')).length===1;
  qa('.tr[data-state=running] button').find(b=>b.textContent==='Abbrechen').click();o.confirm=await until(()=>q('#fb-confirm').open);q('#fb-confirm-ok').click();o.cancel=await until(()=>log.some(x=>x.u.endsWith('/cancel')));
  q('#fb-tabs [data-fbpane=library]').click();await pause(300);const cl=n();await pause(2600);o.libraryNoPoll=n()===cl&&!q('#fb-library').classList.contains('hidden')&&q('#fb-transfers').classList.contains('hidden');
  q('#fb-tabs [data-fbpane=transfers]').click();await until(()=>n()>cl);
  q('[data-view=dashboard]').click();await pause(300);const cv=n();await pause(2600);o.viewNoPoll=n()===cv;
  q('[data-view=files]').click();await until(()=>n()>cv);const ch=n();Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});document.dispatchEvent(new Event('visibilitychange'));await pause(2600);o.hiddenNoPoll=n()===ch;
  Object.defineProperty(document,'hidden',{configurable:true,get:()=>false});document.dispatchEvent(new Event('visibilitychange'));o.visibleResumes=await until(()=>n()>ch,1500);
  FB.pollMs=300;S.fail=true;await trKick();o.errShown=!q('#tr-error').classList.contains('hidden')&&q('#tr-error').getAttribute('role')==='alert'&&qa('#tr-list .tr').length===3;
  const e0=log.length;await pause(6000);const ts=log.slice(e0).filter(x=>x.u.split('?')[0]==='/api/transfers').map(x=>x.at),g1=ts[1]-ts[0],g2=ts[2]-ts[1];o.backoff=ts.length>=3&&g2>g1*1.5;
  S.fail=false;S.active=false;FB.pollMs=2000;await trKick();await until(()=>q('#tr-list .tr[data-state=done]'));await pause(300);const cd=n();await pause(2600);o.doneNoPoll=n()===cd&&!trActive();
  q('#fb-tabs [data-fbpane=submissions]').click();o.archives=await until(()=>q('#sub-list a[href="/api/files/collections/x.zip"]'))&&q('#sub-list').textContent.includes('Erfolgreich');
  selectedIds.clear();selectedIds.add(Number(devices[0].id));q('#collect-files').click();o.collect202=await until(()=>q('#collection-result').textContent.includes('eingereiht'))&&log.some(x=>x.u.endsWith('/api/files/collect')&&x.body.includes('device_ids'));
  uploaded.set('a.txt',{name:'a.txt',id:'file1',status:'bereit'});q('#distribute-files').click();o.distribute202=await until(()=>log.some(x=>x.u.endsWith('/api/files/distribute')&&x.body.includes('"file_id":"file1"')));
  o.noOverflow=document.documentElement.scrollWidth<=window.innerWidth+1;o.touch=qa('#fb-tabs button,#fb-submissions button').every(b=>b.getBoundingClientRect().height>=43.5);
  return o;})()`));
 chk("Upload in Stücken (echter Server, simulierter Abbruch)",await evaluate(`(async()=>{const o={},pause=ms=>new Promise(r=>setTimeout(r,ms));const stubbed=window.fetch;window.fetch=window.__real;const real=window.__real,log=[],inits=[];let failPut=0,failAll=false;
  window.fetch=async(url,opt)=>{const u=String(url),m=((opt&&opt.method)||'GET').toUpperCase();log.push(m+' '+u.split('?')[0]);
   if(m==='PUT'&&failAll&&window.__put++>=1)throw new TypeError('Failed to fetch');if(m==='PUT'&&failPut>0&&opt.headers['Content-Range'].startsWith('bytes 8388608-')){failPut--;throw new TypeError('Failed to fetch');}
   const r=await real(url,opt);if(m==='POST'&&u.endsWith('/api/uploads')){const c=r.clone();inits.push(await c.json());}return r;};
  FB.backoffMs=()=>10;const size=20*1048576+5,data=new Uint8Array(size);for(let i=0;i<size;i+=97)data[i]=(i/97)&255;const file=new File([data],'gross.bin'),states=[];
  failPut=1;let a;try{a=await fbUpload(file,{purpose:'transfer',onState:s=>states.push(s.phase)});}catch(e){o.err1=String(e.message);}
  o.done=!!(a&&a.fileId);o.hashPhase=states[0]==='hash'&&states.includes('send');o.retried=states.includes('retry')&&log.filter(x=>x==='PUT /api/uploads/'+(a?a.uploadId:'')).length>=4&&log.some(x=>x.startsWith('HEAD '));
  const big={name:'riesig.bin',size:101*1048576};const before=log.length;let msg='';try{await fbUpload(big,{purpose:'transfer'});}catch(e){msg=e.message;}o.tooBig=msg.includes('zu groß')&&msg.includes('höchstens')&&log.length===before;
  failPut=0;failAll=true;window.__put=0;FB.retries=1;let e2=null;const f2=new File([data],'zweite.bin');try{await fbUpload(f2,{purpose:'transfer'});}catch(e){e2=e;}
  o.resumable=!!e2&&e2.resumable===true&&e2.message.includes('erneut auswählen');fbPendingRender();o.hint=document.querySelector('#fb-pending').textContent.includes('Datei erneut auswählen')&&document.querySelector('#fb-pending').textContent.includes('zweite.bin');
  failAll=false;FB.retries=5;const n0=inits.length,b=await fbUpload(f2,{purpose:'transfer'});o.resumed=!!b.fileId&&inits[n0].resumed===true&&inits[n0].received>0;
  o.pendingGone=fbPendingRead().length===0;window.fetch=stubbed;return o;})()`));
 chk("Bibliothek, Prüfungsübersicht, Systemzustand, Speicher",await evaluate(`(async()=>{const q=s=>document.querySelector(s),qa=s=>[...document.querySelectorAll(s)],pause=ms=>new Promise(r=>setTimeout(r,ms)),until=async(f,ms=5000)=>{for(let i=0;i<ms/25&&!f();i++)await pause(25);return !!f()},o={},S=window.__S,J=window.__json,log=window.__log,real=window.__real;
  const id=c=>c.repeat(32);let usageBody=null;
  const stor={settings:{file_max:{value:104857600,default:104857600,min:1048576,max:4294967296},lanes:{value:4,default:4,min:2,max:16}},usage:{uploads:100,collections:2000,exams:3000,library:2058,partial:0,free_bytes:5e9,total_bytes:1e10,reserved_bytes:1000},expiring:[{id:'abc123',category:'collections',kind:'archive',size:2000,expires_at:1700000000,expired:true,blocked_until_downloaded:false}],protected_exams:[{id:'ex1',exam_title:'Klausur 9a',archive_id:'ar1'}]};
  const R2=[[/\\/api\\/storage$/,'GET',()=>J(stor)],[/\\/api\\/retention$/,'GET',()=>J({uploads_days:30,collections_days:30,exams_days:90,defaults:{uploads_days:30,collections_days:30,exams_days:90},min_days:1,max_days:365,editable:true,last_run:null})],[/\\/api\\/storage\\/deletions$/,'GET',()=>J({deletions:[{at:1700000000,actor:'admin',category:'uploads',count:2,bytes:300,reason:'retention',dry_run:0}]})],[/\\/api\\/storage\\/settings$/,'PUT',()=>J({ok:true})],[/\\/api\\/storage\\/cleanup$/,'POST',(u,opt)=>J({dry_run:JSON.parse(opt.body).dry_run,count:3,bytes:5000})],
   [/\\/closure$/,'GET',()=>J({id:id('e'),state:'partial',attempt:2,archive_id:'arch12345678',archive_confirmed:false,archive_confirmed_by:null,summary:{expected:5,ok:1,unvollstaendig:1,unverifiziert:1,fehler:1,fehlend:1},devices:[{device_id:1,name:'PC-01',state:'ok',label:'vollständig',verification:'sha256',error:null},{device_id:2,name:'PC-02',state:'unvollstaendig',label:'x',verification:'',error:'Datei fehlt'},{device_id:3,name:'PC-03',state:'unverifiziert',label:'x',verification:'keine Prüfsumme',error:null},{device_id:4,name:'PC-04',state:'fehler',label:'x',verification:'',error:'Zeitüberschreitung'},{device_id:5,name:'PC-05',state:'fehlend',label:'x',verification:'',error:null}]})],[/\\/closure\\/recollect$/,'POST',()=>J({id:id('r'),state:'queued'},202)],[/\\/archive-confirm$/,'POST',()=>J({ok:true})]];
  const prev=window.fetch;window.fetch=async(url,opt)=>{const u=String(url),m=((opt&&opt.method)||'GET').toUpperCase();for(const r of R2)if(r[1]===m&&r[0].test(u)){log.push({u:u,m:m,body:opt&&typeof opt.body==='string'?opt.body:null,at:performance.now()});return r[2](u,opt)}return prev(url,opt)};
  // Bibliothek
  q('[data-view=files]').click();q('#fb-tabs [data-fbpane=library]').click();o.libListed=await until(()=>qa('#lib-list .lib-item').length===2)&&q('#lib-usage progress')!==null&&q('#lib-usage').textContent.includes('lehrerin');
  const s=q('#lib-search'),r0=log.filter(x=>x.u.includes('/api/library?')).length;for(const v of ['G','Ge','Ged']){s.value=v;s.dispatchEvent(new Event('input'));await pause(60);}await pause(700);
  o.debounce=log.filter(x=>x.u.includes('/api/library?')).length-r0===1&&log.filter(x=>x.u.includes('q=Ged')).length===1&&qa('#lib-list .lib-item').length===1&&q('#lib-list').textContent.includes('Gedichte');
  s.value='';s.dispatchEvent(new Event('input'));await until(()=>qa('#lib-list .lib-item').length===2);s.value='zzz';s.dispatchEvent(new Event('input'));o.emptyState=await until(()=>q('#lib-list .state.empty')&&q('#lib-list').textContent.includes('Suchbegriff'));s.value='';s.dispatchEvent(new Event('input'));await until(()=>qa('#lib-list .lib-item').length===2);
  const first=q('#lib-list .lib-item');if(!first){o.firstMissing=q('#lib-list').textContent.slice(0,200)+'|'+q('#lib-search').value+'|'+libState+'|'+libData.items.length;return o;}first.querySelector('details summary').click();o.versions=await until(()=>first.querySelectorAll('details tbody tr').length===2)&&first.querySelector('details').textContent.includes('bruch-v1.pdf')&&first.querySelector('a[href$="download?version=2"]')!==null&&first.querySelector('a[href$="download?version=1"]')!==null;
  [...first.querySelectorAll('button')].find(b=>b.textContent==='Integrität prüfen').click();o.verify=await until(()=>q('#lib-list').textContent.includes('Integrität geprüft'));
  await until(()=>libWorking.size===0);selectedIds.clear();selectedIds.add(Number(devices[0].id));[...q('#lib-list .lib-item').querySelectorAll('button')].find(b=>b.textContent.startsWith('An ausgewählte')).click();await pause(500);o.libDist=await until(()=>log.some(x=>x.u.endsWith('/distribute')&&x.u.includes('/api/library/')&&x.body.includes('"version":2')))&&!q('#fb-transfers').classList.contains('hidden');
  q('#fb-tabs [data-fbpane=library]').click();await until(()=>qa('#lib-list .lib-item').length===2);[...q('#lib-list .lib-item').querySelectorAll('button')].find(b=>b.textContent==='Löschen').click();o.delAsk=await until(()=>q('#fb-confirm').open)&&q('#fb-confirm-text').textContent.includes('Arbeitsblatt Brüche');q('#fb-confirm-ok').click();o.del=await until(()=>log.some(x=>x.m==='DELETE'&&x.u.includes('/api/library/')));
  // Prüfungsübersicht
  q('[data-view=exam]').click();await pause(400);exams=[{id:id('e'),title:'Klausur 9a',username:'admin',status:'ended',started_at:0,ends_at:1,device_ids:[1,2,3,4,5],results:{end:{collection:{download:'#',results:[]}}}}];examState='idle';renderExams();
  q('#exam-ended .closure button').click();o.closure=await until(()=>q('#exam-ended .cl-summary'));
  // Prüfung beenden: Warnung, wenn der Server nicht einsammeln kann (C17-010)
  const base=window.fetch;let link={configured:true,ready:false};window.fetch=async(u,opt)=>String(u).endsWith('/api/connections')?(link?J({transfer:link}):new Response('{"error":"x"}',{status:500})):base(u,opt);
  const note=q('#exam-end-transfer'),shown=()=>!note.classList.contains('hidden'),ask=async v=>{link=v;q('#exam-end-dialog').close();openEnd({id:id('e'),title:'T',device_ids:[1]});await pause(150);};
  await ask({configured:true,ready:false});o.endWarn=shown()&&note.textContent.includes('known_hosts')&&note.getBoundingClientRect().right<=window.innerWidth;
  q('#exam-end-collect').click();o.endWarnNoCollect=!shown();q('#exam-end-collect').click();o.endWarnBack=shown();
  await ask({configured:false,ready:false});o.endUnset=shown()&&note.textContent.includes('nicht eingerichtet');
  await ask({configured:true,ready:true});o.endReady=!shown();
  await ask(null);o.endCheckFailed=shown()&&note.textContent.includes('nicht prüfen');q('#exam-end-dialog').close();
  window.fetch=async(u,opt)=>String(u).endsWith('/end')?new Response(JSON.stringify({error:'Von keinem Gerät konnten Abgaben eingesammelt werden. Es wurde kein Archiv angelegt.',code:'closure_failed'}),{status:502,headers:{'Content-Type':'application/json'}}):base(u,opt);
  openEnd({id:id('e'),title:'T',device_ids:[1]});await pause(150);q('#exam-end-submit').click();o.endFailHint=await until(()=>q('#exam-end-error').textContent.includes('eingetragenen Adresse')&&q('#exam-end-error').textContent.includes('kein Archiv'))&&!q('#exam-end-submit').disabled;q('#exam-end-dialog').close();window.fetch=base;
  const lab=qa('#exam-ended .cl-summary .chip').map(c=>c.textContent.trim());o.fourCategories=['✓ Vollständig','◐ Unvollständig','? Unverifiziert','✕ Fehlerhaft','– Fehlend'].every(x=>lab.includes(x))&&new Set(lab).size===lab.length;
  o.rows=qa('#exam-ended .closure tbody tr').length===5&&q('#exam-ended .closure').textContent.includes('Datei fehlt')&&q('#exam-ended .closure').textContent.includes('Durchlauf 2');
  o.archiveState=q('#exam-ended .cl-archive').textContent.includes('noch nicht bestätigt')&&q('#exam-ended').textContent.includes('keine Bestätigung');
  o.addressHint=!!q('#exam-ended .cl-address-hint')&&q('#exam-ended .cl-address-hint').textContent.includes('PC-04')&&!q('#exam-ended .cl-address-hint').textContent.includes('PC-02')&&q('#exam-ended .cl-address-hint').textContent.includes('erneut einsammeln');
  openForm('devices',null);const hf=q('#admin-fields input[name=host]'),hn=q('#admin-hint-host');o.deviceAddressHint=!!hn&&hf.getAttribute('aria-describedby')==='admin-hint-host'&&hn.textContent.includes('feste Adresse')&&hn.textContent.includes('Einsammeln und Verteilen');q('#admin-dialog').close();
  qa('#exam-ended tbody input[type=checkbox]')[1].click();await pause(50);qa('#exam-ended .tr-actions button').find(b=>b.textContent.startsWith('Ausgewählte erneut')).click();o.recollectSel=await until(()=>log.some(x=>x.u.endsWith('/closure/recollect')&&x.body==='{"device_ids":[2]}'));
  await pause(200);qa('#exam-ended .tr-actions button').find(b=>b.textContent==='Fehlgeschlagene erneut einsammeln').click();o.recollectFail=await until(()=>log.some(x=>x.u.endsWith('/closure/recollect')&&x.body==='{"device_ids":[2,3,4,5]}'));
  qa('#exam-ended .cl-confirm button')[0].click();o.confirmAsk=await until(()=>q('#fb-confirm').open);q('#fb-confirm-ok').click();o.confirmPost=await until(()=>log.some(x=>x.u.endsWith('/archive-confirm')));o.noDownloadConfirm=!log.some(x=>x.u.endsWith('/archive-confirm')&&x.m==='GET');
  // Systemzustand und Zertifikatsspalte
  q('[data-view=system]').click();await until(()=>sysActive);sysShow({zeit:1700000000,cpu:{percent:5,cores:4,load:[0,0,0]},agenten:{verbunden:3,gesamt:4,getrennt:1,gesperrt:0,versionen:{'0.8.0':2},persistent:3,langabfrage:0,verbindungsfehler:1},transfers:{queued:2,running:1,slots_used:3,slots_total:4},storage:{free_bytes:5e9,reserved_bytes:1e6,library_bytes:2058},zertifikate:{ok:1,bald:1,abgelaufen:1,ausstehend:2,nicht_unterstuetzt:1}});
  o.sysCards=q('#sys-xfer').textContent.includes('3 von 4')&&q('#sys-store').textContent.includes('Frei')&&q('#sys-cert').textContent.includes('Erneuerungen ausstehend')&&q('#sys-cert').textContent.includes('Nicht unterstützt')&&q('#sys-conn').textContent.includes('Verbindungsfehler')&&q('#sys-banner').textContent.includes('abgelaufen');
  q('[data-view=devices]').click();agentsEnabled=true;agents.set(Number(devices[0].id),{device_id:devices[0].id,state:'verbunden',certificate:{state:'nicht_unterstuetzt',not_after:null,last_renewal:null,error:null,warn:null}});agents.set(Number(devices[1].id),{device_id:devices[1].id,state:'verbunden',certificate:{state:'bald',not_after:1800000000,last_renewal:1700000000,error:'Erneuerung fehlgeschlagen',warn:null}});renderAdmin('devices');
  const th=qa('#devices-table th').map(h=>h.textContent);o.certColumn=th.includes('Zertifikat')&&q('#devices-table').textContent.includes('Agent 0.8.0')&&q('#devices-table').textContent.includes('Läuft bald ab')&&q('#devices-table').textContent.includes('Erneuerung fehlgeschlagen');
  // Speicher und Aufbewahrung
  q('[data-view=storage]').click();o.storage=await until(()=>q('#st-body .st-panel')&&qa('#st-body .st-panel').length===7);
  o.storageParts=q('#st-body').textContent.includes('Prüfungsabgaben')&&q('#st-body a[href="/api/retention/expiring?format=csv"]')!==null&&q('#st-body').textContent.includes('Klausur 9a')&&q('#st-body').textContent.includes('Löschprotokoll')&&q('#st-body').textContent.includes('Aufbewahrung');
  o.cleanGated=q('#st-clean-run').disabled===true;q('#st-clean-dry').click();o.dry=await until(()=>q('#st-clean-run')&&!q('#st-clean-run').disabled)&&q('#st-clean-out').textContent.includes('Trockenlauf')&&log.some(x=>x.u.endsWith('/api/storage/cleanup')&&x.body==='{"dry_run":true}');
  q('#st-clean-run').click();o.cleanAsk=await until(()=>q('#fb-confirm').open);q('#fb-confirm-ok').click();o.clean=await until(()=>log.some(x=>x.u.endsWith('/api/storage/cleanup')&&x.body==='{"dry_run":false}'));
  q('#st-set-file_max').value='50';q('#st-set-form').requestSubmit();o.settingsPut=await until(()=>log.some(x=>x.m==='PUT'&&x.u.endsWith('/api/storage/settings')&&x.body==='{"file_max":52428800}'));
  // Überlauf in allen neuen Ansichten bei 390 px
  let wide=[];for(const v of ['files','exam','storage','system','devices']){q('[data-view='+v+']').click();await pause(300);if(document.documentElement.scrollWidth>window.innerWidth+1)wide.push(v);}
  q('[data-view=files]').click();for(const p of ['library','submissions','transfers']){q('#fb-tabs [data-fbpane='+p+']').click();await pause(300);if(document.documentElement.scrollWidth>window.innerWidth+1)wide.push('files:'+p);}
  o.noOverflow=wide.length===0;window.fetch=real;q('[data-view=dashboard]').click();return o;})()`));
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
  const labels=[...q('.device-card .facts').querySelectorAll('dt')].map(x=>x.textContent).join()==='Raum,IP,Benutzer,Agent,Internet,Steuerung,Sperre,Sitzung,Bildstand';
  const value=(dl,k)=>{const i=[...dl.querySelectorAll('dt')].findIndex(x=>x.textContent===k);return dl.querySelectorAll('dd')[i].textContent};
  agents.clear();internetStates.clear();previewCache.delete(id);let dl=deviceFacts(devices[0]);
  const unknown=value(dl,'Benutzer')==='Nicht registriert'&&['Internet','Steuerung','Sperre','Sitzung','Bildstand'].every(k=>value(dl,k)==='unbekannt');
  agentsEnabled=true;agents.set(id,{state:'verbunden',capabilities:['live'],report:{user:'schueler',graphical:true}});internetStates.set(id,{blocked:true});previewCache.set(id,{url:'data:,',at:Date.now()-4000});
  dl=deviceFacts(devices[0]);const known=value(dl,'Benutzer')==='schueler'&&value(dl,'Internet')==='gesperrt'&&value(dl,'Steuerung')==='deaktiviert'&&/^vor [45] Sekunden$/.test(value(dl,'Bildstand'));
  agents.set(id,{state:'getrennt',capabilities:['control']});const detached=value(deviceFacts(devices[0]),'Steuerung')==='unbekannt';
  agents.set(id,{state:'verbunden',capabilities:['control']});const allowed=value(deviceFacts(devices[0]),'Steuerung')==='freigegeben';
  const rep=(state,report)=>{agents.set(id,{state,capabilities:[],report});const d=deviceFacts(devices[0]);return [value(d,'Sperre'),value(d,'Sitzung')].join('|');};
  const reports=rep('verbunden',{screen_lock:true,input_lock:false,graphical:true})==='Bildschirm gesperrt|grafische Sitzung vorhanden'&&rep('verbunden',{screen_lock:true,input_lock:true,graphical:false})==='Bildschirm und Eingaben gesperrt|keine'
   &&rep('verbunden',{screen_lock:false,input_lock:true})==='Eingaben gesperrt|unbekannt'&&rep('verbunden',{screen_lock:false,input_lock:false,graphical:true})==='keine|grafische Sitzung vorhanden'
   &&rep('verbunden',{user:null})==='unbekannt|unbekannt'&&rep('verbunden',null)==='unbekannt|unbekannt'&&rep('getrennt',{screen_lock:true,graphical:true})==='unbekannt|unbekannt';
  const marked=q('.device-card .facts').querySelectorAll('dd.unknown').length>=3;
  const user=(state,report,seen)=>{agents.set(id,{state,capabilities:[],report,last_seen_at:seen});return value(deviceFacts(devices[0]),'Benutzer');};
  const now=Date.now()/1000,users=user('verbunden',{user:'schueler',graphical:true})==='schueler'&&user('verbunden',{user:null,graphical:false})==='Niemand angemeldet'&&user('verbunden',{user:'schueler',graphical:false})==='Niemand angemeldet'
   &&user('verbunden',{})==='Agent-Update erforderlich'&&user('getrennt',{user:'schueler',graphical:true},now-60)==='Status unbekannt'&&user('getrennt',{user:'schueler',graphical:true},now-3600)==='Offline'&&user('gesperrt',null,now)==='Nicht registriert';
  const warn=(state,flag)=>{agents.set(id,{state,capabilities:[],report:{lock_interrupted:flag}});render();return [...document.querySelectorAll('.device-card .lock-warning')].map(x=>x.textContent).join();};
  const warning=warn('verbunden',true)==='Sperre wurde unterbrochen. Bitte am Gerät nachsehen.'&&warn('verbunden',false)===''&&warn('getrennt',true)==='';
  const real=window.api;agents.clear();window.api=async path=>path==='/api/agents'?{enabled:true,agents:[{device_id:id,state:'verbunden',capabilities:[],report:{lock_interrupted:true}}]}:{states:[]};
  if(await loadAgents())render();const announced=q('#status').textContent.startsWith('Sperre unterbrochen: '+devices[0].name);render();q('#room-filter').value='none';render();
  const stays=q('#status').textContent.startsWith('Sperre unterbrochen: ');q('#room-filter').value='';window.api=real;agents.clear();render();const cleared=q('#status').textContent.includes('Geräte angezeigt');
  agents.clear();internetStates.clear();agentsEnabled=false;previewCache.delete(id);render();
  return {warning,announced,stays,cleared,labels,unknown,known,detached,allowed,reports,users,marked,noOverflow:document.documentElement.scrollWidth<=window.innerWidth+1};})()`);
 const fv=facts.result?.result?.value;if(!fv||Object.values(fv).some(v=>v!==true))throw Error("Geräteinformationen fehlgeschlagen: "+JSON.stringify(fv??facts));
 // 0.12: Agent-Aufträge im Dashboard. Server und Zeit sind nachgestellt (api, JOBS), die Statusabfrage wird von Hand beantwortet,
 // damit jeder Zwischenzustand sichtbar geprüft werden kann. Die Standardwerte (1,5 s und 60 s) werden vor dem Verkürzen geprüft.
 // Eine Ausnahme im Seitenskript liefert value {} und darf nicht als Erfolg zählen.
 const must=(name,r)=>{const v=r.result?.result?.value;if(r.result?.exceptionDetails||!v||!Object.keys(v).length||Object.values(v).some(x=>x!==true))throw Error(name+" fehlgeschlagen: "+JSON.stringify(r.result?.exceptionDetails?.exception?.description??v??r));};
 // 0.15: Systemzustand. /api/system, die Wartezeiten (setTimeout) und der Tab-Zustand (document.hidden) sind nachgestellt, die Zustände kommen von Hand.
 // Ein erster Lauf geht gegen den echten Server (Vertrag), die Prüfung der Lehrkraft und des Abmeldens folgt am Ende gegen den echten Server.
 await rpc("Emulation.setDeviceMetricsOverride",{width:820,height:1180,deviceScaleFactor:1,mobile:true});
 const sysSetup=await evaluate(`(async()=>{const q=s=>document.querySelector(s),qa=s=>[...document.querySelectorAll(s)],pause=ms=>new Promise(r=>setTimeout(r,ms));
  const S=window.SYS={q,qa,pause,real:api,realSet:window.setTimeout.bind(window),viol:[],calls:[],delays:[],reply:null,hid:false};
  S.until=async(f,ms=8000)=>{for(let i=0;i<ms/25&&!f();i++)await pause(25);return !!f()};
  document.addEventListener('securitypolicyviolation',e=>S.viol.push(e.violatedDirective));
  await api('/api/users',{method:'POST',body:JSON.stringify({username:'lehrerin',password:'LehrkraftPasswort123',role:'lehrkraft'})});
  const nav=q('[data-view=system]');const o={nav:nav.classList.contains('admin')&&nav.getClientRects().length>0&&nav.textContent.includes('Systemzustand')};
  nav.click();o.shown=await S.until(()=>!q('#sys-grid').classList.contains('hidden'));
  o.page=q('#page-title').textContent==='Systemzustand'&&!q('#system').classList.contains('hidden');
  o.banner=['Alles in Ordnung','Aufmerksamkeit nötig','Zustand nicht prüfbar'].includes(q('#sys-banner h2').textContent);
  o.noError=q('#sys-error').classList.contains('hidden');
  o.panels=qa('#sys-grid .panel').length===12&&qa('#sys-grid .panel').every(p=>p.textContent.length>20);
  o.services=qa('#sys-svc li').length>=2&&q('#sys-svc').textContent.includes('SchulLinux-Dienst');
  o.version=/[0-9]+[.][0-9]+[.][0-9]+/.test(q('#sys-info').textContent)&&q('#sys-info').textContent.includes('Laufzeit des Systems');
  q('[data-view=dashboard]').click();o.left=q('#sys-grid').classList.contains('hidden')&&sysActive===false;
  return o;})()`);
 must("Systemzustand (echter Server)",sysSetup);
 const sysMain=await evaluate(`(async()=>{const S=window.SYS,{q,qa,pause,until}=S,o={};const T=s=>s.split(String.fromCharCode(160)).join(' ');
  const evil='<img src=x onerror=window.__sysxss=1>';
  S.mk=(n,over)=>Object.assign({zeit:1766000000+n*5,cpu:{percent:93.4,cores:8,load:[1.52,1.2,0.84]},arbeitsspeicher:{total:17179869184,available:5583457484,used:11596411700,percent:67.5,swap_total:0,swap_used:0},prozess:{rss:188743680,threads:23,open_files:41},
   speicherplatz:{data:{path:'/var/lib/schullinux',total:214748364800,used:200791621632,free:13956743168,percent:93.5},root:{path:'/',total:107374182400,used:47244640256,free:60129542144,percent:44},database:{file:50331648,wal:3145728,uploads:1503238554}},
   netzwerk:{rx_bytes:9663676416,tx_bytes:3221225472,rx_rate:500000+n*1000,tx_rate:80000,interfaces:[{name:'enp3s0',rx_bytes:9663676416,tx_bytes:3221225472}]},
   agenten:{verbunden:27,getrennt:3,gesperrt:1,gesamt:31,versionen:{'0.15.0':24,'0.13.2':6,[evil]:1},letzte_meldung_vor_s:4},
   auftraege:{offen:{pending:4,delivered:1,running:0},offen_gesamt:5,aeltester_offener_s:185,letzte_stunde:{success:42,failed:2},agent_updates_offen:2},
   live:{ansehen:2,vorschau:6,steuern:1,gesamt:9},dateiuebertragungen:{aktiv:{upload:1,download:0,zip:0,verteilen:2},letzte_24h:37},anfragen_aktiv:3,datenbank:{journal_mode:'wal',pages:12480,page_size:4096},
   dienste:{schullinux:'active',nginx:'failed','schullinux-agent':'unbekannt'},version:{server:'0.15.0',python:'3.12.3',sqlite:'3.45.1',system:'Ubuntu 24.04.1 LTS',kernel:'6.8.0-45-generic',architektur:'x86_64',laufzeit_s:3*86400+4*3600+120}},over||{});
  // Wartezeiten des Abrufs (5 s, Wiederholung 10/20/30 s, Zeitgrenze 8 s) laufen hier verkürzt; die verlangten Werte werden mitgeschrieben.
  window.setTimeout=(f,ms,...a)=>{const k={5000:40,10000:80,20000:160,30000:240,8000:1500};if(k[ms]!==undefined){S.delays.push(ms);ms=k[ms];}return S.realSet(f,ms,...a);};
  api=async(p,opt={})=>{if(p!=='/api/system')return S.real(p,opt);S.calls.push(opt.signal);const r=S.reply(S.calls.length);
   if(r==='hang')return new Promise((ok,no)=>opt.signal.addEventListener('abort',()=>no(Object.assign(new Error('abgebrochen'),{name:'AbortError'}))));if(r instanceof Error)throw r;return r;};
  S.reply=n=>S.mk(n);S.calls.length=0;S.delays.length=0;
  q('[data-view=system]').click();await until(()=>S.calls.length>=4);
  o.polls=S.calls.length>=4&&S.delays.includes(5000)&&S.calls.every(s=>s instanceof AbortSignal);
  o.title=q('#page-title').textContent==='Systemzustand'&&!q('#system').classList.contains('hidden')&&q('[data-view=system]').classList.contains('active');
  const banner=T(q('#sys-banner').textContent);
  o.banner=q('#sys-banner h2').textContent==='Aufmerksamkeit nötig'&&banner.includes('Webserver (Nginx)')&&banner.includes('zu 93,4 % ausgelastet')&&banner.includes('3 Min. 5 Sek.')&&banner.includes('Nicht prüfbar')&&banner.includes('schullinux-agent');
  o.live=qa('#system [aria-live]').length===1&&q('#sys-banner').getAttribute('aria-live')==='polite';
  const res=T(q('#sys-res').textContent),disk=T(q('#sys-disk').textContent),info=T(q('#sys-info').textContent),svc=T(q('#sys-svc').textContent),net=T(q('#sys-net').textContent),jobs=T(q('#sys-jobs').textContent);
  o.format=res.includes('93,4 %')&&res.includes('10,8 GB von 16,0 GB')&&res.includes('5,2 GB')&&res.includes('kein Swap eingerichtet')&&res.includes('1,52')&&disk.includes('187,0 GB von 200,0 GB')&&disk.includes('/var/lib/schullinux')&&disk.includes('48,0 MB')&&disk.includes('1,4 GB')&&info.includes('3 Tage 4 Std.')&&info.includes('180,0 MB')&&info.includes('12.480')&&net.includes('KB/s')&&jobs.includes('3 Min. 5 Sek.');
  o.chips=svc.includes('✓ aktiv')&&svc.includes('✕ fehlgeschlagen')&&svc.includes('? unbekannt')&&res.includes('▲ über 90 %')&&jobs.includes('▲ wartet über 2 Min.');
  o.text=T(q('#sys-agents').textContent).includes(evil)&&!q('#system img')&&window.__sysxss===undefined;
  o.numbers=getComputedStyle(q('.sys-num')).fontVariantNumeric.includes('tabular-nums')&&getComputedStyle(q('.sys-rows dd')).fontVariantNumeric.includes('tabular-nums');
  const bar=q('#sys-res .sys-bar'),ratio=bar.firstChild.getBoundingClientRect().width/bar.getBoundingClientRect().width;
  o.bar=ratio>0.92&&ratio<0.95&&bar.classList.contains('high')&&S.viol.length===0;
  const svg=q('#sys-net svg.sys-spark');
  o.spark=!!svg&&svg.getAttribute('role')==='img'&&svg.getAttribute('aria-label').startsWith('Datenrate der letzten')&&svg.querySelector('polyline.rx').getAttribute('points').split(' ').length>=2&&getComputedStyle(svg.querySelector('polyline.tx')).strokeDasharray!=='none';
  for(let i=0;i<70;i++)sysShow(S.mk(100+i));o.cap=sysHistory.length===60;
  const h=q('#sys-banner h2'),c=S.calls.length;await until(()=>S.calls.length>c+1);o.bannerStable=q('#sys-banner h2')===h;
  const r=s=>q(s).getBoundingClientRect(),fits=()=>document.documentElement.scrollWidth<=innerWidth+1,panelsOk=()=>qa('#sys-grid .panel').every(p=>p.getBoundingClientRect().right<=innerWidth+1&&p.scrollWidth<=p.clientWidth+1);
  o.cols2=Math.abs(r('.sys-svc').top-r('.sys-disk').top)<2&&r('.sys-svc').left<r('.sys-disk').left&&r('.sys-res').width>r('.sys-svc').width*1.8;
  o.fit820=innerWidth===820&&fits()&&panelsOk();
  o.targets=['#sys-refresh','.sys-details summary'].every(s=>r(s).height>=43.5);
  q('#sys-refresh').focus();o.focus=document.activeElement===q('#sys-refresh');let k=S.calls.length;q('#sys-refresh').click();await until(()=>S.calls.length>k);o.manual=S.calls.length>k;
  const det=q('.sys-details');q('.sys-details summary').click();o.details=det.open&&T(q('#sys-ifaces-body').textContent).includes('enp3s0');
  k=S.calls.length;await until(()=>S.calls.length>k+1);o.detailsKept=det.open;
  Object.defineProperty(document,'hidden',{configurable:true,get:()=>S.hid});
  S.hid=true;document.dispatchEvent(new Event('visibilitychange'));let n=S.calls.length;await pause(500);o.pausedHidden=S.calls.length===n;
  S.hid=false;document.dispatchEvent(new Event('visibilitychange'));await until(()=>S.calls.length>n);o.resumed=S.calls.length>n;
  q('[data-view=dashboard]').click();n=S.calls.length;await pause(400);
  o.leave=S.calls.length===n&&q('#sys-grid').classList.contains('hidden')&&sysHistory.length===0&&q('#sys-net').children.length===0&&sysActive===false&&sysTimer===null&&sysRequest===null;
  return o;})()`);
 must("Systemzustand (Anzeige, Abruf, 820 px)",sysMain);
 const sysFail=await evaluate(`(async()=>{const S=window.SYS,{q,qa,pause,until}=S,o={};const T=s=>s.split(String.fromCharCode(160)).join(' ');const hiddenErr=()=>q('#sys-error').classList.contains('hidden'),grid=()=>!q('#sys-grid').classList.contains('hidden');
  // Anfrage hängt: kein zweiter Abruf daneben, Verlassen der Ansicht bricht sie ab und zeigt keinen Fehler
  S.reply=()=>'hang';S.calls.length=0;q('[data-view=system]').click();await pause(300);o.noOverlap=S.calls.length===1&&hiddenErr();
  const sig=S.calls[0];q('[data-view=dashboard]').click();await pause(300);o.abortLeave=sig.aborted===true&&S.calls.length===1&&hiddenErr();
  // verborgener Tab bricht die laufende Anfrage ab, Rückkehr ruft sofort neu ab
  S.calls.length=0;q('[data-view=system]').click();await pause(100);const sig2=S.calls[0];S.hid=true;document.dispatchEvent(new Event('visibilitychange'));await pause(100);o.abortHidden=sig2.aborted===true&&hiddenErr();
  S.hid=false;S.reply=n=>S.mk(n);document.dispatchEvent(new Event('visibilitychange'));await until(grid);o.afterHidden=grid();
  // Zeitgrenze: sichtbarer Hinweis (role=alert), Wiederholung mit längerer Pause, danach wieder Daten
  q('[data-view=dashboard]').click();S.reply=()=>'hang';S.calls.length=0;S.delays.length=0;q('[data-view=system]').click();
  await until(()=>!hiddenErr());
  o.timeout=q('#sys-error').getAttribute('role')==='alert'&&q('#sys-error').textContent.includes('Zeitüberschreitung')&&q('#sys-error').textContent.includes('Neuer Versuch')&&T(q('#sys-banner').textContent).includes('Noch keine Daten')&&S.delays.includes(8000)&&!grid();
  S.reply=n=>S.mk(n);await until(()=>grid()&&hiddenErr());o.recovered=grid()&&hiddenErr()&&S.delays.includes(10000);
  // Serverfehler bei vorhandenen Daten: Daten bleiben sichtbar und gelten als veraltet; Pausen 10, 20, 30 s (Obergrenze), Erholung räumt den Hinweis ab
  S.reply=()=>new Error('Testfehler');S.calls.length=0;S.delays.length=0;await until(()=>S.calls.length>=4);
  o.errShown=!hiddenErr()&&q('#sys-error').textContent.includes('Testfehler')&&grid()&&q('#sys-stand').textContent.includes('Veraltet');
  o.backoff=[10000,20000,30000].every(x=>S.delays.includes(x))&&!S.delays.includes(40000);
  S.reply=n=>S.mk(n);await until(()=>hiddenErr()&&!q('#sys-stand').textContent.includes('Veraltet'));o.errRecovered=hiddenErr()&&q('#sys-stand').textContent.startsWith('Stand:');
  // 401: Hinweis, kein weiterer Abruf
  q('[data-view=dashboard]').click();S.reply=()=>Object.assign(new Error('Nicht angemeldet'),{status:401});S.calls.length=0;q('[data-view=system]').click();
  await until(()=>!hiddenErr());const k1=S.calls.length;await pause(500);o.unauth=q('#sys-error').textContent.includes('Bitte erneut anmelden')&&S.calls.length===k1;
  // 403: Ansicht wird verlassen, Hinweis in der Statuszeile, kein weiterer Abruf
  q('[data-view=dashboard]').click();S.reply=()=>Object.assign(new Error('Keine Berechtigung'),{status:403});S.calls.length=0;q('[data-view=system]').click();
  await until(()=>currentView==='dashboard');const st=q('#status').textContent,k2=S.calls.length;await pause(400);
  o.forbidden=st.includes('Administratoren')&&S.calls.length===k2&&!q('#dashboard').classList.contains('hidden')&&q('#system').classList.contains('hidden')&&sysActive===false;
  return o;})()`);
 must("Systemzustand (Fehler, Pause, Abbruch)",sysFail);
 await rpc("Emulation.setDeviceMetricsOverride",{width:390,height:800,deviceScaleFactor:1,mobile:true});
 const sysNarrow=await evaluate(`(async()=>{const S=window.SYS,{q,qa,pause,until}=S,o={};const T=s=>s.split(String.fromCharCode(160)).join(' ');const grid=()=>!q('#sys-grid').classList.contains('hidden');
  const r=s=>q(s).getBoundingClientRect(),fits=()=>document.documentElement.scrollWidth<=innerWidth+1,panelsOk=()=>qa('#sys-grid .panel').every(p=>p.getBoundingClientRect().right<=innerWidth+1&&p.scrollWidth<=p.clientWidth+1);
  S.reply=n=>S.mk(n);q('[data-view=system]').click();await until(grid);await pause(100);
  o.oneCol=new Set(qa('#sys-grid .panel').map(p=>Math.round(p.getBoundingClientRect().left))).size===1&&qa('#sys-grid .panel').every(p=>p.getBoundingClientRect().width>=innerWidth-60);
  o.fit390=innerWidth===390&&fits()&&panelsOk();o.targets=['#sys-refresh','.sys-details summary'].every(s=>r(s).height>=43.5);
  const long='W'.repeat(120);
  S.reply=n=>S.mk(n,{dienste:{[long]:'active',nginx:'failed'},agenten:{verbunden:1,getrennt:0,gesperrt:0,gesamt:1,versionen:{[long]:1},letzte_meldung_vor_s:1},version:{server:long,python:'3',sqlite:'3',system:long,kernel:long,architektur:'x',laufzeit_s:5}});
  await until(()=>q('#sys-svc').textContent.includes(long));await pause(100);o.longNames=q('#sys-info').textContent.includes(long)&&fits()&&panelsOk();
  const nul={cpu:{percent:null,cores:null,load:null},arbeitsspeicher:{total:null,available:null,used:null,percent:null,swap_total:null,swap_used:null},prozess:{rss:null,threads:null,open_files:null},speicherplatz:{data:null,root:null,database:{file:null,wal:null,uploads:null}},netzwerk:{rx_bytes:null,tx_bytes:null,rx_rate:null,tx_rate:null,interfaces:[]},
   agenten:{verbunden:0,getrennt:0,gesperrt:0,gesamt:0,versionen:{},letzte_meldung_vor_s:null},auftraege:{offen:{pending:0,delivered:0,running:0},offen_gesamt:0,aeltester_offener_s:null,letzte_stunde:{},agent_updates_offen:0},dienste:{schullinux:'unbekannt',nginx:'unbekannt'},version:{server:'0.15.0',python:null,sqlite:null,system:null,kernel:null,architektur:null,laufzeit_s:null}};
  S.reply=n=>S.mk(n,nul);await until(()=>q('#sys-banner h2').textContent==='Zustand nicht prüfbar');
  o.nulls=T(q('#sys-res .sys-num').textContent)==='–'&&!/0,0|NaN|undefined|null/.test(q('#system').textContent)&&q('#sys-disk').textContent.includes('keinen Wert')&&q('#sys-agents').textContent.includes('Noch kein Agent')&&q('#sys-jobs').textContent.includes('keine offenen Aufträge')&&q('#sys-ifaces-body').textContent.includes('Keine Netzwerkschnittstellen')&&fits()&&panelsOk();
  return o;})()`);
 must("Systemzustand (390 px, Unbekanntes, lange Namen)",sysNarrow);
 await rpc("Emulation.setDeviceMetricsOverride",{width:1180,height:820,deviceScaleFactor:1,mobile:true});
 const sysWide=await evaluate(`(async()=>{const S=window.SYS,{q,qa,pause,until}=S,o={};const r=s=>q(s).getBoundingClientRect();
  S.reply=n=>S.mk(n);q('[data-view=system]').click();await until(()=>q('#sys-banner h2').textContent==='Aufmerksamkeit nötig');await pause(100);
  o.rows=Math.abs(r('.sys-res').top-r('.sys-svc').top)<2&&r('.sys-res').width>r('.sys-svc').width*1.8&&Math.abs(r('.sys-agents').top-r('.sys-live').top)<2&&r('.sys-info').width>r('.sys-agents').width*2.5;
  o.fit=innerWidth===1180&&document.documentElement.scrollWidth<=innerWidth+1&&qa('#sys-grid .panel').every(p=>p.scrollWidth<=p.clientWidth+1);
  q('[data-view=dashboard]').click();
  window.setTimeout=S.realSet;api=S.real;delete document.hidden;o.csp=S.viol.length===0;
  return o;})()`);
 must("Systemzustand (1180 px, CSP)",sysWide);
 await rpc("Emulation.setDeviceMetricsOverride",{width:390,height:800,deviceScaleFactor:1,mobile:true});
 const jobSetup=await evaluate(`(async()=>{const q=s=>document.querySelector(s);
  const defaults=JOBS.interval===1500&&JOBS.limit===60000;JOBS.interval=40;JOBS.limit=60000;
  const J=window.J={q,pause:ms=>new Promise(r=>setTimeout(r,ms)),posts:[],cancels:[],gets:[],waiters:[],puts:[],examList:[],catalog:[],hid:false,hold:null,actionReply:null,jobsReply:null,
   ctl:{mode:'agent-first',fail:false},realApi:api,evil:'<img src=x onerror="window.__xss=1">',
   saved:{devices,status,selectedIds,agents,agentsEnabled,userRole,appCatalog}};
  J.until=async(f,ms=10000)=>{for(let i=0;i<ms/20&&!f();i++)await J.pause(20);return !!f()};
  J.answer=payload=>J.waiters.shift()(payload);J.poll=()=>J.until(()=>J.waiters.length===1);
  J.rows=()=>[...q('#job-list').children];J.row=id=>q('#job-list [data-id="'+id+'"]');J.label=id=>{const r=J.row(id);return r?r.querySelector('.job-label').textContent:''};
  J.btn=(id,which)=>[...J.row(id).querySelectorAll('.job-actions button')].find(b=>b.textContent===which);J.shown=b=>!!b&&!b.classList.contains('hidden');
  J.summary=()=>q('#job-summary').textContent;J.end=()=>{resetJobs();J.waiters.length=0;J.jobsReply=null;J.hold=null;J.posts.length=J.gets.length=J.cancels.length=0;};
  J.select=ids=>{selectedIds=new Set(ids);renderSelection();};
  J.send=async(name,fill)=>{q('[data-action='+name+']').click();if(fill){await J.until(()=>q('#action-dialog').open);fill();q('#action-form').requestSubmit();}};
  Object.defineProperty(document,'hidden',{configurable:true,get:()=>J.hid});
  api=async(p,o={})=>{
   if(p==='/api/action'){const b=JSON.parse(o.body);J.posts.push(b);if(J.hold)await J.hold;return J.actionReply(b);}
   if(p.startsWith('/api/jobs?batch=')){J.gets.push(p);if(J.jobsReply)return J.jobsReply(p);
    return new Promise((ok,no)=>{J.waiters.push(ok);o.signal&&o.signal.addEventListener('abort',()=>{const i=J.waiters.indexOf(ok);if(i>=0)J.waiters.splice(i,1);no(Object.assign(new Error('abgebrochen'),{name:'AbortError'}));});});}
   if(/^\\/api\\/jobs\\/.+\\/cancel$/.test(p)){J.cancels.push(p);return {ok:true,status:'cancelled'};}
   if(p==='/api/exams')return {now:0,exams:J.examList};
   if(p==='/api/app-catalog'){if(J.ctl.fail)throw new Error('Katalog nicht lesbar');if(o.method==='PUT'){const b=JSON.parse(o.body);J.puts.push(['apps',b]);J.catalog=b.apps.map(a=>({...a}));}return {apps:J.catalog};}
   return J.realApi(p,o);};
  devices=[1,2,3,4,5].map(i=>({id:2000+i,name:i===1?J.evil:'G'+i,host:'g'+i,enabled:1,room_id:null}));
  status=new Map(devices.map(d=>[d.id,d.id!==2005]));agentsEnabled=true;
  agents=new Map(devices.map(d=>[d.id,{state:'verbunden',capabilities:['message','launch','screen-lock','input-lock'],report:null}]));
  q('[data-view=dashboard]').click();render();J.select(devices.map(d=>d.id));
  return {defaults,nav:q('[data-view=steuerung]').classList.contains('admin'),power:['neustarten','herunterfahren'].every(a=>q('[data-action='+a+']').classList.contains('admin')),version:q('.brand small').textContent==='Management Center 0.17.0'};})()`);
 must("Auftragsansicht, Vorbereitung",jobSetup);
 // Ergebnisansicht: kein Erfolg vor "success", Zwischenzustände, keine Wiederholung auf anderem Weg, Ende der Abfrage.
 const jobsA=await evaluate(`(async()=>{const {q,pause,until,evil}=J,J_=J;
  const refuse={ok:false,via:null,status:'rejected',code:'agent-unsupported',error:'Der Agent dieses Geräts ist nicht verbunden oder unterstützt diese Aktion nicht'};
  J.actionReply=()=>({batch:'b1',results:[{id:2001,ok:null,via:'agent',job:'j1',status:'pending'},{id:2002,ok:null,via:'agent',job:'j2',status:'pending'},{id:2003,ok:null,via:'agent',job:'j3',status:'pending'},{id:2004,...refuse},{id:2005,...refuse}]});
  await J.send('nachricht',()=>{const t=q('#dialog-fields textarea');t.value=evil+' Hinweis';t.dispatchEvent(new Event('input'));q('#dialog-fields input[type=checkbox]').checked=true;});
  await J.poll();
  const early=J.summary()==='Nachricht an 5 Geräte: 3 werden verarbeitet, 1 Gerät offline, 1 Agent nicht verfügbar'&&J.rows().length===5&&J.rows().every(li=>li.dataset.state!=='success')&&!/bestätigt|erfolgreich/.test(J.summary())&&J.label(2001)==='wartet';
  const body=J.posts[0],sent=body.action==='nachricht'&&body.device_ids.join()==='2001,2002,2003,2004,2005'&&body.text===evil+' Hinweis'&&body.confirm_read===true;
  const cancels=[2001,2002,2003].every(id=>J.shown(J.btn(id,'Abbrechen')))&&J.rows().every(li=>li.querySelectorAll('.job-actions button').length===1)&&J.label(2004)==='Agent nicht verfügbar'&&J.label(2005)==='Gerät offline';
  J.answer({jobs:[{id:'j1',status:'success',completion:null},{id:'j2',status:'delivered'},{id:'j3',status:'pending'}],done:false});await J.poll();
  const second=J.summary()==='Nachricht an 5 Geräte: 1 bestätigt, 2 werden verarbeitet, 1 Gerät offline, 1 Agent nicht verfügbar'&&J.label(2002)==='zugestellt'&&J.label(2001)==='bestätigt'&&!J.shown(J.btn(2001,'Abbrechen'));
  J.answer({jobs:[{id:'j1',status:'success'},{id:'j2',status:'running'},{id:'j3',status:'failed',error:'Programm nicht verfügbar '+evil,executed:false}],done:false});await J.poll();
  const third=J.summary()==='Nachricht an 5 Geräte: 1 bestätigt, 1 angezeigt, wartet auf Bestätigung, 1 Gerät offline, 1 Agent nicht verfügbar, 1 fehlgeschlagen'&&J.label(2002)==='angezeigt, wartet auf Bestätigung'
   &&J.label(2003)==='fehlgeschlagen'&&J.row(2003).querySelector('.job-detail').textContent==='Programm nicht verfügbar '+evil;
  const uv={action:'nachricht',params:{confirm_read:true},entries:new Map([[1,{status:'success',unconfirmed:true}],[2,{status:'success',unconfirmed:false}]])};
  const unconfirmed=categoryOf(uv,uv.entries.get(1))==='unconfirmed'&&categoryOf(uv,uv.entries.get(2))==='success'&&statusLabel(uv,uv.entries.get(1))==='angezeigt, nicht bestätigt'&&summaryLine(uv)==='Nachricht an 2 Geräte: 1 bestätigt, 1 angezeigt, nicht bestätigt'; // C17-039
  const noRetry=J.rows().every(li=>[...li.querySelectorAll('.job-actions button')].every(b=>b.textContent==='Abbrechen'))&&!q('#job-retry-all')&&!/Veyon|wiederholen/i.test(q('#job-panel').textContent)&&J.posts.length===1&&J.posts[0].via===undefined&&J.posts[0].retry_of===undefined&&J.row(2003).querySelectorAll('.job-actions button:not(.hidden)').length===0;
  await J.poll();J.answer({jobs:[{id:'j1',status:'success'},{id:'j2',status:'success'}],done:true});await until(()=>J.summary().includes('2 bestätigt'));
  const getsBefore=J.gets.length;await pause(200);
  const done=J.summary()==='Nachricht an 5 Geräte: 2 bestätigt, 1 Gerät offline, 1 Agent nicht verfügbar, 1 fehlgeschlagen'&&J.waiters.length===0&&J.gets.length===getsBefore&&q('#job-note').textContent==='';
  const text=window.__xss===undefined&&!q('#job-panel img')&&J.row(2001).querySelector('.job-name').textContent===evil;
  const live=q('#job-summary').getAttribute('role')==='status'&&q('#job-list').getAttribute('aria-label')==='Ergebnis je Gerät'&&J.btn(2003,'Abbrechen').getAttribute('aria-label').startsWith('Auftrag für G3');
  J.end();
  // Ohne Bestätigungswunsch heißt Erfolg "erfolgreich angezeigt"; wartende Aufträge sind einzeln abbrechbar.
  J.select([2001,2002]);J.actionReply=b=>({batch:'b2',results:[{id:2001,ok:null,via:'agent',job:'j11',status:'pending'},{id:2002,ok:null,via:'agent',job:'j12',status:'pending'}]});
  await J.send('nachricht',()=>{const t=q('#dialog-fields textarea');t.value='Kurz';t.dispatchEvent(new Event('input'));});await J.poll();
  J.btn(2002,'Abbrechen').click();await until(()=>J.label(2002)==='abgebrochen');
  const cancelled=J.cancels.length===1&&J.cancels[0]==='/api/jobs/j12/cancel'&&!J.shown(J.btn(2002,'Abbrechen'))&&J.row(2002).querySelectorAll('.job-actions button:not(.hidden)').length===0&&J.shown(J.btn(2001,'Abbrechen'))&&J.posts[0].confirm_read===false;
  await J.poll();J.answer({jobs:[{id:'j11',status:'success'},{id:'j12',status:'cancelled'}],done:true});await until(()=>J.summary().includes('erfolgreich'));
  const wording=J.summary()==='Nachricht an 2 Geräte: 1 erfolgreich angezeigt, 1 abgebrochen';
  J.end();
  return {early,sent,cancels,second,third,unconfirmed,noRetry,done,text,live,cancelled,wording};})()`);
 must("Ergebnisansicht",jobsA);
 // Statusabfrage: Ende nach 60 s (hier verkürzt), Pause im versteckten Tab, Abbruch bei Abmeldung; Zustände ohne Auftrag (Ablehnung, Fehler).
 const jobsB=await evaluate(`(async()=>{const {q,pause,until}=J;
  J.select([2001]);J.jobsReply=()=>({jobs:[{id:'j21',status:'pending'}],done:false});J.actionReply=b=>({batch:'b3',results:[{id:2001,ok:null,via:'agent',job:'j21',status:'pending'}]});
  JOBS.limit=300;await J.send('entsperren');
  await until(()=>q('#job-note').textContent.includes('Ergebnis noch offen'));
  const open=J.summary()==='Entsperren an 1 Gerät: 1 wird verarbeitet'&&J.shown(q('#job-recheck'))&&J.label(2001)==='wartet'&&J.posts[0].action==='entsperren'&&J.posts[0].seconds===undefined;
  const n=J.gets.length;await pause(250);const stopped=J.gets.length===n;
  q('#job-recheck').click();await until(()=>J.gets.length>n);const again=!J.shown(q('#job-recheck'))&&q('#job-note').textContent.includes('laufend abgefragt');
  await until(()=>J.shown(q('#job-recheck')));J.end();
  // versteckter Tab: keine Anfragen, die versteckte Zeit zählt nicht
  JOBS.limit=1500;J.jobsReply=()=>({jobs:[{id:'j21',status:'pending'}],done:false});await J.send('entsperren');await until(()=>J.gets.length>=2);
  J.hid=true;document.dispatchEvent(new Event('visibilitychange'));await pause(60);const m=J.gets.length;await pause(1700);
  const paused=J.gets.length===m&&q('#job-note').textContent.includes('ruht');
  J.hid=false;document.dispatchEvent(new Event('visibilitychange'));await until(()=>J.gets.length>m);
  const resumed=J.gets.length>m&&!q('#job-note').textContent.includes('Ergebnis noch offen');
  await until(()=>J.shown(q('#job-recheck')));const limited=q('#job-note').textContent.includes('Ergebnis noch offen');J.end();
  // Abmeldung bricht die Abfrage ab
  JOBS.limit=60000;J.jobsReply=null;await J.send('entsperren');await J.poll();const hung=J.waiters.length===1;resetJobs();await pause(150);const g=J.gets.length;await pause(150);
  const aborted=hung&&J.waiters.length===0&&J.gets.length===g&&q('#job-panel').classList.contains('hidden')&&jobView===null;J.end();
  // Ablehnung ohne Auftrag (code), ohne Agent wird nichts ausgeführt
  J.select([2001,2002,2003]);JOBS.limit=60000;
  J.actionReply=b=>({batch:null,results:[{id:2001,ok:false,via:null,status:'rejected',code:'agent-unsupported',error:'Der Agent dieses Geräts ist nicht verbunden oder unterstützt diese Aktion nicht'},{id:2002,ok:false,via:null,status:'rejected',code:'busy',error:'Fernsteuerung läuft'},{id:2003,ok:false,via:null,status:'rejected',code:'exam'}]});
  q('#lock-text').value='Pause bis 10:15';await J.send('sperren');await until(()=>J.rows().length===3);
  const rejected=J.summary()==='Bildschirmsperre an 3 Geräte: 1 Agent nicht verfügbar, 2 fehlgeschlagen'&&J.label(2001)==='Agent nicht verfügbar'&&J.row(2001).querySelector('.job-detail').textContent==='Der Agent ist nicht verbunden oder unterstützt die Aktion nicht.'&&J.row(2002).querySelector('.job-detail').textContent==='Fernsteuerung läuft'&&J.row(2003).querySelector('.job-detail').textContent.startsWith('Abgelehnt: Das Gerät gehört zu einer laufenden Prüfung')
   &&J.rows().every(li=>!J.shown(li.querySelector('.job-actions button:last-child')))&&J.waiters.length===0&&J.gets.length===0&&J.posts.at(-1).seconds===900&&J.posts.at(-1).text==='Pause bis 10:15';
  q('#lock-text').value='';J.actionReply=b=>({batch:'b9',results:b.device_ids.map(id=>({id,ok:null,via:'agent',job:'j9'+id,status:'pending'}))});J.jobsReply=()=>({jobs:[],done:false});
  q('#input-lock-seconds').value='600';await J.send('eingaben_sperren');await until(()=>J.rows().length===3);const inputSeconds=J.posts.at(-1).seconds===600&&J.posts.at(-1).text===undefined;J.end();
  // Senden schlägt fehl (Rate-Grenze): Fehlerzustand, kein Erfolg
  J.actionReply=()=>{throw Object.assign(new Error('Zu viele Anfragen'),{status:429});};await J.send('entsperren');await until(()=>q('#job-summary').classList.contains('error'));
  const failed=J.summary()==='Entsperren konnte nicht gesendet werden: Zu viele Anfragen'&&q('#status').textContent==='Zu viele Anfragen'&&J.rows().length===0&&!J.shown(q('#job-recheck'));
  // Antwort ohne Ergebnis wartet nicht ewig: done:true ohne Status gilt als unklar
  J.actionReply=b=>({batch:'b10',results:[{id:2001,ok:null,via:'agent',job:'j10',status:'pending'}]});J.jobsReply=()=>({jobs:[],done:true});await J.send('entsperren');await until(()=>J.label(2001)==='Ergebnis unklar');
  const unclear=J.summary().endsWith('1 Ergebnis unklar')&&J.row(2001).querySelector('.job-detail').textContent.includes('nicht automatisch wiederholt');J.end();
  JOBS.interval=40;JOBS.limit=60000;
  return {open,stopped,again,paused,resumed,limited,aborted,rejected,inputSeconds,failed,unclear};})()`);
 must("Statusabfrage",jobsB);
 // Endzustände bieten keinen zweiten Weg an, Neustart-Abschluss
 const jobsC=await evaluate(`(async()=>{const {q,pause,until}=J;
  const state=async(status,extra)=>{J.select([2001]);J.actionReply=()=>({batch:'bx',results:[{id:2001,ok:null,via:'agent',job:'jx',status:'pending'}]});await J.send('entsperren');await J.poll();J.answer({jobs:[{id:'jx',status,...extra}],done:true});await until(()=>J.label(2001)!=='wartet');const v={shown:[...J.row(2001).querySelectorAll('.job-actions button:not(.hidden)')].length,detail:J.row(2001).querySelector('.job-detail').textContent};J.end();return v;};
  const ends=[await state('failed',{executed:false,error:'x'}),await state('expired',{}),await state('cancelled',{}),await state('failed',{executed:true}),await state('failed',{error:'x'}),await state('success',{}),await state('unknown',{}),await state('running',{})];
  const noFallback=ends.every(e=>e.shown===0&&!/Veyon/.test(e.detail))&&ends[3].detail.includes('möglicherweise teilweise ausgeführt')&&ends[1].detail.startsWith('Nicht ausgeführt')&&ends[2].detail.startsWith('Nicht ausgeführt');
  // Neustart: success ist erst der Anfang, die Beobachtung läuft bis zur Rückkehr
  J.select([2001]);J.actionReply=()=>({batch:'br',results:[{id:2001,ok:null,via:'agent',job:'jr',status:'pending'}]});await J.send('neustarten');
  await until(()=>q('#critical-dialog').open);q('#critical-form').requestSubmit();await J.poll();
  J.answer({jobs:[{id:'jr',status:'success',completion:null}],done:true});await J.poll();
  const first=J.label(2001)==='bestätigt'&&J.row(2001).querySelector('.job-detail').textContent==='Neustart bestätigt, das Gerät wird beobachtet';
  J.answer({jobs:[{id:'jr',status:'success',completion:'offline'}],done:true});await J.poll();
  const offline=J.row(2001).querySelector('.job-detail').textContent==='wird neu gestartet, offline'&&J.summary()==='Neustart an 1 Gerät: 1 Neustart bestätigt';
  J.answer({jobs:[{id:'jr',status:'success',completion:'wieder erreichbar'}],done:true});await until(()=>J.row(2001).querySelector('.job-detail').textContent.includes('wieder erreichbar'));const n=J.gets.length;await pause(150);
  const back=J.row(2001).querySelector('.job-detail').textContent==='neu gestartet, wieder erreichbar'&&J.waiters.length===0&&J.gets.length===n;J.end();
  J.actionReply=()=>({batch:'bs',results:[{id:2001,ok:null,via:'agent',job:'js',status:'pending'}]});await J.send('herunterfahren');await until(()=>q('#critical-dialog').open);q('#critical-form').requestSubmit();await J.poll();
  J.answer({jobs:[{id:'js',status:'success',completion:'abgeschaltet'}],done:true});await until(()=>J.row(2001).querySelector('.job-detail').textContent.includes('abgeschaltet'));
  const shutdown=J.row(2001).querySelector('.job-detail').textContent==='heruntergefahren, abgeschaltet';await pause(100);const ended=J.waiters.length===0;J.end();
  return {noFallback,first,offline,back,shutdown,ended};})()`);
 must("Endzustände und Neustart-Abschluss",jobsC);
 // Bestätigungsdialog: Geräteliste, Prüfungshinweis, Doppelklick-Schutz, Ablehnung, Abbruch, Rechte
 const jobsD=await evaluate(`(async()=>{const {q,pause,until,evil}=J,dlg=q('#critical-dialog');
  J.select([2001,2002,2003,2004,2005]);J.examList=[{id:'x',title:'Klassenarbeit',status:'running',device_ids:[2002]},{id:'y',title:'Alt',status:'ended',device_ids:[2003]}];
  const agentJobs=ids=>{J.jobsReply=()=>({jobs:ids.map(id=>({id:'c'+id,status:'success'})),done:true});return {batch:'bc',results:ids.map(id=>({id,ok:null,via:'agent',job:'c'+id,status:'pending'}))};};
  J.actionReply=b=>agentJobs(b.device_ids);
  q('[data-action=abmelden]').click();await until(()=>dlg.open&&!q('#critical-exam').classList.contains('hidden'));
  const names=[...q('#critical-list').children].map(li=>li.textContent).join('|')===evil+'|G2|G3|G4|G5';
  const content=q('#critical-title').textContent==='Benutzer abmelden?'&&q('#critical-warning').textContent.includes('Nicht gespeicherte Arbeit')&&q('#critical-count').textContent==='Betroffen: 5 Geräte'&&!dlg.querySelector('img')&&window.__xss===undefined;
  const exam=q('#critical-exam').textContent.includes('Klassenarbeit')&&!q('#critical-exam').textContent.includes('Alt')&&!q('#critical-force-row').classList.contains('hidden')&&q('#critical-force').checked===false;
  const focus=document.activeElement.id==='critical-cancel'&&dlg.getAttribute('aria-labelledby')==='critical-title'&&q('#critical-submit').textContent==='Jetzt abmelden';
  q('#critical-cancel').click();await pause(50);const cancel=!dlg.open&&J.posts.length===0;
  // Doppelklick: während die Antwort aussteht, bleibt die Schaltfläche gesperrt und es geht genau eine Anfrage hinaus
  let release;J.hold=new Promise(r=>{release=r;});q('[data-action=abmelden]').click();await until(()=>dlg.open);
  const submit=q('#critical-submit');submit.click();submit.click();q('#critical-form').requestSubmit();await pause(60);
  const once=J.posts.length===1&&submit.disabled&&dlg.open&&J.posts[0].confirm===true&&J.posts[0].force_exam===undefined&&J.posts[0].via===undefined&&J.posts[0].action==='abmelden';
  q('[data-action=abmelden]').click();const guarded=J.posts.length===1&&q('#status').textContent.includes('wird noch gesendet');
  release();J.hold=null;await until(()=>!dlg.open&&J.rows().length===5&&J.summary().includes('abgemeldet'));
  const sent=J.summary()==='Abmeldung an 5 Geräte: 5 abgemeldet'&&!submit.disabled;J.end();
  // Ablehnung wegen Prüfung: Administrator kann trotzdem, die Wahl gilt nur für diese Anfrage
  J.examList=[];J.actionReply=b=>{if(!b.force_exam)throw new Error('Prüfung läuft: Aktion abgelehnt');return agentJobs(b.device_ids);};
  q('[data-action=neustarten]').click();await until(()=>dlg.open);await pause(60);const hiddenFirst=q('#critical-force-row').classList.contains('hidden')&&q('#critical-exam').classList.contains('hidden');
  submit.click();await until(()=>q('#critical-error').textContent!=='');
  const refused=dlg.open&&q('#critical-error').textContent==='Prüfung läuft: Aktion abgelehnt'&&!q('#critical-force-row').classList.contains('hidden')&&!submit.disabled&&J.posts.length===1&&J.posts[0].force_exam===undefined&&J.rows().length===0;
  q('#critical-force').click();submit.click();await until(()=>!dlg.open&&J.rows().length===5&&J.summary().includes('bestätigt'));
  const forced=J.posts[1].force_exam===true&&J.posts[1].confirm===true&&J.summary()==='Neustart an 5 Geräte: 5 Neustart bestätigt';J.end();
  // Rechte: Neustart und Herunterfahren sind Administratoren vorbehalten, Abmelden steht Lehrkräften offen
  userRole='lehrkraft';J.actionReply=b=>({batch:null,results:[]});await action('herunterfahren');
  const teacher=!dlg.open&&J.posts.length===0&&q('#status').textContent.includes('Administratoren')&&['neustarten','herunterfahren'].every(a=>q('[data-action='+a+']').classList.contains('admin'));
  J.examList=[{id:'x',title:'Klassenarbeit',status:'running',device_ids:[2002]}];q('[data-action=abmelden]').click();await until(()=>dlg.open&&!q('#critical-exam').classList.contains('hidden'));
  const teacherHint=q('#critical-exam').textContent.includes('Nur Administratoren')&&q('#critical-force-row').classList.contains('hidden');dlg.close();userRole='administrator';
  return {names,content,exam,focus,cancel,once,guarded,sent,hiddenFirst,refused,forced,teacher,teacherHint};})()`);
 must("Bestätigungsdialog",jobsD);
 // Escape schließt den Dialog ohne Anfrage (echte Taste)
 await evaluate(`(async()=>{J.select([2001]);const trigger=J.q('[data-action=abmelden]');trigger.focus();trigger.click();await J.until(()=>J.q('#critical-dialog').open);})()`);
 for(const type of ["keyDown","keyUp"])await rpc("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27,nativeVirtualKeyCode:27});
 await rpc("Page.bringToFront"); // die Taste Escape versteckt in der Browserattrappe den Tab; die späteren Prüfungen brauchen ihn sichtbar
 const esc=await evaluate(`(async()=>{await J.until(()=>!J.q('#critical-dialog').open);const ok=!J.q('#critical-dialog').open&&J.posts.length===0&&document.activeElement===J.q('[data-action=abmelden]');J.end();return {ok};})()`);
 if(esc.result?.result?.value?.ok!==true)throw Error("Escape am Bestätigungsdialog fehlgeschlagen: "+JSON.stringify(esc.result?.result?.value??esc));
 // Programmauswahl nur aus dem Katalog, auch ohne Agent; Hinweise bei leerem oder fehlendem Katalog
 const jobsE=await evaluate(`(async()=>{const {q,pause,until}=J,dlg=q('#action-dialog');
  J.catalog=[{id:'firefox',name:'Firefox',enabled:true},{id:'geany',name:'Geany',enabled:false},{id:'thunar',name:'Dateien',enabled:true}];
  J.actionReply=b=>({batch:'bp',results:b.device_ids.map(id=>({id,ok:null,via:'agent',job:'jp'+id,status:'pending'}))});J.jobsReply=()=>({jobs:[],done:false});
  J.select([2001,2002]);q('[data-action=programm]').click();await until(()=>dlg.open);
  const sel=q('#dialog-fields select');const list=!!sel&&[...sel.options].map(o=>o.value).join()==='firefox,thunar'&&!q('#dialog-fields input[type=text]')&&!q('#dialog-fields').textContent.includes('Geany');
  sel.value='thunar';q('#action-form').requestSubmit();await until(()=>J.posts.length===1);
  const body=J.posts[0].app==='thunar'&&J.posts[0].application===undefined&&J.posts[0].action==='programm';J.end();
  agents=new Map();q('[data-action=programm]').click();await until(()=>dlg.open);
  const noAgent=!!q('#dialog-fields select')&&!q('#dialog-fields input')&&q('#dialog-hint').textContent.includes('führen den Programmstart nicht aus');
  q('#action-form').requestSubmit();await until(()=>J.posts.length===1);const catalogOnly=J.posts[0].app==='firefox'&&J.posts[0].application===undefined&&J.posts[0].via===undefined;J.end();
  agents=new Map([[2001,{state:'verbunden',capabilities:['launch']}],[2002,{state:'verbunden',capabilities:['launch']}]]);
  q('[data-action=programm]').click();await until(()=>dlg.open);const noFree=!q('#dialog-fields input[type=text]')&&q('#dialog-hint').textContent==='';q('#dialog-cancel').click();await pause(30);const closed=!dlg.open&&J.posts.length===0;
  J.catalog=J.catalog.map(a=>({...a,enabled:false}));q('[data-action=programm]').click();await until(()=>dlg.open);
  const none=!q('#dialog-fields select')&&q('#dialog-ok').disabled&&q('#dialog-hint').textContent.includes('kein Programm freigegeben');q('#dialog-cancel').click();await pause(30);
  J.ctl.fail=true;appCatalog=null;q('[data-action=programm]').click();await until(()=>dlg.open);const failedLoad=q('#dialog-ok').disabled&&q('#dialog-hint').textContent.includes('nicht geladen werden');q('#dialog-cancel').click();await pause(30);J.ctl.fail=false;
  J.select([2001,2003]);agents.set(2003,{state:'getrennt',capabilities:[]});J.catalog=[{id:'firefox',name:'Firefox',enabled:true}];q('[data-action=programm]').click();await until(()=>dlg.open);
  const mixed=q('#dialog-hint').textContent.includes('führen den Programmstart nicht aus')&&!!q('#dialog-fields select');q('#dialog-cancel').click();await pause(30);
  // Webseite: nur http und https, Hinweis zur Internetsperre
  q('[data-action=webseite]').click();await until(()=>dlg.open);const u=q('#dialog-fields input');u.value='javascript:alert(1)';const bad=!u.checkValidity();u.value='https://beispiel.schule/seite';const good=u.checkValidity()&&q('#dialog-hint').textContent.includes('Internetsperre');q('#dialog-cancel').click();await pause(30);
  return {list,body,noAgent,catalogOnly,noFree,closed,none,failedLoad,mixed,bad,good};})()`);
 must("Programmauswahl",jobsE);
 // Administration: Programmkatalog
 const jobsF=await evaluate(`(async()=>{const {q,pause,until}=J;
  J.catalog=[{id:'firefox',name:'Firefox',enabled:true},{id:'geany',name:'Geany',enabled:false},{id:'thunar',name:'Dateien',enabled:true}];J.puts.length=0;
  q('[data-view=steuerung]').click();await until(()=>q('#catalog-form'));
  const view=q('#page-title').textContent==='Programme'&&!q('#mode-form')&&!q('#steuerung input[type=radio]')&&!/Betriebsart|Veyon/.test(q('#steuerung').textContent)&&q('#selection-bar').classList.contains('hidden');
  const rows=[...q('#catalog-form').querySelectorAll('.catalog-row')],catalogRows=rows.length===3&&rows[1].querySelector('input[type=checkbox]').checked===false&&rows[0].querySelector('.catalog-id').textContent==='firefox';
  rows[0].querySelector('input[type=checkbox]').click();const name=rows[1].querySelector('.catalog-name input');name.value='Texteditor';name.dispatchEvent(new Event('input'));rows[1].querySelector('input[type=checkbox]').click();
  q('#catalog-form').requestSubmit();await until(()=>q('#catalog-result').textContent.startsWith('Gespeichert'));
  const put=J.puts[0][1].apps,saved=J.puts.length===1&&put.length===3&&put[0].enabled===false&&put[1].name==='Texteditor'&&put[1].enabled===true&&put[1].id==='geany'&&q('#catalog-result').textContent==='Gespeichert: 2 von 3 Programmen aktiv.';
  // Fehler und Laden: eigener Zustand mit Meldung statt leerer Fläche
  J.ctl.fail=true;q('[data-view=dashboard]').click();q('[data-view=steuerung]').click();const loading=!!q('#catalog-box .state.loading');await until(()=>q('#catalog-box .state.error'));
  const error=loading&&q('#catalog-box .state.error').getAttribute('role')==='alert'&&q('#catalog-box .state.error').textContent.length>5;J.ctl.fail=false;
  J.catalog[1].name='Editor';q('[data-view=dashboard]').click();q('[data-view=steuerung]').click();await until(()=>q('#catalog-form'));const reload=q('#catalog-form .catalog-row:nth-child(2) .catalog-name input').value==='Editor';
  q('[data-view=dashboard]').click();
  return {view,catalogRows,saved,error,reload};})()`);
 must("Programme (Katalog)",jobsF);
 // Layout: kein Überlauf bei 390 und 768 px, Ziele mindestens 44 px, Dialoge im Fenster
 await evaluate(`(async()=>{const {q,pause,until}=J,long='W'.repeat(120);
  devices=Array.from({length:25},(_,i)=>({id:3000+i,name:i%3===0?long:'Gerät '+i,host:'x'+i,enabled:1,room_id:null}));status=new Map(devices.map(d=>[d.id,true]));
  agents=new Map(devices.map(d=>[d.id,{state:'verbunden',capabilities:['message'],report:null}]));render();J.select(devices.map(d=>d.id));
  J.actionReply=b=>({batch:'bl',results:b.device_ids.map((id,i)=>i%5===0?{id,ok:null,via:'agent',job:'l'+id,status:'pending'}:i%5===1?{id,ok:false,via:null,status:'rejected',code:'busy',error:long+' '+long}:{id,ok:null,via:'agent',job:'l'+id,status:'pending'})});
  J.jobsReply=()=>({jobs:devices.map((d,i)=>({id:'l'+d.id,status:['failed','expired','cancelled','unknown','running'][i%5],executed:false,error:i%2?long:''})),done:false});
  await J.send('nachricht',()=>{const t=q('#dialog-fields textarea');t.value=long;t.dispatchEvent(new Event('input'));});await until(()=>J.rows().length===25&&J.label(3002)!=='wartet');
  J.jobsReply=()=>new Promise(()=>{});})()`);
 const viewport2=(width,height,touch)=>rpc("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:touch}).then(()=>rpc("Emulation.setTouchEmulationEnabled",{enabled:touch}));
 const layout=expr=>evaluate(`(async()=>{const {q,pause,until}=J;const fits=()=>document.documentElement.scrollWidth<=innerWidth+1;const target=sel=>[...document.querySelectorAll(sel)].filter(b=>b.getClientRects().length).every(b=>b.getBoundingClientRect().height>=43.5);${expr}})()`);
 for(const [width,height,touch] of [[390,800,true],[768,1024,true],[1024,768,true],[1280,900,false]]){
  await viewport2(width,height,touch);
  const lv=await layout(`
   q('[data-view=dashboard]').click();await pause(100);const panel=q('#job-panel').getBoundingClientRect(),list=q('#job-list').getBoundingClientRect();
   const out={panel:fits()&&panel.right<=innerWidth+1&&list.right<=innerWidth+1&&q('#job-list').scrollWidth<=q('#job-list').clientWidth+1,limits:q('.lock-limits').getBoundingClientRect().right<=innerWidth+1};
   if(${touch}){out.targets=target('#job-panel button')&&target('.actionbar button')&&target('.lock-limits select');}
   q('[data-action=abmelden]').click();await until(()=>q('#critical-dialog').open);const d=q('#critical-dialog').getBoundingClientRect();
   out.dialog=fits()&&d.left>=-1&&d.right<=innerWidth+1&&d.top>=-1&&d.bottom<=innerHeight+1&&q('#critical-list').scrollHeight>q('#critical-list').clientHeight&&q('#critical-list').scrollWidth<=q('#critical-list').clientWidth+1;
   if(${touch})out.dialogTargets=target('#critical-dialog button')&&target('#critical-dialog .check-row');
   q('#critical-cancel').click();await pause(30);
   q('[data-action=nachricht]').click();await until(()=>q('#action-dialog').open);const a=q('#action-dialog').getBoundingClientRect();out.action=fits()&&a.right<=innerWidth+1&&(${touch}?target('#action-dialog button,#action-dialog textarea'):true);q('#dialog-cancel').click();await pause(30);
   q('[data-view=steuerung]').click();await until(()=>q('#catalog-form'));out.steuerung=fits()&&q('#catalog-form').getBoundingClientRect().right<=innerWidth+1&&(${touch}?target('#steuerung button')&&target('#steuerung .check-row'):true);
   q('[data-view=dashboard]').click();return out;`);
  must("Layout bei "+width+" px",lv);
 }
 await viewport2(390,800,false);
 // Aufräumen: nachgestellte Teile entfernen, den echten Stand wiederherstellen
 const jobsEnd=await evaluate(`(async()=>{const {q,saved}=J;J.end();api=J.realApi;delete document.hidden;JOBS.interval=1500;JOBS.limit=60000;
  ({devices,status,selectedIds,agents,agentsEnabled,userRole,appCatalog}=saved);q('[data-view=dashboard]').click();render();renderSelection();delete window.J;
  return {clean:window.__xss===undefined&&typeof document.hidden==='boolean'&&devices.length>0};})()`);
 if(jobsEnd.result?.result?.value?.clean!==true)throw Error("Aufräumen nach den Auftragstests fehlgeschlagen: "+JSON.stringify(jobsEnd.result?.result?.value??jobsEnd));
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
 await send("Runtime.enable");await viewport(1280,1800); // Karten sind mit Sperre und Sitzung höher; alle zwölf Vorschaukarten müssen im Fenster liegen
 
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

 await check("Abmelden",`reset();await until(()=>live().length===4);const mark=T.log.length;const rj=resetJobs;let resets=0;resetJobs=()=>{resets++;rj()};q('#logout').click();await pause(1500);
  const after=T.log.slice(mark).map(x=>x[0]).join()==='delete,delete,delete,delete,logout';
  return {after,none:T.active.size===0&&!q('video[aria-label^="Live-Bild von"]'),jobsReset:resets===1&&jobView===null&&userRole===''};`);
 // 0.15: Systemzustand gegen den echten Server nach dem Abmelden: Der Administrator verlässt die Ansicht beim Abmelden (Abruf beendet, Werte entfernt),
 // die Lehrkraft sieht den Navigationspunkt nicht, die API verweigert sie, und ein erzwungener Aufruf der Ansicht führt zurück zur Übersicht.
 await rpc("Page.navigate",{url:base+"/"});
 for(let i=0;i<100;i++){const ready=(await evaluate("document.readyState==='complete'&&!!document.querySelector('#login-form')&&typeof showSystem==='function'")).result?.result?.value===true;if(ready)break;await sleep(100)}
 const loginAs=(user,password)=>evaluate(`(async()=>{const f=document.querySelector('#login-form');f.elements.username.value=${JSON.stringify(user)};f.elements.password.value=${JSON.stringify(password)};f.requestSubmit();for(let i=0;i<60&&document.querySelector('#dashboard-view').classList.contains('hidden');i++)await new Promise(r=>setTimeout(r,100));return !document.querySelector('#dashboard-view').classList.contains('hidden');})()`);
 const adminIn=(await loginAs("admin","SicheresTestpasswort!")).result?.result?.value===true;
 // Menü (C17-016): jedes Ziel der Rolle ist bei 1280 und 390 px erreichbar; schmal als Klappmenü.
 const menu=async(role,expected,titles)=>{for(const [width,height,touch] of [[1280,900,false],[390,800,true]]){
  await viewport(width,height,touch);const narrow=width<801;
  const state=await evaluate(`(async()=>{const q=s=>document.querySelector(s),pause=ms=>new Promise(r=>setTimeout(r,ms));switchView('dashboard');scrollTo(0,0);await pause(150);
   const toggle=q('#nav-toggle'),shown=e=>e.getClientRects().length>0,o={};
   o.start=${narrow}?shown(toggle)&&!shown(q('#nav-panel'))&&toggle.getAttribute('aria-expanded')==='false'&&toggle.getAttribute('aria-controls')==='nav-panel'&&toggle.getBoundingClientRect().height>=43.5&&toggle.textContent.includes('Menü'):!shown(toggle)&&shown(q('#nav-panel'));
   if(${narrow}){toggle.focus();toggle.click();o.opened=toggle.getAttribute('aria-expanded')==='true'&&shown(q('#nav-panel'));}
   o.titles=[...document.querySelectorAll('.nav-title')].filter(shown).map(x=>x.textContent).join()===${JSON.stringify(titles)};
   o.named=[...document.querySelectorAll('.nav-group')].every(g=>document.getElementById(g.getAttribute('aria-labelledby')));
   return o;})()`);
  const o=state.result?.result?.value;if(!o||Object.values(o).some(v=>v!==true))throw Error("Menü "+role+" "+width+" px: "+JSON.stringify(o??state));
  if(process.env.SLMC_SHOT_DIR&&role==="Admin"){const shot=await rpc("Page.captureScreenshot",{format:"png"});(await import("node:fs")).writeFileSync(process.env.SLMC_SHOT_DIR+(narrow?"/nav-mobil.png":"/nav-desktop.png"),Buffer.from(shot.result.data,"base64"));}
  if(narrow){for(const type of ["keyDown","keyUp"])await rpc("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27,nativeVirtualKeyCode:27});await rpc("Page.bringToFront");}
  const walk=await evaluate(`(async()=>{const q=s=>document.querySelector(s),pause=ms=>new Promise(r=>setTimeout(r,ms)),toggle=q('#nav-toggle'),shown=e=>e.getClientRects().length>0,o={};
   o.escape=!${narrow}||(toggle.getAttribute('aria-expanded')==='false'&&!shown(q('#nav-panel'))&&document.activeElement===toggle);
   const items=[...document.querySelectorAll('.nav')].filter(n=>!n.classList.contains('hidden'));o.items=items.map(n=>n.dataset.view).join()===${JSON.stringify(expected)};
   const bad=[];
   for(const n of items){const view=n.dataset.view;if(${narrow})toggle.click();
    if(!shown(n)||(${touch}&&n.getBoundingClientRect().height<43.5))bad.push(view+' Eintrag');
    n.click();await pause(120);
    const h=q('#page-title'),a=h.getBoundingClientRect(),b=q('#refresh').getBoundingClientRect();
    if(currentView!==view||q('#'+view).classList.contains('hidden')||n.getAttribute('aria-current')!=='page'||document.querySelectorAll('.nav[aria-current]').length!==1)bad.push(view+' Wechsel');
    if(${narrow}&&(shown(q('#nav-panel'))||document.activeElement!==toggle))bad.push(view+' Menü offen');
    if(!shown(q('#status')))bad.push(view+' Statuszeile');
    if(h.scrollWidth>h.clientWidth+1||(a.right>b.left+1&&a.bottom>b.top+1&&a.top<b.bottom-1))bad.push(view+' Titel');
    if(document.documentElement.scrollWidth>innerWidth+1)bad.push(view+' Überlauf '+document.documentElement.scrollWidth);}
   o.walk=bad.length?bad.join('; '):true;
   switchView('files');q('#fb-tabs [data-fbpane=library]').click();await pause(200);const file=q('#lib-file').getBoundingClientRect(),card=q('#lib-file').closest('.panel').getBoundingClientRect();
   o.fileField=file.width>0&&file.right<=card.right+1&&file.bottom<=q('#lib-title').getBoundingClientRect().top+1;
   q('#fb-tabs [data-fbpane=transfers]').click();switchView('dashboard');scrollTo(0,0);return o;})()`);
  const w=walk.result?.result?.value;if(!w||Object.values(w).some(v=>v!==true))throw Error("Menü "+role+" "+width+" px: "+JSON.stringify(w??walk));
 }await viewport(1280,900);};
 await menu("Admin","dashboard,files,exam,internet,devices,rooms,einrichtung,users,steuerung,system,maintenance,storage,audit","Unterricht,Verwaltung,System");
 const sysLogout=await evaluate(`(async()=>{const q=s=>document.querySelector(s),pause=ms=>new Promise(r=>setTimeout(r,ms)),until=async(f,ms=8000)=>{for(let i=0;i<ms/25&&!f();i++)await pause(25);return !!f()};const o={};
  q('[data-view=system]').click();o.shown=await until(()=>!q('#sys-grid').classList.contains('hidden'))&&currentView==='system'&&sysActive;
  q('#logout').click();o.loggedOut=await until(()=>!q('#login-view').classList.contains('hidden'));
  o.stopped=sysActive===false&&sysTimer===null&&sysRequest===null&&sysData===null&&sysHistory.length===0&&currentView!=='system'&&q('#system').classList.contains('hidden')&&q('#sys-grid').classList.contains('hidden')&&q('#sys-res').children.length===0;
  return o;})()`);
 must("Systemzustand (Abmelden)",{result:{exceptionDetails:sysLogout.result?.exceptionDetails,result:{value:{adminIn,...(sysLogout.result?.result?.value||{})}}}});
 const teacherIn=(await loginAs("lehrerin","LehrkraftPasswort123")).result?.result?.value===true;
 await menu("Lehrkraft","dashboard,files,exam,internet,devices","Unterricht,Verwaltung");
 const sysTeacher=await evaluate(`(async()=>{const q=s=>document.querySelector(s),qa=s=>[...document.querySelectorAll(s)],pause=ms=>new Promise(r=>setTimeout(r,ms)),until=async(f,ms=8000)=>{for(let i=0;i<ms/25&&!f();i++)await pause(25);return !!f()};const o={};
  const hiddenNav=s=>{const n=q(s);return n.classList.contains('hidden')&&n.getClientRects().length===0};
  o.role=userRole==='lehrkraft';o.nav=hiddenNav('[data-view=system]')&&hiddenNav('[data-view=maintenance]')&&qa('.nav').filter(n=>n.getClientRects().length).every(n=>!n.classList.contains('admin'));
  o.api=(await fetch('/api/system',{headers:{'X-CSRF-Token':csrf}})).status===403;
  switchView('system');o.back=await until(()=>currentView==='dashboard');await pause(300);
  o.clean=sysActive===false&&q('#system').classList.contains('hidden')&&q('#sys-grid').classList.contains('hidden')&&!qa('.nav.active').some(n=>n.dataset.view==='system');
  return o;})()`);
 must("Systemzustand (Lehrkraft)",{result:{exceptionDetails:sysTeacher.result?.exceptionDetails,result:{value:{teacherIn,...(sysTeacher.result?.result?.value||{})}}}});
 if(thrown.length)throw Error("Unbehandelte Ausnahmen: "+JSON.stringify(thrown));
 ws.close(); finished=true; console.log("Echter Browser-Test erfolgreich.");
} catch(e) { console.error("Browser-Test fehlgeschlagen: "+(e?.message||e)); await diagnose(String(e?.message||e)); process.exitCode=1; } finally { finished=true; clearTimeout(watchdog); await stopChrome(); }
