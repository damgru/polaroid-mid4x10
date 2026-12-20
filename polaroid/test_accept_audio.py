import unittest

from accept_audio import check


CARD = " 0 [MID4X10        ]: simple-card - MID4X10"
PCM = "00-00: i2s : codec : playback 1 : capture 1"


class AcceptAudioTest(unittest.TestCase):
    def evaluate(self, pcm, card=CARD):
        return list(check(lambda cmd: card if cmd.endswith("/cards") else pcm).values())

    def test_directions(self):
        self.assertEqual(self.evaluate(PCM), [True, True])
        self.assertEqual(self.evaluate(PCM.replace(" : capture 1", "")), [True, False])
        self.assertEqual(self.evaluate(PCM.replace("playback 1", "playback 0")), [False, True])

    def test_different_card_and_malformed_pcm(self):
        for card in (None, CARD.replace("MID4X10", "Loopback"), CARD.replace(" 0 ", " 1 ")):
            self.assertFalse(any(self.evaluate(PCM, card)))
        for pcm in (None, "", PCM.replace("00-00", "01-00"), PCM + "\n" + PCM, "playback capture"):
            self.assertFalse(any(self.evaluate(pcm)))
