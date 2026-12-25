export const reasonNames:Record<string,string>={CUSTOMER_NOT_REACHABLE:'Unreachable',ADDRESS_ISSUE:'Address issue',FUTURE_DELIVERY_REQUESTED:'Future delivery',CUSTOMER_REFUSED:'Customer refused',COD_NOT_READY:'COD not ready'}
export const stateNames:Record<string,string>={NEW:'New',AWAITING_CUSTOMER:'Awaiting customer',COLLECTING_DETAILS:'Collecting details',AWAITING_CONFIRMATION:'Awaiting confirmation',EXECUTING_ACTION:'Verifying write',RESOLVED:'Resolved',RTO_CONFIRMED:'RTO confirmed',HUMAN_HANDOFF:'Human review',OPTED_OUT:'Opted out',CLOSED_POLITELY:'Closed',PENDING:'Pending',UNKNOWN:'Unknown',IN_FLIGHT:'In flight',SUCCEEDED:'Verified',FAILED:'Failed',REATTEMPT_SCHEDULED:'Re-attempt scheduled',NDR:'NDR',COD:'COD',PREPAID_PENDING:'Prepaid pending'}
export const actionNames:Record<string,string>={reattempt:'Re-attempt',address_update:'Address update',prepaid:'Prepaid conversion',rto:'Return to origin',opt_out:'Opt-out'}
export const label=(value:string|null|undefined)=>value?(stateNames[value]||actionNames[value]||value.toLowerCase().replaceAll('_',' ').replace(/^./,x=>x.toUpperCase())):'—'
export const dateTime=(date:string|null|undefined)=>date?new Intl.DateTimeFormat('en-IN',{day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit',timeZone:'Asia/Kolkata'}).format(new Date(date)):'—'
export const duration=(value:number|null)=>value===null?'—':value<60?Math.round(value)+'s':value<3600?Math.round(value/60)+'m':(value/3600).toFixed(1)+'h'
export const stateColor=(s:string)=>['RESOLVED','SUCCEEDED','REATTEMPT_SCHEDULED'].includes(s)?'success':['UNKNOWN','HUMAN_HANDOFF','AWAITING_CONFIRMATION','PENDING','IN_FLIGHT','EXECUTING_ACTION'].includes(s)?'warning':['FAILED','RTO_CONFIRMED','OPTED_OUT'].includes(s)?'negative':['AWAITING_CUSTOMER','COLLECTING_DETAILS'].includes(s)?'blue':'neutral'
export function mergeBySequence<T extends {sequence:number}>(older:T[],fresh:T[]):T[]{const map=new Map(older.map(m=>[m.sequence,m]));fresh.forEach(m=>map.set(m.sequence,m));return [...map.values()].sort((a,b)=>a.sequence-b.sequence)}
export function errorMessage(e:unknown){const code=e instanceof Error?e.message:'';return ({
 STALE_PROPOSAL:'This case changed. Refresh and review its current state.',
 CONVERSATION_TERMINAL:'This conversation is closed or opted out.',
 UNRESOLVED_OPERATION_EXISTS:'An operation still needs verification. Resume is blocked.',
 HUMAN_OWNERSHIP_REQUIRED:'Take over the conversation before sending a human reply.',
 COMMERCIAL_PROMISE_NOT_ALLOWED:'Refund or discount language is not permitted in this channel.',
 TMS_CREDENTIAL_MISSING:'Register a TMS key for this tenant first.',
 OPERATION_NOT_FOUND:'This operation is not available.',
 MESSAGE_ID_CONFLICT:'The message identifier was already used with different content.',
 } as Record<string,string>)[code]||'The request could not be completed. Refresh or retry.'}
