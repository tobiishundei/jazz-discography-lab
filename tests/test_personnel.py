import unittest
from copy import deepcopy
from jdl.personnel.parse_personnel import (
    load_roles,
    parse_candidate,
    parse_personnel,
)
from jdl.personnel.parse_personnel_conditions import (
    parse_number_spec,
    parse_conditions,
)
from jdl.personnel.parse_personnel_uncertainty import (
    parse_uncertainty,
)
from jdl.personnel.parse_personnel_alternatives import (
    parse_alternatives,
)
from jdl.personnel.parse_personnel_mixed import (
    parse_mixed,
)
from jdl.personnel.parse_personnel_groups import (
    parse_groups,
)
from jdl.personnel.parse_personnel_membership import (
    parse_membership_candidate,
    parse_personnel_memberships,
)
from jdl.personnel.refine_personnel import refine_personnel
from bs4 import BeautifulSoup
from jdl.extraction.extract_sessions import extract_sessions
from jdl.extraction.extract_metadata import extract_metadata
from jdl.linking.resolve_references import resolve_references
from jdl.extraction.recording_link_analysis import analyze_recording_tables
from jdl.linking.link_recording_personnel import (
    build_recording_personnel_links,
)
from jdl.linking.link_personnel_conditions import (
    build_indexes,
    build_condition_links,
)


class PersonnelMembershipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.roles = load_roles()

    def make_candidate(self, text):
        return {
            "source_id": "test-session",
            "section": "Test section",
            "session_title": "Test session",
            "block_number": 1,
            "segment_number": 1,
            "text_raw": text,
        }

    def make_deferred(self, text):
        return {
            **self.make_candidate(text),
            "status": "deferred",
            "reason": "Test deferred candidate",
            "names": [],
            "roles": [],
        }

    def parse(self, text):
        return parse_membership_candidate(
            self.make_deferred(text),
            self.roles,
        )

    def test_unknown_group_possible_member(self):
        result = self.parse(
            "unidentified musicians possibly "
            "including Sample Alpha, piano."
        )

        self.assertEqual(
            result["status"],
            "parsed_group_membership",
        )

        group, member = result["components"]

        self.assertEqual(
            group["identity_type"],
            "unknown_group",
        )
        self.assertEqual(
            group["certainty"],
            "unknown",
        )
        self.assertEqual(
            member["names"],
            ["Sample Alpha"],
        )
        self.assertEqual(
            member["certainty"],
            "possible",
        )
        self.assertEqual(
            member["membership_relation"],
            "possibly_included",
        )
        self.assertEqual(
            member["roles"][0]["role"],
            "piano",
        )

    def test_named_group_included_member(self):
        result = self.parse(
            "The Sample Delta Singers, "
            "including Sample Beta, vocal."
        )

        self.assertEqual(
            result["status"],
            "parsed_group_membership",
        )

        group, member = result["components"]

        self.assertEqual(
            group["identity_type"],
            "group",
        )
        self.assertEqual(
            group["group_type"],
            "named_ensemble",
        )
        self.assertEqual(
            group["group_label_raw"],
            "The Sample Delta Singers",
        )
        self.assertEqual(
            group["names"],
            [],
        )
        self.assertEqual(
            member["names"],
            ["Sample Beta"],
        )
        self.assertEqual(
            member["membership_relation"],
            "included",
        )
        self.assertEqual(
            member["certainty"],
            "stated",
        )

    def test_unknown_strings_composite(self):
        result = self.parse(
            "unidentified strings, "
            "Sample Gamma, arranger, conductor."
        )

        self.assertEqual(
            result["status"],
            "parsed_composite",
        )

        group, person = result["components"]

        self.assertEqual(
            group["identity_type"],
            "unknown_group",
        )
        self.assertEqual(
            group["group_label_raw"],
            "unidentified strings",
        )
        self.assertEqual(
            person["names"],
            ["Sample Gamma"],
        )
        self.assertEqual(
            [
                role["role"]
                for role in person["roles"]
            ],
            ["arranger", "conductor"],
        )
        self.assertNotIn(
            "membership_relation",
            person,
        )

    def test_membership_not_verified(self):
        result = self.parse(
            "Example Quartet, "
            "including Example Person, piano."
        )

        self.assertEqual(
            result["status"],
            "parsed_group_membership",
        )
        self.assertFalse(
            result["membership_verified"]
        )
        self.assertFalse(
            result["membership_exhaustive"]
        )
        self.assertTrue(
            result["context_review_required"]
        )
        self.assertEqual(
            result["membership_scope"],
            "session_statement",
        )

    def test_unknown_group_count_not_inferred(self):
        result = self.parse(
            "unidentified musicians possibly "
            "including Example Person, trumpet."
        )

        group = result["components"][0]

        self.assertIsNone(group["count_min"])
        self.assertIsNone(group["count_max"])
        self.assertEqual(group["names"], [])
        self.assertEqual(group["roles"], [])

    def test_roles_not_assigned_to_entire_group(self):
        result = self.parse(
            "Example Singers, "
            "including Example Person, vocal."
        )

        group, member = result["components"]

        self.assertEqual(result["roles"], [])
        self.assertEqual(group["roles"], [])
        self.assertEqual(
            member["roles"][0]["role"],
            "vocal",
        )

    def test_top_level_names_not_flattened(self):
        result = self.parse(
            "Example Orchestra, "
            "including Example Person, piano."
        )

        self.assertEqual(result["names"], [])
        self.assertEqual(result["roles"], [])

    def test_input_not_mutated(self):
        candidate = self.make_deferred(
            "Example Band, "
            "including Example Person, piano."
        )

        snapshot = deepcopy(candidate)

        parse_membership_candidate(
            candidate,
            self.roles,
        )

        self.assertEqual(candidate, snapshot)

    def test_membership_parsing_is_idempotent(self):
        first = self.parse(
            "Example Band, "
            "including Example Person, piano."
        )

        second = parse_membership_candidate(
            first,
            self.roles,
        )

        self.assertEqual(first, second)

    def test_unknown_role_remains_deferred(self):
        result = self.parse(
            "Example Band, including "
            "Example Person, unknown-instrument."
        )

        self.assertEqual(
            result["status"],
            "deferred",
        )

    def test_number_condition_not_consumed(self):
        result = self.parse(
            "Example Band, including "
            "Example Person, piano #1."
        )

        self.assertEqual(
            result["status"],
            "deferred",
        )

    def test_batch_count_and_order_preserved(self):
        candidates = [
            self.make_deferred(
                "Example Band, including "
                "Example Person, piano."
            ),
            self.make_deferred(
                "Unsupported personnel notation."
            ),
            self.make_deferred(
                "unidentified strings, "
                "Example Person, arranger."
            ),
        ]

        for index, candidate in enumerate(
            candidates,
            start=1,
        ):
            candidate["segment_number"] = index

        snapshot = deepcopy(candidates)

        results = parse_personnel_memberships(
            candidates,
            self.roles,
        )

        self.assertEqual(
            len(results),
            len(candidates),
        )
        self.assertEqual(
            [
                result["segment_number"]
                for result in results
            ],
            [1, 2, 3],
        )
        self.assertEqual(
            [
                result["status"]
                for result in results
            ],
            [
                "parsed_group_membership",
                "deferred",
                "parsed_composite",
            ],
        )
        self.assertEqual(candidates, snapshot)


class PersonnelParsingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.roles = load_roles()

    def make_candidate(self, text):
        return {
            "source_id": "test-session",
            "section": "Test section",
            "session_title": "Test session",
            "block_number": 1,
            "segment_number": 1,
            "text_raw": text,
        }

    def parse(self, text):
        candidates = [
            self.make_candidate(text)
        ]

        results = parse_personnel(
            candidates,
            self.roles,
        )

        for parser in (
            parse_conditions,
            parse_uncertainty,
            parse_alternatives,
            parse_mixed,
            parse_groups,
            parse_personnel_memberships,
            refine_personnel,
        ):
            results = parser(
                results,
                self.roles,
            )

        self.assertEqual(len(results), 1)
        self.assertEqual(
            results[0]["text_raw"],
            text,
        )

        return results[0]

    def test_basic_single_person(self):
        result = self.parse(
            "Sample Epsilon, alto sax."
        )

        self.assertEqual(
            result["status"],
            "parsed",
        )
        self.assertEqual(
            result["names"],
            ["Sample Epsilon"],
        )
        self.assertEqual(
            result["roles"][0]["role"],
            "alto sax",
        )

    def test_basic_multiple_roles(self):
        result = self.parse(
            "Example Person, piano, organ."
        )

        self.assertEqual(
            result["status"],
            "parsed",
        )
        self.assertEqual(
            result["names"],
            ["Example Person"],
        )
        self.assertEqual(
            [
                role["role"]
                for role in result["roles"]
            ],
            ["piano", "organ"],
        )

    def test_basic_multiple_people(self):
        result = self.parse(
            "Person One, Person Two, trumpet."
        )

        self.assertEqual(
            result["status"],
            "parsed",
        )
        self.assertEqual(
            result["names"],
            ["Person One", "Person Two"],
        )
        self.assertEqual(
            result["roles"][0]["role"],
            "trumpet",
        )

    def test_basic_role_case_insensitive(self):
        result = self.parse(
            "Example Person, PIANO."
        )

        self.assertEqual(
            result["status"],
            "parsed",
        )
        self.assertEqual(
            result["roles"][0]["role"],
            "piano",
        )

    def test_unknown_role_not_adopted(self):
        result = self.parse(
            "Example Person, invalid-instrument."
        )

        self.assertIn(
            result["status"],
            {"deferred", "unparsed"},
        )

    def test_multiple_role_number_conditions(self):
        result = self.parse(
            "Example Person, piano #1-3, organ #4."
        )

        self.assertEqual(
            result["status"],
            "parsed_conditions",
        )

        piano, organ = result["roles"]

        self.assertEqual(
            piano["role"],
            "piano",
        )
        self.assertEqual(
            piano["numbers"],
            [1, 2, 3],
        )
        self.assertEqual(
            organ["role"],
            "organ",
        )
        self.assertEqual(
            organ["numbers"],
            [4],
        )

    def test_probable_person(self):
        result = self.parse(
            "probably Example Person, piano."
        )

        self.assertEqual(
            result["status"],
            "parsed_uncertainty",
        )
        self.assertEqual(
            result["certainty"],
            "probable",
        )
        self.assertEqual(
            result["names"],
            ["Example Person"],
        )
        self.assertEqual(
            result["qualifier_raw"],
            "probably",
        )

    def test_unknown_person(self):
        result = self.parse(
            "unknown, trumpet."
        )

        self.assertEqual(
            result["status"],
            "parsed_uncertainty",
        )
        self.assertEqual(
            result["identity_type"],
            "unknown",
        )
        self.assertEqual(
            result["certainty"],
            "unknown",
        )

    def test_accompaniment_introduction(self):
        result = self.parse(
            "accompanied by Example Person, piano."
        )

        self.assertEqual(
            result["status"],
            "parsed_uncertainty",
        )
        self.assertEqual(
            result["introduction_raw"],
            "accompanied by",
        )
        self.assertEqual(
            result["certainty"],
            "stated",
        )

    def test_possible_person_number_condition(self):
        result = self.parse(
            "possibly Example Person, piano #2."
        )

        self.assertEqual(
            result["status"],
            "parsed_uncertainty",
        )
        self.assertEqual(
            result["certainty"],
            "possible",
        )
        self.assertEqual(
            result["roles"][0]["numbers"],
            [2],
        )

    def test_ambiguous_uncertainty_scope(self):
        result = self.parse(
            "probably Marty Flax, Bob Newman, "
            "baritone sax."
        )

        self.assertEqual(
            result["status"],
            "parsed_mixed",
        )
        self.assertTrue(
            result["context_review_required"]
        )

    def test_alternative_people(self):
        result = self.parse(
            "Person One or Person Two, trumpet."
        )

        self.assertEqual(
            result["status"],
            "parsed_alternative",
        )
        self.assertEqual(
            result["alternative_names"],
            ["Person One", "Person Two"],
        )
        self.assertEqual(
            result["selection_type"],
            "one_of",
        )
        self.assertEqual(
            result["certainty"],
            "possible",
        )
        self.assertEqual(result["names"], [])

    def test_duplicate_alternative_not_adopted(self):
        result = self.parse(
            "Person One or Person One, trumpet."
        )

        self.assertNotEqual(
            result["status"],
            "parsed_alternative",
        )

    def test_unknown_count_range(self):
        result = self.parse(
            "2 or 3 unknown, trumpet."
        )

        self.assertEqual(
            result["status"],
            "parsed_unknown_count",
        )
        self.assertEqual(
            result["count_min"],
            2,
        )
        self.assertEqual(
            result["count_max"],
            3,
        )

    def test_invalid_unknown_count_not_adopted(self):
        for text in (
            "0 unknown, trumpet.",
            "10001 unknown, trumpet.",
            "3 or 2 unknown, trumpet.",
        ):
            with self.subTest(text=text):
                result = self.parse(text)

                self.assertNotEqual(
                    result["status"],
                    "parsed_unknown_count",
                )

    def test_unidentified_group(self):
        result = self.parse(
            "unidentified musicians."
        )

        self.assertEqual(
            result["status"],
            "parsed_group",
        )
        self.assertEqual(
            result["group_type"],
            "unidentified_ensemble",
        )
        self.assertEqual(
            result["certainty"],
            "unknown",
        )
        self.assertEqual(result["names"], [])
        self.assertIsNone(result["count_min"])
        self.assertIsNone(result["count_max"])

    def test_unknown_sidemen(self):
        result = self.parse(
            "unknown sidemen."
        )

        self.assertEqual(
            result["status"],
            "parsed_group",
        )
        self.assertEqual(
            result["group_type"],
            "unknown_sidemen",
        )
        self.assertEqual(result["names"], [])

    def test_unspecified_others(self):
        result = self.parse(
            "and others."
        )

        self.assertEqual(
            result["status"],
            "parsed_group",
        )
        self.assertEqual(
            result["group_type"],
            "unspecified_others",
        )

    def test_group_number_condition(self):
        result = self.parse(
            "unidentified musicians, #1-3."
        )

        self.assertEqual(
            result["status"],
            "parsed_group",
        )
        self.assertEqual(
            result["numbers"],
            [1, 2, 3],
        )
        self.assertEqual(
            result["number_spec_raw"],
            "1-3",
        )

    def test_credit_name_preserved(self):
        result = self.parse(
            'as by "Example Credit": '
            "Example Person, piano."
        )

        self.assertEqual(
            result["status"],
            "parsed_credit",
        )
        self.assertEqual(
            result["credit_name_raw"],
            "Example Credit",
        )
        self.assertEqual(
            result["credit_type"],
            "as_by",
        )
        self.assertEqual(
            result["names"],
            ["Example Person"],
        )

    def test_possible_brief_annotation(self):
        result = self.parse(
            "Possibly also present and heard briefly: "
            "Example Person, trumpet."
        )

        self.assertEqual(
            result["status"],
            "parsed_annotation",
        )
        self.assertEqual(
            result["annotation_type"],
            "heard_briefly",
        )
        self.assertEqual(
            result["certainty"],
            "possible",
        )
        self.assertTrue(
            result["context_review_required"]
        )

    def test_generic_group_role(self):
        result = self.parse(
            "Band, vocal #5."
        )

        self.assertEqual(
            result["status"],
            "parsed_group_role",
        )
        self.assertEqual(
            result["group_type"],
            "generic_ensemble",
        )
        self.assertEqual(result["names"], [])
        self.assertEqual(
            result["roles"][0]["numbers"],
            [5],
        )

    def test_counted_roles_composite(self):
        result = self.parse(
            "1 oboe, 3 violins, 1 viola, "
            "1 cello, 1 harp, "
            "Jimmy Mundy, arranger."
        )

        self.assertEqual(
            result["status"],
            "parsed_composite",
        )
        self.assertEqual(result["names"], [])
        self.assertEqual(result["roles"], [])

        components = result["components"]

        self.assertEqual(len(components), 6)
        self.assertEqual(
            [
                component["count_min"]
                for component in components[:5]
            ],
            [1, 3, 1, 1, 1],
        )
        self.assertEqual(
            components[-1]["names"],
            ["Jimmy Mundy"],
        )
        self.assertEqual(
            components[-1]["roles"][0]["role"],
            "arranger",
        )

    def test_stage8_compound_roles_and_modifiers(self):
        cases = [
            ('Sample Zeta, rhythm guitar, solo guitar, instrumental arrangements', 'Sample Zeta', [('guitar', ['rhythm']), ('guitar', ['solo']), ('instrumental arrangements', [])]),
            ('Sample Eta, solo keyboards, synthesizer, synthesizer bass', 'Sample Eta', [('keyboards', ['solo']), ('synthesizer', []), ('synthesizer bass', [])]),
            ('Sample Theta, Pro Tools editing and sound design', 'Sample Theta', [('Pro Tools editing', []), ('sound design', [])]),
            ('Sample Iota Kappa, drum programming, instrumental arrangements, synthesizer bass', 'Sample Iota Kappa', [('drum programming', []), ('instrumental arrangements', []), ('synthesizer bass', [])]),
            ('Sample Iota Kappa, keyboards, bass, string arrangements, instrumental arrangements, vocal arrangements, drum programming', 'Sample Iota Kappa', [(r, []) for r in ('keyboards', 'bass', 'string arrangements', 'instrumental arrangements', 'vocal arrangements', 'drum programming')]),
            ('Sample Zeta, acoustic guitar, solo acoustic guitar, string arrangements, instrumental arrangements, vocal arrangements', 'Sample Zeta', [('acoustic guitar', []), ('acoustic guitar', ['solo']), ('string arrangements', []), ('instrumental arrangements', []), ('vocal arrangements', [])]),
            ('Example Person, rhythm arrangements, lead bass, solo electric piano', 'Example Person', [('rhythm arrangements', []), ('lead bass', []), ('electric piano', ['solo'])]),
        ]
        for raw, name, expected in cases:
            with self.subTest(raw=raw):
                result = self.parse(raw)
                self.assertEqual(result['status'], 'parsed')
                self.assertEqual(result['names'], [name])
                self.assertEqual([(r['role'], r.get('additional_information', [])) for r in result['roles']], expected)

    def test_stage8_ambiguous_boundaries_and_and(self):
        from common_json.adapters.jazzdisco import add_personnel_reviews
        from jdl.personnel.personnel_syntax import recognize_sequence
        result = self.parse('Sample Lambda, alto, solo sax')
        self.assertEqual(result['names'], ['Sample Lambda'])
        self.assertEqual([r['role'] for r in result['roles']], ['alto sax', 'sax'])
        add_personnel_reviews(result, self.roles)
        self.assertIn({'code': 'role_completion_ambiguous', 'text_raw': 'alto', 'role_index': 0}, result['review_items'])
        for raw in ('Person One, alto, piano', 'Person One, rhythm unlisted, piano', 'Person One, piano and organ #1'):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    recognize_sequence(raw, self.roles)
        deferred = parse_candidate(self.make_candidate('Person One and Person Two, trumpet'), self.roles)
        self.assertEqual(deferred['status'], 'deferred')
        result = self.parse('Sample Mu, Sample Nu, trumpet')
        self.assertEqual(result['names'], ['Sample Mu', 'Sample Nu'])

    def test_stage8_explicit_user_modifier_vocabulary(self):
        from jdl.personnel.role_recognition import RoleVocabulary, recognize_role, standard_modifiers
        from jdl.personnel.modifier_dictionary import load_standard_dictionary, merge_modifier_dictionaries
        modifiers = merge_modifier_dictionaries(load_standard_dictionary(), {'version': 1, 'entries': [{'modifier': 'overdubbed', 'aliases': ['overdub take']}]})
        roles = RoleVocabulary(self.roles, modifiers)
        result = parse_candidate(self.make_candidate('Example Person, overdub take solo acoustic guitar'), roles)
        self.assertEqual(result['names'], ['Example Person'])
        self.assertEqual(result['roles'][0]['role'], 'acoustic guitar')
        self.assertEqual(result['roles'][0]['additional_information'], ['overdubbed', 'solo'])
        self.assertEqual(result['roles'][0]['role_raw'], 'overdub take solo acoustic guitar')
        self.assertIsNone(recognize_role('overdub take guitar', self.roles))
        self.assertNotIn('overdub take', roles)
        self.assertNotIn('overdub take', standard_modifiers())
        custom = dict(self.roles, **{'rhythm guitar': {'role': 'rhythm guitar', 'category': 'strings'}})
        self.assertEqual(recognize_role('rhythm guitar', RoleVocabulary(custom, modifiers)), custom['rhythm guitar'])
        custom['pro tools editing and sound design'] = {'role': 'Pro Tools editing and sound design', 'category': 'other'}
        result = parse_candidate(self.make_candidate('Sample Theta, Pro Tools editing and sound design'), RoleVocabulary(custom, modifiers))
        self.assertEqual(result['roles'], [custom['pro tools editing and sound design']])

    def test_role_dictionary_unchanged(self):
        snapshot = deepcopy(self.roles)

        for text in (
            "Example Person, piano.",
            "possibly Example Person, trumpet.",
            "Person One or Person Two, bass.",
            "unidentified musicians.",
            "Band, vocal #5.",
        ):
            self.parse(text)

        self.assertEqual(
            self.roles,
            snapshot,
        )

    def test_pipeline_deterministic(self):
        for text in (
            "Example Person, piano.",
            "Example Person, piano #1-3.",
            "possibly Example Person, trumpet.",
            "Person One or Person Two, bass.",
            "unidentified musicians.",
            "Band, vocal #5.",
        ):
            with self.subTest(text=text):
                self.assertEqual(
                    self.parse(text),
                    self.parse(text),
                )


class PersonnelLinkTests(unittest.TestCase):
    def make_session(
        self,
        source_id,
        body,
        title="Example Quartet",
    ):
        return (
            f'<h3><a name="{source_id}">'
            f'{title}</a></h3>'
            f'{body}'
        )

    def make_table(self, *matrices):
        rows = "".join(
            f"<tr><td>{matrix}</td>"
            f"<td>Example Tune {index}</td>"
            f"<td>-</td></tr>"
            for index, matrix in enumerate(
                matrices,
                start=1,
            )
        )

        return f"<table>{rows}</table>"

    def build_data(self, *session_html):
        html = (
            '<div id="discography-data">'
            "<h2>1940</h2>"
            + "".join(session_html)
            + "</div>"
        )

        soup = BeautifulSoup(html, "lxml")
        sessions = extract_sessions(soup)
        metadata = extract_metadata(sessions)

        references = resolve_references(
            sessions,
            metadata,
        )

        tables = analyze_recording_tables(
            sessions
        )

        links = build_recording_personnel_links(
            metadata,
            references,
        )

        return (
            sessions,
            metadata,
            references,
            tables,
            links,
        )

    def make_condition(
        self,
        numbers,
        source_id="400101",
        block_number=1,
    ):
        number_spec = ",".join(
            str(number)
            for number in numbers
        )

        return {
            "source_id": source_id,
            "block_number": block_number,
            "segment_number": 1,
            "condition_number": 1,
            "text_raw": (
                f"Example Person, piano "
                f"#{number_spec}."
            ),
            "personnel_status": "parsed_conditions",
            "context_review_required": False,
            "role": "piano",
            "number_spec_raw": number_spec,
            "numbers": list(numbers),
        }

    def make_direct_data(self, *matrices):
        return self.build_data(
            self.make_session(
                "400101",
                "<p>Example Person, piano.</p>"
                '<p class="date">January 1, 1940</p>'
                + self.make_table(*matrices),
            )
        )

    def test_direct_personnel_link(self):
        _, _, _, _, links = self.make_direct_data(
            "M100"
        )

        self.assertEqual(len(links), 1)

        link = links[0]

        self.assertEqual(
            link["link_status"],
            "direct",
        )
        self.assertEqual(
            link["target_source_id"],
            "400101",
        )
        self.assertEqual(
            link["target_block_number"],
            1,
        )
        self.assertEqual(
            link["recording_block_number"],
            3,
        )

    def test_personnel_scope_changes(self):
        _, _, _, _, links = self.build_data(
            self.make_session(
                "400101",
                "<p>Person One, piano.</p>"
                + self.make_table("M100")
                + "<p>Person Two, trumpet.</p>"
                + self.make_table("M101"),
            )
        )

        self.assertEqual(len(links), 2)
        self.assertEqual(
            [
                link["target_block_number"]
                for link in links
            ],
            [1, 3],
        )

    def test_personnel_not_carried_to_next_session(self):
        _, _, _, _, links = self.build_data(
            self.make_session(
                "400101",
                "<p>Example Person, piano.</p>"
                + self.make_table("M100"),
            ),
            self.make_session(
                "400102",
                self.make_table("M101"),
            ),
        )

        self.assertEqual(
            links[0]["link_status"],
            "direct",
        )
        self.assertEqual(
            links[1]["link_status"],
            "unresolved",
        )
        self.assertIsNone(
            links[1]["target_source_id"]
        )

    def test_same_personnel_within_session(self):
        _, _, references, _, links = self.build_data(
            self.make_session(
                "400101",
                "<p>Example Person, piano.</p>"
                + self.make_table("M100")
                + "<p>same personnel.</p>"
                + self.make_table("M101"),
            )
        )

        self.assertEqual(len(references), 1)

        reference = references[0]

        self.assertEqual(
            reference["scope"],
            "within_session",
        )
        self.assertEqual(
            reference["status"],
            "candidate",
        )
        self.assertEqual(
            reference["target_block_number"],
            1,
        )
        self.assertEqual(
            links[1]["link_status"],
            "reference_candidate",
        )

    def test_same_personnel_previous_session(self):
        _, _, references, _, links = self.build_data(
            self.make_session(
                "400101",
                "<p>Example Person, piano.</p>"
                + self.make_table("M100"),
            ),
            self.make_session(
                "400102",
                "<p>same personnel.</p>"
                + self.make_table("M101"),
            ),
        )

        reference = references[0]

        self.assertEqual(
            reference["scope"],
            "between_sessions",
        )
        self.assertEqual(
            reference["status"],
            "candidate",
        )
        self.assertEqual(
            reference["target_source_id"],
            "400101",
        )
        self.assertEqual(
            links[1]["link_status"],
            "reference_candidate",
        )

    def test_long_personnel_reference_chain_and_title_variation(self):
        original = self.make_session("400101", "<p>Person One, piano.</p>"
                                     + self.make_table("M0"), title="Example Trio")
        continuation = [self.make_session(f"session-{n}", "<p>same personnel.</p>"
                        + self.make_table(f"M{n}"), title=" The EXAMPLE  Trio " if n % 2 else "Example Trio")
                        for n in range(1, 27)]
        sessions, metadata, refs, _, links = self.build_data(original, *continuation)
        self.assertEqual(len(refs), 26)
        self.assertTrue(all(r["status"] == "candidate" and r["target_source_id"] == "400101"
                            and r["target_block_number"] == 1 for r in refs))
        self.assertTrue(all(l["link_status"] == "reference_candidate" for l in links[1:]))
        self.assertEqual(len(sessions), 27)
        self.assertEqual(len(links), 27)

    def test_mixed_reference_chain_resets_on_new_personnel(self):
        table = self.make_table("M0")
        _, _, refs, _, links = self.build_data(
            self.make_session("400101", "<p>Person One, piano.</p>" + table),
            self.make_session("400102", "<p>same personnel.</p>" + table
                              + "<p>same session.</p>" + table
                              + "<p>Person Two, bass.</p>" + table
                              + "<p>same session.</p>" + table),
        )
        self.assertEqual([(r["target_source_id"], r["target_block_number"]) for r in refs],
                         [("400101", 1), ("400101", 1), ("400102", 5)])
        self.assertEqual([l["target_block_number"] for l in links], [1, 1, 1, 5, 5])
        self.assertTrue(all(r["status"] == "candidate" for r in refs))

    def test_reference_boundary_and_review_propagation(self):
        table = self.make_table("M0")
        _, _, refs, _, links = self.build_data(
            self.make_session("400101", "<p>Person One, piano.</p>" + table),
            self.make_session("400102", "<p>same personnel.</p>" + table, title="Different"),
            self.make_session("400103", "<p>same personnel.</p>" + table, title="Different"),
            self.make_session("400104", "<p>same personnel except unknown.</p>" + table
                              + "<p>same session.</p>" + table),
            self.make_session("400105", "<p>same personnel.</p>" + table),
            self.make_session("400106", "<p>Person Two, bass.</p>" + table
                              + "<p>same other.</p>" + table + "<p>same session.</p>" + table),
        )
        self.assertEqual([r["status"] for r in refs], ["review_required"] * 2 + ["unresolved"] * 5)
        self.assertIn("Session titles differ", refs[1]["review_reasons"])
        self.assertTrue(all(r["target_source_id"] is None for r in refs[2:]))
        self.assertEqual(links[-2]["link_status"], "unresolved")
        self.assertEqual(links[-1]["link_status"], "unresolved")

    def test_numbered_conditions_remain_at_original_recordings(self):
        table = self.make_table("1. M0", "2. M1")
        _, _, refs, tables, links = self.build_data(
            self.make_session("400101", "<p>Person One, piano #1.</p>" + table),
            self.make_session("400102", "<p>same personnel.</p>" + table
                              + "<p>same session.</p>" + table),
        )
        condition = self.make_condition([1])
        results, impacts = build_condition_links([condition], tables, links)
        self.assertTrue(all(r["status"] == "review_required" for r in refs))
        self.assertEqual(len(impacts), 2)
        self.assertTrue(all(i["status"] == "review_required" and "recording_candidates" not in i for i in impacts))
        self.assertEqual({r["source_id"] for r in results[0]["recording_candidates"]}, {"400101"})

    def test_different_session_title_requires_review(self):
        _, _, references, _, links = self.build_data(
            self.make_session(
                "400101",
                "<p>Example Person, piano.</p>"
                + self.make_table("M100"),
                title="Example Quartet",
            ),
            self.make_session(
                "400102",
                "<p>same personnel.</p>"
                + self.make_table("M101"),
                title="Example Quintet",
            ),
        )

        self.assertEqual(
            references[0]["status"],
            "review_required",
        )
        self.assertIn(
            "Session titles differ",
            references[0]["review_reasons"],
        )
        self.assertEqual(
            links[1]["link_status"],
            "review_required",
        )

    def test_same_session_cross_session_review(self):
        _, _, references, _, _ = self.build_data(
            self.make_session(
                "400101",
                "<p>Example Person, piano.</p>"
                + self.make_table("M100"),
            ),
            self.make_session(
                "400102",
                "<p>same session.</p>"
                + self.make_table("M101"),
            ),
        )

        self.assertEqual(
            references[0]["status"],
            "review_required",
        )
        self.assertIn(
            "Cross-session identity requires review",
            references[0]["review_reasons"],
        )

    def test_multiple_previous_blocks_require_review(self):
        _, _, references, _, _ = self.build_data(
            self.make_session(
                "400101",
                "<p>Person One, piano.</p>"
                + self.make_table("M100")
                + "<p>Person Two, trumpet.</p>"
                + self.make_table("M101"),
            ),
            self.make_session(
                "400102",
                "<p>same personnel.</p>"
                + self.make_table("M102"),
            ),
        )

        reference = references[0]

        self.assertEqual(
            reference["status"],
            "review_required",
        )
        self.assertEqual(
            reference["candidate_count"],
            2,
        )
        self.assertIn(
            "Multiple personnel blocks "
            "in previous session",
            reference["review_reasons"],
        )

    def test_reference_without_previous_session(self):
        _, _, references, _, _ = self.build_data(
            self.make_session(
                "400101",
                "<p>same personnel.</p>"
                + self.make_table("M100"),
            )
        )

        self.assertEqual(
            references[0]["status"],
            "unresolved",
        )
        self.assertIsNone(
            references[0]["target_source_id"]
        )

    def test_reference_cannot_cross_section(self):
        _, _, references, _, _ = self.build_data(
            self.make_session(
                "400101",
                "<p>Example Person, piano.</p>"
                + self.make_table("M100"),
            ),
            "<h2>1941</h2>"
            + self.make_session(
                "410101",
                "<p>same personnel.</p>"
                + self.make_table("M101"),
            ),
        )

        self.assertEqual(
            references[0]["status"],
            "unresolved",
        )
        self.assertIn(
            "Reference crosses section boundary",
            references[0]["review_reasons"],
        )

    def test_numbered_reference_requires_review(self):
        _, _, references, _, _ = self.build_data(
            self.make_session(
                "400101",
                "<p>Example Person, piano #1.</p>"
                + self.make_table("1. M100"),
            ),
            self.make_session(
                "400102",
                "<p>same personnel.</p>"
                + self.make_table("1. M101"),
            ),
        )

        self.assertEqual(
            references[0]["status"],
            "review_required",
        )
        self.assertIn(
            "Numbered personnel conditions",
            references[0]["review_reasons"],
        )

    def test_explicit_number_match(self):
        _, _, _, tables, links = self.make_direct_data(
            "3. M100",
            "7. M101",
        )

        results, impacts = build_condition_links(
            [self.make_condition([7])],
            tables,
            links,
        )

        result = results[0]

        self.assertEqual(
            result["status"],
            "matched",
        )
        self.assertEqual(
            result["matched_numbers"],
            [7],
        )
        self.assertEqual(
            len(result["recording_candidates"]),
            1,
        )
        self.assertEqual(
            result["recording_candidates"][0]["row_number"],
            2,
        )
        self.assertEqual(impacts, [])

    def test_row_number_not_used_as_fallback(self):
        _, _, _, tables, links = self.make_direct_data(
            "M100",
            "M101",
        )

        results, _ = build_condition_links(
            [self.make_condition([2])],
            tables,
            links,
        )

        self.assertEqual(
            results[0]["missing_numbers"],
            [2],
        )
        self.assertEqual(
            results[0]["recording_candidates"],
            [],
        )
        self.assertNotEqual(
            results[0]["status"],
            "matched",
        )

    def test_duplicate_explicit_number_is_ambiguous(self):
        _, _, _, tables, links = self.make_direct_data(
            "1. M100",
            "1. M101",
        )

        results, _ = build_condition_links(
            [self.make_condition([1])],
            tables,
            links,
        )

        self.assertEqual(
            results[0]["ambiguous_numbers"],
            [1],
        )
        self.assertEqual(
            results[0]["matched_numbers"],
            [],
        )
        self.assertNotEqual(
            results[0]["status"],
            "matched",
        )

    def test_condition_does_not_cross_personnel_blocks(self):
        _, _, _, tables, links = self.build_data(
            self.make_session(
                "400101",
                "<p>Person One, piano.</p>"
                + self.make_table("1. M100")
                + "<p>Person Two, trumpet.</p>"
                + self.make_table("2. M101"),
            )
        )

        results, _ = build_condition_links(
            [self.make_condition([2])],
            tables,
            links,
        )

        self.assertEqual(
            results[0]["missing_numbers"],
            [2],
        )
        self.assertEqual(
            results[0]["recording_candidates"],
            [],
        )

    def test_condition_not_inherited_by_reference(self):
        _, _, _, tables, links = self.build_data(
            self.make_session(
                "400101",
                "<p>Example Person, piano #1.</p>"
                + self.make_table("1. M100"),
            ),
            self.make_session(
                "400102",
                "<p>same personnel.</p>"
                + self.make_table("1. M101"),
            ),
        )

        results, impacts = build_condition_links(
            [self.make_condition([1])],
            tables,
            links,
        )

        candidates = results[0]["recording_candidates"]

        self.assertEqual(len(candidates), 1)
        self.assertEqual(
            candidates[0]["source_id"],
            "400101",
        )
        self.assertEqual(len(impacts), 1)
        self.assertEqual(
            impacts[0]["source_id"],
            "400102",
        )
        self.assertEqual(
            impacts[0]["status"],
            "review_required",
        )

    def test_condition_without_direct_table(self):
        _, _, _, tables, links = self.make_direct_data(
            "1. M100"
        )

        results, _ = build_condition_links(
            [
                self.make_condition(
                    [1],
                    source_id="missing-session",
                )
            ],
            tables,
            links,
        )

        self.assertEqual(
            results[0]["status"],
            "review_required",
        )
        self.assertEqual(
            results[0]["missing_numbers"],
            [1],
        )
        self.assertEqual(
            results[0]["recording_candidates"],
            [],
        )

    def test_duplicate_table_identity_rejected(self):
        _, _, _, tables, links = self.make_direct_data(
            "1. M100"
        )

        with self.assertRaises(ValueError):
            build_indexes(
                tables + deepcopy(tables),
                links,
            )

    def test_missing_recording_table_rejected(self):
        _, _, _, _, links = self.make_direct_data(
            "1. M100"
        )

        with self.assertRaises(ValueError):
            build_indexes([], links)

    def test_duplicate_session_identity_rejected(self):
        sessions, metadata, _, _, _ = (
            self.make_direct_data("M100")
        )

        with self.assertRaises(ValueError):
            resolve_references(
                sessions + deepcopy(sessions),
                metadata,
            )

    def test_reference_and_link_inputs_not_mutated(self):
        sessions, metadata, references, _, _ = (
            self.make_direct_data("M100")
        )

        snapshot = deepcopy(
            (sessions, metadata, references)
        )

        resolve_references(sessions, metadata)

        build_recording_personnel_links(
            metadata,
            references,
        )

        self.assertEqual(
            (sessions, metadata, references),
            snapshot,
        )

    def test_condition_inputs_not_mutated(self):
        _, _, _, tables, links = self.make_direct_data(
            "1. M100"
        )

        conditions = [self.make_condition([1])]

        snapshot = deepcopy(
            (conditions, tables, links)
        )

        build_condition_links(
            conditions,
            tables,
            links,
        )

        self.assertEqual(
            (conditions, tables, links),
            snapshot,
        )

    def test_condition_linking_is_deterministic(self):
        _, _, _, tables, links = self.make_direct_data(
            "1. M100",
            "2. M101",
        )

        conditions = [
            self.make_condition([1, 2])
        ]

        first = build_condition_links(
            conditions,
            tables,
            links,
        )

        second = build_condition_links(
            conditions,
            tables,
            links,
        )

        self.assertEqual(first, second)


class NumberSpecificationTests(unittest.TestCase):
    def test_valid_numbers(self):
        for raw, expected in (("3", [3]), ("1,3,5", [1,3,5]), ("2-5", [2,3,4,5]), ("1,3-5,8", [1,3,4,5,8]), ("5,1,3", [1,3,5]), ("1,1,2-4,3", [1,2,3,4]), ("1,10000", [1,10000])):
            with self.subTest(raw=raw):
                self.assertEqual(parse_number_spec(raw), expected)

    def test_invalid_numbers(self):
        for raw in ("0", "-1", "10001", "5-2", "abc"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    parse_number_spec(raw)


class PersonnelV020IntegrationTests(unittest.TestCase):
    def test_generation_reconstruction_and_storage(self):
        import json
        import tempfile
        from pathlib import Path
        from common_json.adapters.jazzdisco import build_datasets
        from common_json.generation import generate_document
        from common_json.reconstruct import reconstruct
        from common_json.source_config import SourceConfig
        from common_json.validation import validate
        from jdl.personnel.role_dictionary import load_role_dictionary
        from jdl.storage import initialize_database, import_document

        rows = ''.join(f'<tr><td>{i}. M{i}</td><td>Tune</td><td>-</td></tr>'
                       for i in range(1, 6))
        raw = ('<div id="discography-data"><h2>Test</h2>'
               '<h3><a name="400101">Test session</a></h3>'
               '<p>Sample Xi, A/K/A "The Sample Alias", bass; '
               'Sample Omicron, right electric piano; '
               'Sample Pi, tenor, baritone sax #1-3,5.</p>'
               '<p class="date">January 1, 1940</p><table>'
               + rows + '</table></div>').encode()
        source = SourceConfig('test', 'test', 'Test', 'test', 'Test',
                              'artist', Path('unused'), 'https://example.com/test')
        document = generate_document(raw, source, standard_only=True)
        self.assertEqual(document['schema_version'], '0.3.0')
        validate(document)
        alias, qualified, scoped = document['personnel_segments']
        self.assertEqual(alias['names'], ['Sample Xi'])
        self.assertEqual(alias['person_aliases'][0]['alias'], 'The Sample Alias')
        self.assertEqual(qualified['roles'][0]['additional_information'], ['right'])
        self.assertNotIn('review_items', qualified)
        self.assertEqual(scoped['names'], ['Sample Pi'])
        self.assertEqual([(r['role'], r['numbers']) for r in scoped['roles']],
                         [('tenor sax', [1, 2, 3, 5]), ('baritone sax', [1, 2, 3, 5])])
        self.assertEqual([c['role_index'] for c in document['personnel_conditions']], [0, 1])
        for link in document['personnel_condition_links']:
            self.assertEqual(link['matched_numbers'], [1, 2, 3, 5])
        dictionary = load_role_dictionary(standard_only=True)
        from jdl.personnel.modifier_dictionary import load_modifier_dictionary
        from jdl.personnel.role_recognition import RoleVocabulary
        mods = load_modifier_dictionary(standard_only=True)
        datasets, _ = build_datasets(raw, roles=RoleVocabulary(dictionary.roles, mods.modifiers, mods.person_modifiers), structured_reviews=True)
        self.assertEqual(reconstruct(document), datasets)
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / 'test.db'
            path = Path(directory) / 'test.json'
            initialize_database(db)
            path.write_text(json.dumps(document), encoding='utf-8')
            self.assertEqual(import_document(db, path).status, 'imported_new_source')

    def test_stage8_compound_personnel_document(self):
        from pathlib import Path
        from common_json.generation import generate_document
        from common_json.source_config import SourceConfig
        from common_json.validation import validate
        raw = ('<div id="discography-data"><h2>Test</h2>'
               '<h3><a name="400101">Test session</a></h3>'
               '<p>Sample Lambda, alto, solo sax; '
               'Sample Zeta, rhythm guitar, solo guitar, instrumental arrangements; '
               'Sample Theta, Pro Tools editing and sound design.</p>'
               '<p class="date">January 1, 1940</p><table>'
               '<tr><td>1. M1</td><td>Tune</td><td>-</td></tr>'
               '</table></div>').encode()
        source = SourceConfig('test', 'test', 'Test', 'test', 'Test',
                              'artist', Path('unused'), 'https://example.com/test')
        doc = generate_document(raw, source, standard_only=True)
        validate(doc)
        michael, randy, kevin = doc['personnel_segments']
        self.assertEqual(michael['names'], ['Sample Lambda'])
        self.assertIn('role_completion_ambiguous', [r['code'] for r in michael['review_items']])
        self.assertEqual(randy['names'], ['Sample Zeta'])
        self.assertEqual([r.get('additional_information', []) for r in randy['roles']], [['rhythm'], ['solo'], []])
        self.assertEqual(kevin['names'], ['Sample Theta'])
        self.assertEqual([r['role'] for r in kevin['roles']], ['Pro Tools editing', 'sound design'])

    def test_repeated_anchor_remains_unconfirmed_by_default(self):
        from jdl.personnel.personnel_syntax import recognize_sequence
        from jdl.personnel.parse_personnel_conditions import apply_condition_groups
        roles = load_roles()
        _, _, sequence = recognize_sequence(
            'Sample Rho, piano #1-10,16, trumpet, piano #14,15', roles)
        self.assertIsNone(apply_condition_groups(sequence, roles)[1]['numbers'])
        trial = apply_condition_groups(sequence, roles, allow_repeated_anchor=True)
        self.assertEqual(trial[1]['numbers'], [14, 15])


class ModifierSnapshotIntegrationTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from dataclasses import replace
        from pathlib import Path
        from jdl.paths import resolve_paths
        from common_json.source_config import SourceConfig
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.paths = replace(resolve_paths(), config_root=self.root / 'config')
        self.source = SourceConfig('test', 'test', 'Test', 'test', 'Test',
                                   'artist', Path('unused'), 'https://example.com/test')
        self.raw = (b'<div id="discography-data"><h2>Test</h2>'
                    b'<h3><a name="400101">Test session</a></h3>'
                    b'<p>Person One, overdub take solo acoustic guitar; Person Two, tpt.</p>'
                    b'<p class="date">January 1, 1940</p><table>'
                    b'<tr><td>1. M1</td><td>Tune</td><td>-</td></tr>'
                    b'</table></div>')

    def generate(self, **kwargs):
        from common_json.generation import generate_document
        return generate_document(self.raw, self.source, paths=self.paths, **kwargs)

    def register(self):
        from jdl.personnel import user_modifier_dictionary as modifiers
        from jdl.personnel import user_role_dictionary as roles
        rev = modifiers.add_user_entry({'modifier': 'overdubbed', 'aliases': ['overdub take']},
                                       expected_revision='missing', paths=self.paths)
        roles.add_user_entry({'role': 'trumpet', 'category': 'brass', 'aliases': ['tpt']},
                             expected_revision='missing', paths=self.paths)
        return rev

    def test_generation_uses_both_dictionaries_and_records_exact_snapshot(self):
        from common_json.validation import validate
        from common_json.reconstruct import reconstruct
        from common_json.adapters.jazzdisco import build_datasets
        from jdl.personnel.role_dictionary import load_role_dictionary
        from jdl.personnel.modifier_dictionary import load_modifier_dictionary
        from jdl.personnel.role_recognition import RoleVocabulary
        from jdl.personnel import user_modifier_dictionary as store
        before = self.generate()
        self.assertFalse(before['extensions']['modifier_dictionary']['user']['present'])
        self.assertFalse(self.paths.user_modifier_dictionary_path.exists())
        rev = self.register()
        doc = self.generate()
        validate(doc)
        self.assertEqual(doc, self.generate())
        person, other = doc['personnel_segments']
        self.assertEqual(person['names'], ['Person One'])
        self.assertEqual(person['roles'][0]['role'], 'acoustic guitar')
        self.assertEqual(person['roles'][0]['additional_information'], ['overdubbed', 'solo'])
        self.assertEqual(other['roles'][0]['role'], 'trumpet')
        roles = load_role_dictionary(paths=self.paths)
        modifiers = load_modifier_dictionary(paths=self.paths)
        self.assertEqual(doc['extensions']['role_dictionary'], roles.snapshot())
        self.assertEqual(doc['extensions']['modifier_dictionary'], modifiers.snapshot())
        datasets, _ = build_datasets(self.raw, roles=RoleVocabulary(roles.roles, modifiers.modifiers, modifiers.person_modifiers), structured_reviews=True)
        self.assertEqual(reconstruct(doc), datasets)
        self.assertEqual(before, self.generate(standard_only=True))
        store.delete_user_entry('overdubbed', expected_revision=rev, paths=self.paths)
        validate(doc)
        self.assertNotEqual(doc['extensions']['modifier_dictionary'], self.generate()['extensions']['modifier_dictionary'])

    def test_optional_extension_validation_and_history(self):
        import copy
        from common_json.errors import CommonJSONError
        from common_json.serialization import canonical
        from common_json.validation import validate
        from common_json.reconstruct import reconstruct
        from jdl.personnel.role_dictionary import canonical_bytes, digest
        from jdl.storage import initialize_database, import_document, list_documents, list_snapshots, activate_document
        # Explicit Stage 8-compatible fixture: historical review behavior,
        # v1 snapshot and v0.2 schema, not a downgraded v0.3 document.
        from common_json.adapters.jazzdisco import build_datasets
        from common_json.transform import transform_review
        from jdl.personnel.modifier_dictionary import build_dictionary_snapshot
        from jdl.personnel.role_dictionary import load_role_dictionary
        from jdl.personnel.role_recognition import RoleVocabulary
        old_roles = load_role_dictionary(standard_only=True)
        old_standard = canonical_bytes({'version': 1, 'entries': ['left', 'overdubbed', 'rhythm', 'right', 'solo']})
        old_snapshot = build_dictionary_snapshot(old_standard, None, snapshot_version=1)
        old_data, old_results = build_datasets(self.raw, roles=RoleVocabulary(old_roles.roles, {'solo': 'solo'}), structured_reviews=True)
        old = transform_review(old_data, recording_results=old_results, raw=self.raw,
            document_key=self.source.document_key, name=self.source.name, source=self.source,
            dictionary_snapshot=old_roles.snapshot(), modifier_dictionary_snapshot=old_snapshot)
        self.assertEqual(old['schema_version'], '0.2.0')
        validate(old)
        optional = copy.deepcopy(old)
        del optional['extensions']['modifier_dictionary']
        validate(optional)
        self.assertEqual(reconstruct(old), reconstruct(optional))
        self.register()
        new = self.generate()
        snapshot = new['extensions']['modifier_dictionary']
        for field, value in [('effective_sha256', '0'*64), ('snapshot_version', 1), ('user', {'present': False, 'content': {}}), ('standard', None)]:
            bad = copy.deepcopy(new)
            bad['extensions']['modifier_dictionary'][field] = value
            with self.subTest(field=field), self.assertRaises(CommonJSONError):
                validate(bad)
        bad = copy.deepcopy(new)
        bad['extensions']['modifier_dictionary']['user']['content']['entries'][0]['aliases'].append('changed')
        with self.assertRaises(CommonJSONError):
            validate(bad)
        # Recompute the content hash: a changed vocabulary still fails the effective hash check.
        user = bad['extensions']['modifier_dictionary']['user']
        user['sha256'] = digest(canonical_bytes(user['content']))
        with self.assertRaises(CommonJSONError):
            validate(bad)
        self.assertEqual(new['extensions']['modifier_dictionary'], snapshot)
        legacy = copy.deepcopy(new)
        del legacy['extensions']['modifier_dictionary']
        with self.assertRaises(CommonJSONError):
            validate(legacy)
        db = self.root / 'test.db'
        initialize_database(db)
        path = self.root / 'old.json'
        path.write_text(canonical(old), encoding='utf-8')
        a = import_document(db, path)
        path2 = self.root / 'new.json'
        path2.write_text(canonical(new), encoding='utf-8')
        b = import_document(db, path2)
        source = a.source_document_id
        self.assertEqual(b.source_document_id, source)
        self.assertEqual(len(list_snapshots(db, source)), 1)
        self.assertEqual([r['active'] for r in list_documents(db, source)], [1, 0])
        activate_document(db, source, b.common_json_document_id)
        self.assertEqual([r['active'] for r in list_documents(db, source)], [0, 1])
        activate_document(db, source, a.common_json_document_id)
        self.assertEqual([r['active'] for r in list_documents(db, source)], [1, 0])


class Stage9ScopedPersonnelTests(unittest.TestCase):
    def setUp(self):
        from jdl.personnel.role_recognition import RoleVocabulary, standard_modifiers
        self.roles = RoleVocabulary(load_roles(), standard_modifiers(), {'featuring': 'Featuring', 'feat.': 'Featuring'})

    def parse(self, raw):
        return parse_candidate({'text_raw': raw}, self.roles)

    def test_person_scope_and_raw_alias(self):
        for raw, prefix in [('Featuring Sample Zeta, guitar', 'Featuring'),
                            ('FEAT. Sample Zeta, guitar', 'FEAT.')]:
            with self.subTest(raw=raw):
                result = self.parse(raw)
                self.assertEqual(result['names'], ['Sample Zeta'])
                self.assertEqual(result['person_modifiers'], [{'name':'Sample Zeta','modifier':'Featuring','text_raw':prefix}])
                self.assertEqual(result['text_raw'], raw)
        result = self.parse('Featuring Sample Xi, A/K/A "The Sample Alias", bass')
        self.assertEqual(result['names'], ['Sample Xi'])
        self.assertEqual(result['person_aliases'][0]['name'], 'Sample Xi')
        self.assertEqual(result['person_aliases'][0]['alias'], 'The Sample Alias')
        self.assertEqual(result['person_modifiers'][0]['name'], 'Sample Xi')
        result = self.parse('Feature Person, guitar')
        self.assertEqual(result['names'], ['Feature Person'])
        self.assertNotIn('person_modifiers', result)

    def test_ambiguous_person_scope_and_equipment(self):
        for raw in ('Featuring, guitar', 'Featuring Sample Zeta, Sample Sigma, guitar',
                    'Featuring Sample Zeta and Sample Sigma, guitar',
                    'Featuring guitar, bass', 'Featuring Featuring Name, bass',
                    'Oberheim, guitar', 'Example Name, Oberheim',
                    'Example Name, Other Name, Oberheim, guitar',
                    'Example Name, piano #1, Oberheim',
                    'Example Name, Unknown Instrument, Oberheim, guitar'):
            with self.subTest(raw=raw):
                result = self.parse(raw)
                self.assertIn(result['status'], ('unparsed', 'deferred'))
                self.assertEqual(result['text_raw'], raw)
                self.assertFalse(result['names'])
        result = self.parse('Example Name, Featuring guitar')
        self.assertNotEqual(result['status'], 'parsed')
        result = self.parse('Example Name, solo guitar')
        self.assertEqual(result['roles'][0]['additional_information'], ['solo'])
        self.assertNotIn('person_modifiers', result)

    def test_partial_retains_only_evidenced_roles(self):
        examples = [
            ('Sample Eta, Oberheim, PPG Wave, sound programming',
             'Sample Eta', ['sound programming'], ['Oberheim', 'PPG Wave']),
            ('Sample Mu, trumpet, Oberheim OB-X-2, Yamaha GS2',
             'Sample Mu', ['trumpet'], ['Oberheim OB-X-2', 'Yamaha GS2']),
            ('Example Name, guitar, Moog bass', 'Example Name', ['guitar'], ['Moog bass']),
            ('Example Name, vocal and horn arrangements', 'Example Name',
             ['horn arrangements'], ['vocal and horn arrangements']),
            ('Featuring Sample Zeta, solo guitar, Oberheim', 'Sample Zeta', ['guitar'], ['Oberheim']),
        ]
        for raw, name, roles, unresolved in examples:
            with self.subTest(raw=raw):
                result = self.parse(raw)
                self.assertEqual(result['status'], 'parsed_partial')
                self.assertEqual(result['names'], [name])
                self.assertEqual([r['role'] for r in result['roles']], roles)
                self.assertEqual([r['text_raw'] for r in result['review_items']], unresolved)
                self.assertEqual(result['text_raw'], raw)
                self.assertTrue(result['reason'])
                self.assertFalse(any(r.get('numbers') for r in result['roles']))
        result = self.parse(examples[-1][0])
        self.assertEqual(result['person_modifiers'][0]['name'], 'Sample Zeta')
        self.assertEqual(result['roles'][0]['additional_information'], ['solo'])

    def test_partial_quality_separate_from_complete(self):
        from jdl.personnel.personnel_quality_analysis import analyze_personnel_quality
        raw = 'Sample Eta, Oberheim, sound programming'
        result = parse_candidate(dict(text_raw=raw, source_id='x', block_number=1, segment_number=1), self.roles)
        findings = analyze_personnel_quality([result], self.roles)
        self.assertIn('partial_statement', {x['code'] for x in findings})
        self.assertNotIn('unresolved_statement', {x['code'] for x in findings})
        # Old/legacy recognition is not silently changed.
        legacy = parse_candidate({'text_raw':raw}, load_roles())
        self.assertNotEqual(legacy['status'], 'parsed_partial')

    def test_compound_roles_unique_completion(self):
        for text, roles in [('instrumental and vocal arrangements', ['instrumental arrangements','vocal arrangements']),
                            ('horn and instrumental arrangements',['horn arrangements','instrumental arrangements']),
                            ('Pro Tools editing and sound design',['Pro Tools editing','sound design'])]:
            with self.subTest(text=text):
                result=self.parse('Example Name, '+text)
                self.assertEqual(result['names'], ['Example Name'])
                self.assertEqual([r['role'] for r in result['roles']], roles)
                self.assertEqual(result['text_raw'], 'Example Name, '+text)
        result = self.parse('Example Name, instrumental and vocal arrangements')
        self.assertEqual(result['roles'][0]['role_raw'], 'instrumental')
        for raw in ('Example Name, instrumental and vocal arrangements #1',
                    'Example Name, instrumental and vocal arrangements, piano #2',
                    'Example Name, imaginary and vocal arrangements',
                    'Example Name, vocal and horn arrangements'):
            self.assertNotEqual(self.parse(raw)['status'], 'parsed')

    def test_version3_validation_and_search(self):
        import copy
        import tempfile
        from dataclasses import replace
        from pathlib import Path
        from common_json.generation import generate_document
        from common_json.source_config import SourceConfig
        from common_json.validation import validate
        from common_json.errors import CommonJSONError
        from common_json.reconstruct import reconstruct
        from jdl.paths import resolve_paths
        from jdl.personnel import user_modifier_dictionary as store
        from jdl.search.matching import personnel_matches
        from jdl.search.review_queries import segment_reviews
        raw = (b'<div id="discography-data"><h2>Test</h2>'
               b'<h3><a name="400101">Test session</a></h3>'
               b'<p>FEAT. Sample Zeta, solo guitar; probably Featuring Sample Sigma, vocal; '
               b'Featuring Sample Xi, A/K/A "The Sample Alias", bass; '
               b'Example Name, Oberheim, PPG Wave, sound programming.</p>'
               b'<p class="date">January 1, 1940</p><table>'
               b'<tr><td>1. M1</td><td>Tune</td><td>-</td></tr></table></div>')
        source = SourceConfig('test','test','Test','test','Test','artist',Path('unused'),'https://example.com/test')
        with tempfile.TemporaryDirectory() as temp:
            paths=replace(resolve_paths(),config_root=Path(temp))
            store.add_user_entry({'modifier':'Featuring','aliases':['feat.'],'scope':'person'}, expected_revision='missing',paths=paths)
            doc=generate_document(raw,source,paths=paths)
            validate(doc)
            self.assertEqual(doc['schema_version'], '0.3.0')
            self.assertEqual(len(reconstruct(doc)), 24)
            a,b,c,d=doc['personnel_segments']
            self.assertTrue(personnel_matches(a,'Sample Zeta',None,'exact'))
            self.assertFalse(personnel_matches(a,'Featuring',None,'exact'))
            self.assertEqual(b['certainty'], 'probable')
            self.assertEqual(b['person_modifiers'][0]['name'],'Sample Sigma')
            self.assertTrue(personnel_matches(c,'The Sample Alias',None,'exact'))
            self.assertFalse(list(segment_reviews(a)))
            self.assertEqual(d['status'], 'parsed_partial')
            self.assertTrue(personnel_matches(d,'Example Name','sound programming','exact'))
            self.assertFalse(personnel_matches(d,'Oberheim',None,'exact'))
            self.assertEqual([x['text_raw'] for x in segment_reviews(d)], ['Oberheim', 'PPG Wave'])
            for changes in ({'review_items': []}, {'names': []}, {'roles': []},
                            {'review_items': [{'code':'personnel_boundary','text_raw':'not in source'}]}):
                bad=copy.deepcopy(doc)
                bad['personnel_segments'][-1].update(changes)
                with self.subTest(partial_changes=changes), self.assertRaises(CommonJSONError):
                    validate(bad)
            for changes in ({'name':'Wrong Name'},{'modifier':'solo'},{'text_raw':'Featuring'}):
                bad=copy.deepcopy(doc)
                bad['personnel_segments'][0]['person_modifiers'][0].update(changes)
                with self.subTest(changes=changes), self.assertRaises(CommonJSONError):
                    validate(bad)
