import unittest

from live_rec_pi import osc


class OscTest(unittest.TestCase):
    def test_request_is_padded_to_four_bytes(self):
        self.assertEqual(osc.encode("/xinfo"), b"/xinfo\0\0,\0\0\0")

    def test_round_trip(self):
        data = osc.encode("/xinfo", "192.168.1.50", "FOH", "XR18", "1.20")
        self.assertEqual(len(data) % 4, 0)
        self.assertEqual(osc.decode(data), ("/xinfo", ["192.168.1.50", "FOH", "XR18", "1.20"]))

    def test_name_with_accents_and_empty_name(self):
        self.assertEqual(osc.decode(osc.encode("/ch/01/config/name", "Violão"))[1], ["Violão"])
        self.assertEqual(osc.decode(osc.encode("/ch/02/config/name", ""))[1], [""])

    def test_garbage_is_a_value_error(self):
        for data in (b"", b"hello", b"/xinfo\0\0,s\0\0no-terminator", b"/x\0,i\0\0\0\0\0\x01", b"\xff\xfe\0\0,\0\0\0"):
            with self.assertRaises(ValueError, msg=data):
                osc.decode(data)


if __name__ == "__main__":
    unittest.main()
