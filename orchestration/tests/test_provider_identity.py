"""R1: provider identity resolves in one place; aliases never bypass policy; unknown identities fail closed; synthetic test providers stay explicit."""
import copy
import sys
from datetime import datetime, timezone
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import providers
from providers import POLICY, check_record, provider_identity, provider_modes, select
from test_providers import fresh
from test_native_budget import Base, paths, rec

NOW = datetime(2026, 11, 29, 19, 20, tzinfo=timezone.utc)
COPILOT_NAMES = ['Copilot', 'COPILOT', ' copilot ', 'copilot ', 'github-copilot', 'GitHub Copilot', 'GitHub_Copilot', 'github  copilot', 'gh-copilot', 'GHCP',
                 'ＣＯＰＩＬＯＴ', 'Copilot​', 'co​pilot', 'Git­Hub Copilot']
UNKNOWN_NAMES = ['', ' ', 'co pilot', 'copilot2', 'copilots', 'cop1lot', 'mystery', 'openai', 'github', 'copilot-pro', 'A1']


class IdentityResolution(unittest.TestCase):
    def test_aliases_resolve_to_one_canonical_identity(self):
        for name in COPILOT_NAMES: self.assertEqual(provider_identity(name), 'copilot', repr(name))
        for name in ('Claude', 'CLAUDE CODE', 'claude-code', 'Anthropic'): self.assertEqual(provider_identity(name), 'claude', repr(name))
        for name in ('Codex', 'OpenAI_Codex', ' CODEX '): self.assertEqual(provider_identity(name), 'codex', repr(name))

    def test_unknown_and_non_string_identities_resolve_to_none(self):
        for name in UNKNOWN_NAMES + [None, 5, [], {}, b'copilot', True]: self.assertIsNone(provider_identity(name), repr(name))

    def test_synthetic_providers_are_explicit(self):
        for name in ('a', 'b', 'standin', 'ACME', ' x '): self.assertIsNotNone(provider_identity(name), repr(name))
        self.assertEqual(sorted(POLICY['synthetic_providers']), sorted(set(POLICY['synthetic_providers'])))
        self.assertFalse(set(POLICY['synthetic_providers']) & {a for al in POLICY['provider_aliases'].values() for a in al}, 'a stand-in must not shadow a real alias')

    def test_policy_tables_are_keyed_by_canonical_identity(self):
        canon = set(POLICY['provider_aliases'])
        for table in ('native_units', 'native_windows'): self.assertLessEqual(set(POLICY[table]), canon, table)
        self.assertLessEqual(set(POLICY['native_budget_required']), canon)
        for canonical, aliases in POLICY['provider_aliases'].items(): self.assertIn(canonical, aliases)


class AliasesCannotBypassPolicy(Base):
    def test_legacy_copilot_aliases_are_blocked_on_every_path(self):
        POLICY.update(copy.deepcopy(self.saved)); POLICY['native_units']['copilot'] = 'unverified'
        for name in COPILOT_NAMES:
            with self.subTest(name=name):
                r = fresh(name); self.assertEqual(paths(r), {'select': 'defer', 'admission': 'defer'})
                mode, auto, manual = provider_modes([r], NOW); self.assertEqual((auto, manual, mode), ([], [], 'suspended'))
                self.assertEqual(select([r], 'low', NOW, operator_authorized=True)['decision'], 'defer')
                r = fresh(name)
                for key in ('availability', 'quota'): r[key]['origin'] = 'operator_observed'
                self.assertEqual(select([r], 'low', NOW, operator_authorized=True)['decision'], 'defer')

    def test_native_copilot_aliases_follow_the_same_unit_policy(self):
        POLICY.update(copy.deepcopy(self.saved)); POLICY['native_units']['copilot'] = 'unverified'
        for name in COPILOT_NAMES:
            with self.subTest(name=name):
                r = rec('copilot', 'credits'); r['provider'] = name
                self.assertTrue(check_record(r)); self.assertEqual(paths(r), {'select': 'defer', 'admission': 'defer'})
        POLICY['native_units']['copilot'] = 'credits'  # even when a unit is later verified, an alias is evaluated exactly like the canonical name
        for name in ('GitHub Copilot', 'COPILOT'):
            r = rec('copilot', 'credits'); r['provider'] = name
            self.assertEqual(check_record(r), []); self.assertEqual(paths(r), {'select': 'admit', 'admission': 'admit'})
            r['budget']['windows'][0]['kind'] = 'weekly'; self.assertEqual(paths(r), {'select': 'defer', 'admission': 'defer'})  # required windows follow the canonical identity

    def test_legacy_protections_still_apply_to_aliases_with_a_budget(self):
        for canonical, alias in (('claude', 'Claude Code'), ('codex', 'OpenAI_Codex')):
            r = rec(canonical); r['provider'] = alias; self.assertEqual(paths(r), {'select': 'admit', 'admission': 'admit'})
            r['quota']['origin'] = 'telemetry_cached'; self.assertEqual(paths(r), {'select': 'defer', 'admission': 'defer'}, alias)  # legacy origin rule must still bind
            r = rec(canonical); r['provider'] = alias; r['quota']['valid_until'] = '2026-11-29T19:19:00Z'; self.assertEqual(paths(r)['select'], 'defer', alias)

    def test_registry_with_two_spellings_of_one_provider_is_rejected(self):
        t = providers.admission; from test_route_admission import AdmissionTests
        c = AdmissionTests(); c.setUp(); c.records = [fresh('codex'), fresh('Codex')]
        base = c.context['candidates'][0]
        c.context['candidates'] = [dict(base, provider=r['provider'], model=r['models'][0]['model']) for r in c.records]  # each spelling is a fully observed candidate
        self.assertEqual(len(c.context['candidates']), 2)
        self.assertEqual(providers.admission(c.records, c.mission, c.context, NOW)['decision'], 'defer')

    def test_claude_and_codex_spellings_keep_working(self):
        for name in ('Claude', 'CLAUDE', 'claude-code', 'Codex', 'OpenAI Codex'):
            r = fresh(name); self.assertEqual(check_record(r), []); self.assertEqual(paths(r), {'select': 'admit', 'admission': 'admit'}, name)
            r['quota']['used_percent'] = 81; self.assertEqual(paths(r), {'select': 'defer', 'admission': 'defer'}, name)  # protections apply to aliases too


class UnknownIdentitiesFailClosed(Base):
    def test_unknown_identity_is_never_admitted(self):
        for name in UNKNOWN_NAMES:
            if not name.strip(): continue
            with self.subTest(name=name):
                r = fresh('a'); r['provider'] = name
                self.assertEqual(select([r], 'low', NOW)['decision'], 'defer')
                self.assertIn('identity unknown', ' '.join(providers._usable(r, ('telemetry_fresh',), NOW)))
                self.assertEqual(provider_modes([r], NOW)[0], 'suspended')
        r = fresh('mystery'); self.assertEqual(paths(r), {'select': 'defer', 'admission': 'defer'})

    def test_unknown_identity_cannot_carry_a_native_budget(self):
        POLICY['native_units']['mystery'] = 'credits'  # a policy entry for a name that is not a canonical provider is still not an identity
        r = rec('copilot', 'credits'); r['provider'] = 'mystery'
        self.assertEqual(paths(r), {'select': 'defer', 'admission': 'defer'}); self.assertTrue(check_record(r))

    def test_explicit_synthetic_providers_keep_working(self):
        for name in ('a', 'b', 'standin', 'acme'):
            self.assertEqual(paths(fresh(name)), {'select': 'admit', 'admission': 'admit'}, name)


if __name__ == '__main__': unittest.main()
