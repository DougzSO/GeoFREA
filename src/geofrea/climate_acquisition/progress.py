"""Progress monitor of a long acquisition: console line, `progress.json`, `progress.csv`, `events.jsonl`, `errors.log`, `summary.md`.

Every figure is measured; a field that is not available prints N/D. A background thread beats every 10 s without any network call.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

import psutil


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class ProgressMonitor:
    def __init__(
        self,
        run_dir: Path,
        strategy: str,
        total_files: int,
        total_bytes: int | None,
        *,
        beat_s: float = 10.0,
        console=print,
    ):
        self.dir = Path(run_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.strategy, self.total_files, self.total_bytes = strategy, total_files, total_bytes
        self.done = self.failed = self.bytes = 0
        self.probe = (
            None  # callable returning the bytes of a transfer in flight (size of its .part file)
        )
        self.state, self.last_event, self.last_error = "INIT", "N/D", "N/D"
        self.t0 = time.time()
        self.console = console
        self._lock = threading.Lock()
        self._samples: list[tuple[float, int]] = []
        self._proc = psutil.Process(os.getpid())
        self._proc.cpu_percent(None)
        self.max_rss = 0.0
        self._stop = threading.Event()
        self._beat_s = beat_s
        self._csv = open(self.dir / "progress.csv", "a", newline="", encoding="utf-8")  # noqa: SIM115 - kept open for the life of the monitor, closed in close()
        self._writer = csv.writer(self._csv)
        if self._csv.tell() == 0:
            self._writer.writerow(
                [
                    "ts",
                    "state",
                    "files_done",
                    "bytes",
                    "mbps_now",
                    "cpu_pct",
                    "rss_mb",
                    "disk_free_gb",
                ]
            )
        self._thread = threading.Thread(target=self._beat, daemon=True)
        self._thread.start()

    def event(self, name: str, **fields) -> None:
        rec = {
            "ts": now_iso(),
            "event": name,
            "strategy": self.strategy,
            "pid": os.getpid(),
            **fields,
        }
        with self._lock:
            with open(self.dir / "events.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")
            self.last_event = f"{name} {fields.get('file', '')}".strip()
            if name in ("ERROR", "RETRY"):
                self.last_error = str(fields.get("error", ""))[:160]
                with open(self.dir / "errors.log", "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec) + "\n")

    def add_bytes(self, n: int) -> None:
        self.bytes += n

    def total_bytes_done(self) -> int:
        return self.bytes + (self.probe() if self.probe else 0)

    def snapshot(self) -> dict:
        elapsed = time.time() - self.t0
        recent = [s for s in self._samples if s[0] >= time.time() - 30]
        now_mbps = (
            (recent[-1][1] - recent[0][1]) / (recent[-1][0] - recent[0][0]) / 1e6
            if len(recent) > 1 and recent[-1][0] > recent[0][0]
            else None
        )
        done = self.total_bytes_done()
        avg = done / elapsed / 1e6 if elapsed > 0 and done else None
        rss = self._proc.memory_info().rss / 1e6
        self.max_rss = max(self.max_rss, rss)
        return {
            "ts": now_iso(),
            "strategy": self.strategy,
            "pid": os.getpid(),
            "state": self.state,
            "files_total": self.total_files,
            "files_done": self.done,
            "files_failed": self.failed,
            "files_pending": self.total_files - self.done - self.failed,
            "bytes_expected": self.total_bytes,
            "bytes_done": done,
            "percent": 100 * done / self.total_bytes if self.total_bytes else None,
            "mbps_now": now_mbps,
            "mbps_avg": avg,
            "eta_s": (self.total_bytes - done) / (avg * 1e6) if avg and self.total_bytes else None,
            "elapsed_s": elapsed,
            "cpu_pct": self._proc.cpu_percent(None),
            "rss_mb": rss,
            "max_rss_mb": self.max_rss,
            "disk_free_gb": shutil.disk_usage(self.dir).free / 1e9,
            "last_event": self.last_event,
            "last_error": self.last_error,
        }

    def _beat(self) -> None:
        n = 0
        while not self._stop.wait(self._beat_s):
            n += 1
            self._samples = [*self._samples, (time.time(), self.total_bytes_done())][-12:]
            s = self.snapshot()
            (self.dir / "progress.json").write_text(json.dumps(s, indent=1), encoding="utf-8")
            if n % 3 == 0:
                self._writer.writerow(
                    [
                        s["ts"],
                        s["state"],
                        s["files_done"],
                        s["bytes_done"],
                        s["mbps_now"],
                        s["cpu_pct"],
                        round(s["rss_mb"], 1),
                        round(s["disk_free_gb"], 1),
                    ]
                )
                self._csv.flush()
            self.console(self.line(s))

    @staticmethod
    def line(s: dict) -> str:
        def f(v, fmt="{:.1f}", unit=""):
            return "N/D" if v is None else fmt.format(v) + unit

        exp = None if s["bytes_expected"] is None else s["bytes_expected"] / 1e6
        return (
            f"[{s['ts']}] {s['strategy']} {s['state']} files {s['files_done']}/{s['files_total']} fail {s['files_failed']} | "
            f"{s['bytes_done'] / 1e6:.1f}/{f(exp)} MB ({f(s['percent'])}%) | now {f(s['mbps_now'], unit=' MB/s')} "
            f"avg {f(s['mbps_avg'], unit=' MB/s')} ETA {f(s['eta_s'], '{:.0f}', ' s')} | CPU {s['cpu_pct']:.0f}% "
            f"RSS {s['rss_mb']:.0f} MB free {s['disk_free_gb']:.0f} GB | last: {s['last_event']} | err: {s['last_error']}"
        )

    def close(self) -> dict:
        self._stop.set()
        self._thread.join(timeout=2)
        s = self.snapshot()
        (self.dir / "progress.json").write_text(json.dumps(s, indent=1), encoding="utf-8")
        (self.dir / "summary.md").write_text(
            f"# {self.strategy}\n\n- state: {s['state']}\n- files: {s['files_done']}/{s['files_total']} (failed {s['files_failed']})\n"
            f"- bytes: {s['bytes_done']}\n- elapsed_s: {s['elapsed_s']:.1f}\n- mbps_avg: {s['mbps_avg']}\n- max_rss_mb: {s['max_rss_mb']:.0f}\n",
            encoding="utf-8",
        )
        self._csv.close()
        return s


__all__ = ["ProgressMonitor", "now_iso"]
