import sys

from core.identity import WINDOWS_APP_ID
from gui.app import ModernEnglishApp


def main():
    if sys.platform == "win32":
        from ctypes import windll
        windll.shell32.SetCurrentProcessExplicitAppUserModelID(WINDOWS_APP_ID)
    app = ModernEnglishApp()
    app.mainloop()


if __name__ == "__main__":
    main()
