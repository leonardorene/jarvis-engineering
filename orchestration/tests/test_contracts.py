import copy
import json
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from validate import validate, validate_transition


def record():
    return {
        'contract_version':'1.0',
        'task':{'id':'ISSUE-1','objective':'Validate behavior','source_ref':'specs/example.md'},
        'executor':{'provider':'provider-a','model':'model-a','reasoning':'medium','agent_id':'agent-a'},
        'ownership':{'coordinator_id':'agent-c','executor_id':'agent-a','reviewer_id':'agent-b'},
        'review':{'required':True,'status':'passed','evidence_ref':'review/1'},
        'worktree':{'path':'worktrees/example','branch':'topic/example','head':'abcdef012345'},
        'artifacts':[{'kind':'diff','ref':'git:abcdef012345'}],
        'evidence':[{'kind':'review','ref':'review/1','status':'observed'}, {'kind':'test','ref':'test/1','status':'observed'}],
        'tests':[{'id':'unit','required':True,'status':'passed','evidence_ref':'test/1'}],
        'acceptance':[{'id':'journey','required':True,'status':'passed','evidence_ref':'test/1'}],
        'blockers':[],'state':'complete','next_step':'Coordinator records completion'
    }


class ContractsTests(unittest.TestCase):
    def test_routing_policy_has_all_factors_without_pinned_models(self):
        policy=json.loads((Path(__file__).resolve().parents[1]/'contracts/routing-policy.json').read_text())
        self.assertEqual(policy['version'],'1.0')
        self.assertEqual(set(policy['factors']),{'complexity','task_nature','required_capabilities',
            'availability','usage_limits','existing_context','historical_quality','independent_review'})
        self.assertEqual(policy['model_ids'],'resolve_from_current_traycer_catalog')
        self.assertEqual(policy['dispatch'],'traycer_native_only')

    def test_valid_handoff(self):
        self.assertEqual(validate('execution',record()),[])

    def test_pending_acceptance_cannot_complete(self):
        data=record(); data['acceptance'][0].update(status='pending',evidence_ref=None)
        self.assertIn('acceptance: required check remains open',validate('execution',data))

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
              'max_attempts':2,'previous_agent_id':'agent-a','previous_agent_stopped':False,
              'previous_agent_status_ref':'status/1','checkpoint_ref':'checkpoint/1',
              'handoff_ref':'handoff/1','evidence_refs':['test/1'],
              'new_executor':{'agent_id':'agent-b','provider':'provider-b','model':'model-b','reasoning':None},
              'new_owner_claim_verified':False,'state':'transferred'}
        self.assertTrue(any('transfer requires' in error for error in validate('fallback',data)))
        data.update(previous_agent_stopped=True,new_owner_claim_verified=True)
        self.assertEqual(validate('fallback',data),[])
        data['attempt']=3
        self.assertIn('fallback attempt limit exceeded',validate('fallback',data))

    def test_unknown_metrics_are_null(self):
        counts={'passed':0,'failed':0,'blocked':0,'pending':1,'waived':0,'not_applicable':0}
        data={'contract_version':'1.0','task_id':'ISSUE-1','provider':'provider-a','model':'model-a',
              'reasoning':None,'started_at':None,'ended_at':None,'elapsed_seconds':None,
              'tokens_input':None,'tokens_output':None,'delegations':0,'human_interventions':0,
              'review_cycles':0,'rework_cycles':0,'tests':copy.copy(counts),
              'acceptance':copy.copy(counts),'outcome':'in_progress'}
        self.assertEqual(validate('metrics',data),[])
        data['tokens_input']=-1
        self.assertTrue(validate('metrics',data))
        data['tokens_input']=None; data['started_at']='2026-11-29T10:00:00'
        self.assertIn('$.started_at: invalid date-time',validate('metrics',data))


if __name__=='__main__': unittest.main()
