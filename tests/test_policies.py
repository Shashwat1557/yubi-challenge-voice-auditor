import unittest
from src.policies import caller_cues, normalized
from src.records import DEFAULT, load_config


class TranscriptTests(unittest.TestCase):
    def test_negated_quoted_and_agent_speech(self):
        policy = load_config(DEFAULT)
        for speaker, text in [
            ("caller", "I didn't say stop calling me"),
            ("caller", '"stop calling me"'),
            ("agent", "Stop calling me!"),
        ]:
            with self.subTest(text=text, speaker=speaker):
                turn = dict(speaker=speaker, text=text, turn_id="x")
                self.assertEqual(caller_cues([turn], policy), {"P2": None, "P3": None})

    def test_cue_normalization(self):
        self.assertEqual(normalized("  STOP  calling   me!?  "), "stop calling me")
