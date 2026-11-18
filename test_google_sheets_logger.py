import unittest
from unittest.mock import Mock

from google_sheets_logger import _write_next_row


class GoogleSheetsLoggerTests(unittest.TestCase):
    def test_appends_rows_without_count_then_update_race(self):
        sheet = Mock()
        row = ["Alice", "repo", 1, 100]

        _write_next_row(sheet, row)

        sheet.append_row.assert_called_once_with(
            row, value_input_option="RAW", table_range="A:D"
        )
        sheet.col_values.assert_not_called()
        sheet.update.assert_not_called()


if __name__ == "__main__":
    unittest.main()
