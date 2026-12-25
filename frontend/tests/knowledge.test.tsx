import {afterEach,expect,it,vi} from 'vitest'
import {cleanup,fireEvent,render,screen} from '@testing-library/react'
import {KnowledgeView} from '../src/ops/KnowledgeView'
const article={id:'policy:pincode:en',topic:'pincode',language:'en',title:'Pincode validation',body:'Check TMS before confirmation.',source:'TMS sandbox contract',brand:'',version:1,customer_safe:true}
const json=(body:unknown)=>new Response(JSON.stringify(body),{status:200,headers:{'content-type':'application/json'}})
afterEach(()=>{cleanup();vi.unstubAllGlobals()})
it('searches authorized tenant and renders citations, not executable actions',async()=>{
 const mock=vi.fn((url:RequestInfo|URL,init?:RequestInit)=>{
 const u=String(url)
 if(u.includes('/brands'))return Promise.resolve(json({data:[{brand:'Demo Brand'}]}))
 if(u.endsWith('/search'))return Promise.resolve(json({data:[{article,score:.81}],cache_hit:true}))
 return Promise.resolve(json({built_in:[article],data:[]}))
 })
 vi.stubGlobal('fetch',mock)
 render(<KnowledgeView auth={{tenant:'demo',key:'mock-key'}} onAuthError={()=>{}}/>)
 await screen.findByText('Pincode validation',{}, {timeout:5000})
 fireEvent.change(screen.getByLabelText('Brand'),{target:{value:'Demo Brand'}})
 fireEvent.change(screen.getByLabelText('Search policy'),{target:{value:'pincode serviceability'}})
 fireEvent.click(screen.getByRole('button',{name:'Search'}))
 expect(await screen.findByText(/1 matches · cached/,{}, {timeout:5000})).toBeTruthy()
 const request=mock.mock.calls.find(([u])=>String(u).endsWith('/search'))?.[1]
 expect(JSON.parse(String(request?.body))).toMatchObject({query:'pincode serviceability',brand:'Demo Brand',language:'en'})
 expect((request?.headers as Record<string,string>)['X-Tenant']).toBe('demo')
 expect(screen.getAllByText(/TMS sandbox contract/).length).toBeGreaterThan(0)
})
