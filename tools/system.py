from datetime import datetime

from tools import tool


@tool("get_current_time", "Get the current local date and time on the user's PC.", {})
def get_current_time():
    return datetime.now().strftime("%A %d %B %Y, %H:%M")
