import sys


def selftest() -> int:
    """Kiểm tra bản đóng gói có đủ thư viện và model OCR; GitHub Actions chạy sau khi build."""
    import cv2
    import numpy as np

    from . import backend, vision
    from .ui import main_window  # noqa: F401
    if sys.platform == "win32":
        import pynput.keyboard  # noqa: F401
        import pynput.mouse  # noqa: F401
    backend.create().find()
    img = np.full((40, 170, 3), 30, np.uint8)
    cv2.putText(img, "1,234", (8, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
    return 0 if vision.parse_money(vision.read_line(img)) == 1234 else 1


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    from PySide6.QtWidgets import QApplication

    from . import updater
    from .ui.main_window import APP, MainWindow
    from .ui import theme
    updater.cleanup()
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    theme.apply(app)
    window = MainWindow()
    window.show()
    window.start_listener()
    if window.settings["check_updates"]:
        window.check_update()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
