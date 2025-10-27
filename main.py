# =====================================================
# main.py — Make/Break Tester with CSV Timing Config
# =====================================================
from machine import Pin, Timer, reset
from utime import sleep, sleep_ms
import micropython, gc, os
from watchdog import feed, start_watchdog

CONFIG_FILE = "timing_config.csv"
STATE_FILE  = "cycle_state.txt"

# Pre-allocate exception buffer
micropython.alloc_emergency_exception_buf(100)

# Heartbeat LED (1 Hz)
led = Pin(25, Pin.OUT)
def heartbeat(_t):
    led.toggle()
Timer().init(freq=1, mode=Timer.PERIODIC, callback=heartbeat)

# ---------- CSV Loader ----------
def load_timing_config():
    """Load timing variables (ms) from CSV file in root."""
    if not CONFIG_FILE in os.listdir():
        print("\n❌ Missing configuration file.")
        print("Expected file:", CONFIG_FILE)
        print("\nCreate a CSV file in the Pico root directory with the following format:")
        print("----------------------------------------------------")
        print("Variable,Value")
        print("DUT_RISE_TIME,20")
        print("DUT_ON_TIME,80")
        print("DUT_FALL_TIME,20")
        print("DUT_OFF_TIME,1640")
        print("BUFFER_TIME,153")
        print("ISO_RISE_TIME,20")
        print("ISO_FALL_TIME,20")
        print("----------------------------------------------------")
        print("\nOnce the file is uploaded, restart the Pico.")
        raise SystemExit

    try:
        timing = {}
        with open(CONFIG_FILE) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "Variable" in line:
                    continue
                name, value = [x.strip() for x in line.split(",")]
                timing[name] = int(value)
        print("\n✅ Loaded timing configuration:")
        for k, v in timing.items():
            print(f"  {k:<15} = {v} ms")
        return timing
    except Exception as e:
        print("\n⚠️  Error reading configuration file:", e)
        raise SystemExit
# ---------------------------------

# ---------- Cycle persistence ----------
def save_cycle(cycle: int):
    try:
        with open(STATE_FILE, "w") as f:
            f.write(str(cycle))
    except:
        pass

def load_cycle() -> int:
    try:
        with open(STATE_FILE) as f:
            return int(f.read().strip() or "0")
    except:
        return 0
# --------------------------------------

# Load timing data
timing = load_timing_config()
DUT_RISE_TIME = timing["DUT_RISE_TIME"]
DUT_ON_TIME   = timing["DUT_ON_TIME"]
DUT_FALL_TIME = timing["DUT_FALL_TIME"]
DUT_OFF_TIME  = timing["DUT_OFF_TIME"]
BUFFER_TIME   = timing["BUFFER_TIME"]
ISO_RISE_TIME = timing["ISO_RISE_TIME"]
ISO_FALL_TIME = timing["ISO_FALL_TIME"]

# Wait a few seconds before start
print("\nWaiting 5 seconds before start... (press Ctrl+C to cancel)")
for i in range(5, 0, -1):
    print(i)
    sleep(1)
print("Starting test...\n")

start_watchdog()

# ---------- Pin Map ----------
dut_pins      = [1, 2, 3, 4, 5, 6]
isolator_pins = [7, 8, 9, 10, 11, 12]
safety_pin    = 0
mains_pin     = 16

DUTS       = [Pin(p, Pin.OUT, value=0) for p in dut_pins]
ISOLATORS  = [Pin(p, Pin.OUT, value=0) for p in isolator_pins]
safety     = Pin(safety_pin, Pin.OUT, value=0)
mains      = Pin(mains_pin, Pin.IN, Pin.PULL_DOWN)

def actuate(pin: Pin, state: int, delay_ms: int):
    pin.value(state)
    sleep_ms(delay_ms)

# ---------- Timing math ----------
N = len(DUTS)
SLOT_DURATION = (
    ISO_RISE_TIME + DUT_RISE_TIME + DUT_ON_TIME +
    DUT_FALL_TIME + ISO_FALL_TIME + BUFFER_TIME
)
TAIL_DELAY = max(0, DUT_OFF_TIME - (N - 1) * SLOT_DURATION)
PERIOD = N * SLOT_DURATION + TAIL_DELAY

print(f"\n[Timing Summary]")
print(f"  SLOT_DURATION : {SLOT_DURATION} ms per DUT")
print(f"  TAIL_DELAY    : {TAIL_DELAY} ms added at end of round")
print(f"  PERIOD        : {PERIOD} ms between triggers on same DUT\n")

# ---------- Main Loop ----------
CYCLES = 2000
miss = 0
weld = 0
miss_track = []

start_cycle = load_cycle()
print(f"Resuming from cycle {start_cycle + 1}")

try:
    for cycle in range(start_cycle + 1, CYCLES + 1):
        feed()
        for i, dut in enumerate(DUTS):
            feed()
            iso = ISOLATORS[i]

            # --- ON Sequence ---
            actuate(iso, 1, ISO_RISE_TIME)
            actuate(dut, 1, DUT_RISE_TIME)
            sleep_ms(DUT_ON_TIME // 2)
            if mains.value() == 0:
                miss += 1
                miss_track.append((cycle, i + 1))
                print(f"[Cycle {cycle}] MISS on DUT {i+1}")
            sleep_ms(DUT_ON_TIME - DUT_ON_TIME // 2)

            # --- OFF Sequence ---
            actuate(dut, 0, DUT_FALL_TIME)
            actuate(iso, 0, ISO_FALL_TIME)

            # --- BUFFER (Weld check) ---
            sleep_ms(BUFFER_TIME // 2)
            if mains.value() == 1:
                weld += 1
                print(f"[Cycle {cycle}] WELD on DUT {i+1} — shutting down")
                raise RuntimeError("WELD detected")
            sleep_ms(BUFFER_TIME - BUFFER_TIME // 2)

            gc.collect()
            if (i + 1) % 2 == 0:
                print(f"Cycle {cycle}, DUT {i+1}, free mem={gc.mem_free()}")

        # --- End of full round ---
        if TAIL_DELAY:
            sleep_ms(TAIL_DELAY)

        save_cycle(cycle)
        print(f"Completed cycle {cycle}/{CYCLES}")

    print("\nAll cycles complete.")
    print(f"MISS={miss}, WELD={weld}")

except KeyboardInterrupt:
    print("\nStopped by user.")
except Exception as e:
    print("\nException:", e)

finally:
    print("\nShutting down outputs...")
    safety.value(0)
    for p in DUTS + ISOLATORS:
        p.value(0)
    sleep(1)

    try:
        if cycle >= CYCLES:
            print("All cycles complete — clearing resume file.")
            os.remove(STATE_FILE)
        else:
            print(f"Saving last completed cycle ({cycle}) for resume.")
            save_cycle(cycle)
    except Exception as e:
        print("File cleanup error:", e)

    if cycle >= CYCLES:
        print("\nTest complete. Holding idle (no restart).")
        while True:
            led.toggle()
            sleep(1)
    else:
        print("\nSystem reset in 3 seconds...")
        sleep(3)
        reset()
