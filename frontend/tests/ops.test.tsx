import { beforeEach,afterEach,describe,it,vi,expect } from 'vitest'
import { cleanup,configure,fireEvent,render,screen,waitFor,within } from '@testing-library/react'
import OpsApp from '../src/ops/OpsApp'
import type { Case,CaseDetail,Metrics } from '../src/ops/types'
import { duration,mergeBySequence } from '../src/ops/format'
configure({asyncUtilTimeout:5000})
const key='private-ops-key-test'
const c:Case={id:'case1',awb:'DEMO-1001',brand:'Test Brand',city:'Lucknow',reason:'CUSTOMER_NOT_REACHABLE',shipment_status:'NDR',payment_mode:'COD',attempt_no:1,attempted_at:'2026-12-24T03:00:00Z',source_status:'open',state:'AWAITING_CONFIRMATION',owner:'AGENT',language:'en',contacted_at:'2026-12-24T03:30:00Z',resolved_at:null,outcome:null,version:3,last_behavior:null,opted_out:false,next_attempt_date:null,next_attempt_slot:null,operation_state:null}
const m:Metrics={period:'all',cases:1,contacted:1,resolved:0,rescued:0,rto_confirmed:0,rescue_percent:0,avg_resolution_seconds:null,human_handoff:0,active_operations:0,unknown_operations:0,by_reason:{CUSTOMER_NOT_REACHABLE:1},by_state:{AWAITING_CONFIRMATION:1},generated_at:'2026-12-24T04:00:00Z'}
const d:CaseDetail={case:c,messages:{data:[{id:'m1',sequence:1,actor:'AGENT',text:'Confirm re-attempt?',created_at:'2026-12-24T03:00:00Z'}],has_older:false,before:1},timeline:{data:[{id:'t1',sequence:1,actor:'SYSTEM',event_type:'NDR_RECEIVED',detail_code:null,created_at:'2026-12-24T03:00:00Z',remote_at:null}],has_older:false,before:1},operations:[],active_operation:false,reconciliation_enabled:false}
const json=(body:unknown,status=200)=>new Response(JSON.stringify(body),{status,headers:{'content-type':'application/json'}})
let current:CaseDetail
function mockFetch(url:RequestInfo|URL,init?:RequestInit){
 const u=String(url)
 if(u.includes('/metrics'))return Promise.resolve(json(m))
 if(u.includes('/takeover')){current={...current,case:{...current.case,version:4,owner:'HUMAN',state:'HUMAN_HANDOFF'}};return Promise.resolve(json({owner:'HUMAN',state:'HUMAN_HANDOFF',version:4}))}
 if(u.includes('/messages')&&init?.method==='POST')return Promise.resolve(json({accepted:true,duplicate:false}))
 if(u.includes('/worklist/case1'))return Promise.resolve(json(current))
 if(u.includes('/worklist?'))return Promise.resolve(json({data:[current.case],page:1,per_page:20,total:1,next_page:null}))
 if(u.includes('/operations'))return Promise.resolve(json({data:[],page:1,per_page:20,total:0,next_page:null,reconciliation_enabled:false}))
 return Promise.resolve(json({},404))
}
async function login(){render(<OpsApp/>);fireEvent.change(screen.getByLabelText('Ops access key'),{target:{value:key}});fireEvent.click(screen.getByRole('button',{name:'Open console'}));await screen.findByText('DEMO-1001')}
beforeEach(()=>{current=structuredClone(d);vi.stubGlobal('fetch',vi.fn(mockFetch));vi.spyOn(crypto,'randomUUID').mockReturnValue('11111111-1111-4111-8111-111111111111')})
afterEach(()=>{cleanup();vi.restoreAllMocks();vi.unstubAllGlobals()})
describe('operator workbench',()=>{
 it('validates key then renders real metrics and queue without persistent ops keys',async()=>{
  await login();expect(screen.getByText('Contacted cases')).toBeTruthy();expect(screen.getAllByText('Unreachable',{exact:true})[0]).toBeTruthy()
  const req=vi.mocked(fetch).mock.calls[0][1]
  expect((req!.headers as Record<string,string>)['X-Ops-Key']).toBe(key)
  expect(sessionStorage.getItem(key)).toBeNull()
 })
 it('sends selected reason, owner and search to server',async()=>{
  await login();fireEvent.change(screen.getByLabelText('All reasons'),{target:{value:'ADDRESS_ISSUE'}})
  fireEvent.change(screen.getByLabelText('All owners'),{target:{value:'HUMAN'}})
  fireEvent.change(screen.getByLabelText('Search shipments'),{target:{value:'Lucknow'}})
  await waitFor(()=>expect(vi.mocked(fetch).mock.calls.some(([url])=>String(url).includes('reason=ADDRESS_ISSUE')&&String(url).includes('owner=HUMAN')&&String(url).includes('q=Lucknow'))).toBe(true))
 })
 it('requires explicit takeover, then permits versioned human reply',async()=>{
  await login();fireEvent.click(screen.getByRole('button',{name:'DEMO-1001'}));const take=await screen.findByRole('button',{name:'Take over'});fireEvent.click(take);fireEvent.click(within(screen.getByRole('dialog',{name:'Confirm action'})).getByRole('button',{name:'Confirm'}))
  await screen.findByRole('button',{name:'Resume agent'})
  fireEvent.change(screen.getByLabelText('Reply as operator'),{target:{value:'Checking delivery'}})
  fireEvent.click(screen.getByRole('button',{name:'Send human reply'}))
  await waitFor(()=>{const row=vi.mocked(fetch).mock.calls.find(([url,req])=>String(url).includes('/messages')&&req?.method==='POST');expect(row).toBeTruthy();expect(JSON.parse(String(row![1]!.body))).toEqual({text:'Checking delivery',expected_version:4,client_message_id:'11111111-1111-4111-8111-111111111111'})})
 })
 it('does not allow agent resume while a write is unresolved',async()=>{
  current={...current,active_operation:true,case:{...current.case,owner:'HUMAN',state:'HUMAN_HANDOFF'}}
  await login();fireEvent.click(screen.getByRole('button',{name:'DEMO-1001'}))
  expect((await screen.findByRole('button',{name:'Resume agent'}) as HTMLButtonElement).disabled).toBe(true)
  expect(screen.getByText(/already|existing TMS operation/i)).toBeTruthy()
 })
 it('renders ledger view, filters and avoids unsafe manual retry by default',async()=>{
  await login();fireEvent.click(screen.getByRole('button',{name:'TMS operations'}))
  expect(await screen.findByText('Operation ledger')).toBeTruthy()
  expect(screen.getByText(/Manual reconciliation is disabled/)).toBeTruthy()
  fireEvent.change(screen.getByLabelText('All operation states'),{target:{value:'UNKNOWN'}})
  await waitFor(()=>expect(vi.mocked(fetch).mock.calls.some(([u])=>String(u).includes('/operations?state=UNKNOWN'))).toBe(true))
 })
 it('formats null metrics honestly and merges sequence',()=>{
  expect(duration(null)).toBe('—');expect(duration(180)).toBe('3m')
  expect(mergeBySequence([{sequence:2}],[{sequence:1},{sequence:2}]).map(x=>x.sequence)).toEqual([1,2])
 })
})
