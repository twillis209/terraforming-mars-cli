import io
import json
import unittest
from contextlib import redirect_stdout
from unittest import mock

import tfm


class DoCommandTestCase(unittest.TestCase):
    def submitted_response(self, waiting_for, *command):
        player = {"waitingFor": waiting_for}
        with mock.patch.object(tfm, "get_player", return_value=player), \
                mock.patch.object(tfm, "post_move") as post_move:
            tfm.cmd_do(list(command))
        post_move.assert_called_once()
        self.assertIs(post_move.call_args.kwargs["pre"], player)
        return post_move.call_args.args[0]

    def assert_command_error(self, expected, waiting_for, *command):
        player = {"waitingFor": waiting_for}
        with mock.patch.object(tfm, "get_player", return_value=player), \
                mock.patch.object(tfm, "post_move") as post_move, \
                self.assertRaises(SystemExit) as raised:
            tfm.cmd_do(list(command))
        self.assertEqual(expected, str(raised.exception))
        post_move.assert_not_called()


class WorkflowCommandTests(DoCommandTestCase):
    def initial_cards_prompt(self):
        return {
            "type": "initialCards",
            "title": "Choose your initial cards",
            "options": [
                {
                    "type": "card",
                    "title": {
                        "message": "Select ${0}",
                        "data": [{"value": "corporation"}],
                    },
                    "cards": [{"name": "Ecoline"}, {"name": "Helion"}],
                    "min": 1,
                    "max": 1,
                },
                {
                    "type": "card",
                    "title": {
                        "message": "Select initial cards to ${0}",
                        "data": [{"value": "buy"}],
                    },
                    "cards": [
                        {"name": "Power Plant"},
                        {"name": "Power Grid"},
                        {"name": "Sponsors"},
                    ],
                    "min": 1,
                    "max": 2,
                },
            ],
        }
    def expansion_initial_cards_prompt(self):
        prompt = self.initial_cards_prompt()
        corporation, projects = prompt["options"]
        prelude = {
            "type": "card",
            "title": "Select 2 Prelude cards",
            "cards": [{"name": "Allied Bank"}, {"name": "Early Settlement"},
                      {"name": "Power Generation"}],
            "min": 2,
            "max": 2,
        }
        ceo = {
            "type": "card",
            "title": "Select CEO",
            "cards": [{"name": "Greta Thunberg"}, {"name": "Thomas Edison"}],
            "min": 1,
            "max": 1,
        }
        prompt["options"] = [corporation, prelude, ceo, projects]
        return prompt


    def test_start_emits_complete_initial_cards_response(self):
        response = self.submitted_response(
            self.initial_cards_prompt(), "start", "eco", "Plant", "sponsors"
        )

        self.assertEqual(
            {
                "type": "initialCards",
                "responses": [
                    {"type": "card", "cards": ["Ecoline"]},
                    {"type": "card", "cards": ["Power Plant", "Sponsors"]},
                ],
            },
            response,
        )

    def test_start_preserves_base_game_zero_project_selection(self):
        prompt = self.initial_cards_prompt()
        prompt["options"][1]["min"] = 0

        response = self.submitted_response(prompt, "start", "Helion")

        self.assertEqual(
            {
                "type": "initialCards",
                "responses": [
                    {"type": "card", "cards": ["Helion"]},
                    {"type": "card", "cards": []},
                ],
            },
            response,
        )

    def test_start_partitions_expansion_cards_in_server_option_order(self):
        response = self.submitted_response(
            self.expansion_initial_cards_prompt(), "start", "ECOLINE", "Sponsors",
            "edison", "early", "allied"
        )

        self.assertEqual(
            {
                "type": "initialCards",
                "responses": [
                    {"type": "card", "cards": ["Ecoline"]},
                    {"type": "card", "cards": ["Early Settlement", "Allied Bank"]},
                    {"type": "card", "cards": ["Thomas Edison"]},
                    {"type": "card", "cards": ["Sponsors"]},
                ],
            },
            response,
        )


    def test_start_rejects_duplicate_ambiguous_and_unavailable_selections(self):
        prompt = self.initial_cards_prompt()
        cases = [
            (
                ("start", "Ecoline", "Sponsors", "Sponsors"),
                "do start: card 'Sponsors' was selected more than once",
            ),
            (
                ("start", "Ecoline", "Power"),
                "do start: card 'Power' matches ['Power Plant', 'Power Grid']",
            ),
            (
                ("start", "Tharsis", "Sponsors"),
                "do start: card 'Tharsis' matches nothing",
            ),
        ]
        for command, expected in cases:
            with self.subTest(command=command):
                self.assert_command_error(expected, prompt, *command)


    def test_start_enforces_each_offered_group_cardinality(self):
        cases = [
            (
                ("start", "Ecoline", "Allied Bank", "Greta Thunberg", "Sponsors"),
                "do start: Select 2 Prelude cards requires exactly 2 cards",
            ),
            (
                ("start", "Ecoline", "Allied Bank", "Early Settlement",
                 "Greta Thunberg", "Thomas Edison", "Sponsors"),
                "do start: Select CEO requires exactly 1 card",
            ),
        ]
        for command, expected in cases:
            with self.subTest(command=command):
                self.assert_command_error(
                    expected, self.expansion_initial_cards_prompt(), *command
                )


    def test_choose_with_json_preserves_outer_index_and_caller_nesting(self):
        prompt = {
            "type": "or",
            "title": "Vitor discard wrapper",
            "options": [
                {
                    "type": "or",
                    "title": "Choose a card",
                    "options": [
                        {"type": "option", "title": "First"},
                        {"type": "option", "title": "Second"},
                    ],
                }
            ],
        }
        nested = {
            "type": "or",
            "index": 1,
            "response": {"type": "card", "cards": ["Power Grid"]},
        }

        response = self.submitted_response(
            prompt, "choose", "0", json.dumps(nested)
        )

        self.assertEqual(
            {"type": "or", "index": 0, "response": nested},
            response,
        )

    def test_choose_without_json_traverses_recursive_singleton_groups(self):
        prompt = {
            "type": "or",
            "title": "Outer wrapper",
            "options": [
                {
                    "type": "or",
                    "title": "Choose an action",
                    "options": [
                        {"type": "option", "title": "First"},
                        {
                            "type": "or",
                            "title": "Second wrapper",
                            "options": [
                                {
                                    "type": "or",
                                    "title": "Final wrapper",
                                    "options": [{"type": "option", "title": "Final"}],
                                }
                            ],
                        },
                    ],
                }
            ],
        }

        response = self.submitted_response(prompt, "choose", "1")

        self.assertEqual(
            {
                "type": "or",
                "index": 0,
                "response": {
                    "type": "or",
                    "index": 1,
                    "response": {
                        "type": "or",
                        "index": 0,
                        "response": {
                            "type": "or",
                            "index": 0,
                            "response": {"type": "option"},
                        },
                    },
                },
            },
            response,
        )

    def test_choose_rejects_negative_and_out_of_range_indexes(self):
        prompt = {
            "type": "or",
            "title": "Choose",
            "options": [
                {"type": "option", "title": "One"},
                {"type": "option", "title": "Two"},
            ],
        }
        for index in ("-1", "2"):
            with self.subTest(index=index):
                self.assert_command_error(
                    f"choice index {index} is outside 0..1",
                    prompt,
                    "choose",
                    index,
                )

    def test_named_milestone_and_award_emit_nested_option_responses(self):
        milestone_prompt = {
            "type": "or",
            "title": "Action",
            "options": [
                {"type": "option", "title": "Pass"},
                {
                    "type": "or",
                    "title": "Claim a milestone",
                    "options": [
                        {"type": "option", "title": "Terraformer"},
                        {"type": "option", "title": "Mayor"},
                    ],
                },
            ],
        }
        award_prompt = {
            "type": "or",
            "title": "Action",
            "options": [
                {
                    "type": "or",
                    "title": "Fund an award",
                    "options": [
                        {"type": "option", "title": "Banker"},
                        {"type": "option", "title": "Landlord"},
                    ],
                },
                {"type": "option", "title": "Pass"},
            ],
        }

        self.assertEqual(
            {
                "type": "or",
                "index": 1,
                "response": {
                    "type": "or",
                    "index": 0,
                    "response": {"type": "option"},
                },
            },
            self.submitted_response(milestone_prompt, "milestone", "terra"),
        )
        self.assertEqual(
            {
                "type": "or",
                "index": 0,
                "response": {
                    "type": "or",
                    "index": 1,
                    "response": {"type": "option"},
                },
            },
            self.submitted_response(award_prompt, "award", "LAND"),
        )

    def test_named_choices_reject_ambiguous_and_unavailable_names(self):
        milestone_prompt = {
            "type": "or",
            "options": [
                {
                    "type": "or",
                    "title": "Claim milestone",
                    "options": [
                        {"type": "option", "title": "Terraformer"},
                        {"type": "option", "title": "Builder"},
                    ],
                }
            ],
        }
        award_prompt = {
            "type": "or",
            "options": [
                {
                    "type": "or",
                    "title": "Fund award",
                    "options": [
                        {"type": "option", "title": "Banker"},
                        {"type": "option", "title": "Landlord"},
                    ],
                }
            ],
        }
        self.assert_command_error(
            "milestone 'er' matches ['Terraformer', 'Builder'] in "
            "['Terraformer', 'Builder']",
            milestone_prompt,
            "milestone",
            "er",
        )
        self.assert_command_error(
            "award 'Scientist' matches nothing in ['Banker', 'Landlord']",
            award_prompt,
            "award",
            "Scientist",
        )

    def test_end_selects_end_turn_independently_of_option_order(self):
        prompt = {
            "type": "or",
            "title": "Select action",
            "options": [
                {"type": "option", "title": "Convert heat into temperature"},
                {"type": "option", "title": "Pass for this generation"},
                {
                    "type": "option",
                    "title": {
                        "message": "${0} turn",
                        "data": [{"value": "End"}],
                    },
                },
            ],
        }
        self.assertEqual(
            {"type": "or", "index": 2, "response": {"type": "option"}},
            self.submitted_response(prompt, "end"),
        )


class PaymentCommandTests(DoCommandTestCase):
    def payment_prompt(self, **payment_options):
        return {
            "type": "payment",
            "title": "Select payment",
            "paymentOptions": payment_options,
        }

    def test_payment_aliases_emit_complete_upstream_schema(self):
        response = self.submitted_response(
            self.payment_prompt(titanium=True), "pay", "mc=7", "ti=2"
        )
        expected_payment = {
            "megacredits": 7,
            "steel": 0,
            "titanium": 2,
            "heat": 0,
            "plants": 0,
            "microbes": 0,
            "floaters": 0,
            "lunaArchivesScience": 0,
            "spireScience": 0,
            "seeds": 0,
            "auroraiData": 0,
            "graphene": 0,
            "kuiperAsteroids": 0,
        }
        self.assertEqual({"type": "payment", "payment": expected_payment}, response)

    def test_payment_accepts_unicode_megacredit_alias(self):
        response = self.submitted_response(
            self.payment_prompt(), "pay", "m€=4"
        )
        self.assertEqual(4, response["payment"]["megacredits"])
        self.assertTrue(
            all(
                value == 0
                for key, value in response["payment"].items()
                if key != "megacredits"
            )
        )

    def test_payment_rejects_malformed_negative_duplicate_and_unknown_values(self):
        prompt = self.payment_prompt(steel=True)
        cases = [
            (("pay", "steel"), "do pay: malformed resource value 'steel' (expected RESOURCE=N)"),
            (("pay", "steel=-1"), "do pay: value for steel must be a non-negative integer"),
            (("pay", "heat=one"), "do pay: value for heat must be a non-negative integer"),
            (("pay", "mc=1", "megacredits=2"), "do pay: duplicate resource 'megacredits'"),
            (("pay", "unobtanium=1"), "do pay: unsupported resource 'unobtanium'"),
        ]
        for command, expected in cases:
            with self.subTest(command=command):
                self.assert_command_error(expected, prompt, *command)

    def test_payment_rejects_resource_disallowed_by_current_prompt(self):
        self.assert_command_error(
            "do pay: resource 'steel' is not supported by this payment prompt",
            self.payment_prompt(steel=False),
            "pay",
            "steel=1",
        )


class StructuredTitleAndCardOutputTests(unittest.TestCase):
    def capture(self, function, *args, **kwargs):
        output = io.StringIO()
        with redirect_stdout(output):
            function(*args, **kwargs)
        return output.getvalue()

    def test_structured_title_interpolation_and_fallbacks(self):
        self.assertEqual(
            "Pay 3 MC for Alpha, Beta",
            tfm.title_of(
                {
                    "title": {
                        "message": "Pay ${0} MC for ${1}",
                        "data": [{"value": 3}, {"value": ["Alpha", "Beta"]}],
                    }
                }
            ),
        )
        self.assertEqual(
            "Missing ? / raw",
            tfm.title_of(
                {
                    "title": {
                        "message": "Missing ${0} / ${1}",
                        "data": [{}, "raw"],
                    }
                }
            ),
        )
        self.assertEqual(
            "Keep ${0}", tfm.title_of({"title": {"message": "Keep ${0}"}})
        )
        malformed = {"data": [{"value": "unused"}]}
        self.assertEqual(str(malformed), tfm.title_of({"title": malformed}))
        self.assertEqual("17", tfm.title_of({"title": 17}))

    def startup_prompt(self, corporations):
        return {
            "type": "initialCards",
            "title": " ",
            "options": [
                {
                    "type": "card",
                    "title": "Select corporation",
                    "cards": corporations,
                },
                {
                    "type": "card",
                    "title": "Select initial cards to buy",
                    "cards": [{"name": "Search for Life", "calculatedCost": 13}],
                    "min": 0,
                    "max": 10,
                },
            ],
        }

    def actions_output(self, waiting_for, **player_metadata):
        player = {"waitingFor": waiting_for, **player_metadata}
        with mock.patch.object(tfm, "get_player", return_value=player):
            return self.capture(tfm.cmd_actions)

    def test_search_for_life_requirement_is_visible_in_option_output(self):
        player = {
            "waitingFor": {
                "type": "card",
                "title": "Research: select cards to buy",
                "cards": [{"name": "Search for Life", "calculatedCost": 13}],
                "min": 0,
                "max": 1,
            }
        }
        with mock.patch.object(tfm, "get_player", return_value=player):
            output = self.capture(tfm.cmd_opts)

        self.assertIn(
            "Search for Life(buy 3 MC; later play 13 MC)", output
        )
        self.assertIn(
            "Search for Life: [active, science, req max 6% O2, VP 3/]", output
        )
        self.assertIn("(Action: Spend 1 MC to reveal the top card", output)

    def test_research_purchase_and_project_play_have_unambiguous_cost_labels(self):
        research = {
            "type": "card",
            "title": "Select card(s) to buy",
            "cards": [{"name": "Search for Life", "calculatedCost": 13}],
            "min": 0,
            "max": 1,
        }
        play = {
            "type": "or",
            "title": "Choose an action",
            "options": [
                {
                    "type": "card",
                    "title": "Play project card",
                    "cards": [{"name": "Search for Life", "calculatedCost": 13}],
                }
            ],
        }

        with mock.patch.object(tfm, "get_player", return_value={"waitingFor": research}):
            research_output = self.capture(tfm.cmd_actions)
        with mock.patch.object(tfm, "get_player", return_value={"waitingFor": play}):
            play_output = self.capture(tfm.cmd_actions)

        self.assertEqual(
            [
                "Select card(s) to buy (pick 0-1):",
                "    * Search for Life (buy 3 MC; later play 13 MC)",
            ],
            research_output.splitlines(),
        )
        self.assertEqual(
            [
                "Choose an action:",
                "  - Play project card",
                "      * Search for Life (play cost 13 MC)",
            ],
            play_output.splitlines(),
        )

    def test_startup_purchase_is_corporation_dependent_during_simultaneous_choice(self):
        output = self.actions_output(
            self.startup_prompt([{"name": "Ecoline"}, {"name": "Polyphemos"}]),
            cardCost=3,
        )

        self.assertIn(
            "Search for Life (buy price corporation-dependent; later play 13 MC)",
            output,
        )
        self.assertNotIn("Search for Life (buy 3 MC", output)

    def test_startup_purchase_uses_player_price_after_corporation_is_known(self):
        startup = self.startup_prompt([])["options"][1]

        output = self.actions_output(startup, cardCost=3)

        self.assertIn(
            "Search for Life (buy 3 MC; later play 13 MC)", output
        )

    def test_startup_purchase_uses_polyphemos_player_price(self):
        startup = self.startup_prompt([])["options"][1]
        output = self.actions_output(
            startup,
            cardCost=5,
            corporationCards=[{"name": "Polyphemos"}],
        )

        self.assertIn(
            "Search for Life (buy 5 MC; later play 13 MC)", output
        )

    def test_startup_purchase_uses_terralabs_player_price(self):
        startup = self.startup_prompt([])["options"][1]
        output = self.actions_output(
            startup,
            cardCost=1,
            corporationCards=[{"name": "Terralabs Research"}],
        )

        self.assertIn(
            "Search for Life (buy 1 MC; later play 13 MC)", output
        )


class StatusOutputTests(unittest.TestCase):
    def status_player(self, corporation="Helion", plants_override=None):
        player = {
            "generation": 3,
            "lastSoloGeneration": 14,
            "corporationCards": [{"name": corporation}],
            "name": "Local",
            "color": "red",
            "phase": "action",
            "temperature": -20,
            "oxygenLevel": 4,
            "oceans": 2,
            "players": [
                {
                    "name": "Local",
                    "color": "red",
                    "isActive": True,
                    "terraformRating": 20,
                    "victoryPointsBreakdown": {"total": 20},
                    "megacredits": 10,
                    "cardsInHandNbr": 2,
                }
            ],
            "passedPlayers": [],
            "victoryPointsBreakdown": {"total": 20, "terraformRating": 20},
            "terraformRating": 20,
            "cardsInHandNbr": 2,
            "deckSize": 30,
            "megaCredits": 10,
            "megaCreditProduction": 1,
            "steel": 2,
            "steelProduction": 0,
            "steelValue": 2,
            "titanium": 1,
            "titaniumProduction": 0,
            "titaniumValue": 3,
            "plants": 6,
            "plantProduction": 1,
            "energy": 2,
            "energyProduction": 1,
            "heat": 4,
            "heatProduction": 2,
            "tags": [],
            "playedCards": [],
            "waitingFor": None,
        }
        if plants_override is not None:
            player["plantsNeededForGreenery"] = plants_override
        return player

    def status_output(self, player):
        output = io.StringIO()
        with redirect_stdout(output):
            tfm.cmd_status(player)
        return output.getvalue()

    def test_greenery_threshold_uses_corporation_default_and_authoritative_override(self):
        cases = [
            ("Ecoline", None, "Plants needed for greenery: 7"),
            ("Helion", None, "Plants needed for greenery: 8"),
            ("Ecoline", 6, "Plants needed for greenery: 6"),
            ("Helion", 9, "Plants needed for greenery: 9"),
        ]
        for corporation, override, expected in cases:
            with self.subTest(corporation=corporation, override=override):
                self.assertIn(
                    expected,
                    self.status_output(self.status_player(corporation, override)),
                )

    def test_local_input_is_actionable_without_mislabeling_active_player(self):
        player = self.status_player()
        player["waitingFor"] = {"type": "option", "title": "Local decision"}
        player["players"] = [
            {
                "name": "Local",
                "color": "red",
                "isActive": False,
                "terraformRating": 20,
                "victoryPointsBreakdown": {"total": 20},
                "megacredits": 10,
                "cardsInHandNbr": 2,
            },
            {
                "name": "Rival",
                "color": "blue",
                "isActive": True,
                "terraformRating": 24,
                "victoryPointsBreakdown": {"total": 27},
                "megacredits": 18,
                "cardsInHandNbr": 5,
            },
        ]

        lines = self.status_output(player).splitlines()
        local_line = next(line for line in lines if "Local (red):" in line)
        rival_line = next(line for line in lines if "Rival (blue):" in line)
        self.assertTrue(local_line.endswith("[ACTIONABLE]"), local_line)
        self.assertNotIn("ACTIVE", local_line)
        self.assertTrue(rival_line.endswith("[ACTIVE]"), rival_line)
        self.assertNotIn("ACTIONABLE", rival_line)


if __name__ == "__main__":
    unittest.main()
