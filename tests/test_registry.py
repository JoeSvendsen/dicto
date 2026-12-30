"""
tests/test_registry.py
Тесты генерации реестровых ключей: экранирование путей, MultiSelectModel="Single",
12 медиа-расширений.
"""

from unittest.mock import MagicMock, patch

from dicto.constants import CONTEXT_MENU_KEY_NAME, CONTEXT_MENU_LABEL
from dicto.platform.win32_context_menu import (
    MEDIA_EXTENSIONS,
    get_command_line,
    register_menu,
    unregister_menu,
)


def test_media_extensions_count():
    assert len(MEDIA_EXTENSIONS) == 12
    for ext in MEDIA_EXTENSIONS:
        assert ext.startswith(".")


def test_command_line_formatting():
    cmd = get_command_line()
    assert cmd.endswith('"%1"')
    assert "whisper-transcribe.py" in cmd
    assert cmd.startswith('"')


def test_register_and_unregister_mock():
    mock_keys = {}

    def mock_create_key(hkey, subkey, reserved, access):
        mock_keys[subkey] = {}
        m = MagicMock()
        m.__enter__.return_value = subkey
        m.__exit__.return_value = None
        return m

    def mock_set_value(key, value_name, reserved, type_id, value):
        if key in mock_keys:
            mock_keys[key][value_name] = value

    def mock_delete_key(hkey, subkey):
        if subkey in mock_keys:
            del mock_keys[subkey]

    with patch("winreg.CreateKeyEx", side_effect=mock_create_key), \
         patch("winreg.SetValueEx", side_effect=mock_set_value), \
         patch("winreg.DeleteKey", side_effect=mock_delete_key):

        reg_count = register_menu()
        assert reg_count == 12

        sample_key = fr"Software\Classes\SystemFileAssociations\.mp3\shell\{CONTEXT_MENU_KEY_NAME}"
        assert sample_key in mock_keys
        assert mock_keys[sample_key].get("MultiSelectModel") == "Single"
        assert mock_keys[sample_key].get("") == CONTEXT_MENU_LABEL

        unreg_count = unregister_menu()
        assert unreg_count == 12
