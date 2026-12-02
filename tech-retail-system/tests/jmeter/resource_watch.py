"""Sample whole-machine Windows CPU and available RAM during a local load run."""
import argparse
import csv
import ctypes
from ctypes import wintypes as w
from datetime import datetime, timezone, timedelta
from pathlib import Path
import time

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--run-dir',required=True)
args=parser.parse_args()
run=Path(args.run_dir).resolve()
assert run.is_dir()
kernel=ctypes.WinDLL('kernel32',use_last_error=True)
kernel.GetSystemTimes.argtypes=[ctypes.POINTER(w.FILETIME)]*3

class Memory(ctypes.Structure):
    _fields_=[('length',w.DWORD),('load',w.DWORD)]+[(name,ctypes.c_ulonglong) for name in
        ['total','available','page_total','page_available','virtual_total','virtual_available','extended']]

def value(ft):return (ft.dwHighDateTime<<32)+ft.dwLowDateTime
def cpu_times():
    idle,kr,us=w.FILETIME(),w.FILETIME(),w.FILETIME()
    kernel.GetSystemTimes(ctypes.byref(idle),ctypes.byref(kr),ctypes.byref(us))
    return value(idle),value(kr)+value(us)

previous=cpu_times()
start=time.monotonic()
with (run/'resources.csv').open('w',newline='',encoding='utf-8') as f:
    writer=csv.DictWriter(f,fieldnames=['timestamp','elapsed_s','cpu_percent','available_ram_mb'])
    writer.writeheader()
    while time.monotonic()-start<1200 and not (run/'monitor.stop').exists():
        current=cpu_times();total=current[1]-previous[1]
        cpu=100*(1-(current[0]-previous[0])/total) if total else 0
        previous=current
        memory=Memory();memory.length=ctypes.sizeof(memory)
        kernel.GlobalMemoryStatusEx(ctypes.byref(memory))
        writer.writerow({'timestamp':datetime.now(timezone(timedelta(hours=7))).isoformat(),
                         'elapsed_s':round(time.monotonic()-start,2),'cpu_percent':round(cpu,2),
                         'available_ram_mb':round(memory.available/1024**2,2)})
        f.flush()
        time.sleep(1)
print('Resource monitor finished')
