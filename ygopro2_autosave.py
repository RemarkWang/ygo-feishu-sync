#!/usr/bin/env python3
import argparse
import ctypes
import os
import struct
import tempfile
import shutil
import subprocess
import sys
import time
import traceback
import zlib
from pathlib import Path


REPLAY_DIR = Path("/Users/remark/Library/Application Support/MyCardLibrary/ygopro2/replay")
TARGET_DIR = REPLAY_DIR / "游戏王agent"
LOCK_FILE = Path("/tmp/ygopro2_autosave.lock")
SCREENSHOT_FILE = Path("/tmp/ygopro2_autosave_screen.png")


class CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


def native_click_absolute(x: int, y: int) -> bool:
    try:
        app_services = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
        )
        app_services.CGEventCreateMouseEvent.restype = ctypes.c_void_p
        app_services.CGEventCreateMouseEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            CGPoint,
            ctypes.c_uint32,
        ]
        app_services.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
        app_services.CFRelease.argtypes = [ctypes.c_void_p]

        point = CGPoint(float(x), float(y))
        for event_type in (5, 1, 2):  # move, left down, left up
            event = app_services.CGEventCreateMouseEvent(None, event_type, point, 0)
            if not event:
                return False
            app_services.CGEventPost(0, event)
            app_services.CFRelease(event)
            time.sleep(0.04)
        return True
    except Exception as e:
        print(f"[native-click-error] {e}", flush=True)
        return False


def frontmost_process_name() -> str:
    script = 'tell application "System Events" to return name of processes whose frontmost is true'
    try:
        res = subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=12,
            check=False,
        )
        return (res.stdout or "").strip().split(",")[0].strip()
    except Exception:
        return ""


def activate_ygopro2() -> bool:
    script = '''
tell application "System Events"
  if exists process "YGOPro2" then
    set frontmost of process "YGOPro2" to true
    return "ok"
  end if
  if exists process "ygopro2" then
    set frontmost of process "ygopro2" to true
    return "ok"
  end if
end tell
return "none"
'''
    try:
        res = subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=12,
            check=False,
        )
        return (res.stdout or "").strip().lower() == "ok"
    except Exception:
        return False


def parse_png_rgba(path: Path):
    raw = path.read_bytes()
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("not_png")
    pos = 8
    width = height = color_type = bit_depth = None
    idat = []
    while pos < len(raw):
        length = struct.unpack(">I", raw[pos:pos + 4])[0]
        kind = raw[pos + 4:pos + 8]
        data = raw[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, bit_depth, color_type = struct.unpack(">IIBB", data[:10])[:4]
        elif kind == b"IDAT":
            idat.append(data)
        elif kind == b"IEND":
            break
    if bit_depth != 8 or color_type not in (2, 6):
        raise ValueError(f"unsupported_png bit={bit_depth} color={color_type}")
    channels = 4 if color_type == 6 else 3
    stride = width * channels
    decompressed = zlib.decompress(b"".join(idat))
    rows = []
    i = 0
    prev = bytearray(stride)
    for _ in range(height):
        filt = decompressed[i]
        i += 1
        row = bytearray(decompressed[i:i + stride])
        i += stride
        for x in range(stride):
            left = row[x - channels] if x >= channels else 0
            up = prev[x]
            up_left = prev[x - channels] if x >= channels else 0
            if filt == 1:
                row[x] = (row[x] + left) & 0xFF
            elif filt == 2:
                row[x] = (row[x] + up) & 0xFF
            elif filt == 3:
                row[x] = (row[x] + ((left + up) // 2)) & 0xFF
            elif filt == 4:
                p = left + up - up_left
                pa = abs(p - left)
                pb = abs(p - up)
                pc = abs(p - up_left)
                pr = left if pa <= pb and pa <= pc else up if pb <= pc else up_left
                row[x] = (row[x] + pr) & 0xFF
        rows.append(row)
        prev = row
    return width, height, channels, rows


def sample_region(rows, channels, width, height, x1, y1, x2, y2, step=4):
    xs = range(max(0, int(width * x1)), min(width, int(width * x2)), step)
    ys = range(max(0, int(height * y1)), min(height, int(height * y2)), step)
    total = dark = bright_neutral = 0
    for y in ys:
        row = rows[y]
        for x in xs:
            idx = x * channels
            r, g, b = row[idx], row[idx + 1], row[idx + 2]
            total += 1
            brightness = (r + g + b) / 3
            if brightness < 75:
                dark += 1
            if r > 145 and g > 145 and b > 145 and max(r, g, b) - min(r, g, b) < 70:
                bright_neutral += 1
    return total, dark, bright_neutral


def replay_dialog_visible(debug=False) -> bool:
    try:
        subprocess.run(["/usr/sbin/screencapture", "-x", str(SCREENSHOT_FILE)], timeout=2, check=True)
        width, height, channels, rows = parse_png_rgba(SCREENSHOT_FILE)
        total, dark, bright = sample_region(rows, channels, width, height, 0.38, 0.36, 0.65, 0.66)
        button_total, _, button_bright = sample_region(rows, channels, width, height, 0.46, 0.53, 0.57, 0.60, step=2)
        dark_ratio = dark / max(1, total)
        bright_ratio = button_bright / max(1, button_total)
        if debug:
            print(f"[detect] screen={width}x{height} dark={dark_ratio:.3f} buttonBright={bright_ratio:.3f}", flush=True)
        return dark_ratio > 0.76
    except Exception as e:
        if debug:
            print(f"[detect] failed: {e}", flush=True)
        return False


def desktop_bounds_points():
    script = 'tell application "Finder" to get bounds of window of desktop'
    try:
        res = subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=12,
            check=False,
        )
        vals = [float(v.strip()) for v in (res.stdout or "").strip().split(",")]
        if len(vals) == 4 and vals[2] > vals[0] and vals[3] > vals[1]:
            return vals
    except Exception:
        pass
    return [0.0, 0.0, 1470.0, 956.0]


def locate_save_button(debug=False):
    try:
        subprocess.run(["/usr/sbin/screencapture", "-x", str(SCREENSHOT_FILE)], timeout=2, check=True)
        width, height, channels, rows = parse_png_rgba(SCREENSHOT_FILE)
        x_min, x_max = int(width * 0.38), int(width * 0.68)
        y_min, y_max = int(height * 0.53), int(height * 0.585)
        xs = []
        ys = []
        for y in range(y_min, y_max):
            row = rows[y]
            for x in range(x_min, x_max):
                idx = x * channels
                r, g, b = row[idx], row[idx + 1], row[idx + 2]
                if r > 145 and g > 145 and b > 145 and max(r, g, b) - min(r, g, b) < 85:
                    xs.append(x)
                    ys.append(y)
        if len(xs) < 80:
            if debug:
                print(f"[locate] not enough bright pixels: {len(xs)}", flush=True)
            return None

        bounds = desktop_bounds_points()
        point_w = bounds[2] - bounds[0]
        point_h = bounds[3] - bounds[1]
        scale_x = width / point_w
        scale_y = height / point_h
        click_x = int((sum(xs) / len(xs)) / scale_x + bounds[0])
        click_y = int((sum(ys) / len(ys)) / scale_y + bounds[1])
        if debug:
            print(
                f"[locate] pixels={len(xs)} png={width}x{height} scale={scale_x:.2f},{scale_y:.2f} click={click_x},{click_y}",
                flush=True,
            )
        return click_x, click_y
    except Exception as e:
        if debug:
            print(f"[locate] failed: {e}", flush=True)
        return None


def click_absolute(x: int, y: int) -> bool:
    if native_click_absolute(x, y):
        return True
    script = f'tell application "System Events" to click at {{{x}, {y}}}'
    res = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, timeout=3, check=False)
    if res.returncode != 0:
        print(f"[click-error] {res.stderr.strip()}", flush=True)
        return False
    return True


def click_save_button_once(click_x: int, click_y: int, debug=False, blind=False, activate=False) -> bool:
    if activate:
        activate_ygopro2()
        time.sleep(0.15)
    front = frontmost_process_name()
    if front.lower() != "ygopro2":
        if debug:
            print(f"[skip] frontmost={front or '-'}", flush=True)
        return False
    if not blind and not replay_dialog_visible(debug=debug):
        return False
    located = None if blind else locate_save_button(debug=debug)
    if located:
        click_x, click_y = located
    if debug:
        print(f"[click-try] front={front} x={click_x} y={click_y}", flush=True)
    return click_absolute(click_x, click_y)


def list_replay_files() -> set[str]:
    if not REPLAY_DIR.exists():
        return set()
    out = set()
    for p in REPLAY_DIR.iterdir():
        if p.is_file() and p.suffix.lower() in (".yrp", ".yrp3d"):
            out.add(p.name)
    return out


def move_new_replays(baseline: set[str], moved_log: list[str]) -> set[str]:
    TARGET_DIR.mkdir(parents=True, exist_ok=True)
    now_files = list_replay_files()
    new_files = sorted(now_files - baseline)
    for name in new_files:
        src = REPLAY_DIR / name
        if not src.exists():
            continue
        ts = time.strftime("%Y%m%d-%H%M%S")
        dst = TARGET_DIR / f"{ts}_{name}"
        n = 1
        while dst.exists():
            dst = TARGET_DIR / f"{ts}_{n}_{name}"
            n += 1
        shutil.move(str(src), str(dst))
        moved_log.append(dst.name)
        moved_log[:] = moved_log[-30:]
        print(f"[move] {src.name} -> {dst}", flush=True)
    baseline |= set(new_files)
    return baseline


def write_lock_or_exit():
    if LOCK_FILE.exists():
        try:
            old_pid = int(LOCK_FILE.read_text(encoding="utf-8").strip() or "0")
        except Exception:
            old_pid = 0
        if old_pid > 0:
            try:
                os.kill(old_pid, 0)
                print(f"[exit] lock exists: {LOCK_FILE}", flush=True)
                sys.exit(1)
            except OSError:
                pass
    LOCK_FILE.write_text(str(os.getpid()), encoding="utf-8")


def clear_lock():
    try:
        if LOCK_FILE.exists():
            LOCK_FILE.unlink()
    except Exception:
        pass


def main():
    parser = argparse.ArgumentParser(description="YGOPro2 自动保存录像助手")
    parser.add_argument("--interval", type=float, default=1.2, help="轮询间隔秒")
    parser.add_argument("--no-move", action="store_true", help="只自动点击保存，不搬运 replay")
    parser.add_argument("--debug", action="store_true", help="输出识别与点击诊断日志")
    parser.add_argument("--blind", action="store_true", help="调试用：YGOPro2 前台时不做弹窗识别，直接点击保存区域")
    parser.add_argument("--activate", action="store_true", help="每轮检测前先把 YGOPro2 置前")
    parser.add_argument("--once", action="store_true", help="只尝试一次点击并搬运，然后退出")
    parser.add_argument("--click-x", type=int, default=807, help="保存录像按钮屏幕横坐标")
    parser.add_argument("--click-y", type=int, default=539, help="保存录像按钮屏幕纵坐标")
    args = parser.parse_args()

    write_lock_or_exit()
    baseline = list_replay_files()
    moved_log: list[str] = []
    print("[start] YGOPro2 自动保存已启动", flush=True)
    print(f"[info] replay dir: {REPLAY_DIR}", flush=True)
    if not args.no_move:
        print(f"[info] target dir: {TARGET_DIR}", flush=True)
    print("[hint] 若无法点击按钮，请给 Terminal 开启“辅助功能”权限", flush=True)

    try:
        if args.once:
            clicked = click_save_button_once(
                args.click_x,
                args.click_y,
                debug=True,
                blind=args.blind,
                activate=args.activate,
            )
            print(f"[once] clicked={clicked}", flush=True)
            if not args.no_move:
                for _ in range(8):
                    time.sleep(1.0)
                    before = len(moved_log)
                    baseline = move_new_replays(baseline, moved_log)
                    if len(moved_log) > before:
                        break
            return

        while True:
            clicked = click_save_button_once(
                args.click_x,
                args.click_y,
                debug=args.debug,
                blind=args.blind,
                activate=args.activate,
            )
            if clicked:
                print(f"[click] 保存录像按钮已点击 @ {time.strftime('%H:%M:%S')}", flush=True)
                time.sleep(1.5)
            if not args.no_move:
                baseline = move_new_replays(baseline, moved_log)
            time.sleep(max(0.3, args.interval))
    except KeyboardInterrupt:
        print("\n[stop] 手动停止", flush=True)
    finally:
        clear_lock()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("[fatal] unexpected error", flush=True)
        traceback.print_exc()
        clear_lock()
        raise
