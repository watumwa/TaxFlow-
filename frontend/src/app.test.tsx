// @vitest-environment jsdom
import React from 'react'
import {afterEach,beforeEach,describe,it,expect,vi} from 'vitest'
import {render,screen,fireEvent,waitFor,cleanup} from '@testing-library/react'
import {App} from './main'
import {api,type Reports,type Operations,type Item} from './api'
vi.mock('./api',()=>({api:vi.fn()}))
const mock=vi.mocked(api)
const report:Reports={sales:0,cogs:0,gross_profit:0,expenses:0,profit:0,output_vat:0,input_vat:0,vat_net:0,vat_balance:0,vat_payments:0,missing_fdn:0,stock:0,wastage:0,assets:{Cash:0},liabilities:{Payables:0},equity:{Capital:0},total_assets:0,total_liabilities_equity:0,balanced:true,tax_rows:[],trial_balance:[],general_ledger:[],cash_flow:{'Closing cash':0}}
const ops:Operations={parties:[],quotes:[],deliveries:[],locks:[],shifts:[],reconciliations:[]}
const item:Item={id:1,sku:'CEM',name:'Cement',unit:'Bag',pack:'Pallet',factor:'50',price:'41300',category:'standard',reorder:'1',qty:'100',wac:30000,stock_value:3000000,low_stock:false}
function setup(initialAuth=true){
 mock.mockImplementation(async(path:string,body?:unknown)=>{
  if(path==='session')return {authenticated:initialAuth,username:initialAuth?'Owner':''} as never
  if(path==='login')return {authenticated:true,username:'Owner'} as never
  if(path==='logout')return {authenticated:false} as never
  if(path==='items')return [item] as never
  if(path.startsWith('reports?'))return report as never
  if(path==='documents')return [] as never
  if(path==='operations')return ops as never
  if(path==='transactions')return {id:5} as never
  throw Error('Unexpected API '+path+JSON.stringify(body))
 })
}
beforeEach(()=>{location.hash='#dashboard';mock.mockReset();Object.defineProperty(HTMLDialogElement.prototype,'showModal',{configurable:true,value:function(this:HTMLDialogElement){this.open=true}});Object.defineProperty(HTMLDialogElement.prototype,'close',{configurable:true,value:function(this:HTMLDialogElement){this.open=false}})})
afterEach(()=>cleanup())
describe('React workspace',()=>{
 it('signs in and loads the dashboard',async()=>{
  setup(false);render(<App/>);await screen.findByRole('heading',{name:'Sign in'})
  fireEvent.change(screen.getByLabelText('Username'),{target:{value:'Owner'}});fireEvent.change(screen.getByLabelText('Password'),{target:{value:'test-password'}})
  fireEvent.click(screen.getByRole('button',{name:'Sign in'}));await screen.findByText('Net sales revenue')
  expect(mock).toHaveBeenCalledWith('login',{username:'Owner',password:'test-password'})
 })
 it('renders all navigation screens and report tabs',async()=>{
  setup();render(<App/>);await screen.findByText('Net sales revenue')
  for(const name of ['Inventory & Items','Sales & POS','Purchases & Expenses','Business Operations','Tax Center','Financial Reports']){
   fireEvent.click(screen.getByRole('link',{name}));await screen.findByRole('heading',{name})
  }
  for(const tab of ['Trial Balance','General Ledger','Cash Flow','Balance Sheet']){
   fireEvent.click(screen.getByRole('button',{name:tab}));await screen.findByRole('heading',{name:tab})
  }
 })
 it('posts a tax-inclusive cement sale through the React POS',async()=>{
  setup();render(<App/>);await screen.findByText('Net sales revenue')
  fireEvent.click(screen.getByRole('link',{name:'Sales & POS'}));await screen.findByRole('heading',{name:'Sales & POS'})
  fireEvent.click(screen.getByRole('button',{name:/Cement/}))
  expect(screen.getByLabelText('Quantity Cement')).toBeTruthy()
  fireEvent.change(screen.getByLabelText('Quantity Cement'),{target:{value:'2'}})
  expect(screen.getAllByText('UGX 82,600').length).toBeGreaterThan(0)
  fireEvent.click(screen.getByRole('button',{name:'F9 Cash'}))
  await waitFor(()=>expect(mock).toHaveBeenCalledWith('transactions',expect.objectContaining({kind:'sale',payment:'cash',lines:[expect.objectContaining({item:1,qty:2,price:'41300',inclusive:true})]})))
  await screen.findByText('Sale completed · TF-5')
 })
})
