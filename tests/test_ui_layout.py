"""Cálculos de distribución sin crear ventanas ni modificar datos."""
import unittest
from gui.components.table import fit_column_widths
from gui.views.exam_view import wrap_choice


class LayoutTests(unittest.TestCase):
    def test_columns_keep_minimums_when_horizontal_scroll_is_required(self):
        self.assertEqual(fit_column_widths([125, 200, 115], [3, 5, 2], 300, 1180), [125, 200, 115])

    def test_columns_use_available_width_and_stop_at_maximum(self):
        for width in (645, 833, 1000, 1180, 2200):
            result = fit_column_widths([175, 240, 120, 110], [3, 5, 2, 2], width, 1180)
            self.assertEqual(sum(result), min(width, 1180))
            self.assertTrue(all(actual >= minimum for actual, minimum in zip(result, [175, 240, 120, 110])))

    def test_fractional_distribution_does_not_accumulate_rounding_errors(self):
        for width in range(835, 1200):
            result = fit_column_widths([125,125,135,135,200,115], [3,3,3,3,5,2], width, 1180)
            self.assertEqual(sum(result), min(width, 1180))

    def test_option_wrapping_measures_wide_glyphs_and_breaks_long_words(self):
        measure = lambda value: sum(15 if char == 'W' else 5 for char in value)
        text = 'A)  WWWWWW muy largo / varias alternativas'
        displayed = wrap_choice(text, measure, 85)
        self.assertTrue(all(measure(line) <= 85 for line in displayed.split('\n')))
        self.assertEqual(''.join(displayed.split()), ''.join(text.split()))

    def test_option_wrapping_keeps_explicit_paragraphs(self):
        self.assertEqual(wrap_choice('walk\n\ncaminar', len, 30), 'walk\n\ncaminar')
