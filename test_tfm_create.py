import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tfm


class CreateGameTests(unittest.TestCase):
    def test_player_count_is_required(self):
        with self.assertRaisesRegex(SystemExit, "requires --players"):
            tfm.parse_create_args(["--dry-run"])

    def test_defaults_are_base_game_and_fill_every_seat(self):
        config, dry_run = tfm.parse_create_args(["--players", "3", "--dry-run"])

        self.assertTrue(dry_run)
        self.assertEqual(config["board"], "tharsis")
        self.assertFalse(config["draftVariant"])
        self.assertTrue(all(enabled is False for enabled in config["expansions"].values()))
        self.assertEqual(
            [(player["name"], player["color"], player["first"])
             for player in config["players"]],
            [("Player 1", "red", True),
             ("Player 2", "green", False),
             ("Player 3", "yellow", False)],
        )

    def test_partial_player_names_and_option_overrides(self):
        config, _ = tfm.parse_create_args([
            "--players", "2",
            "--player", "Alice:red",
            "--set", "expansions.prelude=true",
            "--set", "board=hellas",
        ])

        self.assertEqual(config["players"][0]["name"], "Alice")
        self.assertEqual(config["players"][1]["name"], "Player 2")
        self.assertEqual(config["players"][1]["color"], "green")
        self.assertTrue(config["expansions"]["prelude"])
        self.assertEqual(config["board"], "hellas")

    def test_options_file_deep_merges_and_set_applies_last(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "options.json"
            path.write_text(json.dumps({
                "expansions": {"colonies": True},
                "showOtherPlayersVP": True,
            }))
            config, _ = tfm.parse_create_args([
                "--players", "1",
                "--options", str(path),
                "--set", "showOtherPlayersVP=false",
            ])

        self.assertTrue(config["expansions"]["colonies"])
        self.assertFalse(config["expansions"]["prelude"])
        self.assertFalse(config["showOtherPlayersVP"])

    def test_create_posts_request_and_prints_all_credentials(self):
        response_model = {
            "id": "g-created",
            "name": "Test Game",
            "spectatorId": "s-created",
            "players": [
                {"id": "p-one", "name": "Player 1", "color": "red"},
                {"id": "p-two", "name": "Player 2", "color": "green"},
            ],
        }
        urlopen = mock.MagicMock()
        urlopen.return_value.__enter__.return_value.read.return_value = (
            json.dumps(response_model).encode()
        )
        output = io.StringIO()

        with mock.patch.object(tfm, "base_url", return_value="https://server.example"), \
                mock.patch.object(tfm.urllib.request, "urlopen", urlopen), \
                contextlib.redirect_stdout(output):
            result = tfm.cmd_create(["--players", "2"])

        request = urlopen.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(request.full_url, "https://server.example/api/creategame")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(len(payload["players"]), 2)
        self.assertEqual(result, response_model)
        text = output.getvalue()
        self.assertIn("game?id=g-created", text)
        self.assertIn("spectator?id=s-created", text)
        self.assertIn("player?id=p-one", text)
        self.assertIn("player?id=p-two", text)


if __name__ == "__main__":
    unittest.main()
