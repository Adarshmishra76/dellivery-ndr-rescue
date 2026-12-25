import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import {cleanup,render,screen,fireEvent,waitFor} from '@testing-library/react'
import {BrandView,EvaluationView} from '../src/ops/QualityViews'
import type {BrandPolicy,EvalReport} from '../src/ops/types'
const auth={tenant:'pilot',key:'only-in-memory'}
const brand:BrandPolicy={brand:'Synthetic Brand',version:1,configured:true,tone:'polite',allowed_actions:['reattempt','address_update','prepaid','rto','opt_out'],languages:['en','hi','hinglish','ta'],enabled:true}
const report:EvalReport={schema_version:2,mode:'offline_actual_agent_mock_tms_no_gemini',clock:'2026-12-24',dataset_source:'provided_jsonl',dataset_sha256:null,total:2,passed:1,outcome_accuracy:.5,class_accuracy:1,macro_f1:1,verified_rescue_proxy:1,labels:['reattempt','opt_out'],confusion_matrix:{reattempt:{reattempt:1,opt_out:0},opt_out:{reattempt:0,opt_out:1}},per_label:{},by_language:{en:{total:2,passed:1}},by_action:{reattempt:{total:1,passed:1},opt_out:{total:1,passed:0}},safety:{stop_suppression:{checked:1,passed:0,failed:1},finite_classifier_features:{checked:0,passed:0,failed:0}},cost:{mode:'illustrative_configurable_estimate_not_actual_spend',currency:'INR',rates:{agent_message_inr:.1},units:{agent_messages:6,tms_requests:12},components_inr:{agent_message_inr:.6},total_inr:.6,correct_verified_rescues:1,cost_per_rescue_inr:.6,gemini_api_calls:0,gemini_inr:0},failures:[{case_index:2,language:'en',expected_action:'opt_out',actual_action:'opt_out',actual_state:'OPTED_OUT',behavior:'opt_out',effects:1}]}
const json=(body:unknown,status=200)=>new Response(JSON.stringify(body),{status,headers:{'content-type':'application/json'}})
let empty=false,conflict=false
beforeEach(()=>{empty=false;conflict=false;vi.stubGlobal('fetch',vi.fn(async (url:RequestInfo|URL,init?:RequestInit)=>{
 if(String(url).includes('evaluations'))return json({data:empty?[]:[{id:'r',created_at:'2026-12-24T04:00:00Z',report}]})
 if(String(url).includes('brands')){
  if(init?.method==='POST'){if(conflict)return json({detail:'STALE_BRAND_POLICY'},409);const body=JSON.parse(String(init.body));return json({...brand,...body,version:2,allowed_actions:[...new Set([...body.allowed_actions,'opt_out'])]})}
  return json({data:[brand]})
 }return json({},404)
}))})
afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.restoreAllMocks()})
describe('evaluation and policies',()=>{
 it('shows strict and classification metrics, actual matrix, safety failures and cost',async()=>{
  render(<EvaluationView auth={auth} onAuthError={()=>{}}/>)
  await screen.findByText('Strict outcome accuracy')
  expect(screen.getAllByText('50.0%').length).toBeGreaterThan(0)
  expect(screen.getByText('Confusion matrix')).toBeTruthy()
  expect(screen.getByText('Not exercised')).toBeTruthy()
  expect(screen.getByText('Failure review')).toBeTruthy()
  expect(screen.getAllByText('₹0.60').length).toBeGreaterThan(0)
  expect(screen.getByText(/Offline · Mock TMS · No Gemini/)).toBeTruthy()
 })
 it('shows truthful empty state with local replay command',async()=>{
  empty=true;render(<EvaluationView auth={auth} onAuthError={()=>{}}/>)
  expect(await screen.findByText('No evaluation report yet')).toBeTruthy()
  expect(screen.getByText(/--tenant pilot/)).toBeTruthy()
 })
 it('updates brand tone and actions with version guard, STOP immutable',async()=>{
  render(<BrandView auth={auth} onAuthError={()=>{}}/>)
  await screen.findByRole('heading',{name:'Synthetic Brand'})
  expect((screen.getByRole('checkbox',{name:/Opt-out/}) as HTMLInputElement).disabled).toBe(true)
  fireEvent.change(screen.getByLabelText('Reply tone'),{target:{value:'formal'}})
  fireEvent.click(screen.getByRole('checkbox',{name:'Prepaid'}))
  fireEvent.click(screen.getByRole('button',{name:'Save policy'}))
  expect(await screen.findByRole('status')).toBeTruthy()
  const req=vi.mocked(fetch).mock.calls.find(([url,x])=>String(url).includes('brands')&&x?.method==='POST')
  const body=JSON.parse(String(req![1]!.body))
  expect(body.expected_version).toBe(1);expect(body.tone).toBe('formal');expect(body.allowed_actions).not.toContain('prepaid')
 })
 it('requires at least one language and reports stale policy',async()=>{
  conflict=true;render(<BrandView auth={auth} onAuthError={()=>{}}/>);await screen.findByRole('heading',{name:'Synthetic Brand'})
  for(const lang of ['English','Hindi','Hinglish','Tamil'])fireEvent.click(screen.getByRole('checkbox',{name:lang}))
  expect((screen.getByRole('button',{name:'Save policy'}) as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(screen.getByRole('checkbox',{name:'English'}))
  fireEvent.click(screen.getByRole('button',{name:'Save policy'}))
  expect(await screen.findByText(/policy changed since/)).toBeTruthy()
 })
})
