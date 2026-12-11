"""Anki add-on entry point."""

try:
    import aqt
except ModuleNotFoundError as error:
    if error.name != "aqt":
        raise
else:
    if aqt.mw is not None:
        from .dialog import MakerDialog, add_browser_menu

        _dialog = None

        def _closed():
            global _dialog
            _dialog = None

        def _open():
            global _dialog
            if aqt.mw.col is None:
                return
            if _dialog is None:
                _dialog = MakerDialog(aqt.mw, _closed)
            _dialog.show()
            _dialog.raise_()
            _dialog.activateWindow()

        def _close_for_profile():
            if _dialog is not None:
                _dialog.dispose()

        aqt.mw.form.menuTools.addAction("例句制卡…", _open)
        aqt.gui_hooks.browser_menus_did_init.append(add_browser_menu)
        aqt.gui_hooks.profile_will_close.append(_close_for_profile)
