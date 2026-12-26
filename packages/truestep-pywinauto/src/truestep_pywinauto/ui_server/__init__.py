"""The generic UI tools of flowir (level L0): ``ui.focus_element``, ``ui.send_keys``, ``ui.wait_element``,
``ui.press_button``, ``ui.click_element``, ``ui.run_application``, ``ui.get_window``, ``ui.close_window``, ``ui.set_text``.
See spec/ui.md. The logic is platform independent; the Windows backend is ``uia_backend`` (pywinauto) and the MCP wiring
is ``server``."""
