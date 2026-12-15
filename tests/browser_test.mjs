import {spawn} from "node:child_process";
const sleep=ms=>new Promise(r=>setTimeout(r,ms)), port=10000+(process.pid%20000);
const chrome=spawn(process.env.CHROMIUM_BIN||"/usr/bin/chromium",["--headless=new","--no-sandbox","--disable-gpu","--unsafely-treat-insecure-origin-as-secure=http://127.0.0.1:3010","--remote-debugging-address=127.0.0.1",`--remote-debugging-port=${port}`,`--user-data-dir=/tmp/slmc-chromium-${process.pid}`,"about:blank"],{stdio:"ignore"});
try {
 let info; for(let i=0;i<30;i++){try{info=await (await fetch(`http://127.0.0.1:${port}/json/version`)).json();break}catch{await sleep(100)}}
 if(!info) throw Error("Chromium-CDP nicht verfügbar");
 const tab=await (await fetch(`http://127.0.0.1:${port}/json/new?http://127.0.0.1:3010/`,{method:"PUT"})).json();
 const ws=new WebSocket(tab.webSocketDebuggerUrl); await new Promise((ok,no)=>{ws.onopen=ok;ws.onerror=no}); let id=0; const pending=new Map(); ws.onmessage=e=>{const x=JSON.parse(e.data),p=pending.get(x.id);if(p){pending.delete(x.id);p(x)}};
 const evaluate=expression=>new Promise(resolve=>{const n=++id;pending.set(n,x=>resolve(x));ws.send(JSON.stringify({id:n,method:"Runtime.evaluate",params:{expression,awaitPromise:true,returnByValue:true}}))});
 const result=await evaluate(`(async()=>{const f=document.querySelector('#login-form');f.elements.username.value='admin';f.elements.password.value='SicheresTestpasswort!';f.requestSubmit();for(let i=0;i<40&&(document.querySelector('#dashboard-view').classList.contains('hidden')||!document.querySelector('.device-check'));i++)await new Promise(r=>setTimeout(r,100));document.querySelector('#select-all').click();document.querySelector('[data-view="files"]').click();return {dashboard:!document.querySelector('#dashboard-view').classList.contains('hidden'),selected:document.querySelectorAll('.device-check:checked').length,view:!document.querySelector('#files').classList.contains('hidden'),upload:!!document.querySelector('#upload-files'),collect:!!document.querySelector('#collect-files'),css:[...document.styleSheets].some(x=>x.href.endsWith('/static/style.css')),script:!!document.querySelector('script[src="/static/app.js"]'),logout:!!document.querySelector('#logout'),error:document.querySelector('#login-error').textContent};})()`);
 const value=result.result?.result?.value;if(!value?.dashboard||value.selected!==1||!value.view||!value.upload||!value.collect||!value.css||!value.script||!value.logout)throw Error("Browser-Prüfung fehlgeschlagen: "+JSON.stringify(value));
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
 const mobile=await evaluate(`(async()=>{const bad=[];for(const v of ['dashboard','files','exam','devices','rooms','maintenance','users','audit']){document.querySelector('[data-view='+v+']').click();await new Promise(r=>setTimeout(r,250));if(document.documentElement.scrollWidth>window.innerWidth+1)bad.push(v+':'+document.documentElement.scrollWidth);}return bad;})()`);
 if(mobile.result?.result?.value?.length!==0)throw Error("Horizontaler Überlauf bei 390 px: "+JSON.stringify(mobile.result?.result?.value??mobile));
 const notices=await evaluate(`(async()=>{const out={};for(const [v,id] of [['files','#transfer-config'],['maintenance','#maint-config']]){document.querySelector('[data-view='+v+']').click();await new Promise(r=>setTimeout(r,400));const n=document.querySelector(id);out[v]=n.classList.contains('hidden')?'':n.textContent;}return out;})()`);
 const nv=notices.result?.result?.value||{};
 if(!/Dateiübertragung ist auf dem Server nicht eingerichtet/.test(nv.files||"")||!/Wartung ist auf dem Server nicht eingerichtet/.test(nv.maintenance||""))throw Error("Verbindungshinweise fehlen: "+JSON.stringify(nv));
 const reboot=await evaluate(`[runCell({status:'running',started_at:100,result:{phase:'reboot',since:100}}).textContent,runCell({status:'running',started_at:100,result:{}}).textContent,lastActionText({runs:{reboot:{status:'ok',started_at:100,finished_at:130,result:{ok:true,seconds:42}}}}).textContent]`);
 const rv=reboot.result?.result?.value||[];
 if(!/^Neustart läuft, Client offline seit .+…$/.test(rv[0]||"")||!/^läuft seit/.test(rv[1]||"")||!/Neustart erfolgreich.*wieder erreichbar nach 42 s/.test(rv[2]||""))throw Error("Neustart-Zustand falsch: "+JSON.stringify(rv));
 ws.close(); console.log("Echter Browser-Test erfolgreich.");
} finally { chrome.kill("SIGTERM"); }
