from pywinauto import Desktop
from truestep_actions import ui_selector_actions

ui_selector_actions.wait_for_window_element(Desktop(backend="uia").window(title='ShareX - Hash checker'), Desktop(backend="uia").window(title='ShareX - Hash checker').child_window(auto_id='btnStartHashCheck', control_type='Button'), present=True, timeout=8)
Desktop(backend="uia").window(title='ShareX - Hash checker').child_window(auto_id='btnStartHashCheck', control_type='Button').invoke()
