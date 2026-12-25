import type { Message } from '../types'
export interface OpsAuth {key:string;tenant:string}
export interface Case {id:string; awb:string;brand:string;city:string;reason:string;shipment_status:string;payment_mode:string;attempt_no:number;attempted_at:string;source_status:string;state:string;owner:'AGENT'|'HUMAN';language:string|null;contacted_at:string|null;resolved_at:string|null;outcome:string|null;version:number;last_behavior:string|null;opted_out:boolean;next_attempt_date:string|null;next_attempt_slot:string|null;operation_state:string|null}
export interface Operation {operation_id:string;action:string;state:string;attempt_count:number;last_error_code:string|null;verified_at:string|null;next_recovery_at?:string|null;recovery_exhausted?:boolean;created_at:string;awb?:string;conversation_id?:string}
export interface Timeline {id:string;sequence:number;actor:string;event_type:string;detail_code:string|null;created_at:string;remote_at:string|null}
export interface History<T>{data:T[];has_older:boolean;before:number|null}
export interface CaseDetail {case:Case;messages:History<Message>;timeline:History<Timeline>;operations:Operation[];active_operation:boolean;reconciliation_enabled:boolean}
export interface Page<T>{data:T[];total:number;page:number;per_page:number;next_page:number|null;reconciliation_enabled?:boolean}
export interface Metrics {period:string;cases:number;contacted:number;resolved:number;rescued:number;rto_confirmed:number;rescue_percent:number|null;avg_resolution_seconds:number|null;human_handoff:number;active_operations:number;unknown_operations:number;by_reason:Record<string,number>;by_state:Record<string,number>;generated_at:string}
export interface Filters {q:string;reason:string;state:string;owner:string;shipment_status:string;source_status:string;operation_state:string}

export interface BrandPolicy {brand:string;version:number;configured:boolean;tone:'polite'|'formal'|'concise';allowed_actions:string[];languages:string[];enabled:boolean}
export interface EvalCount{total:number;passed:number}
export interface SafetyCount{checked:number;passed:number;failed:number}
export interface EvalReport{
 schema_version:number;mode:string;clock:string;dataset_source:string;dataset_sha256:string|null;total:number;passed:number;outcome_accuracy:number;class_accuracy:number;macro_f1:number|null;verified_rescue_proxy:number;
 labels:string[];confusion_matrix:Record<string,Record<string,number>>;
 per_label:Record<string,{support:number;predicted:number;precision:number|null;recall:number|null;f1:number|null}>;
 by_action:Record<string,EvalCount>;by_language:Record<string,EvalCount>;safety:Record<string,SafetyCount>;
 cost:{mode:string;currency:string;rates:Record<string,number>;units:Record<string,number>;components_inr:Record<string,number>;total_inr:number;correct_verified_rescues:number;cost_per_rescue_inr:number|null;gemini_api_calls:number;gemini_inr:number};
 failures:{case_index:number;language:string;expected_action:string;actual_action:string;actual_state:string;behavior:string|null;effects:number}[];
}
export interface EvalRun{id:string;created_at:string;report:EvalReport}
export interface VoiceRow {id:string;conversation_id:string;awb:string;brand:string;language:string;status:string;outcome:string|null;created_at:string;expires_at:string;finished_at:string|null}
