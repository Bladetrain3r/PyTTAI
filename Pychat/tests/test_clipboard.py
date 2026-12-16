import base64
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from lmchat.core.controllers import ClipboardController
from lmchat.core.models import CommandResult
from lmchat.features.clipboard import create_paste_handler


class ClipboardControllerTests(unittest.TestCase):
    def test_encodes_clipboard_image(self):
        image = Image.new("RGBA", (2, 3), color=(0, 0, 0, 255))
        with patch(
            "lmchat.core.controllers.ImageGrab.grabclipboard",
            return_value=image,
        ):
            result = ClipboardController.get_image()

        self.assertTrue(result.success)
        self.assertEqual(result.content["format"], "png")
        self.assertEqual(result.content["width"], 2)
        self.assertEqual(result.content["height"], 3)
        self.assertTrue(base64.b64decode(result.content["data"]).startswith(b"\x89PNG"))


class PasteHandlerTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_sends_clipboard_image(self):
        clipboard = SimpleNamespace(
            is_image_available=Mock(return_value=True),
            get_image=Mock(return_value=CommandResult.success_data({
                "data": "encoded-image",
                "format": "png",
            })),
            get_clipboard=Mock(),
        )
        controller = SimpleNamespace(
            clipboard=clipboard,
            send_image=Mock(),
            send_message=Mock(),
            status=Mock(),
        )

        result = create_paste_handler(controller)("Describe this image")

        self.assertIsNone(result)
        controller.send_image.assert_called_once_with(
            "Describe this image", "encoded-image", "png"
        )
        controller.send_message.assert_not_called()
        clipboard.get_clipboard.assert_not_called()

    def test_falls_back_to_text_when_clipboard_has_no_image(self):
        clipboard = SimpleNamespace(
            is_image_available=Mock(return_value=True),
            get_image=Mock(return_value=CommandResult.error("No image")),
            get_clipboard=Mock(return_value=CommandResult.success_text("copied text")),
        )
        controller = SimpleNamespace(
            clipboard=clipboard,
            send_image=Mock(),
            send_message=Mock(),
            status=Mock(),
        )

        result = create_paste_handler(controller)("")

        self.assertIsNone(result)
        controller.send_image.assert_not_called()
        controller.send_message.assert_called_once_with("copied text")


if __name__ == "__main__":
    unittest.main()
