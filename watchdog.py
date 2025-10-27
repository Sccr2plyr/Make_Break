# ==========================================
# watchdog.py — simple system watchdog helper
# ==========================================
from machine import WDT

_wdt = None

def start_watchdog(timeout_ms=10000):
    """Start watchdog timer (default 10 s)."""
    global _wdt
    if _wdt is None:
        _wdt = WDT(timeout=timeout_ms)
    return _wdt

def feed():
    """Reset watchdog timer to prevent reboot."""
    if _wdt:
        _wdt.feed()
