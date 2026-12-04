from __future__ import annotations

import unittest
from collections import Counter
from unittest import mock

from textforensics import features as feature_module
from textforensics.features import (
    AI_CLICHES,
    CONTRACTION_RE,
    SENTENCE_RE,
    TRANSITIONS,
    WORD_RE,
    _cv,
    _entropy,
    _sentence_starts,
    extract_features,
    text_counts,
)


class RegexTests(unittest.TestCase):
    def test_word_regex_matches_apostrophes(self):
        self.assertEqual(WORD_RE.findall("don't can't"), ["don't", "can't"])

    def test_word_regex_is_unicode_aware(self):
        words = WORD_RE.findall("café naïve résumé")
        self.assertEqual(words, ["café", "naïve", "résumé"])

    def test_sentence_regex_splits_on_punctuation(self):
        sentences = SENTENCE_RE.split("First. Second! Third?")
        self.assertEqual(len(sentences), 3)

    def test_sentence_regex_completes_quickly_on_long_whitespace_runs(self):
        # Regression test for CodeQL py/polynomial-redos (alert #1):
        # the pre-fix ``\s+`` form backtracked over long whitespace runs
        # after a sentence terminator when the lookahead failed. The
        # possessive ``\s++`` form must split this pathological input —
        # many terminators each followed by a long tab run and a
        # lowercase letter (so no split ever matches) — in well under a
        # second. The 5 s bound is deliberately generous so a loaded
        # runner cannot flake; the fixed code takes ~0.05 s.
        import time

        text = ("!" + "\t" * 2000 + "x") * 200
        start = time.perf_counter()
        sentences = SENTENCE_RE.split(text)
        elapsed = time.perf_counter() - start
        self.assertEqual(sentences, [text])
        self.assertLess(elapsed, 5.0)
        start = time.perf_counter()
        features = extract_features(text)
        elapsed = time.perf_counter() - start
        self.assertEqual(features["sentence_count"], 1)
        self.assertLess(elapsed, 5.0)

    def test_transition_list_is_non_empty(self):
        self.assertIn("furthermore", TRANSITIONS)
        self.assertIn("in conclusion", TRANSITIONS)

    def test_cliche_list_is_non_empty(self):
        self.assertIn("delve into", AI_CLICHES)
        self.assertIn("landscape", AI_CLICHES)

    def test_contraction_regex_matches_common_contractions(self):
        self.assertEqual(len(CONTRACTION_RE.findall("I don't think it's can't")), 3)


class HelperTests(unittest.TestCase):
    def test_cv_returns_zero_for_single_value(self):
        self.assertEqual(_cv([5]), 0.0)

    def test_cv_returns_zero_for_constant_values(self):
        self.assertAlmostEqual(_cv([3, 3, 3]), 0.0)

    def test_cv_returns_zero_for_zero_mean(self):
        # Line 38: return 0.0 when mean is zero
        # Values [-1, 1] have mean 0
        self.assertEqual(_cv([-1, 1]), 0.0)

    def test_cv_is_positive_for_varying_values(self):
        self.assertGreater(_cv([1, 2, 3]), 0.0)

    def test_entropy_is_zero_for_empty(self):
        self.assertEqual(_entropy(Counter(), 0), 0.0)

    def test_entropy_is_zero_for_single_repeated_token(self):
        self.assertAlmostEqual(_entropy(Counter(a=2), 2), 0.0)

    def test_entropy_is_positive_for_mixed_tokens(self):
        self.assertGreater(_entropy(Counter(a=1, b=1), 2), 0.0)


class SentenceStartsTests(unittest.TestCase):
    def test_returns_first_two_words_lowercased(self):
        self.assertEqual(_sentence_starts(["The Quick Brown Fox."]), ["the quick"])

    def test_skips_sentences_without_words(self):
        self.assertEqual(_sentence_starts(["...", "The cat."]), ["the cat"])


class FeatureExtractionTests(unittest.TestCase):
    def test_text_counts_use_the_same_segmentation_as_features(self):
        for text in ("", " \t\n", "...?!", "Café. École. مرحبًا!", "- one\n\n- two\r\n"):
            with self.subTest(text=text):
                counts = text_counts(text)
                features = extract_features(text)
                self.assertEqual(counts, {key: features[key] for key in counts})

    def test_empty_text_yields_zero_counts(self):
        f = extract_features("")
        self.assertEqual(f["word_count"], 0)
        self.assertEqual(f["sentence_count"], 0)
        self.assertEqual(f["type_token_ratio"], 0.0)

    def test_whitespace_only_yields_zero_counts(self):
        f = extract_features("   \n\t  ")
        self.assertEqual(f["word_count"], 0)

    def test_word_count_matches_regex(self):
        f = extract_features("one two three four")
        self.assertEqual(f["word_count"], 4)

    def test_feature_extraction_counts_words_once_per_sentence(self):
        examples = (
            ("\u00a0Café’s couriers checked crate 2.\t", 5, 5, 0.0, 1),
            ("Café’s couriers checked crate 2. They returned early.", 8, 4, 0.25, 2),
            ("İzmir’s team logged 2.\u00a0'That's complete.'", 6, 3, 1 / 3, 2),
        )
        for text, word_count, mean_length, sentence_cv, scans in examples:
            with self.subTest(text=text):
                with mock.patch.object(feature_module, "WORD_RE", wraps=WORD_RE) as word_re:
                    features = extract_features(text)
                self.assertEqual(features["word_count"], word_count)
                self.assertEqual(features["mean_sentence_length"], mean_length)
                self.assertEqual(features["sentence_length_cv"], sentence_cv)
                self.assertEqual(features["paragraph_length_cv"], 0.0)
                self.assertEqual(word_re.findall.call_count, scans)

    def test_type_token_ratio_is_between_zero_and_one(self):
        f = extract_features("the cat the cat the dog")
        self.assertTrue(0.0 <= f["type_token_ratio"] <= 1.0)

    def test_repeated_trigram_ratio_is_between_zero_and_one(self):
        f = extract_features("alpha beta gamma alpha beta gamma")
        self.assertTrue(0.0 <= f["repeated_trigram_ratio"] <= 1.0)

    def test_repeated_sentence_start_ratio_is_between_zero_and_one(self):
        f = extract_features("The cat sat. The dog ran. The bird flew.")
        self.assertTrue(0.0 <= f["repeated_sentence_start_ratio"] <= 1.0)

    def test_transition_density_counts_phrases(self):
        f = extract_features("Furthermore, it is important to note. Moreover, however.")
        self.assertGreater(f["transition_density"], 0.0)

    def test_cliche_density_counts_phrases(self):
        f = extract_features("This robust solution will seamlessly unlock the potential.")
        self.assertGreater(f["cliche_density"], 0.0)

    def test_contraction_density_counts_contractions(self):
        f = extract_features("I don't think it's can't won't.")
        self.assertGreater(f["contraction_density"], 0.0)

    def test_punctuation_variety_counts_distinct_symbols(self):
        f = extract_features("Hello; world: test—done?")
        self.assertGreater(f["punctuation_variety"], 0)

    def test_paragraph_count_splits_on_blank_lines(self):
        f = extract_features("para one.\n\npara two.\n\n\npara three.")
        self.assertEqual(f["paragraph_count"], 3)

    def test_question_rate_and_semicolon_rate_are_non_negative(self):
        f = extract_features("Why? What? Now; then.")
        self.assertGreaterEqual(f["question_rate"], 0.0)
        self.assertGreaterEqual(f["semicolon_rate"], 0.0)

    def test_features_are_json_serializable(self):
        import json

        f = extract_features("A simple test sentence with several words.")
        serialized = json.dumps(f, default=str)
        self.assertIsInstance(json.loads(serialized), dict)

    def test_unicode_text_is_accepted(self):
        f = extract_features("Café naïve résumé. Héllo wörld!")
        self.assertGreater(f["word_count"], 0)

    def test_text_without_sentence_punctuation_treated_as_single_sentence(self):
        # Line 65: sentences = [clean] when no sentences but clean text exists
        f = extract_features("just words without punctuation")
        self.assertEqual(f["sentence_count"], 1)
        self.assertEqual(f["word_count"], 4)


if __name__ == "__main__":
    unittest.main()
