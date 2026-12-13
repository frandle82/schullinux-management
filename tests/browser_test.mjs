import {spawn} from "node:child_process";
const sleep=ms=>new Promise(r=>setTimeout(r,ms)), port=10000+(process.pid%20000);
const chrome=spawn("/usr/bin/chromium",["--headless=new","--no-sandbox","--disable-gpu","--unsafely-treat-insecure-origin-as-secure=http://127.0.0.1:3010","--remote-debugging-address=127.0.0.1",`--remote-debugging-port=${port}`,`--user-data-dir=/tmp/slmc-chromium-${process.pid}`,"about:blank"],{stdio:"ignore"});
try {
 let info; for(let i=0;i<30;i++){try{info=await (await fetch(`http://127.0.0.1:${port}/json/version`)).json();break}catch{await sleep(100)}}
 if(!info) throw Error("Chromium-CDP nicht verfügbar");
 const tab=await (await fetch(`http://127.0.0.1:${port}/json/new?http://127.0.0.1:3010/`,{method:"PUT"})).json();
 const ws=new WebSocket(tab.webSocketDebuggerUrl); await new Promise((ok,no)=>{ws.onopen=ok;ws.onerror=no}); let id=0; const pending=new Map(); ws.onmessage=e=>{const x=JSON.parse(e.data),p=pending.get(x.id);if(p){pending.delete(x.id);p(x)}};
 const evaluate=expression=>new Promise(resolve=>{const n=++id;pending.set(n,x=>resolve(x));ws.send(JSON.stringify({id:n,method:"Runtime.evaluate",params:{expression,awaitPromise:true,returnByValue:true}}))});
 const result=await evaluate(`(async()=>{const f=document.querySelector('#login-form');f.elements.username.value='admin';f.elements.password.value='SicheresTestpasswort!';f.requestSubmit();for(let i=0;i<40&&(document.querySelector('#dashboard-view').classList.contains('hidden')||!document.querySelector('.device-check'));i++)await new Promise(r=>setTimeout(r,100));document.querySelector('#select-all').click();document.querySelector('[data-view="files"]').click();return {dashboard:!document.querySelector('#dashboard-view').classList.contains('hidden'),selected:document.querySelectorAll('.device-check:checked').length,view:!document.querySelector('#files').classList.contains('hidden'),upload:!!document.querySelector('#upload-files'),collect:!!document.querySelector('#collect-files'),css:[...document.styleSheets].some(x=>x.href.endsWith('/static/style.css')),script:!!document.querySelector('script[src="/static/app.js"]'),logout:!!document.querySelector('#logout'),error:document.querySelector('#login-error').textContent};})()`);
 const value=result.result?.result?.value;if(!value?.dashboard||value.selected!==1||!value.view||!value.upload||!value.collect||!value.css||!value.script||!value.logout)throw Error("Browser-Prüfung fehlgeschlagen: "+JSON.stringify(value));
 ws.close(); console.log("Echter Browser-Test erfolgreich.");
} finally { chrome.kill("SIGTERM"); }
