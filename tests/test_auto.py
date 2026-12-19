import autoshift_test_env  # noqa: F401  (must stay first: isolates data dir)
import contextlib
import io
import unittest

from unittest import mock

import auto


def parse(*argv):
    return auto.setup_argparser().parse_args(list(argv))


class ParseRedeemMappingTest(unittest.TestCase):
    def test_maps_each_game_to_its_platforms(self):
        args = parse("--redeem", "bl3:steam,epic", "bl2:epic")
        self.assertEqual(
            auto.parse_redeem_mapping(args),
            {"bl3": ["steam", "epic"], "bl2": ["epic"]},
        )

    def test_ignores_blank_platforms_and_entries_without_colon(self):
        args = parse("--redeem", "bl3:steam,,epic ", "bl2")
        with self.assertLogs(auto._L, level="ERROR") as logs:
            mapping = auto.parse_redeem_mapping(args)
        self.assertEqual(mapping, {"bl3": ["steam", "epic"]})
        self.assertIn("Invalid --redeem entry: bl2", logs.output[0])

    def test_returns_none_without_redeem(self):
        args = parse("--games", "bl3", "--platforms", "steam")
        self.assertIsNone(auto.parse_redeem_mapping(args))


class ArgparserTest(unittest.TestCase):
    def test_legacy_games_and_platforms(self):
        args = parse("--games", "bl4", "bl3", "--platforms", "epic", "steam")
        self.assertEqual(args.games, ["bl4", "bl3"])
        self.assertEqual(args.platforms, ["epic", "steam"])

    def test_rejects_unknown_platform(self):
        stderr = io.StringIO()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(stderr):
            parse("--games", "bl3", "--platforms", "pc")
        self.assertIn("invalid choice: 'pc'", stderr.getvalue())


class FakeClient:
    """Stands in for ShiftClient: answers each redeem with the next status."""

    def __init__(self, statuses, default):
        self.statuses = list(statuses)
        self.default = default
        self.last_status = None
        self.codes = []

    def redeem(self, code, game, platform):
        self.codes.append(code)
        self.last_status = self.statuses.pop(0) if self.statuses else self.default
        return self.last_status


class RedeemPacingTest(unittest.TestCase):
    """main() must pause for SHiFT's throttling and retry the refused key."""

    def run_main(self, statuses, keys_per_platform):
        import query
        from shift import Status

        all_keys = {
            "bl4": {
                platform: [
                    query.Key(
                        id=n,
                        reward="Weapon Skin",
                        code=f"{platform}-{n}",
                        game="bl4",
                        platform=platform,
                    )
                    for n in range(count)
                ]
                for platform, count in keys_per_platform.items()
            }
        }
        client = FakeClient(statuses, Status.SUCCESS)
        args = parse("--redeem", "bl4:" + ",".join(keys_per_platform))
        with mock.patch.object(auto, "client", client), mock.patch.object(
            auto, "query_keys_with_mapping", return_value=all_keys
        ), mock.patch.object(query.db, "set_redeemed"), mock.patch(
            "time.sleep"
        ) as sleep:
            auto.main(args)
        return client.codes, sleep.call_count

    def test_throttled_key_is_retried_after_one_pause(self):
        from shift import Status

        codes, pauses = self.run_main([Status.SUCCESS, Status.SLOWDOWN], {"steam": 3})
        self.assertEqual(codes, ["steam-0", "steam-1", "steam-1", "steam-2"])
        self.assertEqual(pauses, 1)

    def test_pauses_count_lookups_across_platforms(self):
        per_pause = auto.LOOKUPS_PER_PAUSE
        codes, pauses = self.run_main([], {"steam": per_pause - 2, "epic": 4})
        self.assertEqual(len(codes), per_pause + 2)
        self.assertEqual(pauses, 1)

    def test_no_extra_pause_right_after_a_throttle_pause(self):
        from shift import Status

        per_pause = auto.LOOKUPS_PER_PAUSE
        # the last lookup before the regular pause is refused
        statuses = [Status.SUCCESS] * (per_pause - 1) + [Status.SLOWDOWN]
        codes, pauses = self.run_main(statuses, {"steam": per_pause + 1})
        self.assertEqual(len(codes), per_pause + 2)
        self.assertEqual(pauses, 1)

    def test_stops_when_shift_keeps_refusing(self):
        from shift import Status

        codes, pauses = self.run_main([Status.SLOWDOWN] * 50, {"steam": 3, "epic": 3})
        self.assertEqual(codes, ["steam-0"] * (auto.MAX_SLOWDOWN_RETRIES + 1))
        self.assertEqual(pauses, auto.MAX_SLOWDOWN_RETRIES)


if __name__ == "__main__":
    unittest.main()
