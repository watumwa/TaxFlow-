export type TaxCategory='standard'|'zero'|'exempt'
export interface Item {id:number;sku:string;name:string;unit:string;pack:string;factor:string;price:string;category:TaxCategory;reorder:string;qty:string;wac?:number;stock_value?:number;low_stock:boolean}
export interface Document {id:number;day:string;kind:string;party:string;payment:string;gross:number;reason:string;due_day:string;fdn:string;actor_name?:string}
export interface Journal {account:string;debit:number;credit:number;doc:number;day:string;kind:string;party:string}
export interface TaxLine {id:number;doc:number;day:string;kind:string;label:string;category:TaxCategory;net:number;vat:number;gross:number;fdn:string;quantity:string;unit:string;price:string;discount:string;inclusive:number;created:string;journal:Journal[]}
export interface Trial {account:string;category:string;opening:number;debit:number;credit:number;closing_debit:number;closing_credit:number}
export interface Reports {sales:number;cogs:number;gross_profit:number;expenses:number;profit:number;output_vat:number;input_vat:number;vat_net:number;vat_balance:number;vat_payments:number;missing_fdn:number;stock:number;wastage:number;assets:Record<string,number>;liabilities:Record<string,number>;equity:Record<string,number>;total_assets:number;total_liabilities_equity:number;balanced:boolean;tax_rows:TaxLine[];trial_balance:Trial[];general_ledger:Journal[];cash_flow:Record<string,number>}
export interface Invoice {id:number;due_day:string;gross:number;settled:number;outstanding:number}
export interface Party {id:number;name:string;role:'customer'|'supplier';tin:string;phone:string;email:string;outstanding:number;overdue:number;invoices:Invoice[]}
export interface SaleLine {item:number;qty:number|string;price:string;discount:number|string;inclusive:boolean;pack:boolean}
export interface Quote {id:number;party:string;valid_until:string;total:number;converted:number|null;lines:SaleLine[]}
export interface Delivery {id:number;invoice:number;party:string;destination:string;status:string}
export interface Shift {id:number;operator:string;opened:string;closed:string|null;opening:number;closing:number|null;expected:number|null;variance:number|null}
export interface Lock {id:number;through_day:string;reason:string;created:string}
export interface Reconciliation {id:number;day:string;account:string;statement:number;ledger:number;difference:number;notes:string}
export interface Operations {parties:Party[];quotes:Quote[];deliveries:Delivery[];shifts:Shift[];locks:Lock[];reconciliations:Reconciliation[]}
export interface ReturnLine {id:number;label:string;unit:string;quantity:string;remaining:string;gross:number}
export interface Session {demo?:boolean;authenticated:boolean;username:string;role:string;role_label:string;permissions:string[]}
export interface ManagedUser {id:number;username:string;name:string;email:string;role:string;role_label:string;active:boolean;superuser:boolean;last_login:string|null}
export interface UserDirectory {users:ManagedUser[];roles:{id:string;label:string}[]}
export interface AuditEvent {id:number;created:string;actor:string;action:string;outcome:string;target:string;detail:Record<string,unknown>}

function csrf(){return decodeURIComponent(document.cookie.split('; ').find(x=>x.startsWith('csrftoken='))?.split('=')[1]??'')}
export async function api<T>(path:string,body?:unknown):Promise<T>{
 const response=await fetch('/api/'+path,{credentials:'same-origin',...(body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-CSRFToken':csrf()},body:JSON.stringify(body)})});
 if(!response.ok){let error:unknown;try{const data=await response.json();error=data.detail??data}catch{};throw new Error(typeof error==='string'?error:Array.isArray(error)?error.join(' '):error?JSON.stringify(error):'Request failed ('+response.status+')')}
 return response.json() as Promise<T>
}
