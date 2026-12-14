import sys

from PySide6.QtWidgets import QApplication

from gorilla import theme
from gorilla.ui import MainWindow, app_icon


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Gorilla")
    app.setStyle("Fusion")  # consistent look: the native Windows style ignores parts of the stylesheet
    app.setFont(theme.font(13))
    app.setStyleSheet(theme.QSS)
    app.setWindowIcon(app_icon())
    w = MainWindow()
    w.show()
    if len(sys.argv) > 1:  # "Open with…" / drag onto the exe
        w.load(sys.argv[1])
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
