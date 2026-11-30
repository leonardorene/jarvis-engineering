import copy
import json
from datetime import datetime, timezone
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from validate import validate, validate_handoff, validate_metrics_against_execution, validate_transition


def record():
    return {
        'contract_version':'1.0',
        'task':{'id':'ISSUE-1','objective':'Validate behavior','source_ref':'specs/example.md'},
        'executor':{'provider':'provider-a','model':'model-a','reasoning':'medium','agent_id':'agent-a'},
        'ownership':{'coordinator_id':'agent-c','executor_id':'agent-a','reviewer_id':'agent-b'},
        'review':{'required':True,'status':'passed','evidence_ref':'review/1'},
        'quality_profile':'service_logic',
        'required_gates':['unit'],
        'worktree':{'path':'worktrees/example','branch':'topic/example','head':'abcdef012345'},
        'artifacts':[{'kind':'diff','ref':'git:abcdef012345'}],
        'evidence':[{'kind':'review','ref':'review/1','status':'observed'}, {'kind':'test','ref':'test/1','status':'observed'}],
        'tests':[{'id':'unit','required':True,'status':'passed','evidence_ref':'test/1'}],
        'acceptance':[{'id':'journey','required':True,'status':'passed','evidence_ref':'test/1'}],
        'blockers':[],'state':'complete','next_step':'Coordinator records completion'
    }


def cost():
    return {'contract_version':'1.0','task_id':'ISSUE-1','provider':'provider-a','provider_state':'usable',
        'additional_cost_brl':0,'authorization_ref':None,'attempts':1,'rework_cycles':0,
        'context':[{'responsibility':'executor','budget_tokens':1000,'used_tokens':None,'source_ref':None}],
        'outcome':'complete','evidence_refs':['test/1']}


class ContractsTests(unittest.TestCase):
    def test_routing_policy_has_all_factors_without_pinned_models(self):
        policy=json.loads((Path(__file__).resolve().parents[1]/'contracts/routing-policy.json').read_text())
        self.assertEqual(policy['version'],'1.0')
        self.assertEqual(set(policy['factors']),{'complexity','task_nature','required_capabilities',
            'availability','usage_limits','existing_context','historical_quality','independent_review'})
        self.assertEqual(policy['model_ids'],'resolve_from_current_traycer_catalog')
        self.assertEqual(policy['dispatch'],'traycer_native_only')

    def test_cost_policy_is_zero_incremental_and_never_invents_values(self):
        c=json.loads((Path(__file__).resolve().parents[1]/'contracts/cost-policy.json').read_text())
        self.assertEqual(c['incremental_cost_brl'],0)
        self.assertEqual(c['order'][0],'deterministic_execution')
        self.assertEqual(c['max_attempts'],3)
        self.assertEqual(c['unknown_cost_tokens_quota'],'null_never_estimated')
        self.assertTrue({'per_token_paid_api','additional_credits'}<=set(c['forbidden_without_explicit_authorization']))

    def test_cost_record_rejects_policy_violations(self):
        self.assertEqual(validate('cost',cost()),[])
        cases=[({'additional_cost_brl':5},'additional spend'),({'provider_state':'unavailable'},'provider unavailable'),
            ({'attempts':4},'attempt limit'),({'rework_cycles':3},'rework limit'),({'evidence_refs':[]},'without evidence')]
        for change,text in cases:
            with self.subTest(text):
                self.assertTrue(any(text in e for e in validate('cost',{**cost(),**change})))
        self.assertEqual(validate('cost',{**cost(),'additional_cost_brl':5,'authorization_ref':'owner/1'}),[])
        over=cost(); over['context'][0].update(used_tokens=1001,source_ref='obs/1')
        self.assertIn('cost: context executor over budget',validate('cost',over))
        unsourced=cost(); unsourced['context'][0]['used_tokens']=10
        self.assertIn('cost: context executor usage has no source',validate('cost',unsourced))

    def test_coordinator_transfer_requires_authorization_and_preserves_evidence(self):
        a=record(); a['state']='validating'; a['evidence'].append({'kind':'note','ref':'note/1','status':'observed'}); b=copy.deepcopy(a); b['state']='handoff'; b['ownership']['coordinator_id']='agent-new'
        grant={'previous_coordinator_id':'agent-c','new_coordinator_id':'agent-new','authorization_ref':'owner/1'}
        self.assertIn('coordinator changed without separate authorization',validate_handoff(a,b))
        self.assertIn('coordinator transfer authorization lacks observed evidence',validate_handoff(a,b,coordinator_transfer=grant))
        b['evidence'].append({'kind':'authorization','ref':'owner/1','status':'observed'})
        self.assertEqual(validate_handoff(a,b,coordinator_transfer=grant),[])
        b['evidence']=[e for e in b['evidence'] if e['ref']!='note/1']
        self.assertIn('evidence: existing references lost',validate_handoff(a,b,coordinator_transfer=grant))

    def test_fallback_attempt_limit_follows_cost_policy(self):
        data={'contract_version':'1.0','task_id':'ISSUE-1','reason':'usage_limit','attempt':1,
              'max_attempts':2,'previous_agent_id':'agent-a','previous_agent_stopped':True,
              'previous_agent_status_ref':'s','previous_role_released':True,'previous_release_ref':'r',
              'checkpoint_ref':'c','handoff_ref':'h','evidence_refs':[],
              'new_executor':{'agent_id':'agent-b','provider':'p','model':'m','reasoning':None},
              'new_owner_claim_verified':True,'new_claim_ref':'n','state':'transferred'}
        self.assertEqual(validate('fallback',data),['fallback max_attempts differs from cost policy'])
        self.assertEqual(validate('fallback',{**data,'max_attempts':3}),[])

    def test_valid_handoff(self):
        self.assertEqual(validate('execution',record()),[])

    def test_pending_acceptance_cannot_complete(self):
        data=record(); data['acceptance'][0].update(status='pending',evidence_ref=None)
        self.assertIn('acceptance: required check remains open',validate('execution',data))

    def test_mission_specific_gates_beyond_profile_are_required(self):
        data=record(); data['required_gates']=['unit','core_e2e']
        self.assertIn('quality: missing required core_e2e gate',validate('execution',data))
        data['tests'].append({'id':'core_e2e','required':True,'status':'passed','evidence_ref':'test/1'})
        self.assertEqual(validate('execution',data),[])

    def test_handoff_cannot_drop_required_gates_or_complete_without_mission(self):
        old=record(); old['state']='validating'; old['required_gates']=['unit','core_e2e']
        new=copy.deepcopy(old); new['state']='complete'; new['required_gates']=['unit']
        errors=validate_handoff(old,new)
        self.assertIn('quality: required mission gates downgraded during handoff',errors)
        self.assertIn('quality: mission contract required for completed handoff',errors)

    def test_pass_requires_evidence_and_independent_review(self):
        data=record(); data['tests'][0]['evidence_ref']=None
        data['ownership']['reviewer_id']='agent-a'
        errors=validate('execution',data)
        self.assertTrue(any('passed without observed evidence' in error for error in errors))
        self.assertIn('review: independent reviewer required',errors)

    def test_simulated_evidence_cannot_pass(self):
        data=record(); data['evidence'][1]['status']='simulated'
        self.assertTrue(any('passed without observed evidence' in error for error in validate('execution',data)))

    def test_blocked_requires_reason_and_rejects_unknown_fields(self):
        data=record(); data['state']='blocked'; data['secret']='forbidden'
        errors=validate('execution',data)
        self.assertTrue(any('secret: unknown field' in error for error in errors))
        data.pop('secret')
        self.assertIn('blocked task needs a blocker',validate('execution',data))

    def test_lifecycle_rejects_shortcut(self):
        self.assertTrue(validate_transition('validating','complete'))
        self.assertFalse(validate_transition('planning','complete'))
        self.assertFalse(validate_transition('complete','implementing'))

    def test_fallback_requires_safe_transfer(self):
        data={'contract_version':'1.0','task_id':'ISSUE-1','reason':'usage_limit','attempt':1,
              'max_attempts':3,'previous_agent_id':'agent-a','previous_agent_stopped':False,
              'previous_agent_status_ref':'status/1','previous_role_released':False,
              'previous_release_ref':'release/1','checkpoint_ref':'checkpoint/1',
              'handoff_ref':'handoff/1','evidence_refs':['test/1'],
              'new_executor':{'agent_id':'agent-b','provider':'provider-b','model':'model-b','reasoning':None},
              'new_owner_claim_verified':False,'new_claim_ref':'claim/1','state':'transferred'}
        self.assertTrue(any('transfer requires' in error for error in validate('fallback',data)))
        data.update(previous_agent_stopped=True,previous_role_released=True,new_owner_claim_verified=True)
        self.assertEqual(validate('fallback',data),[])
        data['attempt']=4
        self.assertTrue(any('above maximum' in error for error in validate('fallback',data)))
        data['attempt']=1; data['max_attempts']=1000000
        self.assertTrue(any('above maximum' in error for error in validate('fallback',data)))

    def test_unknown_metrics_are_null(self):
        counts={'passed':None,'failed':None,'blocked':None,'pending':None,'waived':None,'not_applicable':None}
        data={'contract_version':'1.0','task_id':'ISSUE-1','provider':'provider-a','model':'model-a',
              'reasoning':None,'started_at':None,'ended_at':None,'elapsed_seconds':None,
              'tokens_input':None,'tokens_output':None,'delegations':None,'human_interventions':None,
              'review_cycles':None,'rework_cycles':None,'tests':copy.copy(counts),
              'acceptance':copy.copy(counts),'outcome':'in_progress','artifacts':[],'measurements':[]}
        self.assertEqual(validate('metrics',data),[])
        data['tokens_input']=42
        self.assertIn('metrics: tokens_input has no observed source',validate('metrics',data))
        data['tokens_input']=None; data['started_at']='2026-11-29T10:00:00'
        self.assertIn('$.started_at: invalid date-time',validate('metrics',data))

    def test_metrics_counts_must_match_execution_when_supplied(self):
        counts={'passed':None,'failed':None,'blocked':None,'pending':None,'waived':None,'not_applicable':None}
        data={'contract_version':'1.0','task_id':'ISSUE-1','provider':'provider-a','model':'model-a',
              'reasoning':'medium','started_at':None,'ended_at':None,'elapsed_seconds':None,
              'tokens_input':None,'tokens_output':None,'delegations':None,'human_interventions':None,
              'review_cycles':None,'rework_cycles':None,'tests':copy.copy(counts),
              'acceptance':copy.copy(counts),'outcome':'complete','artifacts':['results/1'],
              'measurements':[{'field':'tests.passed','source_ref':'results/1','status':'observed'}]}
        data['tests']['passed']=2
        self.assertIn('metrics: tests.passed differs from execution',
                      validate_metrics_against_execution(data,record()))

    def test_route_rejects_unavailable_and_unknown_quota(self):
        status={'state':'usable','source':'traycer_fresh','source_ref':'status/1',
                'checked_at':'2026-11-29T10:00:00Z','valid_until':'2026-11-29T10:05:00Z'}
        data={'contract_version':'1.0','task_id':'ISSUE-1','candidate':{'provider':'provider-a',
              'model':'model-a','reasoning':None},'capabilities_supported':True,
              'workspace_authorized':True,'availability':copy.copy(status),'quota':copy.copy(status),
              'decision':'admit','rationale':'Matches task'}
        now=datetime(2026,11,29,10,1,tzinfo=timezone.utc)
        self.assertEqual(validate('route',data,now),[])
        data['availability']['state']='unavailable'
        self.assertIn('availability: not freshly verified usable',validate('route',data,now))
        data['availability']['state']='usable'; data['quota']['state']='unknown'
        self.assertIn('quota: not freshly verified usable',validate('route',data,now))
        data['decision']='defer'
        self.assertEqual(validate('route',data,now),[])

    def test_handoff_preserves_refs_and_requires_verified_release(self):
        old=record(); old['state']='validating'
        new=copy.deepcopy(old); new['state']='handoff'
        new['executor']['agent_id']='agent-b'; new['ownership']['executor_id']='agent-b'
        new['ownership']['reviewer_id']='agent-r'
        self.assertIn('executor changed without transfer',validate_handoff(old,new))
        new['artifacts']=[]
        self.assertIn('artifacts: existing references lost',validate_handoff(old,new))
        new['artifacts']=copy.deepcopy(old['artifacts'])+[
            {'kind':'checkpoint','ref':'checkpoint/1'},{'kind':'handoff','ref':'handoff/1'}]
        new['evidence'] += [{'kind':'status','ref':ref,'status':'observed'} for ref in ('status/1','release/1','claim/1')]
        transfer={'contract_version':'1.0','task_id':'ISSUE-1','reason':'usage_limit','attempt':1,
                  'max_attempts':3,'previous_agent_id':'agent-a','previous_agent_stopped':True,
                  'previous_agent_status_ref':'status/1','previous_role_released':True,
                  'previous_release_ref':'release/1','checkpoint_ref':'checkpoint/1',
                  'handoff_ref':'handoff/1','evidence_refs':['test/1'],
                  'new_executor':{'agent_id':'agent-b','provider':'provider-b','model':'model-b','reasoning':None},
                  'new_owner_claim_verified':True,'new_claim_ref':'claim/1','state':'transferred'}
        self.assertEqual(validate_handoff(old,new,transfer),[])
        transfer['previous_role_released']=False
        self.assertTrue(validate_handoff(old,new,transfer))
        transfer['previous_role_released']=True
        new['quality_profile']='contract_only'
        self.assertIn('quality profile changed during handoff',validate_handoff(old,new,transfer))

    def test_evidence_records_validate(self):
        ev=Path(__file__).resolve().parents[1]/'evidence/return-drill-2026-11-29'
        load=lambda n: json.loads((ev/n).read_text())
        for n in ('run1-checkpoint.json','run2-checkpoint.json','run2-result.json'):
            self.assertEqual(validate('execution',load(n)),[],n)
        self.assertEqual(validate_handoff(load('run2-checkpoint.json'),load('run2-result.json')),[])
        self.assertEqual(validate('route',load('route-copilot-defer.json')),[])
        text=''.join(p.read_text() for p in ev.iterdir())
        for leak in ('/Users/','732677e5','82145c1d','7da2ae49'):
            self.assertNotIn(leak,text)

    def test_ownership_transfer_evidence_validates(self):
        ev=Path(__file__).resolve().parents[1]/'evidence/ownership-transfer-2026-11-29'
        load=lambda n: json.loads((ev/n).read_text())
        for n in ('checkpoint0.json','checkpoint1-partial.json','handoff-result.json'):
            self.assertEqual(validate('execution',load(n)),[],n)
        self.assertEqual(validate('fallback',load('transfer.json')),[])
        self.assertEqual(validate_handoff(load('checkpoint1-partial.json'),load('handoff-result.json'),load('transfer.json')),[])
        text=''.join(p.read_text() for p in ev.iterdir())
        for leak in ('/Users/','732677e5','7da2ae49','6e619804'):
            self.assertNotIn(leak,text)


if __name__=='__main__': unittest.main()
