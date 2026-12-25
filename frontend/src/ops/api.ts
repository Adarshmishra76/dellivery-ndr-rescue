import { ApiError } from '../api'
import type { OpsAuth,Case,CaseDetail,Page,Metrics,Filters,Operation,History,Timeline } from './types'
import type { Message } from '../types'
const base=(import.meta.env.VITE_API_BASE_URL||'').replace(/\/$/,'')
async function request<T>(auth:OpsAuth,path:string,signal?:AbortSignal,body?:unknown):Promise<T>{
 const r=await fetch(base+'/api/ops'+path,{signal,method:body===undefined?'GET':'POST',cache:'no-store',referrerPolicy:'no-referrer',headers:{'X-Ops-Key':auth.key,'X-Tenant':auth.tenant,'Content-Type':'application/json'},...(body===undefined?{}:{body:JSON.stringify(body)})})
 if(!r.ok){let detail='REQUEST_FAILED';try{detail=(await r.json()).detail||detail}catch{/* do not log provider body */}throw new ApiError(r.status,detail)}
 return r.json() as Promise<T>
}
const params=(obj:Record<string,string|number>)=>new URLSearchParams(Object.entries(obj).filter(([,v])=>v!=='').map(([k,v])=>[k,String(v)])).toString()
export const emptyFilters:Filters={q:'',reason:'',state:'',owner:'',shipment_status:'',source_status:'',operation_state:''}
export const getMetrics=(auth:OpsAuth,days:string,signal?:AbortSignal)=>request<Metrics>(auth,'/metrics?'+params({days}),signal)
export const getCases=(auth:OpsAuth,filters:Filters,page:number,signal?:AbortSignal)=>request<Page<Case>>(auth,'/worklist?'+params({...filters,page,per_page:20}),signal)
export const getDetail=(auth:OpsAuth,id:string,signal?:AbortSignal)=>request<CaseDetail>(auth,'/worklist/'+id,signal)
export const getHistory=<T extends Message|Timeline>(auth:OpsAuth,id:string,kind:'messages'|'timeline',before:number)=>request<History<T>>(auth,'/worklist/'+id+'/history?'+params({kind,before}))
export const changeOwner=(auth:OpsAuth,id:string,action:'takeover'|'resume',version:number)=>request<{owner:string;state:string;version:number}>(auth,'/worklist/'+id+'/'+action,undefined,{expected_version:version})
export const humanSend=(auth:OpsAuth,id:string,text:string,version:number,mid:string)=>request<{accepted:boolean;duplicate:boolean}>(auth,'/worklist/'+id+'/messages',undefined,{text,expected_version:version,client_message_id:mid})
export const syncCase=(auth:OpsAuth,id:string)=>request<unknown>(auth,'/worklist/'+id+'/sync',undefined,{})
export const issueAccess=(auth:OpsAuth,id:string)=>request<{access_token:string;expires_at:string}>(auth,'/conversations/'+id+'/customer-access',undefined,{})
export const revokeAccess=(auth:OpsAuth,id:string)=>request<{revoked:boolean}>(auth,'/conversations/'+id+'/customer-access/revoke',undefined,{})
export const getOperations=(auth:OpsAuth,state:string,page:number,signal?:AbortSignal)=>request<Page<Operation>>(auth,'/operations?'+params({state,page,per_page:20}),signal)
export const reconcileOperation=(auth:OpsAuth,id:string)=>request<Operation>(auth,'/operations/'+id+'/reconcile',undefined,{})

export const getBrands=(auth:OpsAuth,signal?:AbortSignal)=>request<{data:import('./types').BrandPolicy[]}>(auth,'/brands',signal)
export const saveBrand=(auth:OpsAuth,p:import('./types').BrandPolicy)=>request<import('./types').BrandPolicy>(auth,'/brands',undefined,{brand:p.brand,expected_version:p.version,tone:p.tone,allowed_actions:p.allowed_actions,languages:p.languages,enabled:p.enabled})
export const getEvaluations=(auth:OpsAuth,signal?:AbortSignal)=>request<{data:import('./types').EvalRun[]}>(auth,'/evaluations',signal)
export const getVoice=(auth:OpsAuth,status:string,signal?:AbortSignal)=>request<{mode:string;enabled:boolean;data:import('./types').VoiceRow[]}>(auth,'/voice?'+params({status,limit:100}),signal)

export type KnowledgeArticle={id:string;slug?:string;topic:string;language:string;title:string;body:string;source:string;brand:string;version:number;customer_safe?:boolean}
export type KnowledgeEdit={slug:string;topic:string;language:string;title:string;body:string;source:string;brand:string;expected_version:number}
export const listKnowledge=(auth:OpsAuth,brand:string,signal?:AbortSignal)=>request<{built_in:KnowledgeArticle[];data:KnowledgeArticle[]}>(auth,'/knowledge?'+params({brand}),signal)
export const searchKnowledge=(auth:OpsAuth,query:string,brand:string,language:string,signal?:AbortSignal)=>request<{data:{article:KnowledgeArticle;score:number}[];cache_hit:boolean;method:string}>(auth,'/knowledge/search',signal,{query,brand,language,limit:5})
export const saveKnowledge=(auth:OpsAuth,body:KnowledgeEdit)=>request<KnowledgeArticle>(auth,'/knowledge',undefined,body)
