export type Lang = 'en'|'hi'|'hinglish'|'ta'
export type State = 'NEW'|'AWAITING_CUSTOMER'|'COLLECTING_DETAILS'|'AWAITING_CONFIRMATION'|'EXECUTING_ACTION'|'RESOLVED'|'RTO_CONFIRMED'|'HUMAN_HANDOFF'|'OPTED_OUT'|'CLOSED_POLITELY'
export interface Message {id:string; sequence:number; actor:'AGENT'|'CUSTOMER'|'HUMAN'|'SYSTEM';text:string;created_at:string}
export interface Proposal {action:'reattempt'|'address_update'|'rto'|'prepaid';fields:Record<string,string>;version:number}
export interface Shipment {awb:string;brand:string;city:string;status:string;payment_mode:string;next_attempt_date:string|null;next_attempt_slot:string|null;reason:string;opted_out:boolean}
export interface Snapshot {conversation_id:string;state:State;owner:'AGENT'|'HUMAN';language:Lang;version:number;outcome:string|null;shipment:Shipment;proposal:Proposal|null;expires_at:string;messages:Message[];next_after:number;has_more:boolean;voice_attempt?:VoiceInvitation|null}
export interface Turn {text:string;client_message_id:string;expected_version:number}
export interface VoiceInvitation {id:string;language:Lang;status:'RINGING';expires_at:string;prompt:string;choices:Record<'continue_chat'|'human'|'stop',string>;expected_version:number;mode:'virtual_sandbox'}
