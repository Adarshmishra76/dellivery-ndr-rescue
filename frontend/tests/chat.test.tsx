import { afterEach, beforeEach, describe, expect,it,vi } from 'vitest'
import { cleanup,fireEvent,render,screen,waitFor } from '@testing-library/react'
import App from '../src/App'
import { mergeMessages,isAccessToken,getChat,postMessage,readToken } from '../src/api'
import type { Snapshot, Message } from '../src/types'
const token='a'.repeat(43)
const msg:Message={id:'msg-1',actor:'AGENT',sequence:1,text:'May we deliver again?',created_at:'2026-12-24T04:00:00Z'}
const sample:Snapshot={conversation_id:'example',state:'AWAITING_CUSTOMER',owner:'AGENT',language:'en',version:0,outcome:null,shipment:{awb:'DEMO-1001',brand:'Example Store',city:'Lucknow',status:'NDR',payment_mode:'COD',reason:'CUSTOMER_NOT_REACHABLE',next_attempt_date:null,next_attempt_slot:null,opted_out:false},proposal:null,expires_at:'2026-12-27T04:00:00Z',messages:[msg],next_after:1,has_more:false}
const json=(body:unknown,status=200)=>new Response(JSON.stringify(body),{status,headers:{'content-type':'application/json'}})
beforeEach(()=>{sessionStorage.clear();location.hash='';vi.stubGlobal('fetch',vi.fn());vi.spyOn(crypto,'randomUUID').mockReturnValue('11111111-1111-4111-8111-111111111111')})
afterEach(()=>{cleanup();vi.restoreAllMocks();vi.unstubAllGlobals()})
describe('customer chat',()=>{
 it('requires an unguessable access code and opens actual history',async()=>{
  vi.mocked(fetch).mockResolvedValue(json(sample))
  render(<App/>);const button=screen.getByRole('button',{name:/open conversation/i}) as HTMLButtonElement
  expect(button.disabled).toBe(true)
  fireEvent.change(screen.getByLabelText('Access code'),{target:{value:token}})
  expect(button.disabled).toBe(false);fireEvent.click(button)
  expect(await screen.findByText('May we deliver again?')).toBeTruthy()
  expect(screen.getByText('DEMO-1001')).toBeTruthy()
  expect(vi.mocked(fetch).mock.calls[0][0]).toContain('/api/customer/chat')
  expect((vi.mocked(fetch).mock.calls[0][1]!.headers as Record<string,string>).Authorization).toBe('Bearer '+token)
 })
 it('versioned proposal sends explicit confirmation and keeps secret out of URL',async()=>{
  const proposal={...sample,state:'AWAITING_CONFIRMATION',version:3,proposal:{action:'reattempt',fields:{date:'2026-12-25',slot:'evening'},version:3}} as Snapshot
  vi.mocked(fetch).mockImplementation(async(_url,init)=>init?.method==='POST'?json({accepted:true}):json(proposal))
  sessionStorage.setItem('ndr-chat-access',token)
  render(<App/>);const button=await screen.findByRole('button',{name:'Confirm'});fireEvent.click(button)
  await waitFor(()=>expect(vi.mocked(fetch).mock.calls.some(([_,req])=>req?.method==='POST')).toBe(true))
  const [url,req]=vi.mocked(fetch).mock.calls.find(([_,r])=>r?.method==='POST')!
  expect(url).toBe('/api/customer/messages')
  expect(JSON.parse(String(req?.body))).toEqual({text:'Yes, correct',expected_version:3,client_message_id:'11111111-1111-4111-8111-111111111111'})
 })
 it('clears invalid access',async()=>{
  vi.mocked(fetch).mockResolvedValue(json({detail:'invalid'},401))
  sessionStorage.setItem('ndr-chat-access',token)
  render(<App/>)
  expect(await screen.findByText(/expired or been revoked/)).toBeTruthy()
  expect(sessionStorage.getItem('ndr-chat-access')).toBeNull()
 })
 it('does not show a composer after STOP',async()=>{
  vi.mocked(fetch).mockResolvedValue(json({...sample,state:'OPTED_OUT',shipment:{...sample.shipment,opted_out:true}}))
  sessionStorage.setItem('ndr-chat-access',token);render(<App/>)
  expect((await screen.findByRole('textbox') as HTMLTextAreaElement).disabled).toBe(true)
  expect(screen.getByRole('button',{name:'Stop messages'})).toHaveProperty('disabled',true)
 })
 it('deduplicates and sorts polled messages',()=>{
  const second={...msg,id:'2',sequence:2}
  expect(mergeMessages([second],[msg,second]).map(m=>m.sequence)).toEqual([1,2])
 })
 it('accepts only well-formed access codes and removes fragment',()=>{
  expect(isAccessToken('awb')).toBe(false);expect(isAccessToken(token)).toBe(true)
  location.hash='access='+token
  expect(readToken()).toBe(token);expect(location.hash).toBe('')
 })
})
describe('Phase 8 bonus features',()=>{
 it('shows a virtual English call, no microphone, and sends a versioned choice',async()=>{
  const voice={id:'call-1',language:'en',status:'RINGING',expires_at:sample.expires_at,prompt:'Simulated support call. No changes are made.',choices:{continue_chat:'Continue chat',human:'Speak to an operator',stop:'Stop messages'},expected_version:4,mode:'virtual_sandbox'} as const
  vi.mocked(fetch).mockImplementation(async(_url,init)=>init?.method==='POST'?json({accepted:true,outcome:'continue_chat'}):json({...sample,version:4,voice_attempt:voice}))
  sessionStorage.setItem('ndr-chat-access',token);render(<App/>)
  const button=await screen.findByRole('button',{name:'Continue chat'})
  expect(screen.getByText(/no phone call or microphone/i)).toBeTruthy()
  expect(document.querySelector('audio')?.getAttribute('src')).toBe('/voice/demo-en.mp3')
  fireEvent.click(button)
  await waitFor(()=>expect(vi.mocked(fetch).mock.calls.some(([url])=>String(url).includes('/voice/call-1/respond'))).toBe(true))
  const sent=vi.mocked(fetch).mock.calls.find(([url])=>String(url).includes('/voice/call-1/respond'))!
  expect(JSON.parse(String(sent[1]?.body))).toEqual({action:'continue_chat',expected_version:4})
 })
 it('uses a Hindi text invitation without English demo audio',async()=>{
  vi.mocked(fetch).mockResolvedValue(json({...sample,language:'hi',voice_attempt:{id:'call-2',language:'hi',status:'RINGING',expires_at:sample.expires_at,prompt:'नमस्ते। यह डेमो कॉल है।',choices:{continue_chat:'चैट जारी रखें',human:'ऑपरेटर की मदद लें',stop:'संदेश बंद करें'},expected_version:0,mode:'virtual_sandbox'}}))
  sessionStorage.setItem('ndr-chat-access',token);render(<App/>)
  expect(await screen.findByText('नमस्ते। यह डेमो कॉल है।')).toBeTruthy()
  expect(document.querySelector('audio')).toBeNull()
  expect(screen.getByText('आपके उत्तर की प्रतीक्षा')).toBeTruthy()
 })
 it('checks native-script PIN before sending an address proposal',async()=>{
  vi.mocked(fetch).mockImplementation(async(url,init)=>String(url).includes('/pincode')?json({status:'not_serviceable',advisory:true}):init?.method==='POST'?json({accepted:true}):json({...sample,language:'ta'}))
  sessionStorage.setItem('ndr-chat-access',token);render(<App/>)
  fireEvent.click(await screen.findByRole('button',{name:'முகவரியை மாற்று'}))
  fireEvent.change(screen.getByLabelText('முழு முகவரி'),{target:{value:'12 தெரு'}})
  fireEvent.change(screen.getByLabelText('அருகிலுள்ள அடையாளம்'),{target:{value:'பள்ளி'}})
  fireEvent.change(screen.getByLabelText('பின்கோடு'),{target:{value:'௬௦௦௦௦௧'}})
  fireEvent.click(screen.getByRole('button',{name:'கோரிக்கை அனுப்பு'}))
  expect((await screen.findByRole('alert')).textContent).toContain('இந்த பின்கோடில் சேவை இல்லை')
  const req=vi.mocked(fetch).mock.calls.find(([url])=>String(url).includes('/pincode'))!
  expect(JSON.parse(String(req[1]?.body))).toEqual({pincode:'600001'})
  expect(vi.mocked(fetch).mock.calls.some(([url])=>String(url).includes('/customer/messages'))).toBe(false)
 })
})
