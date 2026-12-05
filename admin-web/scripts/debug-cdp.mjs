const CDP='http://127.0.0.1:9222'
const sleep=(ms)=>new Promise(r=>setTimeout(r,ms))
const res=await fetch(`${CDP}/json/new?${encodeURIComponent('about:blank')}`,{method:'PUT'})
const target=await res.json()
const ws=new WebSocket(target.webSocketDebuggerUrl)
await new Promise((resolve,reject)=>{ws.addEventListener('open',resolve,{once:true});ws.addEventListener('error',reject,{once:true})})
let id=0; const pending=new Map()
ws.addEventListener('message',(ev)=>{const m=JSON.parse(ev.data); if(m.id&&pending.has(m.id)){const p=pending.get(m.id);pending.delete(m.id);m.error?p.reject(new Error(JSON.stringify(m.error))):p.resolve(m.result)}})
const send=(method,params={})=>new Promise((resolve,reject)=>{const i=++id;pending.set(i,{resolve,reject});ws.send(JSON.stringify({id:i,method,params}))})
const evaluate=async(expr)=>{const r=await send('Runtime.evaluate',{expression:expr,returnByValue:true,awaitPromise:true}); return r.result?r.result.value:r}
await send('Runtime.enable'); await send('Page.enable'); await send('Log.enable')
const logs=[]
ws.addEventListener('message',(ev)=>{const m=JSON.parse(ev.data); if(m.method==='Runtime.exceptionThrown'||m.method==='Log.entryAdded'||m.method==='Runtime.consoleAPICalled') logs.push(m)})
await send('Page.navigate',{url:'http://127.0.0.1:4173/login'})
await sleep(5000)
const info=await evaluate(`(() => ({
  href: location.href, title: document.title, ready: document.readyState,
  bodyLen: document.body ? document.body.innerHTML.length : -1,
  textLen: document.body ? document.body.innerText.length : -1,
  htmlHead: document.documentElement ? document.documentElement.outerHTML.slice(0,600) : '',
  resources: performance.getEntriesByType('resource').map(r=>r.name).slice(-8),
  app: !!document.querySelector('#app'),
  appChildren: document.querySelector('#app') ? document.querySelector('#app').children.length : -1,
}))()`)
console.log(JSON.stringify(info,null,2))
console.log('LOGS:', logs.slice(-10).map(l=>({m:l.method, p: JSON.stringify(l.params).slice(0,300)})))
ws.close()
