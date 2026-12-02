from voucherlines.ordinance_editions.service import head
from voucherlines.filing_dialogue.service import prepare
from voucherlines.filing_dialogue.rewrite import excluded_marks
from voucherlines.primitives import Problem, RequestFrame
from tests import Workspace


class TestFollowUpFacts(Workspace):
    def follow_up(self, facts, query='还有呢', request='fu-1'):
        base = self.case['normal']
        self.install_catalog()
        self.desk.lookup(base, self.reader)
        message = {'at': self.at, 'request': request, 'follows': base['request'],
                   'query': query, 'facts': facts, 'limit': 6}
        return self.desk.lookup(message, self.reader)

    def test_follow_up_inherits_class_and_copy_requirements(self):
        # 补问只给用途时，原档案类别与复印要求仍然生效。
        result = self.follow_up({'purpose': 'audit'})
        self.assertEqual(result['rows'][0]['key'], 'desk-a')
        stored_facts = result['query']
        self.assertTrue(stored_facts['follows_context'])

    def test_follow_up_with_empty_facts_still_succeeds(self):
        result = self.follow_up({})
        self.assertIn('desk-a', {row['key'] for row in result['rows']})

    def test_follow_up_cannot_change_archive_class(self):
        with self.assertRaisesRegex(Problem, 'FOLLOW_UP_FACT_LOCKED'):
            self.follow_up({'class': 'stub', 'purpose': 'audit',
                            'max_clauses': 2, 'copies': True})

    def test_follow_up_cannot_relax_copy_requirement(self):
        with self.assertRaisesRegex(Problem, 'FOLLOW_UP_FACT_LOCKED'):
            self.follow_up({'class': 'original', 'purpose': 'audit',
                            'max_clauses': 2, 'copies': False})

    def test_follow_up_accepts_unchanged_locked_facts(self):
        result = self.follow_up({'class': 'original', 'purpose': 'audit',
                                 'max_clauses': 2, 'copies': True})
        self.assertIn('desk-a', {row['key'] for row in result['rows']})

    def test_follow_up_rereads_question_with_current_dictionary(self):
        # 俗称在新版词典下重新判定，而不是沿用上一版释义。
        base = self.case['normal']
        self.follow_up({}, request='seed-lookup')
        self.desk.stage(self.case['delta'])
        self.desk.release({'expected': 1, 'batch': self.case['delta']['batch'],
                           'aliases': self.case['aliases_next'], 'at': self.at + 150})
        result = self.desk.lookup({'at': self.at + 150, 'request': 'fu-new',
                                   'follows': base['request'], 'query': '还有呢',
                                   'facts': {}, 'limit': 6}, self.reader)
        self.assertIn('复核', result['query']['effective'])
        self.assertTrue(result['query']['follows_context'])

    def test_prepare_merges_saved_facts_from_previous_request(self):
        self.install_catalog()
        with self.desk.store.transaction() as tx:
            edition = head(tx)
        frame = RequestFrame.read({'request': 'fu', 'follows': 'parent', 'query': '还有呢',
                                   'at': self.at, 'facts': {'purpose': 'audit'}}, self.reader)
        previous = {'edition': edition.number, 'question': '找 原票怎么拿',
                    'facts': dict(self.case['normal']['facts'])}
        terms = prepare(frame, edition, previous)
        self.assertEqual(terms.facts['class'], 'original')
        self.assertIs(terms.facts['copies'], True)
        self.assertEqual(terms.facts['purpose'], 'audit')

    def test_inline_class_override_still_conflicts_with_carried_class(self):
        with self.assertRaisesRegex(Problem, 'CONFLICTING_INLINE_CLASS'):
            self.follow_up({}, query='还有呢 档类=stub')


class TestExcludedVolume(Workspace):
    def test_marks_recognize_locator_and_record_key(self):
        marks, reserved = excluded_marks('问 原票怎么拿 -条号=卷7/第3条')
        self.assertEqual(marks, ('卷7/第3条',))
        self.assertIn('条号=卷7/第3条', reserved)
        marks, _ = excluded_marks('问 原票怎么拿 -desk-a')
        self.assertEqual(marks, ('desk-a',))

    def test_explicitly_excluded_key_never_selected(self):
        self.install_catalog()
        question = self.case['normal']['query'] + ' -desk-a'
        result = self.desk.lookup({**self.case['normal'], 'request': 'ex-key', 'query': question},
                                  self.reader)
        self.assertEqual(result['rows'], [])
        self.assertEqual(result['status'], 'insufficient_evidence')

    def test_explicitly_excluded_locator_never_selected(self):
        self.install_catalog()
        for index, suffix in enumerate(('-条号=卷7/第3条', '-卷7/第3条', '排除:条号=卷7/第3条')):
            result = self.desk.lookup(
                {**self.case['normal'], 'request': f'ex-loc-{index}',
                 'query': self.case['normal']['query'] + ' ' + suffix}, self.reader)
            self.assertNotIn('desk-a', {row['key'] for row in result['rows']})

    def test_locator_exclusion_does_not_hit_other_volumes(self):
        # 同卷词项碎片（卷/第/条）不得误伤卷号不同的其他记录。
        self.install_catalog()
        self.desk.stage(self.case['delta'])
        self.desk.release({'expected': 1, 'batch': self.case['delta']['batch'],
                           'aliases': self.case['aliases_next'], 'at': self.at + 150})
        from copy import deepcopy
        source = self.case['feed']['rows'][0]
        rows = []
        for index in (0, 1):
            row = deepcopy(source)
            row['key'] = f'vol-{index}'
            row['group'] = f'g{index}'
            row['fields'] = {**source['fields'], 'locator': f'卷{10 + index}/第1条'}
            rows.append(row)
        self.desk.stage({'batch': 'more', 'rows': rows})
        self.desk.release({'batch': 'more', 'expected': 2, 'at': self.at + 200})
        result = self.desk.lookup(
            {**self.case['normal'], 'at': self.at + 200, 'request': 'surgical',
             'query': self.case['normal']['query'] + ' -条号=卷11/第1条'}, self.reader)
        self.assertEqual({row['key'] for row in result['rows']}, {'vol-0', 'desk-a'})

    def test_unrelated_exclusion_leaves_matching_volume(self):
        self.install_catalog()
        result = self.desk.lookup(
            {**self.case['normal'], 'request': 'keep',
             'query': self.case['normal']['query'] + ' -work-notice'}, self.reader)
        self.assertIn('desk-a', {row['key'] for row in result['rows']})
