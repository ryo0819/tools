"""pyautogui をスタブに置き換えて main.py の動きを確かめるテスト（画面やマウスは使わない）。

実行: cd skipAD && python -m unittest discover -s tests
"""
import importlib
import os
import sys
import types
import unittest
from unittest import mock

SKIPAD_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ImageNotFoundException(Exception):
    pass


def _fake_pyautogui():
    pag = types.ModuleType("pyautogui")
    pag.ImageNotFoundException = ImageNotFoundException
    pag.locateOnScreen = mock.MagicMock()
    pag.center = mock.MagicMock(side_effect=lambda box: (box[0] + box[2] // 2, box[1] + box[3] // 2))
    pag.click = mock.MagicMock()
    pag.keyDown = mock.MagicMock()
    pag.keyUp = mock.MagicMock()
    pag.press = mock.MagicMock()
    pag.screenshot = mock.MagicMock()
    pag.size = mock.MagicMock()
    return pag


class SkipAdTest(unittest.TestCase):
    def setUp(self):
        self.pag = _fake_pyautogui()
        patcher = mock.patch.dict(sys.modules, {"pyautogui": self.pag})
        patcher.start()
        self.addCleanup(patcher.stop)
        sys.path.insert(0, SKIPAD_DIR)
        self.addCleanup(sys.path.remove, SKIPAD_DIR)
        sys.modules.pop("main", None)
        self.main = importlib.import_module("main")
        self.addCleanup(sys.modules.pop, "main", None)

    def test_import_does_not_touch_keyboard(self):
        self.pag.keyDown.assert_not_called()
        self.pag.locateOnScreen.assert_not_called()

    def test_click_center_once_when_found(self):
        self.pag.locateOnScreen.return_value = (100, 200, 40, 20)
        self.assertTrue(self.main.find_and_click("ad1.png", 2))
        self.pag.locateOnScreen.assert_called_once()
        self.pag.click.assert_called_once_with(60, 105)

    def test_no_click_when_not_found(self):
        for result in (None, ImageNotFoundException()):
            with self.subTest(result=result):
                self.pag.click.reset_mock()
                if isinstance(result, Exception):
                    self.pag.locateOnScreen.side_effect = result
                else:
                    self.pag.locateOnScreen.side_effect = None
                    self.pag.locateOnScreen.return_value = result
                self.assertFalse(self.main.find_and_click("ad1.png", 2))
                self.pag.click.assert_not_called()

    def test_screen_scale(self):
        self.pag.size.return_value = (1440, 900)
        self.pag.screenshot.return_value = types.SimpleNamespace(size=(2880, 1800))
        self.assertEqual(self.main.screen_scale(), 2)
        self.pag.screenshot.return_value = types.SimpleNamespace(size=(1920, 1080))
        self.pag.size.return_value = (1920, 1080)
        self.assertEqual(self.main.screen_scale(), 1)

    def test_loop_waits_between_searches(self):
        self.pag.locateOnScreen.return_value = None
        self.pag.size.return_value = (1440, 900)
        self.pag.screenshot.return_value = types.SimpleNamespace(size=(2880, 1800))
        sleeps = []

        def fake_sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 3:
                raise KeyboardInterrupt

        with mock.patch.object(self.main.os.path, "isfile", return_value=True), \
                mock.patch.object(self.main.time, "sleep", side_effect=fake_sleep):
            with self.assertRaises(SystemExit):
                self.main.main()
        self.assertEqual(self.pag.locateOnScreen.call_count, 3)
        self.assertEqual(sleeps, [self.main.interval] * 3)

    def test_missing_image_exits_with_message(self):
        with mock.patch.object(self.main.os.path, "isfile", return_value=False):
            with self.assertRaises(SystemExit) as cm:
                self.main.main()
        self.assertIn("ad1.png", str(cm.exception.code))
        self.pag.keyDown.assert_not_called()


if __name__ == "__main__":
    unittest.main()
