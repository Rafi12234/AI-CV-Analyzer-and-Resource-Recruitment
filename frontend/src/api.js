export async function api(path, options={}){
  const isForm=options.body instanceof FormData
  const headers={...(isForm?{}:options.body?{'Content-Type':'application/json'}:{}),...options.headers}
  const r=await fetch('/api'+path,{credentials:'same-origin',...options,headers,body:options.body&&!isForm?JSON.stringify(options.body):options.body})
  if(!r.ok){
    const data=await r.json().catch(()=>({detail:'Request failed'}))
    const detail=data.detail
    const message=typeof detail==='string'?detail:detail?.message|| (Array.isArray(detail)?detail.map(x=>x.msg).join('; '):'Request failed')
    const e=new Error(message); e.status=r.status;e.detail=detail;throw e
  }
  return r.json()
}
export const display=(v)=>v===null||v===undefined||v===''?'—':Array.isArray(v)?v.map(x=>typeof x==='object'?JSON.stringify(x):String(x)).join(', '):typeof v==='object'?JSON.stringify(v):String(v)
export const pretty=(v)=>String(v||'').replaceAll('_',' ').replace(/^./,s=>s.toUpperCase())
export const when=(s)=>s?new Date(s.endsWith('Z')?s:s+'Z').toLocaleString():'—'
