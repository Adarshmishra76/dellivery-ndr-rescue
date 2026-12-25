import type { Snapshot, Turn, Message } from './types'
export class ApiError extends Error { constructor(public status:number,public code:string){super(code)} }
const base=(import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/,'')
async function request<T>(token:string,path:string,init:RequestInit={}):Promise<T>{
  const res=await fetch(base+path,{...init,cache:'no-store',referrerPolicy:'no-referrer',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json',...init.headers}})
  if(!res.ok) {let code='CONNECTION_FAILED';try{code=(await res.json()).detail||code}catch{/* no server body */}throw new ApiError(res.status,code)}
  return res.json() as Promise<T>
}
export const getChat=(token:string,after:number,signal?:AbortSignal)=>request<Snapshot>(token,`/api/customer/chat?after=${after}&limit=100`,{signal})
export const postMessage=(token:string,turn:Turn)=>request<{accepted:boolean}>(token,'/api/customer/messages',{method:'POST',body:JSON.stringify(turn)})
export function mergeMessages(previous:Message[],next:Message[]):Message[]{
  const all=new Map(previous.map(m=>[m.sequence,m]));next.forEach(m=>all.set(m.sequence,m));return [...all.values()].sort((a,b)=>a.sequence-b.sequence)
}
export function isAccessToken(value:string){return /^[A-Za-z0-9_-]{43}$/.test(value)}
export function readToken(){try{const fragment=new URLSearchParams(window.location.hash.slice(1));const value=fragment.get('access');if(value){history.replaceState(null,'',location.pathname+location.search);if(isAccessToken(value))return value;}const saved=sessionStorage.getItem('ndr-chat-access');return saved&&isAccessToken(saved)?saved:''}catch{return ''}}
export function rememberToken(token:string){try{if(token)sessionStorage.setItem('ndr-chat-access',token);else sessionStorage.removeItem('ndr-chat-access')}catch{/* memory-only */}}
export const checkPincode=(token:string,pincode:string)=>request<{status:'serviceable'|'not_serviceable'|'invalid_format'|'unavailable';advisory:boolean}>(token,'/api/customer/pincode',{method:'POST',body:JSON.stringify({pincode})})
export const respondVoice=(token:string,id:string,action:'continue_chat'|'human'|'stop',expected_version:number)=>request<{accepted:boolean;outcome:string}>(token,'/api/customer/voice/'+id+'/respond',{method:'POST',body:JSON.stringify({action,expected_version})})
