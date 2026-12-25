import sys
import os
import unittest
from unittest.mock import MagicMock, AsyncMock, patch

for key, value in {
    "GOOGLE_EMAIL": "test@example.com",
    "GOOGLE_TOKEN": "test-token",
    "KEEP_LIST_ID": "test-list-id",
    "BRING_EMAIL": "test@example.com",
    "BRING_PASSWORD": "test-password",
}.items():
    os.environ.setdefault(key, value)

# Mock missing third-party dependencies if not installed
for mod in ["aiohttp", "gkeepapi", "gkeepapi.node", "schedule", "decouple", "bring_api"]:
    if mod not in sys.modules:
        try:
            __import__(mod)
        except ImportError:
            m = MagicMock()
            if mod == "decouple":
                def mock_config(key, default=None, cast=None):
                    val = os.environ.get(key, default)
                    if val is not None and cast is not None:
                        return cast(val)
                    return val
                m.config = mock_config
            sys.modules[mod] = m

from src.app import (
    ShoppingItem,
    parse_specification,
    parse_bring_specification,
    format_specification,
    extract_amount_from_title,
    parse_keep_item,
    format_keep_item,
    delete_duplicates,
    shopping_item_key,
    build_bring_items,
    merge_duplicates,
    BringClient,
    get_bring_list,
    BRING_LANGUAGE_CODE,
)


class TestBringListSelection(unittest.TestCase):
    def setUp(self):
        self.lists = [
            {"name": "Home", "listUuid": "first"},
            {"name": "Work", "listUuid": "second"},
        ]

    def test_unset_or_empty_name_uses_first_list(self):
        for name in (None, ""):
            with self.subTest(name=name), patch("src.app.BRING_LIST_NAME", name):
                self.assertIs(get_bring_list(self.lists), self.lists[0])

    @patch("src.app.BRING_LIST_NAME", "Work")
    def test_selects_exact_match(self):
        self.assertIs(get_bring_list(self.lists), self.lists[1])

    @patch("src.app.BRING_LIST_NAME", "work")
    def test_missing_exact_match_does_not_fall_back(self):
        with self.assertRaisesRegex(
            ValueError,
            r"No Bring list matches BRING_LIST_NAME='work'\. Available lists: 'Home', 'Work'\.",
        ):
            get_bring_list(self.lists)

    @patch("src.app.BRING_LIST_NAME", "Home")
    def test_duplicate_names_are_ambiguous(self):
        self.lists.append({"name": "Home", "listUuid": "third"})
        with self.assertRaisesRegex(
            ValueError,
            r"Multiple \(2\) Bring lists match BRING_LIST_NAME='Home'\.",
        ):
            get_bring_list(self.lists)

    @patch("src.app.BRING_LIST_NAME", None)
    def test_no_lists_available(self):
        with self.assertRaisesRegex(ValueError, "No Bring lists"):
            get_bring_list([])


class TestGKeepBringSync(unittest.TestCase):

    def test_parse_specification(self):
        self.assertEqual(parse_specification(""), (1, ""))
        self.assertEqual(parse_specification("2"), (2, ""))
        self.assertEqual(parse_specification("2 Organic"), (2, "Organic"))
        self.assertEqual(parse_specification("15 2L Milk"), (15, "2L Milk"))
        self.assertEqual(parse_specification("For the car"), (1, "For the car"))

    def test_parse_bring_specification(self):
        self.assertEqual(parse_bring_specification(""), [(1, "")])
        self.assertEqual(parse_bring_specification("2"), [(2, "")])
        self.assertEqual(parse_bring_specification("2 Bio"), [(2, "Bio")])
        self.assertEqual(parse_bring_specification("2 Bio + 4 Bio"), [(2, "Bio"), (4, "Bio")])
        self.assertEqual(parse_bring_specification("2 + 4 Bio"), [(2, ""), (4, "Bio")])
        self.assertEqual(parse_bring_specification("Salt + Pepper"), [(1, "Salt + Pepper")])

    def test_format_specification(self):
        self.assertEqual(format_specification(1, ""), "")
        self.assertEqual(format_specification(2, ""), "2")
        self.assertEqual(format_specification(2, "Organic"), "2 Organic")
        self.assertEqual(format_specification(15, "2L Milk"), "15 2L Milk")

    def test_extract_amount_from_title(self):
        self.assertEqual(extract_amount_from_title("Milk"), ("Milk", 1))
        self.assertEqual(extract_amount_from_title("2 Milk"), ("Milk", 2))
        self.assertEqual(extract_amount_from_title("2x Milk"), ("Milk", 2))
        self.assertEqual(extract_amount_from_title("15 2L Milk"), ("2L Milk", 15))
        # Ensure quantity words 'Ein', 'Eine', 'One', 'Two', 'Zwei', 'Drei' extract item name and quantity
        self.assertEqual(extract_amount_from_title("Ein Apfel"), ("Apfel", 1))
        self.assertEqual(extract_amount_from_title("Eine Flasche Milch"), ("Flasche Milch", 1))
        self.assertEqual(extract_amount_from_title("One Milk"), ("Milk", 1))
        self.assertEqual(extract_amount_from_title("Two Milk"), ("Milk", 2))
        self.assertEqual(extract_amount_from_title("Zwei Flaschen"), ("Flaschen", 2))
        self.assertEqual(extract_amount_from_title("Drei Packungen"), ("Packungen", 3))
        # Ensure trailing model numbers are NOT parsed as quantity
        self.assertEqual(extract_amount_from_title("iPhone 15"), ("iPhone 15", 1))
        self.assertEqual(extract_amount_from_title("Studio 54"), ("Studio 54", 1))

    def test_parse_keep_item(self):
        item1 = parse_keep_item("Milk")
        self.assertEqual(item1.name, "Milk")
        self.assertEqual(item1.amount, 1)
        self.assertEqual(item1.comment, "")

        item2 = parse_keep_item("Milk (2)")
        self.assertEqual(item2.name, "Milk")
        self.assertEqual(item2.amount, 2)
        self.assertEqual(item2.comment, "")

        item3 = parse_keep_item("Milk (2 Bio)")
        self.assertEqual(item3.name, "Milk")
        self.assertEqual(item3.amount, 2)
        self.assertEqual(item3.comment, "Bio")

        item4 = parse_keep_item("Eine Flasche Milch (Bio)")
        self.assertEqual(item4.name, "Flasche Milch")
        self.assertEqual(item4.amount, 1)
        self.assertEqual(item4.comment, "Bio")

        item5 = parse_keep_item("iPhone 15 (2)")
        self.assertEqual(item5.name, "iPhone 15")
        self.assertEqual(item5.amount, 2)
        self.assertEqual(item5.comment, "")

    def test_format_keep_item(self):
        self.assertEqual(format_keep_item(ShoppingItem("Milk", 1, "")), "Milk")
        self.assertEqual(format_keep_item(ShoppingItem("Milk", 2, "")), "Milk (2)")
        self.assertEqual(format_keep_item(ShoppingItem("Milk", 2, "Bio")), "Milk (2 Bio)")

    def test_merge_duplicates(self):
        items = [
            ShoppingItem("Milk", 1, ""),
            ShoppingItem("Milk", 2, ""),
            ShoppingItem("Apples", 3, "Organic"),
        ]
        merged = merge_duplicates(items)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0].name, "Milk")
        self.assertEqual(merged[0].amount, 3)
        self.assertEqual(merged[1].name, "Apples")
        self.assertEqual(merged[1].amount, 3)

    def test_build_bring_items(self):
        items = [
            ShoppingItem("Milk", 2, ""),
            ShoppingItem("Milk", 4, "Bio"),
            ShoppingItem("Milk", 3, "Oat"),
        ]
        bring_items = build_bring_items(items)
        self.assertEqual(len(bring_items), 1)
        self.assertEqual(bring_items[0].name, "Milk")
        self.assertEqual(bring_items[0].comment, "2 + 4 Bio + 3 Oat")

    def test_non_destructive_delete_duplicates(self):
        item_a1 = MagicMock()
        item_a1.text = "Milk"

        item_a2 = MagicMock()
        item_a2.text = "Milk (2)"

        item_b = MagicMock()
        item_b.text = "Bread"

        keep_list = MagicMock()
        keep_list.unchecked = [item_a1, item_a2, item_b]

        delete_duplicates(keep_list)

        self.assertEqual(item_a1.text, "Milk (3)")
        item_a2.delete.assert_called_once()
        self.assertEqual(item_b.text, "Bread")
        item_b.delete.assert_not_called()

    def test_bring_language_code_default_none(self):
        self.assertIsNone(BRING_LANGUAGE_CODE)

    def test_bring_client_init_and_close(self):
        client = BringClient("test@example.com", "secret")
        self.assertIsNotNone(client._loop)
        client.close()
        self.assertTrue(client._loop.is_closed())

    def test_bring_client_require_client_raises_before_login(self):
        client = BringClient("test@example.com", "secret")
        with self.assertRaises(RuntimeError):
            client._require_client()
        client.close()

    def test_bring_client_delegation(self):
        client = BringClient("test@example.com", "secret")
        mock_bring = MagicMock()
        client._client = mock_bring

        # loadLists
        list_item = MagicMock()
        list_item.listUuid = "uuid-123"
        list_item.name = "Groceries"
        lists_response = MagicMock()
        lists_response.lists = [list_item]
        mock_bring.load_lists = AsyncMock(return_value=lists_response)

        result = client.loadLists()
        self.assertEqual(result, {"lists": [{"listUuid": "uuid-123", "name": "Groceries"}]})

        # getItems
        purchase_item = MagicMock()
        purchase_item.itemId = "Bread"
        purchase_item.specification = "Fresh"
        items_response = MagicMock()
        items_response.items.purchase = [purchase_item]
        mock_bring.get_list = AsyncMock(return_value=items_response)

        items = client.getItems("uuid-123")
        self.assertEqual(items, {"purchase": [{"name": "Bread", "specification": "Fresh"}]})

        # saveItem
        mock_bring.save_item = AsyncMock()
        client.saveItem("uuid-123", "Milk", "2L")
        mock_bring.save_item.assert_called_once_with("uuid-123", "Milk", "2L")

        # removeItem
        mock_bring.remove_item = AsyncMock()
        client.removeItem("uuid-123", "Milk")
        mock_bring.remove_item.assert_called_once_with("uuid-123", "Milk")

        # setListArticleLanguage
        mock_bring.set_list_article_language = AsyncMock()
        mock_bring.reload_user_list_settings = AsyncMock()
        mock_bring.reload_article_translations = AsyncMock()
        client.setListArticleLanguage("uuid-123", "de-DE")
        mock_bring.set_list_article_language.assert_called_once_with("uuid-123", "de-DE")
        mock_bring.reload_user_list_settings.assert_called_once()
        mock_bring.reload_article_translations.assert_called_once()

        client.close()

    def _run_bidirectional_sync(self, keep_items, bring_items, cached_items):
        import src.app as app

        with patch.object(app, "SYNC_MODE", 0), \
                patch.object(app, "keep", MagicMock()), \
                patch.object(app, "delete_old_items"), \
                patch.object(app, "delete_duplicates"), \
                patch.object(app, "getAllItemsKeep", return_value=keep_items), \
                patch.object(app, "getAllItemsBring", return_value=bring_items), \
                patch.object(app, "load_cached_list", return_value=cached_items), \
                patch.object(app, "save_list"), \
                patch.object(app, "apply_list") as apply_list:
            app.sync(MagicMock(), {"listUuid": "uuid-123"})

        return [item.name for item in apply_list.call_args[0][0]]

    def test_sync_keeps_item_added_on_both_sides(self):
        # Same item added in Google Keep and Bring between two syncs
        names = self._run_bidirectional_sync(
            keep_items=[ShoppingItem("Milk")],
            bring_items=[ShoppingItem("Milk")],
            cached_items=[],
        )
        self.assertEqual(names, ["Milk"])

    def test_sync_keeps_items_without_cached_list(self):
        # First run: no cached list yet, items already on both sides
        names = self._run_bidirectional_sync(
            keep_items=[ShoppingItem("Milk"), ShoppingItem("Bread")],
            bring_items=[ShoppingItem("Milk"), ShoppingItem("Bread")],
            cached_items=None,
        )
        self.assertEqual(sorted(names), ["Bread", "Milk"])
