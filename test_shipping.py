import unittest
from shipping import shipping


class CheckoutTests(unittest.TestCase):
    def test_standard_below_threshold(self):
        self.assertEqual(shipping(49), 5)

    def test_standard_at_threshold(self):
        self.assertEqual(shipping(50), 0)

    def test_standard_above_threshold(self):
        self.assertEqual(shipping(65), 0)

    def test_express_above_threshold(self):
        self.assertEqual(shipping(65, True), 12)

    def test_express_below_threshold(self):
        self.assertEqual(shipping(18, True), 12)


if __name__ == "__main__":
    unittest.main()
