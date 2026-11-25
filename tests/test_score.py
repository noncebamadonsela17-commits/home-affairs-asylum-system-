"""A passport and a long claim score higher than a short claim with no passport."""
import unittest

from app import calculate_eligibility_score


COUNTRIES = {
    "persecution_types": {
        "political": {"valid": True},
    }
}


def _claim(narrative, has_passport):
    return {
        "country_code": "SO",
        "persecution_type": "political",
        "has_passport": has_passport,
        "claim_narrative": narrative,
    }


class EligibilityScoreTests(unittest.TestCase):
    def test_passport_and_long_claim_score_higher_than_short_claim(self):
        short_claim = calculate_eligibility_score(
            _claim("Short claim.", "0"),
            COUNTRIES,
            country={},
        )
        long_claim = calculate_eligibility_score(
            _claim("A" * 301, "1"),
            COUNTRIES,
            country={},
        )
        self.assertGreater(long_claim, short_claim)


if __name__ == "__main__":
    unittest.main()
