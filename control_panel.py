from __future__ import annotations

import os
import queue
import signal
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk


ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
MAIN_MODULE = "bot.main"


class BotControlPanel:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("QeYsAr-Dev Telegram Project Manager")
        self.root.geometry("720x520")
        self.root.minsize(650, 450)

        self.process: subprocess.Popen[str] | None = None
        self.output_queue: queue.Queue[str] = queue.Queue()

        self.status_var = tk.StringVar(value="STOPPED")

        self._build_ui()
        self._refresh_output()
        self._refresh_status()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root, padding=20)
        container.pack(fill="both", expand=True)

        title = ttk.Label(
            container,
            text="QeYsAr-Dev Telegram Project Manager",
            font=("Segoe UI", 18, "bold"),
        )
        title.pack(pady=(0, 6))

        subtitle = ttk.Label(
            container,
            text="Bot Control Panel",
            font=("Segoe UI", 10),
        )
        subtitle.pack(pady=(0, 18))

        status_frame = ttk.Frame(container)
        status_frame.pack(fill="x", pady=(0, 15))

        ttk.Label(
            status_frame,
            text="Status:",
            font=("Segoe UI", 11, "bold"),
        ).pack(side="left")

        self.status_label = ttk.Label(
            status_frame,
            textvariable=self.status_var,
            font=("Segoe UI", 11, "bold"),
        )
        self.status_label.pack(side="left", padx=(8, 0))

        buttons = ttk.Frame(container)
        buttons.pack(fill="x", pady=(0, 15))

        self.start_button = ttk.Button(
            buttons,
            text="START",
            command=self.start_bot,
        )
        self.start_button.pack(side="left", padx=(0, 8))

        self.stop_button = ttk.Button(
            buttons,
            text="STOP",
            command=self.stop_bot,
        )
        self.stop_button.pack(side="left", padx=8)

        self.restart_button = ttk.Button(
            buttons,
            text="RESTART",
            command=self.restart_bot,
        )
        self.restart_button.pack(side="left", padx=8)

        self.clear_button = ttk.Button(
            buttons,
            text="CLEAR LOG",
            command=self.clear_log,
        )
        self.clear_button.pack(side="left", padx=8)

        log_frame = ttk.LabelFrame(
            container,
            text="Bot Output",
            padding=8,
        )
        log_frame.pack(fill="both", expand=True)

        self.log_text = tk.Text(
            log_frame,
            wrap="word",
            font=("Consolas", 10),
            state="disabled",
        )
        self.log_text.pack(side="left", fill="both", expand=True)

        scrollbar = ttk.Scrollbar(
            log_frame,
            orient="vertical",
            command=self.log_text.yview,
        )
        scrollbar.pack(side="right", fill="y")

        self.log_text.configure(yscrollcommand=scrollbar.set)

    def _log(self, text: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _refresh_output(self) -> None:
        try:
            while True:
                message = self.output_queue.get_nowait()
                self._log(message)
        except queue.Empty:
            pass

        self.root.after(100, self._refresh_output)

    def _refresh_status(self) -> None:
        running = self.process is not None and self.process.poll() is None

        if running:
            self.status_var.set("RUNNING")
            self.start_button.configure(state="disabled")
            self.stop_button.configure(state="normal")
            self.restart_button.configure(state="normal")
        else:
            self.status_var.set("STOPPED")
            self.start_button.configure(state="normal")
            self.stop_button.configure(state="disabled")
            self.restart_button.configure(state="disabled")

            if self.process is not None:
                self.process = None

        self.root.after(500, self._refresh_status)

    def _read_output(self, process: subprocess.Popen[str]) -> None:
        if process.stdout is None:
            return

        for line in iter(process.stdout.readline, ""):
            if line:
                self.output_queue.put(line)

        return_code = process.wait()

        self.output_queue.put(
            f"\n[Bot process exited with code {return_code}]\n"
        )

    def start_bot(self) -> None:
        if self.process is not None and self.process.poll() is None:
            return

        if not PYTHON.exists():
            messagebox.showerror(
                "Python Environment Error",
                f"Virtual environment not found:\n{PYTHON}",
            )
            return

        env = os.environ.copy()

        try:
            self.process = subprocess.Popen(
                [
                    str(PYTHON),
                    "-m",
                    MAIN_MODULE,
                ],
                cwd=str(ROOT),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        except OSError as exc:
            messagebox.showerror(
                "Start Error",
                str(exc),
            )
            self.process = None
            return

        self.output_queue.put(
            "\n========== BOT STARTED ==========\n"
        )

        threading.Thread(
            target=self._read_output,
            args=(self.process,),
            daemon=True,
        ).start()

    def stop_bot(self) -> None:
        if self.process is None or self.process.poll() is not None:
            return

        try:
            self.process.send_signal(signal.CTRL_BREAK_EVENT)
        except (OSError, ValueError):
            try:
                self.process.terminate()
            except OSError:
                pass

        self.output_queue.put(
            "\n========== STOP REQUEST SENT ==========\n"
        )

    def restart_bot(self) -> None:
        self.stop_bot()

        def delayed_start() -> None:
            self.root.after(1500, self.start_bot)

        delayed_start()

    def clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _on_close(self) -> None:
        if self.process is not None and self.process.poll() is None:
            answer = messagebox.askyesno(
                "Bot is Running",
                "The bot is still running.\n\nStop it and close the panel?",
            )

            if not answer:
                return

            self.stop_bot()

        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    BotControlPanel(root)
    root.mainloop()


if __name__ == "__main__":
    main()
