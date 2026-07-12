import io
import json
import unittest
import urllib.error
from contextlib import redirect_stdout
from unittest import mock

import tfm


class StubResponse:
    def __init__(self, payload):
        self.payload = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self):
        return self.payload


class FetchRetryTests(unittest.TestCase):
    def test_transient_get_failures_are_bounded_and_can_recover(self):
        service_unavailable = urllib.error.HTTPError(
            "https://example.test/api/player", 503, "Service Unavailable", {}, None
        )
        expected = {"generation": 7, "phase": "action"}
        with mock.patch.object(
            tfm.urllib.request,
            "urlopen",
            side_effect=[service_unavailable, TimeoutError("timed out"), StubResponse(expected)],
        ) as urlopen, mock.patch.object(tfm.time, "sleep") as sleep:
            actual = tfm.fetch_from("https://example.test", "/api/player", id="p1")

        self.assertEqual(expected, actual)
        self.assertEqual(3, urlopen.call_count)
        self.assertEqual(2, sleep.call_count)
        self.assertTrue(all(call.args[0].get_method() == "GET" for call in urlopen.call_args_list))

    def test_transient_get_exhaustion_has_a_concise_error(self):
        failure = urllib.error.URLError("network unreachable")
        with mock.patch.object(
            tfm.urllib.request, "urlopen", side_effect=failure
        ) as urlopen, mock.patch.object(tfm.time, "sleep") as sleep:
            with self.assertRaises(tfm.TransportError) as raised:
                tfm.fetch_from("https://example.test", "/api/player", id="p1")

        message = str(raised.exception)
        self.assertEqual(
            "GET /api/player failed after 3 attempt(s): network unreachable", message
        )
        self.assertNotIn("Traceback", message)
        self.assertLess(len(message), 100)
        self.assertEqual(tfm.GET_ATTEMPTS, urlopen.call_count)
        self.assertEqual(tfm.GET_ATTEMPTS - 1, sleep.call_count)


class PostMoveTransportTests(unittest.TestCase):
    def test_post_transport_failure_is_not_retried_and_explains_unknown_outcome(self):
        output = io.StringIO()
        with mock.patch.object(tfm, "_PLAYER_ID", "p-test"), mock.patch.object(
            tfm, "fetch", return_value=[]
        ), mock.patch.object(
            tfm.urllib.request,
            "urlopen",
            side_effect=urllib.error.URLError("connection reset after send"),
        ) as urlopen, mock.patch.object(tfm.time, "sleep") as sleep, redirect_stdout(output):
            with self.assertRaises(SystemExit) as raised:
                tfm.post_move({"type": "option", "index": 0}, pre={"generation": 4})

        self.assertEqual(2, raised.exception.code)
        self.assertEqual(1, urlopen.call_count)
        self.assertEqual("POST", urlopen.call_args.args[0].get_method())
        sleep.assert_not_called()
        text = output.getvalue()
        self.assertIn("UNKNOWN: submission transport failed: connection reset after send", text)
        self.assertIn("Refresh game state before deciding whether to retry", text)
        self.assertIn("the move may have been accepted", text)
        self.assertNotIn("Traceback", text)

    def test_accepted_post_returns_state_when_log_refresh_fails(self):
        accepted = {
            "generation": 5,
            "phase": "action",
            "terraformRating": 23,
            "temperature": -20,
            "oxygenLevel": 3,
            "oceans": 2,
            "megaCredits": 14,
            "steel": 1,
            "titanium": 2,
            "plants": 4,
            "energy": 3,
            "heat": 5,
            "waitingFor": {"type": "or", "title": "Choose an action", "options": []},
        }
        output = io.StringIO()
        with mock.patch.object(tfm, "_PLAYER_ID", "p-test"), mock.patch.object(
            tfm,
            "fetch",
            side_effect=[[], tfm.TransportError("GET /api/game/logs failed")],
        ) as fetch, mock.patch.object(
            tfm.urllib.request, "urlopen", return_value=StubResponse(accepted)
        ) as urlopen, redirect_stdout(output):
            result = tfm.post_move(
                {"type": "option", "index": 0}, quiet=True, pre={"generation": 4}
            )

        self.assertEqual(accepted, result)
        self.assertEqual(1, urlopen.call_count)
        self.assertEqual(2, fetch.call_count)
        text = output.getvalue()
        self.assertIn("move accepted, but log refresh failed", text)
        self.assertIn("OK  gen 5 | TR 23", text)
        self.assertNotIn("UNKNOWN", text)


class NoInputMessageTests(unittest.TestCase):
    def test_actual_end_phase_is_game_over(self):
        self.assertEqual(
            "Game over.",
            tfm.no_input_message(
                {
                    "phase": "end",
                    "color": "red",
                    "players": [{"name": "Opponent", "color": "blue", "isActive": True}],
                }
            ),
        )

    def test_active_opponent_is_reported_as_a_wait(self):
        self.assertEqual(
            "Waiting for active player: Opponent.",
            tfm.no_input_message(
                {
                    "phase": "action",
                    "color": "red",
                    "players": [
                        {"name": "You", "color": "red", "isActive": False},
                        {"name": "Opponent", "color": "blue", "isActive": True},
                    ],
                }
            ),
        )

    def test_multiplayer_startup_without_active_player_is_not_game_over(self):
        self.assertEqual(
            "Waiting for other players or startup resolution.",
            tfm.no_input_message(
                {
                    "phase": "starting",
                    "color": "red",
                    "players": [
                        {"name": "You", "color": "red", "isActive": False},
                        {"name": "Opponent", "color": "blue", "isActive": False},
                    ],
                }
            ),
        )


class WatchTransportTests(unittest.TestCase):
    def test_watch_initial_network_failure_exits_cleanly_without_sleeping(self):
        output = io.StringIO()
        with mock.patch.object(tfm, "_PLAYER_ID", "p-test"), mock.patch.object(
            tfm, "get_player", side_effect=tfm.TransportError("GET /api/player failed")
        ), mock.patch.object(tfm.time, "sleep") as sleep, redirect_stdout(output):
            with self.assertRaises(SystemExit) as raised:
                tfm.cmd_watch(timeout=5)

        self.assertEqual(2, raised.exception.code)
        sleep.assert_not_called()
        text = output.getvalue()
        self.assertEqual(
            "watch could not load the selected player: GET /api/player failed\n", text
        )
        self.assertNotIn("Traceback", text)


if __name__ == "__main__":
    unittest.main()
