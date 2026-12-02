from dataclasses import replace

from voucherlines.ordinance_editions.service import head
from voucherlines.filing_dialogue.service import prepare
from voucherlines.clause_concordance.postings import rank_fuse
from voucherlines.clause_concordance.service import retrieve
from voucherlines.access_revocations.contracts import LiveView, Signal
from voucherlines.primitives import Problem, RequestFrame
from tests import Workspace


class TestRecall(Workspace):
    def search(self, *, state=None, at=None, query=None):
        with self.desk.store.transaction() as tx:
            current = head(tx)
        request = {**self.case['normal'],'at':self.at if at is None else at}
        if query is not None:
            request['query'] = query
        frame = RequestFrame.read(request,self.reader)
        terms = prepare(frame,current)
        health = LiveView(current.number,1,state or {})
        return retrieve(terms,current,frame,health)

    def test_rank_fusion_is_invariant_under_channel_scaling(self):
        # TRAP-50: unrelated scales must not swamp the other retrieval path.
        raw = {'lex':{'first':2,'second':1},'metadata':{'second':500,'first':2}}
        expected = rank_fuse(raw,20)
        scaled = {**raw,'metadata':{'second':500_000_000,'first':2_000_000}}
        self.assertEqual(rank_fuse(scaled,20),expected)
        self.assertAlmostEqual(expected['first'][0],1/29+1/30)
        self.assertEqual(expected['first'][1],('lex','metadata'))

    def test_all_masked_returns_empty(self):
        # TRAP-35: an empty authorized set cannot cause an invalid score or ranking.
        self.install_catalog()
        live={row['key']:Signal(blocked=True) for row in self.case['feed']['rows']}
        results = self.search(state=live)
        self.assertEqual(results.hits,())
        self.assertEqual(results.pool_size,0)
        self.assertEqual(sum(results.route_counts.values()),0)

    def test_protected_documents_absent_from_retrieval(self):
        self.install_catalog()
        candidates=self.search().hits
        self.assertIn('desk-a',{hit.row['key'] for hit in candidates})
        self.assertTrue(all(hit.row['key']!='restricted-proof' for hit in candidates))
        self.assertTrue(all(hit.edition==1 for hit in candidates))

    def test_expiry_is_half_open(self):
        # TRAP-23: the end boundary belongs to the following interval.
        self.install_catalog()
        row=self.case['feed']['rows'][0]
        self.assertIn('desk-a',{hit.row['key'] for hit in self.search(at=row['closes']-1).hits})
        self.assertNotIn('desk-a',{hit.row['key'] for hit in self.search(at=row['closes']).hits})

    def test_exclusion_applies_to_every_channel(self):
        self.install_catalog()
        term=self.case['feed']['rows'][0]['tags'][0]
        result=self.search(query=self.case['normal']['query']+' -'+term)
        self.assertEqual(result.hits,())

    def test_narrowed_role_removes_clause_from_inverted_recall_and_ranking(self):
        # 授权收紧后，越权条款既不进倒排集合，也不占引文排位。
        from voucherlines.access_revocations.service import snapshot
        self.install_catalog()
        visible_before = self.search().pool_size
        self.desk.update({'event':'narrow','kind':'access','target':'desk-a','revision':1,
                          'at':self.at,'data':{'roles':['reviewer']}})
        with self.desk.store.transaction() as tx:
            live = snapshot(tx, head(tx), self.at)
        result = self.search(state=live.states)
        self.assertNotIn('desk-a', {hit.row['key'] for hit in result.hits})
        self.assertEqual(result.pool_size, visible_before - 1)

    def test_blocked_clause_leaves_the_inverted_index_entirely(self):
        from voucherlines.access_revocations.service import snapshot
        self.install_catalog()
        before = {hit.row['key'] for hit in self.search().hits}
        self.assertIn('desk-a', before)
        self.desk.update({'event':'stop','kind':'block','target':'desk-a','revision':1,
                          'at':self.at,'data':{}})
        with self.desk.store.transaction() as tx:
            live = snapshot(tx, head(tx), self.at)
        result = self.search(state=live.states)
        after = {hit.row['key'] for hit in result.hits}
        self.assertNotIn('desk-a', after)
        self.assertEqual(before - after, {'desk-a'})

    def test_retrieval_is_version_bound(self):
        self.install_catalog()
        with self.desk.store.transaction() as tx:
            catalog=head(tx)
        frame=RequestFrame.read(self.case['normal'],self.reader)
        terms=replace(prepare(frame,catalog),stamp='outdated')
        with self.assertRaisesRegex(Problem,'RETRIEVAL_VERSION_CHANGED'):
            retrieve(terms,catalog,frame,LiveView(catalog.number,0,{}))
